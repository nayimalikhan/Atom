"""The home screen: true, quick and put together without any AI."""

import time
from datetime import datetime, timedelta

import pytest

from atom.day import Day, brief
from atom.links import Links

NOON = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)


@pytest.fixture
def links(atom, settings, keys):
    links = Links(settings, keys)
    links.attach(atom, None)
    return links


@pytest.fixture
def day(links):
    return Day(links, now=lambda: NOON)


def connect(monkeypatch, links, events):
    """Stands in for a connected calendar."""
    monkeypatch.setattr(type(links.diary), "ready", True)
    links.diary.between = events


def event(title, hour, whole=False):
    return {"title": title, "start": NOON.replace(hour=hour), "whole": whole, "place": ""}


def settled(day):
    for _ in range(100):
        if not (seen := day.look())["reading"]:
            return seen
        time.sleep(0.01)
    raise AssertionError("the calendar never came")


def test_the_day_is_in_order_and_says_what_is_late(day, links, monkeypatch):
    connect(monkeypatch, links, lambda *_: [event("Dinner", 21), event("Holiday", 0, whole=True)])
    memory = links.atom.memory
    memory.add_item("Pay the bill", NOON.replace(hour=19).timestamp(), "test")
    memory.add_item("Call the bank", (NOON - timedelta(days=2)).timestamp(), "test")
    memory.add_item("Tomorrow's thing", (NOON + timedelta(days=1)).timestamp(), "test")
    memory.add_item("Someday", None, "test")
    seen = settled(day)
    assert [(r["title"], r["kind"]) for r in seen["rows"] if r["kind"] != "atom"] == [
        ("Holiday", "event"), ("Call the bank", "late"), ("Pay the bill", "todo"), ("Dinner", "event")]
    assert seen["undated"] == 1 and seen["brief"] == "“Call the bank” is late. Next is “Pay the bill” at 19:00."


def test_an_empty_day_makes_nothing_up(day):
    seen = day.look()
    assert seen["brief"] == "Nothing needs you right now." and not seen["calendar"] and not seen["reading"] and not seen["doing"]


def test_the_window_never_waits_for_google_and_reads_it_seldom(day, links, monkeypatch):
    asked = []

    def slow(*_):
        asked.append(1)
        time.sleep(0.2)
        return [event("Dinner", 21)]

    connect(monkeypatch, links, slow)
    begin = time.monotonic()
    assert day.look()["reading"] and time.monotonic() - begin < 0.1
    time.sleep(0.3)
    assert "Dinner" in [r["title"] for r in day.look()["rows"]]
    day.look()
    assert len(asked) == 1
    day.look(again=True)
    time.sleep(0.05)
    assert len(asked) == 2


def test_a_broken_calendar_is_said_and_the_rest_still_shows(day, links, monkeypatch):
    connect(monkeypatch, links, lambda *_: 1 / 0)
    links.atom.memory.add_item("Pay the bill", NOON.replace(hour=19).timestamp(), "test")
    seen = settled(day)
    assert "couldn't read" in seen["trouble"] and "Pay the bill" in [r["title"] for r in seen["rows"]]


def test_the_stop_switch_also_stops_reading_the_calendar(day, links, monkeypatch):
    connect(monkeypatch, links, lambda *_: pytest.fail("read while stopped"))
    links.atom.store.set_stopped(True)
    assert day.look()["doing"][-1]["title"] == "Everything is stopped"


def test_the_brief_counts_what_needs_the_owner():
    assert brief(1, [], 0) == "One thing needs you." and brief(2, [], 0) == "Two things need you."


def test_running_work_and_reminders_are_shown(day, links):
    links.atom.store.add_task("Compare three microphones")
    links.atom.memory.add_item("Pay the bill", NOON.replace(hour=19).timestamp(), "test")
    assert [d["state"] for d in day.look(running=True)["doing"]] == ["working", "ok"]
    assert [d["state"] for d in day.look()["doing"]] == ["ok"]


def test_older_messages_can_be_read_back(store):
    for n in range(5):
        store.add_message("user", str(n))
    store.new_chat()
    assert store.messages() == [] and [m["text"] for m in store.messages_before(4, 2)] == ["1", "2"]


def test_the_page_gets_the_day_and_older_messages(atom):
    from starlette.testclient import TestClient

    from atom.app import build_app

    atom.store.add_message("user", "hello")
    atom.store.new_chat()
    atom.store.add_approval("delete_file", {}, "delete", "ask", "Delete a.txt.", "x", None)
    with TestClient(build_app(atom, "t0ken"), base_url="http://127.0.0.1:8765") as client:
        assert client.get("/api/day").status_code == client.get("/api/earlier?before=9").status_code == 403
        client.get("/?t=t0ken")
        assert client.get("/api/day").json()["brief"].startswith("One thing needs you.")
        assert [m["text"] for m in client.get("/api/earlier?before=9").json()["messages"]] == ["hello"]
        assert client.get("/api/earlier?before=x").json()["messages"] == []
        assert client.get("/home.js").status_code == 200
