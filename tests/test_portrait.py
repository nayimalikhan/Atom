"""The summary of the owner: written from the notes, nothing added, and never holding on to what was forgotten."""

import asyncio
import json


def write(atom, ai, *sentences, again=()):
    ai.requests, ai.replies = [], [json.dumps({"sentences": [{"about": a, "text": t, "from": f} for a, t, f in s]}) for s in (sentences, *([again] if again else []))]
    asyncio.run(atom.portrait.catch_up())
    return [s["text"] for p in atom.portrait.look()["paragraphs"] for s in p]


def know(atom, *texts, kind="fact"):
    return [atom.memory.add(t, kind, "test") for t in texts]


def test_it_reads_as_a_short_story_in_a_steady_order(atom, ai):
    a, b, c = know(atom, "I love football.", "My sister Sara lives in Delhi.", "Ali likes window seats.")
    assert write(atom, ai, ("likes", "You love football and like window seats.", [a, c]), ("people", "Your sister Sara lives in Delhi.", [b])) == [
        "Your sister Sara lives in Delhi.", "You love football and like window seats."]
    look = atom.portrait.look()
    assert len(look["paragraphs"]) == 2 and not look["stale"] and look["at"]
    assert write(atom, ai) and not ai.requests  # written once, until something changes


def test_guesses_and_turned_around_facts_are_left_out(atom, ai):
    a, b = know(atom, "I love football.", "I never drink coffee.")
    guess = ("likes", "You love football and support Liverpool.", [a])
    turned = ("likes", "You drink coffee.", [b])
    assert write(atom, ai, guess, turned, ("likes", "You love football.", [99]), again=[("likes", "You love football.", [a]), turned]) == ["You love football."]
    assert len(ai.requests) == 2


def test_forgetting_takes_it_out_at_once(atom, ai):
    a, b = know(atom, "I love football.", "I have a cat called Miso.")
    write(atom, ai, ("likes", "You love football.", [a]), ("people", "You have a cat called Miso.", [b]))
    atom.memory.forget(a)
    assert "football" not in (atom.store.note("portrait") or "")
    look = atom.portrait.look()
    assert look["stale"] and [s["text"] for p in look["paragraphs"] for s in p] == ["You have a cat called Miso."]


def test_a_correction_takes_the_old_line_out_and_writes_again(atom, ai):
    a, = know(atom, "I live in Pune.")
    write(atom, ai, ("you", "You live in Pune.", [a]))
    b = atom.memory.add("I live in Delhi.", "fact", "test", a)
    assert atom.portrait.look()["paragraphs"] == []
    assert write(atom, ai, ("you", "You live in Delhi.", [b])) == ["You live in Delhi."]


def test_no_notes_no_ai_and_rules_for_atom_are_not_about_the_owner(atom, ai):
    know(atom, "Always answer in short sentences.", kind="habit")
    assert write(atom, ai) == [] and not ai.requests and not atom.portrait.look()["stale"]


def test_it_waits_for_the_ai_and_for_the_owner(atom, ai):
    know(atom, "I love football.")
    asyncio.run(atom.portrait.catch_up(lambda: True))
    assert not ai.requests
    ai.replies = [500]
    asyncio.run(atom.portrait.catch_up())
    assert atom.portrait.look()["stale"]


def test_an_answer_that_makes_no_sense_is_not_asked_for_again_and_again(atom, ai):
    know(atom, "I love football.")
    ai.replies = ["Sorry.", "[1]"]
    asyncio.run(atom.portrait.catch_up())
    asked = len(ai.requests)
    asyncio.run(atom.portrait.catch_up())
    assert len(ai.requests) == asked and atom.portrait.look()["paragraphs"] == []
