import os, sys, tempfile, unittest
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from app import create_app, next_occurrence  # noqa: E402
from scheduler import generate_schedule, priority_score  # noqa: E402

TODAY = date.today()


def task(title="Study", days=2, duration=60, priority="Medium", **kw):
    d = {"title": title, "deadline": (TODAY + timedelta(days=days)).isoformat(), "dueTime": "17:00",
         "duration": duration, "priority": priority, "repeat": "none", "notes": ""}
    d.update(kw)
    return d


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.client = create_app(self.tmp.name).test_client()

    def tearDown(self):
        os.unlink(self.tmp.name)

    def add(self, **kw):
        r = self.client.post("/api/tasks", json=task(**kw))
        self.assertEqual(r.status_code, 201, r.get_json())
        return r.get_json()

    # --- tasks ---
    def test_create_list_update_delete(self):
        t = self.add(title="Report")
        self.assertIn("score", t)
        self.assertEqual(len(self.client.get("/api/tasks").get_json()), 1)
        r = self.client.put(f"/api/tasks/{t['id']}", json=task(title="Report v2", priority="High"))
        self.assertEqual(r.get_json()["title"], "Report v2")
        self.assertEqual(self.client.delete(f"/api/tasks/{t['id']}").status_code, 200)
        self.assertEqual(self.client.get("/api/tasks").get_json(), [])
        self.assertEqual(self.client.delete(f"/api/tasks/{t['id']}").status_code, 404)

    def test_validation(self):
        for bad in [task(title=" "), task(title="x" * 91), task(duration=5), task(duration="abc"),
                    task(priority="Urgent"), task(repeat="yearly"), task(deadline="31-12-2026"),
                    task(dueTime="25:00")]:
            r = self.client.post("/api/tasks", json=bad)
            self.assertEqual(r.status_code, 400, bad)
            self.assertIn("error", r.get_json())
        self.assertEqual(self.client.post("/api/tasks", data="nope").status_code, 400)

    def test_toggle_and_recurring_spawns_once(self):
        t = self.add(repeat="weekly")
        self.client.post(f"/api/tasks/{t['id']}/toggle")
        self.client.post(f"/api/tasks/{t['id']}/toggle")  # reopen
        self.client.post(f"/api/tasks/{t['id']}/toggle")  # complete again
        tasks = self.client.get("/api/tasks").get_json()
        self.assertEqual(len(tasks), 2)  # original + exactly one next occurrence
        nxt = [x for x in tasks if x["id"] != t["id"]][0]
        self.assertEqual(nxt["deadline"], (TODAY + timedelta(days=9)).isoformat())
        self.assertFalse(nxt["done"])

    def test_monthly_clamps_to_month_end(self):
        self.assertEqual(next_occurrence("2026-01-31", "monthly"), date(2026, 2, 28))
        self.assertEqual(next_occurrence("2026-12-15", "monthly"), date(2027, 1, 15))

    def test_breakdown(self):
        r = self.client.post("/api/tasks/breakdown", json={"title": "Thesis", "count": 5})
        self.assertEqual(r.get_json()["created"], 5)
        self.assertEqual(len(self.client.get("/api/tasks").get_json()), 5)
        self.assertEqual(self.client.post("/api/tasks/breakdown", json={"title": ""}).status_code, 400)

    # --- schedule ---
    def test_schedule_generation_and_cleanup(self):
        t = self.add(title="A", days=1)
        self.add(title="B", days=3, priority="Low")
        r = self.client.post(f"/api/schedule/generate?today={TODAY.isoformat()}").get_json()
        self.assertEqual(r["scheduled"], 2)
        self.assertEqual(self.client.get("/api/schedule/conflicts").get_json()["conflicts"], [])
        self.client.post(f"/api/tasks/{t['id']}/toggle")  # completing removes its slot
        self.assertEqual(len(self.client.get("/api/schedule").get_json()), 1)
        self.client.delete(f"/api/tasks/{t['id']}")
        self.assertEqual(len(self.client.get("/api/state").get_json()["schedule"]), 1)

    def test_schedule_needs_pending_tasks(self):
        self.assertEqual(self.client.post("/api/schedule/generate").status_code, 400)

    # --- assistant & insights ---
    def test_assistant_and_prediction(self):
        self.add(title="Lab record", days=0, priority="High")
        r = self.client.post("/api/assistant", json={"message": "What should I do next?"}).get_json()
        self.assertIn("Lab record", r["reply"])
        r = self.client.post("/api/assistant", json={"message": "plan my week"}).get_json()
        self.assertEqual(r["action"], "schedule")
        self.assertEqual(len(self.client.get("/api/schedule").get_json()), 1)
        self.assertEqual(self.client.get("/api/prediction").get_json()["risk"], "Low")
        self.assertEqual(self.client.post("/api/assistant", json={"message": ""}).status_code, 400)

    def test_overdue_makes_risk_high(self):
        self.add(title="Late", days=-2)
        self.assertEqual(self.client.get("/api/prediction").get_json()["risk"], "High")
        self.assertEqual(self.client.get("/api/reports/weekly").get_json()["overdue"], 1)

    # --- goals / profile / export ---
    def test_goals(self):
        g = self.client.post("/api/goals", json={"title": "Read", "target": 3}).get_json()
        for _ in range(5):
            self.client.post(f"/api/goals/{g['id']}/progress", json={"delta": 1})
        self.assertEqual(self.client.get("/api/state").get_json()["goals"][0]["progress"], 3)  # capped
        self.client.post(f"/api/goals/{g['id']}/progress", json={"delta": -10})
        self.assertEqual(self.client.get("/api/state").get_json()["goals"][0]["progress"], 0)
        self.assertEqual(self.client.post("/api/goals", json={"title": "x", "target": 0}).status_code, 400)

    def test_profile(self):
        self.assertIsNone(self.client.get("/api/profile").get_json())
        self.client.put("/api/profile", json={"name": "Hitha", "email": "h@example.com"})
        self.assertEqual(self.client.get("/api/profile").get_json()["name"], "Hitha")
        self.assertEqual(self.client.put("/api/profile", json={"name": "H", "email": "bad"}).status_code, 400)

    def test_csv_export_blocks_formula_injection(self):
        self.add(title="=HYPERLINK(\"http://evil\")")
        r = self.client.get("/api/export/csv")
        self.assertIn("text/csv", r.content_type)
        self.assertIn("attachment", r.headers["Content-Disposition"])
        self.assertIn("'=HYPERLINK", r.get_data(as_text=True))

    def test_frontend_served(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"Planwise", r.data)


class SchedulerUnitTests(unittest.TestCase):
    def test_score_orders_by_urgency_and_importance(self):
        now = datetime(2026, 1, 1, 9, 0)
        urgent = dict(task(), id="1", deadline="2026-01-01", priority="High")
        relaxed = dict(task(), id="2", deadline="2026-01-20", priority="Low")
        self.assertGreater(priority_score(urgent, now), priority_score(relaxed, now))

    def test_breaks_respected_and_no_overlap(self):
        now = datetime(2026, 1, 1, 6, 0)
        tasks = [dict(task(duration=120), id=str(i), title=f"T{i}", deadline="2026-01-05") for i in range(4)]
        entries, left = generate_schedule(tasks, ["2026-01-01", "2026-01-02"], now)
        self.assertEqual(left, [])
        for e in entries:
            for b in [("10:30", "10:45"), ("12:30", "13:30"), ("15:30", "15:45")]:
                self.assertFalse(e["start"] < b[1] and e["end"] > b[0], (e, b))
        spans = sorted((e["date"], e["start"], e["end"]) for e in entries)
        for a, b in zip(spans, spans[1:]):
            if a[0] == b[0]:
                self.assertLessEqual(a[2], b[1])

    def test_task_that_cannot_fit_is_reported(self):
        now = datetime(2026, 1, 1, 6, 0)
        t = dict(task(duration=600), id="x", title="Huge", deadline="2026-01-02")
        entries, left = generate_schedule([t], ["2026-01-01", "2026-01-02"], now)
        self.assertEqual((entries, left), ([], ["Huge"]))

    def test_does_not_schedule_in_the_past_today(self):
        now = datetime(2026, 1, 1, 14, 7)
        t = dict(task(duration=60), id="x", deadline="2026-01-01")
        entries, _ = generate_schedule([t], ["2026-01-01"], now)
        self.assertGreaterEqual(entries[0]["start"], "14:15")


if __name__ == "__main__":
    unittest.main()
