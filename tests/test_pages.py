"""Pages for discussions, picking up the thread, and the daily look back."""

import asyncio
import json
import time
from datetime import datetime, timedelta

import pytest

from atom.pages import backed
from tests.test_coordinator import ask, said

TALK = [("user", "I need to choose where the newsletter tool runs. It must run while my laptop is asleep."),
        ("atom", "Three ways:\n- Option A: a small rented server\n- Option B: a scheduled job on the laptop\n- Option C: a hosted automation service"),
        ("user", "Option B won't work because the laptop sleeps at night. Should I take the server or the hosted one?")]
KINDS = {"1": "problem", "2": "limit", "3": "option", "4": "option", "5": "option", "6": "ruled out", "7": "open"}
NAMES = {"3": {"name": "Option A", "same": None}, "4": {"name": "Option B", "same": None}, "5": {"name": "Option C", "same": None}, "6": {"name": "Option B", "same": 4}}


def say(atom, rows, ago, private=False):
    for n, (role, text) in enumerate(rows):
        number = atom.store.add_message(role, text, private, "local" if role == "atom" else None)
        atom.store.db.execute("UPDATE messages SET at=? WHERE id=?", (time.time() - ago + n, number))


def read(atom, ai, *replies):
    ai.replies, ai.requests = [r if isinstance(r, str) else json.dumps(r) for r in replies], []
    asyncio.run(atom.pages.catch_up())
    return atom.pages.all()


def page(atom, ai, private=False, kinds=KINDS):
    say(atom, TALK, 2 * 86_400, private)
    return read(atom, ai, kinds, NAMES)[0]


def test_a_page_holds_only_lines_that_were_said(atom, ai):
    body = page(atom, ai)["body"]
    messages = {m["id"]: " ".join(m["text"].split()) for m in atom.store.messages()}
    assert all(e["line"] in messages[e["message"]] for entries in body.values() for e in entries)
    assert [e["name"] for e in body["option"]] == ["Option A", "Option B", "Option C"] and body["ruled out"][0]["line"] == "Option B won't work because the laptop sleeps at night."
    assert atom.pages.left(body) == ["Option A", "Option C"] and "decided" not in body


@pytest.mark.parametrize(("kind", "line", "own", "holds"), [
    ("ruled out", "Option B sounds fine.", True, False), ("ruled out", "Option B is too slow.", True, True), ("ruled out", "Option B is too slow.", False, False),
    ("decided", "Maybe we go with B.", True, False), ("decided", "Let's go with B.", True, True), ("decided", "I recommend A.", False, False), ("limit", "I like blue.", True, False),
    ("open", "The garden is big.", True, False), ("reopen", "I'd change my mind if the price doubles.", True, True)])
def test_the_wording_has_to_agree(kind, line, own, holds):
    assert backed(kind, line, own) is holds


def test_small_talk_gets_no_page_and_a_running_talk_waits(atom, ai):
    say(atom, [("user", "Good morning, how are you today?"), ("atom", "Well, thank you.")], 7_200)
    assert read(atom, ai) == [] and ai.requests == []
    say(atom, TALK, 60)
    assert read(atom, ai) == [] and ai.requests == []


def test_an_invented_name_is_not_used(atom, ai):
    say(atom, TALK, 86_400)
    body = read(atom, ai, KINDS, {**NAMES, "3": {"name": "Cheap cloud box", "same": None}})[0]["body"]
    assert "name" not in body["option"][0] and body["option"][0]["line"] == "Option A: a small rented server"


def test_two_subjects_become_two_pages(atom, ai):
    say(atom, [*TALK, ("user", "Something else, the green paint for the kitchen wall is out because it's too dark.")], 86_400)
    pages = read(atom, ai, {"it": "new"}, KINDS, NAMES, {"1": "ruled out"}, {"1": {"name": "green paint", "same": None}})
    assert sorted(p["body"]["ruled out"][0]["name"] for p in pages) == ["Option B", "green paint"]


def test_a_single_doubt_is_too_little_for_a_page(atom, ai):
    say(atom, [("user", "I can't decide what to cook on Saturday evening for everyone.")], 86_400)
    assert read(atom, ai, {"1": "open"}) == []


def test_picking_up_the_thread(atom, ai):
    page(atom, ai)
    ai.replies, ai.requests = ['{"it": "continues"}', "A small server costs about five dollars a month."], []
    out = said(ask(atom, "Back to the newsletter tool, what would the server need?", choice="local"))
    assert out.startswith("We’d narrowed it down to Option A and Option C. Still open was your question: “Should I take the server or the hosted one?”\n\nA small server")
    assert atom.store.messages()[-1]["text"] == out.strip()
    assert "don't repeat it" in json.dumps(ai.requests[-1][1]["messages"])
    ai.replies, ai.requests = ["Yes."], []
    assert said(ask(atom, "And would the newsletter tool server need updates?", choice="local")) == "Yes."  # said once, not with every message


def test_going_with_what_was_ruled_out_is_followed_and_not_argued_with(atom, ai):
    page(atom, ai)
    ai.replies, ai.requests = ["Good, B it is."], []
    assert said(ask(atom, "Let's go with option B.", choice="local")) == "Good, B it is."
    now = atom.pages.all()[0]
    assert now["body"]["decided"][0]["line"] == "Let's go with option B." and "ruled out" not in now["body"] and "open" not in now["body"]
    assert "Go along with that" in json.dumps(ai.requests[-1][1]["messages"])
    assert "ruled out" in atom.store._rows("SELECT body FROM old_pages")[0]["body"]  # how it was before is kept


@pytest.mark.parametrize("text", ["I can't go with option B.", "If we go with option B, what changes?", "Should I go with option B", "We could go with option B or option A."])
def test_talking_about_an_option_is_not_choosing_it(atom, ai, text):
    page(atom, ai)
    ai.replies = ['{"it": "other"}', "Sure."]
    ask(atom, text, choice="local")
    assert "decided" not in atom.pages.all()[0]["body"]


def test_an_article_is_not_option_a(atom):
    assert atom.pages._letters("Let's go with A new design") == set() and atom.pages._letters("Let's take option b.") == atom.pages._letters("B, please") == {"b"}


@pytest.mark.parametrize("does", ["mentions", "other", ""])
def test_silent_when_it_is_only_mentioned(atom, ai, does):
    page(atom, ai)
    ai.replies, ai.requests = [json.dumps({"it": does}), "Nice."], []
    assert said(ask(atom, "I told Sam about the newsletter tool on the laptop.", choice="local")) == "Nice."
    assert "earlier talk about this" not in json.dumps(ai.requests[-1][1]["messages"])


def test_another_subject_costs_nothing(atom, ai):
    page(atom, ai)
    ai.replies, ai.requests = ["Four."], []
    assert said(ask(atom, "How many strings does a ukulele have?", choice="local")) == "Four." and len(ai.requests) == 1


def test_a_private_page_never_reaches_a_cloud_ai(atom, ai):
    found = {"page": page(atom, ai, private=True), "opener": "", "old": None}
    assert found["page"]["private"] and atom.pages.beside(found, True) == "" and "Option B" in atom.pages.beside(found, False)


def test_a_page_grows_with_the_next_talk_and_can_be_forgotten(atom, ai):
    first = page(atom, ai)
    say(atom, [("user", "I've decided the newsletter tool goes on the server, option A.")], 86_400)
    pages = read(atom, ai, {"it": "same"}, {**KINDS, "8": "decided"}, {**NAMES, "8": {"name": "option A", "same": 3}})
    assert len(pages) == 1 and pages[0]["id"] == first["id"] and pages[0]["body"]["decided"][0]["name"] == "Option A"
    assert said(ask(atom, "Forget the talk about the newsletter tool.")).startswith("Done. I’ve dropped my notes on 1 talk")
    assert atom.pages.all() == [] and atom.store._rows("SELECT * FROM old_pages") == []


def test_where_was_i_says_what_was_ruled_out(atom, ai):
    page(atom, ai)
    ai.replies = ['{"open": [1], "next": ""}']
    assert "**Ruled out**\n- “Option B won't work" in said(ask(atom, "Where was I with the newsletter tool?"))


# Looking back
def evening(atom):
    """The evening of yesterday, so nothing is ahead of the real clock."""
    at = (datetime.now() - timedelta(days=1)).replace(hour=21, minute=0, second=0, microsecond=0)
    atom.lookback.now = lambda: at.timestamp()
    return at


def note(atom, text, at, due=None):
    atom.store.db.execute("INSERT INTO items (at, text, due, source) VALUES (?,?,?,?)", (at.timestamp(), text, due and due.timestamp(), "You said you would"))


def look(atom, ai, *answers):
    ai.replies, ai.requests = [json.dumps({"it": a}) for a in answers], []
    asyncio.run(atom.lookback.catch_up())
    return atom.lookback.to_ask()


def test_two_things_at_the_same_time_are_asked_about_once(atom, ai):
    at, due = evening(atom), datetime.now().replace(hour=15, minute=0) + timedelta(days=2)
    note(atom, "Call Sam about the logo", at - timedelta(days=2), due)
    note(atom, "Record the podcast with Meera", at - timedelta(hours=3), due + timedelta(minutes=10))
    asked = look(atom, ai, "one", "one")
    assert asked["text"] == "These two seem to fall at the same time: “Call Sam about the logo” and “Record the podcast with Meera”. Which one goes ahead?"
    assert look(atom, ai) and ai.requests == []  # once a day
    shown = atom.questions.today(at.date().isoformat())
    assert shown["kind"] == "clash" and atom.questions.answer(shown["key"], "Sam first", at.date().isoformat()) == "Thank you. I’ll go by that."
    assert "Sam first" in atom.memory.all()[0]["text"] and atom.lookback.to_ask() is None


@pytest.mark.parametrize("answers", [("both",), ("one", "both"), ("one", "apart")])
def test_one_yes_is_not_enough(atom, ai, answers):
    at, due = evening(atom), datetime.now().replace(hour=15, minute=0) + timedelta(days=2)
    note(atom, "Call Sam about the logo", at - timedelta(days=2), due)
    note(atom, "Record the podcast with Meera", at - timedelta(hours=3), due)
    assert look(atom, ai, *answers) is None


@pytest.mark.parametrize("text", ["Take my mother to the doctor", "Talk to the bank about the loan"])
def test_looking_back_leaves_family_health_and_money_alone(atom, ai, text):
    at, due = evening(atom), datetime.now().replace(hour=15, minute=0) + timedelta(days=2)
    note(atom, "Call Sam about the logo", at - timedelta(days=2), due)
    note(atom, text, at - timedelta(hours=3), due)
    assert look(atom, ai) is None and ai.requests == []


def test_it_waits_until_the_owner_has_gone_quiet(atom, ai):
    at = evening(atom)
    atom.store.add_message("user", "Still here.")
    atom.store.db.execute("UPDATE messages SET at=?", (at.timestamp() - 60,))
    look(atom, ai)
    assert atom.store.note("looked-back") is None
