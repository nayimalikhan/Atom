"""Where was I, promises, the decision diary and the question at the side."""

import asyncio
import json
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from atom import times
from atom.links import Links
from atom.promises import SOURCE, spot
from atom.question import BANK
from tests.test_coordinator import ask, said

FRIDAY = datetime(2027, 1, 1, 15, 0)


def sort(**lines):
    """The AI's answer about the lines: n1=("promise", "named")."""
    return json.dumps({n[1:]: {"kind": kind, "named": named} for n, (kind, named) in lines.items()})


def notice(atom, ai, text, *replies, private=False, reply="Nice.", ago=0, before=None):
    """A chat message, read afterwards. Facts are another test's business."""
    if before:
        atom.store.add_message("atom", before, False, "local")
    atom.store.add_message("user", text, private)
    atom.store.add_message("atom", reply, private, "local")
    if ago:
        atom.store.db.execute("UPDATE messages SET at=at-?", (ago,))
    ai.replies, ai.requests = [*replies, *['{"facts": []}'] * 3], []
    asyncio.run(atom.learn.catch_up())


def listed(atom):
    return [i["text"] for i in atom.memory.items()]


@pytest.mark.parametrize(("text", "when", "rest"), [
    ("send it tomorrow", datetime(2027, 1, 2, 10), "send it"), ("call Sam by Friday at 5", datetime(2027, 1, 8, 17), "call Sam"),
    ("do it tonight", datetime(2027, 1, 1, 20), "do it"), ("finish this on Monday morning", datetime(2027, 1, 4, 10), "finish this"),
    ("ring her in two hours", datetime(2027, 1, 1, 17), "ring her"), ("sort it this weekend", datetime(2027, 1, 2, 10), "sort it"),
    ("email them next week", datetime(2027, 1, 4, 10), "email them"), ("write 3 posts", None, "write 3 posts")])
def test_times_in_plain_words(text, when, rest):
    assert times.read(text, FRIDAY) == (when, rest)


@pytest.mark.parametrize(("text", "when"), [
    ("send it tomorrow", datetime(2027, 1, 2, 19)), ("review it by Sunday", datetime(2027, 1, 3, 19)), ("tidy up this weekend", datetime(2027, 1, 3, 19)),
    ("visit next week", datetime(2027, 1, 8, 19)), ("call Sam by Friday at 5", datetime(2027, 1, 8, 17)), ("write it on Monday morning", datetime(2027, 1, 4, 10))])
def test_a_promise_is_asked_about_once_its_time_is_nearly_over(text, when):
    assert times.read(text, FRIDAY, end=True)[0] == when


@pytest.mark.parametrize(("line", "text"), [
    ("My sister Sara lives in Pune and I'll visit her next week.", "“My sister Sara lives in Pune and I'll visit her next week”"),
    ("I promised Tom to review his script by Sunday.", "“I promised Tom to review his script by Sunday”"), ("I'll call Sam and send him the file.", "Call Sam and send him the file")])
def test_a_promise_keeps_the_name_it_is_about(atom, ai, line, text):
    notice(atom, ai, line, sort(n1=("promise", "")))
    assert listed(atom) == [text]


@pytest.mark.parametrize(("line", "kept"), [("I'll send Meera the logo files tomorrow.", False), ("My sister Sara lives in Pune and I'll visit her next week.", True),
                                            ("I need to take my tablets every morning.", True)])
def test_a_promise_is_a_memory_only_if_it_also_holds_a_fact(atom, ai, line, kept):
    notice(atom, ai, line, sort(n1=("promise", "")), json.dumps({"facts": [{"line": 1, "note": line, "corrects": None}]}), '{"1": "lasting"}', '{"1": "literal"}')
    assert len(atom.memory.items()) == 1
    assert [m["text"] for m in atom.memory.all()] == ([line.replace(" and I'll visit her next week", "")] if kept else [])


def test_picking_an_answer_in_the_chat_is_no_decision_and_a_reason_is_no_fact(atom, ai):
    notice(atom, ai, "I'll go with the shorter one.", sort(n1=("decision", "")))
    assert atom.decisions.all() == []
    notice(atom, ai, "We're going with the blue logo. Because it stands out on a phone.", sort(n1=("decision", "")),
           '{"facts": [{"line": 2, "note": "Because it stands out on a phone.", "corrects": null}]}')
    assert [m["text"] for m in atom.memory.all()] == ["We're going with the blue logo."]


@pytest.mark.parametrize("line", ["I'll think about it.", "I'll be in Delhi tomorrow.", "I have to say this is good.", "I'll tell you later.", "If it rains I'll stay.",
                                  "Will I send it?", "I have been busy.", "I need to know the price."])
def test_what_is_not_a_promise(line):
    assert spot(line) == ""


def test_a_promise_in_passing_goes_on_the_list_with_its_time(atom, ai):
    notice(atom, ai, "Long day. I'll send Meera the logo files tomorrow.", sort(n2=("promise", "I'll send Meera the logo files tomorrow.")))
    [item] = atom.memory.items()
    due = datetime.fromtimestamp(item["due"])
    assert item["text"] == "Send Meera the logo files" and item["source"] == SOURCE
    assert due.date() == datetime.now().date() + timedelta(days=1) and due.hour == 19
    assert "hold you to it" in next(m["text"] for m in atom.store.messages() if m["role"] == "kept")
    notice(atom, ai, "I'll send Meera the logo files tonight.", sort(n1=("promise", "")))
    assert len(atom.memory.items()) == 1  # the same promise, said again


def test_names_are_filled_in_only_from_what_was_said(atom, ai):
    notice(atom, ai, "I'll send them tomorrow.", sort(n1=("promise", "I'll send the logo files tomorrow.")), before="Did Meera get the logo files?")
    assert listed(atom) == ["Send the logo files"]
    notice(atom, ai, "I'll call him tomorrow.", sort(n1=("promise", "I'll call Rahul tomorrow.")))
    assert listed(atom)[-1] == "“I'll call him tomorrow”"  # nobody said Rahul
    notice(atom, ai, "I'll do it tomorrow.", sort(n1=("promise", "")))
    assert "“I'll do it tomorrow”" in listed(atom)


def test_ordinary_talk_costs_nothing_and_the_ai_can_say_neither(atom, ai):
    notice(atom, ai, "What a day. Thanks!")
    assert not ai.requests
    notice(atom, ai, "I'll have the second option, and I should go to bed.", sort(n1=("neither", "")))
    assert listed(atom) == []


def test_a_promise_already_listed_in_the_chat_or_long_ago_is_left_alone(atom, ai):
    ai.replies = [[("add_to_list", {"text": "Call Sam", "due": ""})], "Added."]
    ask(atom, "I need to call Sam about the shoot")
    ai.replies = [sort(n1=("promise", "")), '{"facts": []}']
    asyncio.run(atom.learn.catch_up())
    assert listed(atom) == ["Call Sam"]
    notice(atom, ai, "I'll book the studio tomorrow.", ago=5 * 86_400)
    assert listed(atom) == ["Call Sam"] and not any("sort lines" in json.dumps(r) for r in ai.requests)


def test_a_message_waits_while_the_ai_is_away_and_private_stays_private(atom, ai):
    ai.models = []
    notice(atom, ai, "I'll see my doctor. I'll collect my prescription tomorrow.", private=True)
    assert listed(atom) == []
    ai.models, ai.replies = ["tiny-local"], [sort(n2=("promise", "")), '{"facts": []}']
    asyncio.run(atom.learn.catch_up())
    assert atom.memory.items()[0]["private"] == 1 and atom.memory.items(cloud=True) == []
    assert all(m["private"] for m in atom.store.messages())


@pytest.fixture
def links(atom, settings, keys):
    links = Links(settings, keys)
    links.attach(atom, None)
    links.told = []
    links.watch.notify = lambda text, item=None: links.told.append(text)
    links.clock = datetime.now().replace(hour=10, minute=30)
    links.watch.now = atom.promises.now = lambda: links.clock
    return links


def promise(atom, links, *texts):
    return [atom.memory.add_item(t, links.clock.timestamp() - 60, SOURCE) for t in texts]


def test_atom_asks_once_in_one_message_and_within_the_daily_limit(atom, links, settings):
    promise(atom, links, "Send Meera my logo files")
    asyncio.run(links.watch.reminders())
    asyncio.run(links.watch.reminders())
    assert links.told == ["You said you’d send Meera your logo files. Is it done?"]
    promise(atom, links, "Call Sam", "Book the studio")
    asyncio.run(links.watch.reminders())
    assert len(links.told) == 2 and "Call Sam" in links.told[1] and "Book the studio" in links.told[1]
    settings.update({"reports": {"interruptions": 2}})
    promise(atom, links, "Buy tape")
    asyncio.run(links.watch.reminders())
    assert len(links.told) == 2
    links.clock += timedelta(days=1)
    asyncio.run(links.watch.reminders())
    assert "buy tape" in links.told[2]
    links.clock = links.clock.replace(hour=3)
    promise(atom, links, "Sleep")
    asyncio.run(links.watch.reminders())
    assert len(links.told) == 3  # never at night


@pytest.mark.parametrize(("text", "status"), [("Done!", "done"), ("yes", "done"), ("I sent it yesterday", "done"), ("Yes, it's done, thanks", "done"), ("never mind", "gone"),
                                              ("not yet", "later"), ("no, ask me again on Monday", "later"), ("I'll do it tonight", "later")])
def test_a_short_answer_to_the_question_needs_no_ai(atom, links, ai, text, status):
    [number] = promise(atom, links, "Send the files")
    asyncio.run(links.watch.reminders())
    ai.requests = []
    answer = said(ask(atom, text))
    assert answer and not ai.requests
    row = atom.memory._rows("SELECT * FROM items WHERE id=?", number)
    assert ("gone" if not row else "done" if row[0]["status"] == "done" else "later" if row[0]["due"] > links.clock.timestamp() and not row[0]["reminded"] else "") == status


def test_done_means_the_promise_only_right_after_the_question(atom, links, ai):
    promise(atom, links, "Send the files")
    asyncio.run(links.watch.reminders())
    ai.replies = ["It is sunny.", "Great."]
    ask(atom, "How is the weather?")
    ask(atom, "done")
    assert listed(atom) == ["Send the files"] and len(ai.requests) == 2


# Decisions
def decide(atom, text="I decided to edit in CapCut because it is faster.", ago=0):
    return atom.decisions.keep(text, "", "", {"at": time.time() - ago, "private": 0})


def test_a_decision_is_kept_with_its_reason(atom, ai):
    notice(atom, ai, "I decided to edit in CapCut because it is faster.", sort(n1=("decision", "")))
    [entry] = atom.decisions.all()
    assert entry["why"] == "it is faster" and entry["check_at"] > time.time() + 20 * 86_400
    notice(atom, ai, "We're going with the blue logo. Because it stands out on a phone.", sort(n1=("decision", "")))
    assert atom.decisions.all()[0]["why"] == "it stands out on a phone"
    assert [m["kind"] for m in atom.memory.all()] == ["decision", "decision"]  # not a second time as a fact
    notice(atom, ai, "I haven't decided on a name yet.")
    assert not any("sort lines" in json.dumps(r) for r in ai.requests) and len(atom.decisions.all()) == 2


def test_an_earlier_decision_comes_up_when_it_matters(atom, ai):
    entry = decide(atom, ago=40 * 86_400)
    atom.decisions.write(entry["id"], "outcome", "it kept crashing")
    ai.replies = ["Hm."]
    ask(atom, "Should I use CapCut for the new series?")
    assert "kept crashing" in ai.requests[-1][1]["messages"][-1]["content"]
    ai.replies = ["Sunny."]
    ask(atom, "How is the weather?")
    assert "decided this before" not in ai.requests[-1][1]["messages"][-1]["content"]


def test_a_private_decision_never_reaches_a_cloud_ai(with_claude, ai):
    atom = with_claude
    entry = decide(atom)
    atom.decisions.write(entry["id"], "why", "my medical report says so")
    assert atom.decisions.near("Should I use CapCut?", True) == [] and atom.decisions.near("Should I use CapCut?", False)
    ai.replies = ["Hm."]
    ask(atom, "Help me compare CapCut and Premiere, and write a plan for choosing")
    assert ai.requests[-1][0] == "claude" and "decided" not in json.dumps(ai.requests[-1][1]["messages"]) and "medical" not in json.dumps(ai.requests[-1])


def test_forgetting_or_correcting_a_decision_takes_its_page_along(atom):
    entry = decide(atom)
    new = atom.memory.add("I decided to edit in Premiere.", "decision", "Corrected by you", entry["id"])
    assert atom.decisions.all()[0]["check_at"] and atom.decisions.all()[0]["id"] == new
    atom.memory.forget(new)
    assert atom.decisions.all() == [] and atom.memory._rows("SELECT * FROM decisions") == []


# The question at the side
def day(n):
    return (FRIDAY + timedelta(days=n)).strftime("%Y-%m-%d")


def visit(atom, monkeypatch, n=0):
    """The owner opens Atom again, a while later."""
    monkeypatch.setattr("atom.question.SAME", 0)
    return atom.questions.opened(day(n))


def test_a_question_waits_and_never_comes_back_once_dealt_with(atom):
    q = atom.questions.today(day(0))
    assert atom.questions.today(day(0)) == q and atom.questions.today(day(2)) == q  # it waits
    assert atom.questions.today(day(3))["key"] != q["key"]  # but not for ever
    seen, n = {q["key"]}, 3
    while (q := atom.questions.today(day(n))) and n < 200:
        assert q["key"] not in seen
        seen.add(q["key"])
        atom.questions.skip(q["key"], day(n))
        assert atom.questions.today(day(n)) is None
        n += 1
    assert len(seen) == len(BANK)


def test_every_opening_brings_another_question(atom, monkeypatch):
    first = atom.questions.opened(day(0))
    assert atom.questions.opened(day(0)) == first  # a second look within a minute is the same visit
    atom.questions.skip(first["key"], day(0))
    assert atom.questions.today(day(0)) is None
    seen = [first["key"]]
    for _ in range(20):
        seen.append(visit(atom, monkeypatch)["key"])
    assert len(set(seen)) == 21


def test_a_question_left_alone_returns_twice_and_can_still_be_answered(atom, monkeypatch):
    monkeypatch.setattr("atom.question.BANK", {k: BANK[k] for k in ("focus", "proud")})
    shown = [q["key"] for _ in range(9) if (q := visit(atom, monkeypatch))]
    assert sorted(shown) == ["focus"] * 3 + ["proud"] * 3 and shown[0] != shown[1]
    monkeypatch.setattr("atom.question.BANK", dict(BANK))
    first, _ = visit(atom, monkeypatch), visit(atom, monkeypatch)
    now = atom.questions.today(day(0))
    atom.questions.answer(first["key"], "Something", day(0))  # from the tablet, where it is still on the screen
    assert atom.memory.all()[0]["text"].endswith(": Something.") and atom.questions.today(day(0)) == now


def test_what_came_up_is_asked_once_a_day_and_the_rest_is_about_the_owner(atom, monkeypatch):
    decide(atom, "I decided to post on Sundays.")
    assert [visit(atom, monkeypatch)["kind"] for _ in range(4)] == ["why", "general", "general", "general"]
    assert visit(atom, monkeypatch, 1)["kind"] == "why"


def test_the_emptiest_part_of_the_map_is_asked_about_first(atom, monkeypatch):
    for n, name in enumerate(("chess", "tea", "rain", "jazz")):
        note = atom.memory.add(f"I like {name}.", "fact", "test", private=True)
        atom.map.keep(atom.memory.one(note), {"things": [{"name": name, "kind": "like"}]}, [])
    parts = []
    for _ in range(12):
        q = visit(atom, monkeypatch)
        atom.questions.skip(q["key"], day(0))
        parts.append(BANK[q["key"]][3])
    assert "like" not in parts and len(set(parts)) == 6


def test_an_answer_becomes_a_memory_that_can_be_read(atom):
    q = atom.questions.today(day(0))
    atom.questions.answer(q["key"], "Late at night, after eleven", day(0))
    assert atom.memory.all()[0]["text"] == "When I think best: Late at night, after eleven."
    assert atom.questions.today(day(0)) is None and atom.questions.today(day(1))["key"] != q["key"]
    assert "When you think best" in atom.portrait._lines(atom.memory.all())[atom.memory.all()[0]["id"]]


def test_it_asks_about_what_the_map_hardly_knows(atom):
    note = atom.memory.add("Meera designs my thumbnails.", "fact", "test")
    atom.map.keep(atom.memory.one(note), {"things": [{"name": "Meera", "kind": "person"}]}, [])
    assert "Meera" in " ".join(atom.questions._pick(day(n))["text"] for n in range(2))
    atom.memory.db.execute("UPDATE memories SET private=1")
    assert "Meera" not in " ".join(atom.questions._pick(day(n))["text"] for n in range(2))


def test_decisions_come_first_why_now_and_the_outcome_weeks_later(atom):
    entry = decide(atom, "I decided to post on Sundays.")
    q = atom.questions.today(day(0))
    assert q["kind"] == "why" and "post on Sundays" in q["text"]
    atom.questions.answer(q["key"], "more people are at home", day(0))
    atom.decisions.now = lambda: time.time() + 22 * 86_400
    q = atom.questions.today(day(22))
    assert q["kind"] == "outcome" and "How did it turn out?" in q["text"]
    atom.questions.skip(q["key"], day(22))
    assert atom.decisions.due() is None  # asked again only two weeks later
    atom.decisions.now = lambda: time.time() + 37 * 86_400
    q = atom.questions.today(day(37))
    atom.questions.answer(q["key"], "views doubled", day(37))
    assert atom.decisions.line(atom.decisions.all()[0]).endswith("The reason: more people are at home. How it turned out: views doubled.")
    assert entry["id"] == atom.decisions.all()[0]["id"]


def test_the_question_can_be_switched_off_and_stops_with_atom(atom, settings, store):
    store.set_stopped(True)
    assert atom.questions.today(day(0)) is None
    store.set_stopped(False)
    settings.update({"reports": {"question": False}})
    assert atom.questions.today(day(0)) is None


# What would change your mind?
def turned(*verdicts, things="same"):
    """What the AI says: whether it happened, then for each that did, whether it is about the same thing."""
    return [json.dumps({str(n): v for n, v in enumerate(verdicts, 1)}), *[json.dumps({"things": things}) for v in verdicts if v == "happened"]]


@pytest.mark.parametrize(("text", "why", "flip"), [
    ("I decided to edit in CapCut because it is faster. I'd change my mind if it starts crashing.", "it is faster", "it starts crashing"),
    ("I decided to edit in CapCut. Because it is faster. I'd reconsider if the price doubles.", "it is faster", "the price doubles"),
    ("I decided to edit in CapCut because it is faster, unless it starts crashing.", "it is faster", "it starts crashing"),
    ("I decided to stay with CapCut until June.", "", "")])
def test_what_would_change_their_mind_is_kept_in_their_words(atom, ai, text, why, flip):
    notice(atom, ai, text, sort(n1=("decision", "")))
    [entry] = atom.decisions.all()
    assert (entry["why"], entry["flip"]) == (why, flip)
    assert [m["kind"] for m in atom.memory.all()] == ["decision"]


def test_a_decision_comes_up_once_when_its_turning_point_has_come(atom, ai):
    entry = decide(atom, "I decided to edit in CapCut.")
    atom.decisions.write(entry["id"], "flip", "it starts crashing")
    for harmless in ("Is CapCut crashing for everyone?", "It might start crashing one day.", "I love football."):
        notice(atom, ai, harmless)
        assert not any("turning point" in json.dumps(r) for r in ai.requests)
    notice(atom, ai, "My old phone keeps crashing.", *turned("happened", things="different"))
    assert not any("still stand" in m["text"] for m in atom.store.messages())
    notice(atom, ai, "CapCut crashed on me twice today.", *turned("happened"))
    told = [m["text"] for m in atom.store.messages() if "still stand" in m["text"]]
    assert len(told) == 1 and "it starts crashing" in told[0]
    notice(atom, ai, "It crashed again.", *turned("happened"))
    assert sum("still stand" in m["text"] for m in atom.store.messages()) == 1
    atom.decisions.write(entry["id"], "flip", "it crashes every day")  # a new turning point counts afresh
    assert atom.decisions.touched("It crashed again.")


def test_a_private_decision_is_reopened_privately(atom, ai):
    entry = decide(atom, "I decided to edit in CapCut.")
    atom.decisions.write(entry["id"], "flip", "it starts crashing")
    atom.memory.db.execute("UPDATE memories SET private=1")
    notice(atom, ai, "CapCut crashed on me twice today.", *turned("happened"))
    assert next(m for m in atom.store.messages() if "still stand" in m["text"])["private"]


def test_the_question_what_would_change_your_mind_comes_once_after_the_reason(atom):
    entry = decide(atom, "I decided to post on Sundays.")
    atom.decisions.write(entry["id"], "why", "more people are at home")
    q = atom.questions.today(day(0))
    assert q["kind"] == "flip" and "What would change your mind?" in q["text"]
    assert "settled" in atom.questions.answer(q["key"], "Nothing really", day(0))
    assert atom.decisions.all()[0]["flip"] == "" and atom.questions.today(day(1))["kind"] != "flip"
    other = decide(atom, "I decided to drop the podcast.")
    atom.decisions.write(other["id"], "why", "no time")
    q = atom.questions.today(day(5))  # the one from before has had its three days
    atom.questions.answer(q["key"], "someone offers to edit it", day(5))
    entry = next(d for d in atom.decisions.all() if d["id"] == other["id"])
    assert entry["flip"] == "someone offers to edit it" and "Worth another look if: someone offers to edit it" in atom.decisions.line(entry)


def test_an_older_diary_gets_the_new_columns(tmp_path):
    import sqlite3

    from atom.store import Store

    db = sqlite3.connect(tmp_path / "old.db")
    db.execute("CREATE TABLE decisions (memory INTEGER PRIMARY KEY, why TEXT NOT NULL DEFAULT '', check_at REAL, asked INTEGER NOT NULL DEFAULT 0, outcome TEXT NOT NULL DEFAULT '', outcome_at REAL)")
    db.execute("INSERT INTO decisions (memory, why) VALUES (1, 'old')")
    db.commit()
    db.close()
    [row] = Store(tmp_path / "old.db")._rows("SELECT * FROM decisions")
    assert (row["why"], row["flip"], row["raised"]) == ("old", "", None)


# Where was I?
def talk(atom, *pairs, ago=86_400):
    for n, (mine, reply) in enumerate(pairs):
        task = atom.store.add_task(mine)
        atom.store.set_task(task, "done")
        for role, text in (("user", mine), ("atom", reply)):
            number = atom.store.add_message(role, text, brain="local", task=task)
            atom.store.db.execute("UPDATE messages SET at=? WHERE id=?", (time.time() - ago + n * 60, number))


def test_where_was_i_tells_the_record_and_one_step(atom, ai):
    talk(atom, ("Let's outline the garden series.", "Here are three parts."), ("I'm not sure if it needs an intro.", "A short one helps."), ago=5 * 86_400)
    talk(atom, ("The podcast needs new cover art.", "Bold type would work."), ("I can't decide between red and green for the cover.", "Red reads better."))
    atom.memory.add_item("Order podcast microphone", None, "test")
    atom.store.new_chat()
    ai.replies = ['{"open": [1], "next": "Pick red or green for the podcast cover"}']
    answer = said(ask(atom, "Where was I with the podcast?"))
    assert "yesterday" in answer and "red and green" in answer and "**Still undecided**" in answer and "Order podcast microphone" in answer
    assert answer.endswith("**Next small step:** Pick red or green for the podcast cover.") and "garden" not in answer
    ai.replies = ['{"open": [1], "next": "Write the intro"}']
    answer = said(ask(atom, "where did we leave off on the garden series"))
    assert "needs an intro" in answer and "podcast" not in answer
    ai.replies = ['{"open": [], "next": ""}']
    assert "red and green" in said(ask(atom, "Where was I?"))  # the last real talk, not these questions


def test_a_step_that_was_made_up_is_replaced_by_the_record(atom, ai):
    talk(atom, ("The podcast needs new cover art.", "Bold type would work."))
    atom.memory.add_item("Order podcast microphone", None, "test")
    for bad in ("Email Rahul about the podcast cover", "The podcast cover is already finished", "Buy 3 podcast covers", "Relax"):
        ai.replies = [json.dumps({"open": [], "next": bad})]
        assert said(ask(atom, "Where was I with the podcast?")).endswith("Order podcast microphone.")


def test_where_was_i_works_without_an_ai_and_when_nothing_is_known(atom, ai, monkeypatch):
    monkeypatch.setattr(type(atom.local), "STARTER", Path("/nowhere"))
    ai.models = []
    assert "can’t find anything about the opera" in said(ask(atom, "Where was I with the opera?"))
    talk(atom, ("The podcast needs new cover art.", "Bold type would work."))
    assert "cover art" in said(ask(atom, "Where was I?"))


def test_where_was_i_keeps_private_things_private_and_off_the_cloud(with_claude, ai, store):
    talk(with_claude, ("The podcast sponsor wants my bank statement.", "I kept that here."))
    store.db.execute("UPDATE messages SET private=1")
    ai.replies = ['{"open": [], "next": ""}']
    ask(with_claude, "Where was I with the podcast?")
    assert {kind for kind, _ in ai.requests} == {"local"} and store.messages()[-1]["private"] == 1


def test_on_a_call_the_answer_is_short_and_has_no_symbols(atom, ai):
    talk(atom, ("The podcast needs new cover art.", "Bold type would work."))
    ai.replies = ['{"open": [], "next": "Sketch the podcast cover"}']
    answer = said(ask(atom, "Where was I?", call=True))
    assert "*" not in answer and "\n" not in answer and answer.endswith("Next small step: Sketch the podcast cover.")


def test_the_window_can_answer_change_and_remove(atom):
    from starlette.testclient import TestClient

    from atom.app import build_app

    item = atom.memory.add_item("Call Sam", None, SOURCE)
    entry = decide(atom)
    with TestClient(build_app(atom, "t0ken"), base_url="http://127.0.0.1:8765") as client:
        assert client.post("/api/question", json={}).status_code == 403
        client.get("/?t=t0ken")
        client.headers["origin"] = "http://127.0.0.1:8765"
        q = client.get("/api/day").json()["question"]
        assert client.post("/api/question", json={"key": "x", "text": "hi"}).status_code == 400
        assert "bring this decision up" in client.post("/api/question", json={"key": q["key"], "text": "It gets slow"}).json()["text"]
        assert client.get("/api/day").json()["question"] is None
        client.post("/api/memory", json={"what": "reword", "id": item, "text": "Call Sana"})
        assert listed(atom) == ["Call Sana"]
        client.post("/api/memory", json={"what": "drop-item", "id": item})
        client.post("/api/memory", json={"what": "outcome", "id": entry["id"], "text": "It went well"})
        assert listed(atom) == [] and next(m for m in client.get("/api/state").json()["memories"] if m["id"] == entry["id"])["outcome"] == "It went well"


def test_only_a_decision_about_the_same_thing_settles_a_doubt(atom, ai):
    decide(atom, "I decided to record the podcast on Sundays.", ago=3_600)
    talk(atom, ("I can't decide between red and green for the podcast cover.", "Red reads better."))
    ai.replies = ["{}", "{}"]
    assert "Still undecided" in said(ask(atom, "Where was I with my podcast?"))
    decide(atom, "I decided to make the podcast cover red.")
    answer = said(ask(atom, "Where was I with my podcast?"))
    assert "Still undecided" not in answer and answer.startswith("You left off with your podcast yesterday")


def test_a_decision_keeps_the_day_it_was_made(atom):
    decide(atom, ago=22 * 86_400)
    made = datetime.now() - timedelta(days=22)
    assert f"{made.day} {made:%B}" in atom.questions.today(day(0))["text"]


def test_the_next_step_never_makes_the_choice(atom, ai):
    talk(atom, ("I can't decide between red and green for the podcast cover.", "I'd pick red."))
    ai.replies = ['{"open": [1], "next": "Choose the color red for the podcast cover"}']
    assert "**Next small step:** Decide between red and green for the podcast cover." in said(ask(atom, "Where was I with the podcast?"))


def test_two_lookups_at_once_never_mix_up_their_rows(atom):
    for n in range(40):
        atom.memory.add(f"Note number {n}", "fact", "test")
    wrong = []

    def look():
        for _ in range(1500):
            try:
                if len(rows := atom.memory.all()) != 40 or any(r["text"] is None for r in rows):
                    wrong.append(1)
            except Exception as e:  # noqa: BLE001
                wrong.append(e)
    threads = [threading.Thread(target=look) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not wrong


def test_going_back_to_an_earlier_atom_finds_its_own_question(atom, store):
    store.note("question", '{"key": "proud", "kind": "general", "text": "x", "since": "2027-01-01"}')
    atom.questions.opened(day(0))
    assert "proud" in store.note("question") and "x" in store.note("question")
