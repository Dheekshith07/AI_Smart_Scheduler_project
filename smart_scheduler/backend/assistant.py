"""Rule-based assistant, task breakdown, workload prediction and weekly report.

Still rule-based (no live AI model), exactly like the original demo, but now
running on the server so it can be swapped for a real LLM API later.
"""
import re
from datetime import date, timedelta

from scheduler import priority_score, sort_by_priority

STEPS = [
    "Research requirements", "Prepare outline and plan", "Complete the main work",
    "Review and improve", "Finalize and submit", "Collect feedback", "Prepare presentation",
]


def _d(s):
    return date.fromisoformat(s)


def breakdown(title, count, today):
    """Create `count` starter subtasks, one per day starting today."""
    count = max(1, min(count, len(STEPS)))
    return [{
        "title": f"{title}: {STEPS[i]}",
        "deadline": (today + timedelta(days=i)).isoformat(),
        "dueTime": "17:00", "duration": 45,
        "priority": "High" if i == 0 else "Medium",
        "repeat": "none", "notes": "Generated starter subtask",
    } for i in range(count)]


def prediction(tasks, today):
    pending = [t for t in tasks if not t["done"]]
    overdue = [t for t in pending if _d(t["deadline"]) < today]
    due_soon = [t for t in pending if (_d(t["deadline"]) - today).days <= 2]
    hours = sum(t["duration"] for t in pending) / 60
    if overdue:
        risk = "High"
    elif len(due_soon) >= 3 or hours > 20:
        risk = "Moderate"
    else:
        risk = "Low"
    advice = ("Prioritize overdue tasks and reschedule lower-priority work."
              if overdue else "Review your nearest deadlines and protect focus time.")
    return {"risk": risk, "pending": len(pending), "hours": round(hours, 1),
            "overdue": len(overdue), "dueSoon": len(due_soon), "advice": advice}


def weekly_report(tasks, today):
    done = sum(1 for t in tasks if t["done"])
    pending = [t for t in tasks if not t["done"]]
    overdue = sum(1 for t in pending if _d(t["deadline"]) < today)
    hours = sum(t["duration"] for t in pending) / 60
    if overdue:
        rec = "Recommendation: resolve overdue tasks first."
    elif pending:
        rec = "Recommendation: begin with your highest-priority task."
    else:
        rec = "Great work — your task list is clear."
    return {"total": len(tasks), "completed": done, "pending": len(pending),
            "overdue": overdue, "hoursRemaining": round(hours, 1), "recommendation": rec}


def reply(message, tasks, today):
    """Return {'reply': str, 'action': 'schedule' | None}."""
    text = message.lower()
    pending = [t for t in tasks if not t["done"]]
    ranked = sort_by_priority(pending)
    if re.search(r"next|start|priority", text):
        if ranked:
            t = ranked[0]
            return {"reply": f"Start with {t['title']}. Priority score {priority_score(t)}/100; due {t['deadline']}.",
                    "action": None}
        return {"reply": "No pending tasks. Add a task first.", "action": None}
    if re.search(r"schedule|plan|organize", text):
        return {"reply": "I generated a 7-day schedule. Review it in Smart Calendar and run the conflict scan.",
                "action": "schedule"}
    if re.search(r"break|divide|split", text):
        return {"reply": "Use Automatic Task Breakdown to create 3, 5 or 7 starter subtasks.", "action": None}
    overdue = sum(1 for t in pending if _d(t["deadline"]) < today)
    hours = sum(t["duration"] for t in pending) / 60
    return {"reply": f"You have {len(pending)} pending tasks, {overdue} overdue and {hours:.1f} estimated hours remaining.",
            "action": None}
