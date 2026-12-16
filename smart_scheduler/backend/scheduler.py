"""Priority scoring and automatic schedule generation.

This is the Python port of the logic that used to live in index.html
(priorityScore() and generateSchedule()).
"""
import math
from datetime import datetime

IMPORTANCE = {"High": 100, "Medium": 65, "Low": 30}

# Working window 08:00-18:00, in minutes since midnight
WORK_START = 8 * 60
WORK_END = 18 * 60
# Protected breaks: short morning break, lunch, short afternoon break
BREAKS = [(10 * 60 + 30, 10 * 60 + 45), (12 * 60 + 30, 13 * 60 + 30), (15 * 60 + 30, 15 * 60 + 45)]
STEP = 15  # slot granularity in minutes


def _round_half_up(x):
    # Python's round() is banker's rounding; the original JS used Math.round
    return int(math.floor(x + 0.5))


def fmt(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def to_minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def priority_score(task, now=None):
    """0-100 score from urgency (50%), importance (35%) and task size (15%)."""
    now = now or datetime.now()
    due = datetime.strptime(f"{task['deadline']} {task.get('dueTime') or '17:00'}", "%Y-%m-%d %H:%M")
    days_left = (due - now).total_seconds() / 86400
    urgency = 100 if days_left < 0 else max(0, 100 - days_left * 12)
    importance = IMPORTANCE.get(task["priority"], 50)
    size_factor = max(20, 100 - task["duration"] / 6)  # shorter tasks score a bit higher
    return _round_half_up(0.5 * urgency + 0.35 * importance + 0.15 * size_factor)


def sort_by_priority(tasks, now=None):
    return sorted(tasks, key=lambda t: priority_score(t, now), reverse=True)


def generate_schedule(pending, days, now=None):
    """Greedy first-fit scheduling.

    pending: list of task dicts (unfinished)
    days:    list of 'YYYY-MM-DD' strings (the planning window, usually 7 days)
    Returns (entries, unscheduled_titles).
    Highest-priority tasks are placed first, in the earliest free slot that
    avoids breaks, other tasks, and finishes before the task's deadline.
    """
    now = now or datetime.now()
    busy = {d: [tuple(b) for b in BREAKS] for d in days}
    entries, unscheduled = [], []

    for task in sort_by_priority(pending, now):
        duration = task["duration"]
        due_minutes = to_minutes(task.get("dueTime") or "17:00")
        placed = False
        for day in days:
            if day > task["deadline"]:
                continue
            # Do not plan into the past when scheduling for today
            earliest = WORK_START
            if day == now.strftime("%Y-%m-%d"):
                now_min = now.hour * 60 + now.minute
                earliest = max(earliest, -(-now_min // STEP) * STEP)
            start = earliest
            while start + duration <= WORK_END:
                end = start + duration
                if day == task["deadline"] and end > due_minutes:
                    break  # later starts only end later
                if not any(start < b_end and end > b_start for b_start, b_end in busy[day]):
                    busy[day].append((start, end))
                    entries.append({
                        "taskId": task["id"], "title": task["title"], "date": day,
                        "start": fmt(start), "end": fmt(end), "score": priority_score(task, now),
                    })
                    placed = True
                    break
                start += STEP
            if placed:
                break
        if not placed:
            unscheduled.append(task["title"])
    return entries, unscheduled


def find_conflicts(entries):
    """Return human-readable descriptions of overlapping schedule blocks."""
    out = []
    for i in range(len(entries)):
        for j in range(i + 1, len(entries)):
            a, b = entries[i], entries[j]
            if a["date"] == b["date"] and a["start"] < b["end"] and a["end"] > b["start"]:
                out.append(f"{a['title']} overlaps {b['title']} on {a['date']}")
    return out
