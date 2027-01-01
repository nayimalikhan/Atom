"""The summary of the owner: every note in it, nothing added, and never holding on to what was forgotten."""

import asyncio
import json

import pytest

from atom.portrait import to_you


def write(atom, ai, sorted_as, *merged):
    """What the AI says: the part each note belongs to, then one reply for each part with more than one note."""
    ai.requests, ai.replies = [], [json.dumps({str(n): p for n, p in sorted_as.items()}) if isinstance(sorted_as, dict) else sorted_as,
                                   *(json.dumps({"text": t}) for t in merged)]
    asyncio.run(atom.portrait.catch_up())
    return atom.portrait.look()["paragraphs"]


def know(atom, *texts, kind="fact"):
    return [atom.memory.add(t, kind, "test") for t in texts]


@pytest.mark.parametrize("note, said", [
    ("My favorite game to play is football; I love the game.", "Your favorite game to play is football; you love the game."),
    ("Ali likes window seats.", "You like window seats."), ("Ali's sister is Sara.", "Your sister is Sara."), ("Ali has two cats and is happy.", "You have two cats and is happy."),
    ("Honestly I can't stand early meetings.", "You can't stand early meetings."), ("I'm allergic to peanuts.", "You're allergic to peanuts."),
    ("Omar, my cousin, called me.", "Omar, your cousin, called you."), ("I was born in Pune. I am 30.", "You were born in Pune. You are 30."),
])
def test_a_note_is_turned_to_the_owner_by_code(note, said):
    assert to_you(note, "Ali") == said


def test_it_reads_as_a_short_story_in_a_steady_order(atom, ai, settings):
    settings.update({"name": "Ali"})
    a, b, c = know(atom, "I love football.", "My sister Sara lives in Delhi.", "Ali likes window seats.")
    assert write(atom, ai, {a: "likes", b: "people", c: "likes"}, "You love football and like window seats.") == ["Your sister Sara lives in Delhi.", "You love football and like window seats."]
    look = atom.portrait.look()
    assert not look["stale"] and look["at"]
    assert write(atom, ai, {}) and not ai.requests  # written once, until something changes


@pytest.mark.parametrize("bad", ["You love football and support Liverpool, and never drink coffee.",  # adds
                                 "You love football.",  # leaves out
                                 "You love football and drink coffee.",  # turns around
                                 "You never love football, and drink coffee."])  # swaps
def test_a_sentence_that_isnt_true_to_the_notes_is_replaced_by_the_notes(atom, ai, bad):
    a, b = know(atom, "I love football.", "I never drink coffee.")
    assert write(atom, ai, {a: "likes", b: "likes"}, bad, bad) == ["You love football. You never drink coffee."]


def test_two_people_are_never_mixed_up(atom, ai):
    a, b = know(atom, "Sara is vegetarian.", "Omar is getting married on 12 February.")
    mixed = "Sara is getting married on 12 February and Omar is vegetarian."
    assert write(atom, ai, {a: "people", b: "people"}, mixed, "Sara is vegetarian, and Omar is getting married on 12 February.") == [
        "Sara is vegetarian, and Omar is getting married on 12 February."]


def test_what_is_no_longer_true_may_go(atom, ai):
    a, b = know(atom, "My sister Sara lives in Pune and she is vegetarian.", "Sara moved to Delhi last month, she no longer lives in Pune.")
    assert write(atom, ai, {a: "people", b: "people"}, "Your sister Sara is vegetarian and moved to Delhi last month.") == ["Your sister Sara is vegetarian and moved to Delhi last month."]
    atom.store.note("portrait", "")
    wrong = "Your sister Sara is vegetarian, lives in Pune and moved to Delhi last month."
    assert "no longer lives in Pune" in write(atom, ai, {a: "people", b: "people"}, wrong, wrong)[0]


def test_forgetting_takes_it_out_at_once_and_leaves_the_rest(atom, ai):
    a, b = know(atom, "I love football.", "I have a cat called Miso.")
    write(atom, ai, {a: "likes", b: "likes"}, "You love football and have a cat called Miso.")
    atom.memory.forget(a)
    assert "football" not in atom.store.note("portrait")
    look = atom.portrait.look()
    assert look["stale"] and look["paragraphs"] == ["You have a cat called Miso."]
    atom.memory.forget(b)
    assert atom.portrait.look()["paragraphs"] == [] and not atom.portrait.look()["stale"]


def test_a_correction_takes_the_old_line_out_and_writes_again(atom, ai):
    a, = know(atom, "I live in Pune.")
    write(atom, ai, {a: "you"})
    b = atom.memory.add("I live in Delhi.", "fact", "test", a)
    assert atom.portrait.look()["paragraphs"] == []
    assert write(atom, ai, {b: "you"}) == ["You live in Delhi."]


def test_rules_for_atom_are_not_about_the_owner(atom, ai):
    know(atom, "Always answer in short sentences.", kind="habit")
    assert write(atom, ai, {}) == [] and not ai.requests and not atom.portrait.look()["stale"]


def test_it_waits_for_the_ai_and_for_the_owner(atom, ai):
    know(atom, "I love football.")
    asyncio.run(atom.portrait.catch_up(lambda: True))
    assert not ai.requests
    ai.replies = [500]
    asyncio.run(atom.portrait.catch_up())
    assert atom.portrait.look()["stale"]


def test_an_ai_that_makes_no_sense_costs_nothing(atom, ai):
    know(atom, "I love football.", "I like tea.")
    assert write(atom, ai, "Sorry.", "", "") == ["You love football. You like tea."]
    assert not atom.portrait.look()["stale"]


def test_a_long_part_becomes_the_main_points(atom, ai):
    ids = know(atom, *(f"I like {x}." for x in ("tea", "mangoes", "rain", "trains", "chess", "jazz", "kites", "maps")))
    assert write(atom, ai, dict.fromkeys(ids, "likes"), "You like tea, mangoes, trains and chess.") == ["You like tea, mangoes, trains and chess."]
    atom.memory.forget(ids[0])
    assert "tea" not in atom.portrait.look()["paragraphs"][0]
