"""SQLite storage layer (standard library only)."""
import sqlite3
import time
import uuid

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    deadline TEXT NOT NULL,
    due_time TEXT NOT NULL DEFAULT '17:00',
    duration INTEGER NOT NULL,
    priority TEXT NOT NULL,
    repeat TEXT NOT NULL DEFAULT 'none',
    notes TEXT NOT NULL DEFAULT '',
    done INTEGER NOT NULL DEFAULT 0,
    completed_at INTEGER,
    spawned_next INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS schedule (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    date TEXT NOT NULL,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    score INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS goals (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    target INTEGER NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT ''
);
"""


def connect(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(path):
    conn = connect(path)
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


def new_id():
    return uuid.uuid4().hex[:12]


# ---------- tasks ----------
def task_from_row(r):
    return {"id": r["id"], "title": r["title"], "deadline": r["deadline"], "dueTime": r["due_time"],
            "duration": r["duration"], "priority": r["priority"], "repeat": r["repeat"],
            "notes": r["notes"], "done": bool(r["done"]), "completedAt": r["completed_at"]}


def list_tasks(conn):
    return [task_from_row(r) for r in conn.execute("SELECT * FROM tasks ORDER BY created_at, rowid")]


def get_task(conn, task_id):
    r = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return task_from_row(r) if r else None


def insert_task(conn, t):
    tid = t.get("id") or new_id()
    conn.execute(
        "INSERT INTO tasks (id,title,deadline,due_time,duration,priority,repeat,notes,done,created_at) "
        "VALUES (?,?,?,?,?,?,?,?,0,?)",
        (tid, t["title"], t["deadline"], t["dueTime"], t["duration"], t["priority"],
         t["repeat"], t["notes"], int(time.time() * 1000)))
    return tid


def update_task(conn, task_id, t):
    conn.execute(
        "UPDATE tasks SET title=?,deadline=?,due_time=?,duration=?,priority=?,repeat=?,notes=? WHERE id=?",
        (t["title"], t["deadline"], t["dueTime"], t["duration"], t["priority"], t["repeat"], t["notes"], task_id))


def delete_task(conn, task_id):
    return conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,)).rowcount  # schedule rows cascade


# ---------- schedule ----------
def list_schedule(conn):
    rows = conn.execute("SELECT * FROM schedule ORDER BY date, start")
    return [{"taskId": r["task_id"], "title": r["title"], "date": r["date"],
             "start": r["start"], "end": r["end"], "score": r["score"]} for r in rows]


def replace_schedule(conn, entries):
    conn.execute("DELETE FROM schedule")
    conn.executemany(
        "INSERT INTO schedule (task_id,title,date,start,end,score) VALUES (?,?,?,?,?,?)",
        [(e["taskId"], e["title"], e["date"], e["start"], e["end"], e["score"]) for e in entries])


def clear_task_schedule(conn, task_id):
    conn.execute("DELETE FROM schedule WHERE task_id = ?", (task_id,))


# ---------- goals ----------
def list_goals(conn):
    return [dict(r) for r in conn.execute("SELECT id,title,target,progress FROM goals ORDER BY rowid")]


# ---------- profile ----------
def get_profile(conn):
    r = conn.execute("SELECT name,email FROM profile WHERE id = 1").fetchone()
    return dict(r) if r else None


def save_profile(conn, name, email):
    conn.execute(
        "INSERT INTO profile (id,name,email) VALUES (1,?,?) "
        "ON CONFLICT(id) DO UPDATE SET name=excluded.name, email=excluded.email", (name, email))
