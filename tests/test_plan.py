"""Plans by the AI on this Mac: it picks the times, and code keeps what is in them true."""

import asyncio
import json
from datetime import date, datetime, timedelta

import pytest

from atom.brains import LocalBrain
from atom.plan import plan, written
from tests.test_coordinator import ask, said

NOW = datetime(2027, 1, 1, 23, 30)
DAYS = [date(2027, 1, 2) + timedelta(days=n) for n in range(7)]


def item(text, due=None):
    return {"text": text, "due": due.timestamp() if due else None, "private": 0}


def make(settings, ai, reply, items, events=(), now=NOW, days=DAYS):
    ai.replies = [reply if isinstance(reply, str) else json.dumps({"plan": [dict(zip(("job", "day", "time"), r, strict=True)) for r in reply]})]
    settings.update({"local": {"url": f"{ai.base}/v1"}})
    return [(r["what"], str(r["day"]), r["at"]) for r in asyncio.run(plan(LocalBrain(settings), days, items, list(events), [], now))]


def test_the_ai_picks_times_and_the_plan_is_in_order(settings, ai):
    rows = make(settings, ai, [(1, "2027-01-04", "10:30"), (2, "2027-01-02", "9:00")], [item("Record"), item("Pay")])
    assert rows == [("Pay", "2027-01-02", 540), ("Record", "2027-01-04", 630)]


@pytest.mark.parametrize("reply", [
    "I can't do that.", '{"plan": 4}', '{"plan": ["x", {"job": "1"}]}', [], [(1, "2027-01-02", "10:00")] * 3, [(1, "2027-01-02", "10:00"), (2, "2027-01-02", "10:30")],
    [(7, "2027-01-02", "10:00"), (1, "2030-01-02", "10:00"), (2, "2027-01-03", "03:00")]])
def test_every_job_is_there_once_whatever_the_ai_says(settings, ai, reply):
    rows = make(settings, ai, reply, [item("Record"), item("Pay")])
    assert sorted(what for what, *_ in rows) == ["Pay", "Record"]
    assert all(480 <= at <= 1260 for *_, at in rows) and (rows[0][1] != rows[1][1] or abs(rows[0][2] - rows[1][2]) >= 60)


def test_due_times_and_events_stay_where_they_are(settings, ai):
    event = {"start": datetime(2027, 1, 3, 10, 0), "whole": False, "title": "Call with Meera"}
    rows = make(settings, ai, [(1, "2027-01-03", "10:00")], [item("Rent", datetime(2027, 1, 5, 18, 0)), item("Record"), item("Next month", datetime(2027, 2, 5, 18, 0))], [event])
    assert rows == [("Call with Meera", "2027-01-03", 600), ("Record", "2027-01-03", 660), ("Rent", "2027-01-05", 1080)]


def test_today_only_offers_what_is_left_of_it(settings, ai):
    rows = make(settings, ai, [(1, "2027-01-01", "09:00")], [item("Record")], now=datetime(2027, 1, 1, 15, 10), days=[date(2027, 1, 1)])
    assert rows == [("Record", "2027-01-01", 930)]


def test_a_plan_reads_as_a_table_and_sounds_like_a_sentence():
    rows = [{"day": DAYS[0], "at": 600, "what": "Record | edit", "fixed": False}, {"day": DAYS[2], "at": 1050, "what": "Pay.", "fixed": True}]
    assert "| Saturday 2 Jan | 10:00 | Record / edit |\n| Monday 4 Jan | 17:30 | Pay. |" in written(rows, DAYS, False)
    assert written(rows, DAYS, True).endswith("Saturday at 10 AM: Record | edit. Monday at 5:30 PM: Pay.")


def test_plan_my_week_gives_the_whole_list(atom, ai):
    atom.memory.add_item("Record the video", None, "test")
    atom.memory.add_item("Pay the bill", None, "test")
    ai.replies = ["no idea"]
    answer = said(ask(atom, "Hey Atom, can you plan my week please?", choice="local"))
    assert answer.count("Record the video") == answer.count("Pay the bill") == 1 and "| Day | Time | What |" in answer
    assert atom.store.messages()[-1]["text"] == answer and not atom.store.messages()[-1]["text"].endswith("?")
