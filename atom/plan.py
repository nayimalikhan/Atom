"""A plan from the AI on this Mac. The AI only chooses when. Code holds what is in it, so nothing is missing, repeated or made up."""

import json
import re
import time
from datetime import date, datetime, timedelta

from .brains import START_AGAIN, BrainError

SYSTEM = """You choose a good day and time for each job on a list. Use what the owner said about how they like to work. Give a job a day before \
it is needed, spread jobs out, and keep clear of the times already taken. Reply with JSON only: {"plan": [{"job": 1, "day": "2027-01-02", "time": "10:00"}]}"""
FIRST, LAST = 8 * 60, 21 * 60  # jobs start between 08:00 and 21:00


def _shape(jobs: int, days: list[date]) -> dict:
    row = {"type": "object", "additionalProperties": False, "required": ["job", "day", "time"], "properties": {
        "job": {"type": "integer", "minimum": 1, "maximum": jobs}, "day": {"type": "string", "enum": [str(d) for d in days]},
        "time": {"type": "string"}}}
    return {"type": "json_schema", "json_schema": {"name": "plan", "strict": True, "schema": {
        "type": "object", "additionalProperties": False, "required": ["plan"], "properties": {"plan": {"type": "array", "items": row}}}}}


async def _wishes(local, jobs: list[str], days: list[date], taken: list[str], known: list[str], now: datetime) -> dict:
    """The AI's choice for each job. Whatever it leaves out or gets wrong is simply not here."""
    asked = (f"Now: {now:%A %Y-%m-%d %H:%M}\nDays: {', '.join(f'{d:%A} {d}' for d in days)}\nAlready taken: {'; '.join(taken) or 'nothing'}\n"
             f"The owner said: {' '.join(known) or 'nothing'}\nJobs:\n" + "\n".join(f"{n}. {job}" for n, job in enumerate(jobs, 1)))
    out = ""
    try:
        session = await local.start(SYSTEM, [{"role": "user", "content": asked}], [])
        session.longest = 60 + 50 * len(jobs)
        session.extras = {"response_format": _shape(len(jobs), days), **session.extras}
        async for piece in session.step():
            out = "" if piece == START_AGAIN else out + piece if isinstance(piece, str) else out
        rows = json.loads(re.search(r"\{.*\}", out, re.DOTALL)[0])["plan"]
    except (BrainError, ValueError, TypeError, KeyError):
        return {}
    wishes = {}
    for row in rows if isinstance(rows, list) else []:
        clock = re.fullmatch(r"(\d{1,2}):(\d\d)", str(row.get("time", ""))) if isinstance(row, dict) else None
        day = next((d for d in days if isinstance(row, dict) and str(d) == row.get("day")), None)
        if clock and day and isinstance(row.get("job"), int):
            wishes.setdefault(row["job"] - 1, (day, int(clock[1]) * 60 + int(clock[2])))
    return wishes


async def plan(local, days: list[date], items: list[dict], events: list[dict], known: list[str], now: datetime) -> list[dict]:
    """Every open item once, between what is already fixed, in order of time."""
    rows, jobs = [], []
    for event in events:
        rows.append({"day": event["start"].date(), "at": None if event["whole"] else event["start"].hour * 60 + event["start"].minute, "what": event["title"], "fixed": True})
    for item in items:
        due = datetime.fromtimestamp(item["due"]) if item["due"] else None
        if due and due > now:
            if due.date() in days:
                rows.append({"day": due.date(), "at": due.hour * 60 + due.minute, "what": item["text"], "fixed": True})
        else:
            jobs.append(item["text"])

    def free(day: date, at: int) -> bool:
        early = day == now.date() and at <= now.hour * 60 + now.minute
        return not early and FIRST <= at <= LAST and all(r["day"] != day or r["at"] is None or abs(r["at"] - at) >= 60 for r in rows)

    wishes = await _wishes(local, jobs, days, [f"{r['day']} " + (_clock(r["at"]) if r["at"] is not None else "all day") + f" {r['what']}" for r in rows], known, now) if jobs else {}
    for n, job in enumerate(jobs):
        wish = wishes.get(n)
        # Without a wish that fits, the next free hour, starting on a different day for each job.
        spots = [wish] if wish else []
        turned = days[n % len(days):] + days[:n % len(days)]
        spots += [(wish[0], at) for at in range(600, LAST + 1, 30)] if wish else []
        spots += [(day, at) for day in turned for at in (*range(600, LAST + 1, 30), *range(FIRST, 600, 30))]
        spot = next((s for s in spots if free(*s)), None)
        rows.append({"day": spot[0] if spot else days[-1], "at": spot[1] if spot else None, "what": job, "fixed": False})
    return sorted(rows, key=lambda r: (r["day"], -1 if r["at"] is None else r["at"]))


def _clock(at: int) -> str:
    return f"{at // 60:02}:{at % 60:02}"


def written(rows: list[dict], days: list[date], call: bool) -> str:
    chosen = any(not r["fixed"] for r in rows)
    if call:
        def says(r):
            at = "" if r["at"] is None else " at " + time.strftime("%I:%M %p", time.struct_time((2000, 1, 1, r["at"] // 60, r["at"] % 60, 0, 0, 1, -1))).lstrip("0").replace(":00", "")
            return f"{r['day']:%A}{at}: {r['what'].rstrip('.')}."
        more = f" And {len(rows) - 6} more. Ask me to write it down to see them all." if len(rows) > 6 else ""
        return "Here’s how I’d do it. " + " ".join(map(says, rows[:6])) + more
    table = "\n".join(f"| {r['day']:%A} {r['day'].day} {r['day']:%b} | {'Any time' if r['at'] is None else _clock(r['at'])} | {r['what'].replace('|', '/')} |" for r in rows)
    one = len(days) == 1
    first = f"Here’s {'your day' if one else 'your plan'}, with everything on your list that belongs in it."
    return f"{first}\n\n| Day | Time | What |\n|---|---|---|\n{table}" + ("\n\nI chose the times for anything that had none." if chosen else "")


def until(days: list[date]) -> tuple[datetime, datetime]:
    begin = datetime.combine(days[0], datetime.min.time()).astimezone()
    return begin, datetime.combine(days[-1] + timedelta(days=1), datetime.min.time()).astimezone()
