"""The summary of the owner: one text with every note in it, nothing added, and nothing that was forgotten."""

import asyncio
import json
import random

import pytest

from atom.portrait import OPENERS, compose, settle, theme_of, to_you, told, weave


def know(atom, *texts, kind="fact"):
    return [atom.memory.add(t, kind, "test") for t in texts]


def text(atom):
    return atom.portrait.look()["text"]


@pytest.mark.parametrize("note, said", [
    ("My favorite game to play is football; I love the game.", "Your favorite game to play is football; you love the game."),
    ("Ali likes window seats.", "You like window seats."), ("Ali's sister is Sara.", "Your sister is Sara."), ("Ali has two cats and is happy.", "You have two cats and is happy."),
    ("Honestly I can't stand early meetings.", "You can't stand early meetings."), ("I'm allergic to peanuts.", "You're allergic to peanuts."),
    ("Omar, my cousin, called me.", "Omar, your cousin, called you."), ("I was born in Pune. I am 30.", "You were born in Pune. You are 30."),
])
def test_a_note_is_turned_to_the_owner_by_code(note, said):
    assert to_you(note, "Ali") == said


def test_it_is_one_text_and_needs_no_ai(atom, ai, settings):
    settings.update({"name": "Sam"})
    know(atom, "I love football.", "My sister Sara lives in Delhi.", "Sam likes window seats.", "I live in Pune.")
    assert text(atom) == "You live in Pune, and your sister Sara lives in Delhi. You love football and like window seats."
    asyncio.run(atom.sort_memories())
    assert not any("summary" in json.dumps(r[1]["messages"]) for r in ai.requests)


@pytest.mark.parametrize("line, said", [
    ("When you think best: Late at night, after eleven.", "You think best late at night, after eleven."), ("What you listen to while you work: Jazz.", "You listen to Jazz while you work."), ("What you listen to while you work: Old jazz records.", "You listen to old jazz records while you work."), ("The town or city you live in: Goa.", "You live in Goa."),
    ("What helps you switch off: You go for a walk.", "What helps you switch off is that you go for a walk."), ("Who you turn to when you're stuck: Omar.", "Who you turn to when you're stuck is Omar."),
    ("About Meera: A friend from school.", "About Meera: A friend from school."), ("You love football.", "You love football."),
])
def test_an_answer_to_a_question_reads_as_a_sentence(line, said):
    assert told(line) == said


def test_without_the_ai_it_still_reads_as_sentences():
    assert [t for _, t in weave(["You live in Pune.", "You never eat meat.", "You love football.", "You can't stand early meetings.", "Your sister is Sara.", "You like tea because it is warm."])] == [
        "You live in Pune, love football and never eat meat.", "You can't stand early meetings.", "Your sister is Sara.", "You like tea because it is warm."]


@pytest.mark.parametrize("old, new, now", [
    ("Your sister Sara lives in Pune and she is vegetarian.", "Sara moved to Delhi last month, she no longer lives in Pune.", ["Your sister Sara is vegetarian.", "Sara moved to Delhi last month."]),
    ("Your sister Sara lives in Pune.", "Sara moved to Delhi and no longer lives in Pune.", ["Sara is your sister.", "Sara moved to Delhi."]),
    ("Your flight to Delhi is on Thursday.", "Your flight to Delhi is on Friday, not Thursday.", ["", "Your flight to Delhi is on Friday."]),
    ("You work at Acme and you like tea.", "You no longer work at Acme.", ["You like tea.", "You no longer work at Acme."]),
    ("You love football.", "You don't love tennis.", ["You love football.", "You don't love tennis."]),
    ("You live in Pune.", "Sara no longer lives in Pune.", ["You live in Pune.", "Sara no longer lives in Pune."]),
])
def test_what_is_over_is_cut_by_code(old, new, now):
    assert settle([old, new]) == now


def test_what_is_over_is_never_told_as_if_it_were_still_so(atom):
    know(atom, "My sister Sara lives in Pune and she is vegetarian.", "Sara moved to Delhi last month, she no longer lives in Pune.")
    assert text(atom) == "Your sister Sara is vegetarian. Sara moved to Delhi last month."


def test_what_is_forgotten_or_corrected_is_gone_at_once(atom):
    a, b = know(atom, "I live in Pune.", "I have a cat called Miso.")
    assert text(atom) == "You live in Pune. You have a cat called Miso."
    atom.memory.add("I live in Delhi.", "fact", "test", a)
    assert text(atom) == "You live in Delhi. You have a cat called Miso."
    atom.memory.forget(b)
    assert text(atom) == "You live in Delhi."


def test_no_text_is_kept_from_an_earlier_atom(atom, settings, store):
    from atom.portrait import Portrait

    store.note("summary", '{"pieces": [{"from": [1], "text": "You love football."}]}')
    store.note("portrait", '{"parts": [{"from": [1], "text": "You love football."}]}')
    Portrait(store, atom.memory, settings)
    assert store.note("summary") == store.note("portrait") == ""


def test_rules_for_atom_are_not_about_the_owner(atom):
    know(atom, "Always answer in short sentences.", kind="habit")
    assert text(atom) == "" and atom.portrait.look()["facts"] == 0


MANY = ["tea", "mangoes", "rain", "trains", "chess", "jazz", "kites", "maps", "lemons", "rivers", "paper", "bread", "stars", "boats", "violins", "clocks", "moss", "sand", "ferns", "owls", "salt", "ink", "drums", "plums", "wool"]


def test_very_many_notes_become_the_main_points(atom):
    know(atom, "I live in Pune.", *(f"I like {x}." for x in MANY), "I work at night.")
    assert text(atom) == "You live in Pune. You work at night. You like ink, drums and plums. You like wool."


def test_nothing_is_lost(atom):
    know(atom, *(f"I like {x}." for x in MANY[:8]))
    assert text(atom) == "You like tea, mangoes and rain. As for the little things, you like trains, chess and jazz. You like kites and maps."


def test_health_comes_first(atom):
    know(atom, "Meera designs the Blue Kite app.", "I'm allergic to peanuts.")
    assert text(atom) == "You're allergic to peanuts. Meera designs the Blue Kite app."


def test_the_map_doesnt_tie_what_is_over(atom, ai):
    a, _ = know(atom, "My sister Sara lives in Pune.", "Sara moved to Delhi, she no longer lives in Pune.")
    ai.replies = [json.dumps({"things": [{"name": "Sara", "kind": "person"}, {"name": p, "kind": "place"}], "ties": [["Sara", "lives in", p]], "same_as": None}) for p in ("Pune", "Delhi")]
    asyncio.run(atom.map.catch_up())
    look = atom.map.look()
    names = {t["id"]: t["name"] for t in look["things"]}
    assert [(names[t["one"]], names[t["two"]]) for t in look["ties"]] == [("Sara", "Delhi")]
    assert [t["past"] for t in look["things"] if t["name"] == "Pune"] == [[a]]  # the note itself can still be reached


NOTES = ["You live in Lisbon.", "Your sister Meera designs the Blue Kite app.", "You work at night.", "You think best late at night, after eleven.", "You work best in silence.", "You edit your videos in Resolve.",
         "You listen to old jazz records while you work.", "You prefer window seats.", "You never drink coffee.", "You love football.", "You go for a walk every evening.", "You want to visit Japan in spring."]


def test_it_reads_as_one_text():
    assert " ".join(t for _, t in compose(NOTES, [theme_of(x) for x in NOTES])) == (
        "You live in Lisbon, and your sister Meera designs the Blue Kite app. You work at night, work best in silence and think best late, after eleven. "
        "You also edit your videos in Resolve and listen to old jazz records while you work. As for the little things, you prefer window seats, love football and never drink coffee. "
        "Every evening you go for a walk. Looking ahead, you want to visit Japan in spring.")


def test_a_few_notes_are_told_plainly_and_begin_with_the_owner():
    few = [NOTES[1], NOTES[2], NOTES[3], NOTES[5], NOTES[7], NOTES[10]]
    assert " ".join(t for _, t in compose(few, [theme_of(x) for x in few])) == (
        "You work at night, edit your videos in Resolve and think best late, after eleven. Your sister Meera designs the Blue Kite app. You prefer window seats. Every evening you go for a walk.")


def test_a_link_phrase_never_says_what_the_note_doesnt():
    """Window seats are never about work, and football is never a plan, whatever else is known."""
    random.seed(1)
    for _ in range(200):
        some = random.sample(NOTES, random.randint(1, len(NOTES)))
        pieces = compose(some, [theme_of(x) for x in some])
        assert sorted(i for of, _ in pieces for i in of) == list(range(len(some)))  # each note once
        for of, said in pieces:
            if theme := next((k for k, v in OPENERS.items() if said.startswith(v)), ""):
                assert {theme_of(some[i]) for i in of} == {theme}
