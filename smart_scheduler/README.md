# Planwise AI — Smart Scheduler (Python backend)

The original front-end demo now has a real **Python (Flask) backend with a SQLite database**.
The browser no longer stores your data in `localStorage` — everything is saved on the server.

## Project structure
```
smart_scheduler/
├── backend/
│   ├── app.py          Flask app: REST API, validation, CSV export, serves the frontend
│   ├── scheduler.py    Priority scoring + automatic schedule generation + conflict detection
│   ├── assistant.py    Rule-based assistant, task breakdown, workload prediction, weekly report
│   ├── db.py           SQLite schema and queries (tasks, schedule, goals, profile)
│   └── requirements.txt
├── frontend/index.html Same UI as before, now calling the API with fetch()
└── tests/test_api.py   17 automated tests
```

## Run it
```bash
cd backend
pip install -r requirements.txt
python app.py
```
Open **http://127.0.0.1:5000** . The database file `backend/planwise.db` is created automatically.
(Set `PORT=8000` or `PLANWISE_DB=/path/file.db` to change the port or database location.)

Run the tests from the project root: `python -m unittest discover -s tests -v`

## API
| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/state` | tasks (with priority score), schedule, goals, profile |
| GET/POST | `/api/tasks` | list / create task |
| PUT/DELETE | `/api/tasks/<id>` | edit / delete task |
| POST | `/api/tasks/<id>/toggle` | complete / reopen (creates next occurrence for recurring tasks) |
| POST | `/api/tasks/breakdown` | `{title, count}` → starter subtasks |
| POST | `/api/schedule/generate` | build the 7-day schedule |
| GET | `/api/schedule`, `/api/schedule/conflicts` | read schedule / detect overlaps |
| POST | `/api/assistant` | `{message}` → assistant reply |
| GET | `/api/prediction`, `/api/reports/weekly` | workload risk, weekly review |
| POST | `/api/goals`, `/api/goals/<id>/progress` | create goal, `{delta}` progress |
| GET/PUT | `/api/profile` | workspace profile |
| GET | `/api/export/csv` | Excel-compatible CSV download |

## What moved to the backend
Priority scoring, schedule generation (breaks protected, deadlines respected), recurring tasks,
conflict detection, assistant, prediction, weekly report, goals, profile and CSV export.
Pomodoro timer, dark mode, browser notifications and print-to-PDF remain in the browser (they are UI features).

## Improvements over the original
- Input validation on the server (title, dates, duration, priority, email, etc.)
- Recurring tasks create the next occurrence only once, and monthly repeats handle month ends (31 Jan → 28 Feb)
- Schedules for today no longer place tasks in time slots that have already passed
- CSV export is protected against spreadsheet formula injection

## Still not production-ready
- No login: there is a single shared workspace. Add authentication (e.g. Flask-Login or JWT) and a `user_id` column per table for multi-user use.
- The assistant is still rule-based. `assistant.reply()` is the single place to plug in a real AI API.
- Flask's built-in server is for development; deploy with gunicorn/waitress behind HTTPS.
