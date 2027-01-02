"""Atom keeps only what it is sure of. Code decides, and a yes-saying AI can't change that."""

import asyncio
import json
import time

import pytest

from atom.sure import clear_part, ends, grade, same
from atom.tools import ToolError
from checks.keeping_check import FACTS, TRAPS
from tests.test_coordinator import ask

DAY = 86_400


def hear(atom, ai, text, verdict="lasting", ago=0.0, note=None, private=False, meant="literal"):
    """A message, with an AI that keeps whatever it is shown."""
    atom.store.add_message("user", text, private)
    atom.store.add_message("atom", "Nice.", private, "local")
    if ago:
        atom.store.db.execute("UPDATE messages SET at=? WHERE id>=?", (time.time() - ago * DAY, atom.store.last_id() - 1))
    pick = json.dumps({"facts": [{"line": n, "note": note or "", "corrects": None} for n in range(1, 5)]})
    ai.replies, ai.requests = [pick, *[json.dumps({str(n): w for n in range(1, 5)}) for w in (verdict, meant)]], []
    asyncio.run(atom.learn.catch_up())
    return [m["text"] for m in reversed(atom.memory.all())]


def maybes(atom):
    return [m["text"] for m in atom.learn.sure.maybes()]


@pytest.mark.parametrize("line", TRAPS)
def test_no_trap_becomes_a_fact_even_when_the_ai_says_yes_to_everything(line):
    assert grade(line) != "fact" and not clear_part(line)


def test_most_plain_facts_need_no_second_telling():
    missed = [line for line in FACTS if grade(line) != "fact"]
    assert len(missed) <= 0.1 * len(FACTS), missed


def test_an_unclear_line_waits_and_is_used_for_nothing(atom, ai):
    assert hear(atom, ai, "I might move the studio to Goa.") == [] and maybes(atom) == ["I might move the studio to Goa."]
    ai.replies, ai.requests = ["Sure."], []
    ask(atom, "Where should the studio be?")
    assert "I might move" not in json.dumps(ai.requests[-1][1]["messages"][0])


def test_said_again_on_another_day_makes_it_a_fact(atom, ai):
    hear(atom, ai, "My cat Miso is maybe scared of thunder.", ago=3)
    assert hear(atom, ai, "My cat Miso is really maybe scared of thunder.", ago=2.999) == []  # the same day is the same telling
    assert hear(atom, ai, "My cat Miso is so maybe scared of thunder.")[0] == "My cat Miso is so maybe scared of thunder." and maybes(atom) == []
    page, = atom.learn.sure.pages().values()
    assert page["days"] == 2


def test_a_veto_from_the_second_reading(atom, ai):
    assert hear(atom, ai, "I have two lives, obviously.", "joking") == [] == maybes(atom)
    assert hear(atom, ai, "I have two kitchens.", "unsure") == [] and maybes(atom) == ["I have two kitchens."]
    assert hear(atom, ai, "I'm allergic to long meetings.", meant="figure of speech") == [] and len(maybes(atom)) == 2
    assert hear(atom, ai, "I love long queues.", meant="ironic") == [] and len(maybes(atom)) == 3  # a plain like is asked about, never lost
    assert hear(atom, ai, "I have two gardens.", meant="") == [] and "I have two gardens." in maybes(atom)  # no clear answer is no yes


def test_a_condition_stays_with_what_it_belongs_to(atom, ai):
    line = "I use my sister's laptop when mine is being repaired."
    assert hear(atom, ai, line, note="I use my sister's laptop.") == [line]


def test_only_the_open_part_of_a_line_is_left_out():
    assert clear_part("My sister Sara lives in Pune and I might visit her") == "My sister Sara lives in Pune"
    assert clear_part("I think my sister lives in Pune and my brother lives in Goa") == ""
    assert clear_part("If I move, my sister lives in Pune and I might visit") == ""


def test_what_is_true_for_a_time_ends_by_itself(atom, ai):
    assert hear(atom, ai, "I'm in Goa this week.", "passing") == [] and len(maybes(atom)) == 1
    assert hear(atom, ai, "Please remember that I'm in Delhi this week.") == ["I'm in Delhi this week."]
    atom.learn.sure.tidy_up()
    assert len(atom.memory.all()) == 1 == len(maybes(atom))
    atom.learn.sure.now = lambda: time.time() + 8 * DAY
    atom.learn.sure.tidy_up()
    assert atom.memory.all() == [] == maybes(atom) and atom.learn.sure.pages() == {}
    friday = time.mktime((2027, 1, 1, 15, 0, 0, 0, 0, -1))
    assert time.localtime(ends("I'm away until Sunday", friday))[:4] == (2027, 1, 4, 0)
    assert ends("I work from home on Fridays this year, always", friday) is None


def test_a_maybe_is_dropped_after_sixty_days(atom, ai):
    hear(atom, ai, "I might learn the piano.")
    atom.learn.sure.now = lambda: time.time() + 61 * DAY
    atom.learn.sure.tidy_up()
    assert maybes(atom) == []


def test_an_unclear_contradiction_is_asked_about_once(atom, ai):
    old = atom.memory.add("My sister Sara lives in Pune.", "fact", "test")
    atom.store.add_message("user", "My sister Sara lives in Delhi.")
    ai.replies = [json.dumps({"facts": [{"line": 1, "note": "My sister Sara lives in Delhi.", "corrects": old}]}), '{"1": "lasting"}']
    asyncio.run(atom.learn.catch_up())
    assert [m["id"] for m in atom.memory.all()] == [old]
    day = time.strftime("%Y-%m-%d")
    q = atom.questions.today(day)
    assert q["kind"] == "maybe" and "Pune" in q["text"] and "Delhi" in q["text"]
    with pytest.raises(ToolError):
        atom.questions.answer(q["key"], "hm", day)
    atom.questions.answer(q["key"], "Yes, since March", day)
    assert [m["text"] for m in atom.memory.all()] == ["My sister Sara lives in Delhi (since March)."]


def test_no_drops_it(atom, ai):
    hear(atom, ai, "I might learn the piano.")
    day = time.strftime("%Y-%m-%d")
    atom.questions.answer(atom.questions.today(day)["key"], "no", day)
    assert maybes(atom) == [] == atom.memory.all()


def test_a_fact_told_again_is_counted(atom, ai):
    hear(atom, ai, "I love football.", ago=4)
    hear(atom, ai, "I love football!")
    assert [p["days"] for p in atom.learn.sure.pages().values()] == [2]


def test_same_needs_the_same_names_numbers_and_denials():
    assert same("I think I like green tea", "I like green tea a lot")
    for a, b in (("I might move to Goa", "I might not move to Goa"), ("I run 5 km often", "I run 8 km often"), ("my sister works with Meera", "my sister works with Tom")):
        assert not same(a, b)


def test_an_ai_cannot_save_what_was_never_said(atom, ai):
    def remember(text):
        return [("remember", {"text": text, "kind": "fact", "replaces": ""})]
    ai.replies = [remember("The owner lives in Goa."), "Nice place."]
    ask(atom, "Is Goa nice in March?")
    assert atom.memory.all() == []
    ai.replies = [remember("The owner hates early meetings."), "Noted."]
    ask(atom, "I might start to hate early meetings.")
    assert atom.memory.all() == []
    ai.replies = [remember("The owner's wedding anniversary is 5 May."), "Noted."]
    ask(atom, "Please remember my anniversary is 5 May.")
    assert [m["text"] for m in atom.memory.all()] == ["My anniversary is 5 May."]


@pytest.mark.parametrize("line", ["I'm in Porto for a wedding.", "I'm taking the bus because the bike's at the shop.", "My kitchen is being painted.", "I lost my gloves.", "I keep adding scenes."])
def test_where_someone_is_now_is_never_a_fact_whatever_the_ai_says(atom, ai, line):
    assert hear(atom, ai, line) == [] and maybes(atom) == [line]


@pytest.mark.parametrize("line", ["I sleepwalk.", "I keep bees.",  "I'm left-handed.", "I stay with Meera when I'm in Porto.", "I lost my hearing in one ear years ago."])
def test_short_and_settled_facts_are_kept(atom, ai, line):
    assert hear(atom, ai, line) == [line]


def test_a_friend_is_not_a_stranger(atom, ai):
    assert hear(atom, ai, "My best friend lives in Porto.", "others") == [] and maybes(atom) == ["My best friend lives in Porto."]


@pytest.mark.parametrize("line", ["The launch film must stay under two minutes.", "I need to choose where my newsletter tool runs.", "It must run while my laptop is asleep.", "We have to decide on a colour."])
def test_what_a_piece_of_work_needs_is_no_fact_about_the_owner(atom, ai, line):
    assert hear(atom, ai, line) == [] and maybes(atom) == []


@pytest.mark.parametrize("line", ["My dog must eat at six.", "Meera has to avoid nuts.", "The dog must never eat grapes."])
def test_what_people_and_pets_need_is_still_heard(atom, ai, line):
    assert hear(atom, ai, line) + maybes(atom) == [line]
