"""How the owner likes work done, and the pattern of the week."""

import json
import time
from datetime import datetime, timedelta

from atom.ways import LIKED
from tests.test_coordinator import ask

DAY = 86_400
TODAY = time.strftime("%Y-%m-%d")


def talk(atom, ago, *lines, private=False):
    """Owner and Atom in turn, some days ago."""
    for i, text in enumerate(lines):
        number = atom.store.add_message("atom" if i % 2 else "user", text, private, "local" if i % 2 else None)
        atom.store.db.execute("UPDATE messages SET at=? WHERE id=?", (time.time() - ago * DAY + i, number))


def sent_back(atom, ago, change="Make it shorter.", then="Perfect, thanks", work="Write a caption for the harbour video", private=False):
    talk(atom, ago, work, "A very long caption.", change, "Short caption.", then, "Good.", private=private)


def test_a_change_asked_for_twice_becomes_a_rule_after_a_yes(atom):
    sent_back(atom, 5)
    assert atom.ways.proposals() == []
    sent_back(atom, 2, "That's too long", work="Write a title for the market video")
    q = atom.questions.today(TODAY)
    assert q["kind"] == "way" and "keep what you write short" in q["text"]
    atom.questions.answer(q["key"], "yes, except for scripts", TODAY)
    habit, = atom.memory.all()
    assert habit["kind"] == "habit" and habit["text"] == "Keep what you write short (except for scripts)."
    assert atom.ways.proposals() == []


def test_a_no_is_remembered_and_mixed_wishes_are_no_rule(atom):
    sent_back(atom, 5)
    sent_back(atom, 2)
    atom.questions.answer(atom.questions.today(TODAY)["key"], "No", TODAY)
    assert atom.memory.all() == [] and atom.ways.proposals() == []
    for ago, change in ((9, "More casual please"), (8, "More casual"), (7, "Make it more formal")):
        sent_back(atom, ago, change)
    assert atom.ways.proposals() == []


def test_the_same_day_or_work_private_talk_and_exceptions_do_not_count(atom):
    talk(atom, 4, "Write a caption", "Long.", "Shorter", "Less long.", "Even shorter", "Short.")
    sent_back(atom, 3, private=True)
    sent_back(atom, 2, "Shorter this time")
    sent_back(atom, 1, "Don't make it shorter")
    assert atom.ways.proposals() == []


def test_silence_is_no_praise_and_a_but_is_not_either(atom):
    assert LIKED.match("Perfect!") and LIKED.match("That's much better") and not LIKED.match("Great, but the end is weak") and not LIKED.match("What about Monday?")
    sent_back(atom, 2, then="What is on my list?")
    assert atom.ways.example("Write a caption for the harbour walk") == ""


def test_the_local_ai_sees_one_turned_down_and_one_liked(atom, ai):
    sent_back(atom, 2)
    atom.store.new_chat()
    ai.replies = ["A caption."]
    ask(atom, "Write a caption for the harbour walk")
    sent = json.dumps(ai.requests[0][1]["messages"][-1], ensure_ascii=False)
    assert "turned down this: “A very long caption”" in sent and "liked this: “Short caption”" in sent
    assert atom.ways.example("Explain black holes") == ""


def test_a_doubt_on_three_days_is_pointed_out_once_a_week_with_the_evidence(atom):
    for ago in (20, 9):
        talk(atom, ago, "I can't decide between the podcast and the newsletter.", "Hm.")
    assert atom.ways.pattern(TODAY) is None
    talk(atom, 1, "Should I do the podcast or the newsletter first?", "Hm.")
    q = atom.questions.today(TODAY)
    assert q["kind"] == "pattern" and "on 3 days" in q["text"] and q["text"].count("podcast") == 2
    atom.questions.answer(q["key"], "I'm scared of recording", TODAY)
    assert "scared of recording" in atom.memory.all()[0]["text"]
    soon, later = ((datetime.fromisoformat(TODAY) + timedelta(days=d)).date().isoformat() for d in (3, 8))
    assert atom.ways.pattern(soon) is None and atom.ways.pattern(later) is None  # never the same one again


def test_a_decision_ends_it_and_sensitive_things_are_left_alone(atom):
    for ago in (20, 9, 1):
        talk(atom, ago, "I can't decide between the podcast and the newsletter.", "Hm.", "Should I tell my doctor about the podcast and newsletter stress?", "Hm.")
    atom.decisions.keep("I decided on the podcast over the newsletter.", "", "", {"at": time.time(), "private": 0})
    assert atom.ways.pattern(TODAY) is None
    for ago in (20, 9, 1):
        talk(atom, ago, "Should I tell my family about the loan for the house?", "Hm.")
    assert atom.ways.pattern(TODAY) is None


def test_the_most_important_thing_that_waits(atom):
    atom.memory.add("What I most want finished in three months: the harbour documentary.", "fact", "test")
    atom.memory.add_item("Edit the harbour documentary", None, "Added in chat")
    assert atom.ways.pattern(TODAY) is None
    atom.store.db.execute("UPDATE items SET at=at-?", (30 * DAY,))
    assert "30 days" in atom.ways.pattern(TODAY)["text"]
