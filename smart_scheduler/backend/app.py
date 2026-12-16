"""Planwise AI - Smart Scheduler backend (Flask + SQLite).

Run:  python app.py        then open http://127.0.0.1:5000
"""
import calendar
import csv
import io
import os
import re
import time
from datetime import date, datetime, timedelta

from flask import Flask, Response, g, jsonify, request, send_from_directory

import assistant
import db
from scheduler import find_conflicts, generate_schedule, priority_score

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.join(os.path.dirname(BASE_DIR), "frontend")

PRIORITIES = ("High", "Medium", "Low")
REPEATS = ("none", "daily", "weekly", "monthly")


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message, self.status = message, status


# ---------- validation helpers ----------
def parse_date(value, field="date"):
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise ApiError(f"Invalid {field}; use YYYY-MM-DD.")


def clean_task(data):
    """Validate and normalise task input from the client."""
    if not isinstance(data, dict):
        raise ApiError("Expected a JSON object.")
    title = str(data.get("title", "")).strip()
    if not title:
        raise ApiError("Task title is required.")
    if len(title) > 90:
        raise ApiError("Task title must be 90 characters or fewer.")
    deadline = parse_date(data.get("deadline"), "deadline").isoformat()
    due_time = str(data.get("dueTime") or "17:00")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", due_time):
        raise ApiError("Invalid due time; use HH:MM.")
    try:
        duration = int(data.get("duration"))
    except (TypeError, ValueError):
        raise ApiError("Duration must be a number of minutes.")
    if not 15 <= duration <= 600:
        raise ApiError("Duration must be between 15 and 600 minutes.")
    priority = data.get("priority", "Medium")
    if priority not in PRIORITIES:
        raise ApiError("Priority must be High, Medium or Low.")
    repeat = data.get("repeat", "none")
    if repeat not in REPEATS:
        raise ApiError("Repeat must be none, daily, weekly or monthly.")
    return {"title": title, "deadline": deadline, "dueTime": due_time, "duration": duration,
            "priority": priority, "repeat": repeat, "notes": str(data.get("notes", "")).strip()[:1000]}


def next_occurrence(deadline, repeat):
    d = date.fromisoformat(deadline)
    if repeat == "daily":
        return d + timedelta(days=1)
    if repeat == "weekly":
        return d + timedelta(days=7)
    # monthly: clamp to the last day of the next month (31 Jan -> 28/29 Feb)
    year, month = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def csv_safe(value):
    """Prevent spreadsheet formula injection when the CSV is opened in Excel."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


# ---------- app factory ----------
def create_app(db_path=None):
    app = Flask(__name__, static_folder=None)
    app.config["DB_PATH"] = db_path or os.environ.get("PLANWISE_DB", os.path.join(BASE_DIR, "planwise.db"))
    db.init_db(app.config["DB_PATH"])

    def conn():
        if "conn" not in g:
            g.conn = db.connect(app.config["DB_PATH"])
        return g.conn

    @app.teardown_appcontext
    def close_conn(_exc):
        c = g.pop("conn", None)
        if c is not None:
            c.close()

    def client_today():
        """The browser sends its local date so 'today' matches the user's timezone."""
        raw = request.args.get("today")
        return parse_date(raw, "today") if raw else date.today()

    def body():
        data = request.get_json(silent=True)
        if data is None:
            raise ApiError("Request body must be valid JSON.")
        return data

    def with_scores(tasks):
        now = datetime.now()
        for t in tasks:
            t["score"] = priority_score(t, now)
        return tasks

    def run_scheduler(today):
        pending = [t for t in db.list_tasks(conn()) if not t["done"]]
        if not pending:
            raise ApiError("Add at least one pending task first.")
        days = [(today + timedelta(days=i)).isoformat() for i in range(7)]
        entries, unscheduled = generate_schedule(pending, days)
        db.replace_schedule(conn(), entries)
        conn().commit()
        return entries, unscheduled

    # ---------- errors ----------
    @app.errorhandler(ApiError)
    def handle_api_error(e):
        return jsonify(error=e.message), e.status

    @app.errorhandler(404)
    def handle_404(_e):
        return jsonify(error="Not found."), 404

    @app.errorhandler(405)
    def handle_405(_e):
        return jsonify(error="Method not allowed."), 405

    # ---------- frontend ----------
    @app.get("/")
    def index():
        return send_from_directory(FRONTEND_DIR, "index.html")

    # ---------- state ----------
    @app.get("/api/state")
    def state():
        return jsonify(tasks=with_scores(db.list_tasks(conn())), schedule=db.list_schedule(conn()),
                       goals=db.list_goals(conn()), profile=db.get_profile(conn()))

    # ---------- tasks ----------
    @app.get("/api/tasks")
    def tasks_list():
        return jsonify(with_scores(db.list_tasks(conn())))

    @app.post("/api/tasks")
    def tasks_create():
        tid = db.insert_task(conn(), clean_task(body()))
        conn().commit()
        return jsonify(with_scores([db.get_task(conn(), tid)])[0]), 201

    @app.put("/api/tasks/<task_id>")
    def tasks_update(task_id):
        if not db.get_task(conn(), task_id):
            raise ApiError("Task not found.", 404)
        db.update_task(conn(), task_id, clean_task(body()))
        db.clear_task_schedule(conn(), task_id)  # its old time slot may no longer be valid
        conn().commit()
        return jsonify(with_scores([db.get_task(conn(), task_id)])[0])

    @app.delete("/api/tasks/<task_id>")
    def tasks_delete(task_id):
        if not db.delete_task(conn(), task_id):
            raise ApiError("Task not found.", 404)
        conn().commit()
        return jsonify(ok=True)

    @app.post("/api/tasks/<task_id>/toggle")
    def tasks_toggle(task_id):
        c = conn()
        t = db.get_task(c, task_id)
        if not t:
            raise ApiError("Task not found.", 404)
        if t["done"]:  # reopen
            c.execute("UPDATE tasks SET done=0, completed_at=NULL WHERE id=?", (task_id,))
        else:
            c.execute("UPDATE tasks SET done=1, completed_at=? WHERE id=?", (int(time.time() * 1000), task_id))
            db.clear_task_schedule(c, task_id)
            # Recurring task: create the next occurrence (only once per task)
            row = c.execute("SELECT spawned_next FROM tasks WHERE id=?", (task_id,)).fetchone()
            if t["repeat"] != "none" and not row["spawned_next"]:
                nxt = {k: v for k, v in t.items() if k != "id"}  # new id is generated on insert
                nxt["deadline"] = next_occurrence(t["deadline"], t["repeat"]).isoformat()
                db.insert_task(c, nxt)
                c.execute("UPDATE tasks SET spawned_next=1 WHERE id=?", (task_id,))
        c.commit()
        return jsonify(with_scores([db.get_task(c, task_id)])[0])

    @app.post("/api/tasks/breakdown")
    def tasks_breakdown():
        data = body()
        title = str(data.get("title", "")).strip()
        if not title:
            raise ApiError("Enter a project name.")
        if len(title) > 60:
            raise ApiError("Project name must be 60 characters or fewer.")
        try:
            count = int(data.get("count", 5))
        except (TypeError, ValueError):
            raise ApiError("Count must be a number.")
        subtasks = assistant.breakdown(title, count, client_today())
        for s in subtasks:
            db.insert_task(conn(), s)
        conn().commit()
        return jsonify(created=len(subtasks)), 201

    # ---------- schedule ----------
    @app.get("/api/schedule")
    def schedule_get():
        return jsonify(db.list_schedule(conn()))

    @app.post("/api/schedule/generate")
    def schedule_generate():
        entries, unscheduled = run_scheduler(client_today())
        return jsonify(scheduled=len(entries), unscheduled=unscheduled, schedule=db.list_schedule(conn()))

    @app.get("/api/schedule/conflicts")
    def schedule_conflicts():
        return jsonify(conflicts=find_conflicts(db.list_schedule(conn())))

    # ---------- AI assistant / insights ----------
    @app.post("/api/assistant")
    def assistant_chat():
        message = str(body().get("message", "")).strip()
        if not message:
            raise ApiError("Message is required.")
        today = client_today()
        result = assistant.reply(message[:500], db.list_tasks(conn()), today)
        if result["action"] == "schedule":
            try:
                run_scheduler(today)
            except ApiError as e:
                result["reply"] = e.message
                result["action"] = None
        return jsonify(result)

    @app.get("/api/prediction")
    def prediction():
        return jsonify(assistant.prediction(db.list_tasks(conn()), client_today()))

    @app.get("/api/reports/weekly")
    def weekly():
        return jsonify(assistant.weekly_report(db.list_tasks(conn()), client_today()))

    # ---------- goals ----------
    @app.post("/api/goals")
    def goals_create():
        data = body()
        title = str(data.get("title", "")).strip()
        try:
            target = int(data.get("target"))
        except (TypeError, ValueError):
            raise ApiError("Target must be a number.")
        if not title:
            raise ApiError("Goal title is required.")
        if not 1 <= target <= 10000:
            raise ApiError("Target must be between 1 and 10000.")
        gid = db.new_id()
        conn().execute("INSERT INTO goals (id,title,target) VALUES (?,?,?)", (gid, title[:90], target))
        conn().commit()
        return jsonify(id=gid, title=title[:90], target=target, progress=0), 201

    @app.post("/api/goals/<goal_id>/progress")
    def goals_progress(goal_id):
        try:
            delta = int(body().get("delta", 1))
        except (TypeError, ValueError):
            raise ApiError("Delta must be a number.")
        c = conn()
        row = c.execute("SELECT target,progress FROM goals WHERE id=?", (goal_id,)).fetchone()
        if not row:
            raise ApiError("Goal not found.", 404)
        progress = max(0, min(row["target"], row["progress"] + delta))
        c.execute("UPDATE goals SET progress=? WHERE id=?", (progress, goal_id))
        c.commit()
        return jsonify(id=goal_id, progress=progress)

    @app.delete("/api/goals/<goal_id>")
    def goals_delete(goal_id):
        if not conn().execute("DELETE FROM goals WHERE id=?", (goal_id,)).rowcount:
            raise ApiError("Goal not found.", 404)
        conn().commit()
        return jsonify(ok=True)

    # ---------- profile ----------
    @app.get("/api/profile")
    def profile_get():
        return jsonify(db.get_profile(conn()))

    @app.put("/api/profile")
    def profile_put():
        data = body()
        name = str(data.get("name", "")).strip()
        email = str(data.get("email", "")).strip()
        if not name:
            raise ApiError("Display name is required.")
        if len(name) > 60:
            raise ApiError("Display name must be 60 characters or fewer.")
        if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise ApiError("Enter a valid email address.")
        db.save_profile(conn(), name, email)
        conn().commit()
        return jsonify(name=name, email=email)

    # ---------- export ----------
    @app.get("/api/export/csv")
    def export_csv():
        out = io.StringIO()
        w = csv.writer(out, quoting=csv.QUOTE_ALL)
        w.writerow(["Task", "Deadline", "Due time", "Duration", "Priority", "Repeat", "Status", "Notes"])
        for t in db.list_tasks(conn()):
            w.writerow([csv_safe(t["title"]), t["deadline"], t["dueTime"], t["duration"], t["priority"],
                        t["repeat"], "Completed" if t["done"] else "Pending", csv_safe(t["notes"])])
        # BOM so Excel detects UTF-8
        return Response("\ufeff" + out.getvalue(), mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": "attachment; filename=planwise_tasks_report.csv"})

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)), debug=False)
