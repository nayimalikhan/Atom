"""The map: what the notes are about, how they belong together, and nothing the notes don't say."""

import asyncio
import json

import pytest

from atom.map import KINDS, TURNS, placed
from atom.portrait import to_you
from atom.tools import ToolError
from tests.test_coordinator import ask


def note(atom, ai, text, things=(), ties=(), same=None, kind="fact", private=False):
    number = atom.memory.add(text, kind, "test", private=private)
    ai.replies = [json.dumps({"things": [{"name": n, "kind": k} for n, k in things], "ties": ties, "same_as": same})]
    asyncio.run(atom.map.catch_up())
    return number


def names(atom):
    return {t["name"]: t["kind"] for t in atom.map.look()["things"]}


def test_notes_about_the_same_thing_meet_on_the_map(atom, ai):
    note(atom, ai, "Meera designs the Blue Kite app.", [("Meera", "person"), ("Blue Kite", "project")], [["Meera", "designs", "Blue Kite"]])
    note(atom, ai, "blue kite launches in March.", [("Blue Kite", "project")])
    look = atom.map.look()
    assert names(atom) == {"Meera": "person", "Blue Kite": "project"} and look["waiting"] == 0
    assert len(next(t for t in look["things"] if t["name"] == "Blue Kite")["notes"]) == 2 and look["ties"][0]["word"] == "designs"


def test_only_what_the_note_says_is_kept(atom, ai):
    note(atom, ai, "I like window seats.", [("window seat", "like"), ("Lufthansa", "app"), ("I", "person"), ("seats", "spaceship")],
         [["window seat", "on", "Lufthansa"]])
    assert names(atom) == {"window seat": "like", "seats": "topic"} and not atom.map.look()["ties"]


@pytest.mark.parametrize("reply", ["Sorry, I can't.", '{"things": "x", "ties": 5}', "{broken", '{"things": [5], "ties": [[1]]}', "[1]"])
def test_a_reply_that_makes_no_sense_costs_nothing(atom, ai, reply):
    atom.memory.add("I like tea.", "fact", "test")
    ai.replies = [reply]
    asyncio.run(atom.map.catch_up())
    assert [t["name"] for t in atom.map.look()["things"]] == ["tea"] and not atom.map.waiting()  # code reads a plain note by itself and len(atom.memory.all()) == 1


def test_a_shorter_reply_still_counts(atom, ai):
    atom.memory.add("n8n runs the uploads for the history channel.", "fact", "test")
    ai.replies = [json.dumps({"things": ["n8n", 7], "ties": [["n8n", "uploads for", "history channel"]], "same_as": None})]
    asyncio.run(atom.map.catch_up())
    assert names(atom) == {"n8n": "topic", "history channel": "topic"} and len(atom.map.look()["ties"]) == 1


def test_what_has_nothing_to_do_with_a_question_is_set_apart(atom, ai):
    for text in ("I edit in DaVinci Resolve.", "I don't like aisle seats."):
        atom.memory.add(text, "fact", "test")
    close, other = atom.memory.as_context("Which laptop suits DaVinci Resolve?", cloud=False).split("Other things you remember")
    assert "DaVinci" in close and "aisle" not in close and "aisle" in other


def test_a_question_finds_what_is_one_step_away(atom, ai):
    note(atom, ai, "Meera designs Blue Kite.", [("Meera", "person"), ("Blue Kite", "project")], [["Meera", "designs", "Blue Kite"]])
    note(atom, ai, "Blue Kite launches in March.", [("Blue Kite", "project")])
    note(atom, ai, "I like tea.", [("tea", "like")])
    assert atom.memory.about("How is Meera?", cloud=False) == ["Meera designs Blue Kite.", "Blue Kite launches in March."]
    for n in range(200):
        atom.memory.add(f"Something else entirely, number {n}, with some more words.", "fact", "test")
    known = atom.memory.as_context("How is Meera?", cloud=False)
    assert "launches in March" in known and "I like tea" not in known


def test_private_notes_never_reach_the_cloud_by_way_of_the_map(atom, ai):
    note(atom, ai, "Meera designs Blue Kite.", [("Meera", "person"), ("Blue Kite", "project")], [["Meera", "designs", "Blue Kite"]])
    note(atom, ai, "Blue Kite owes money.", [("Blue Kite", "project")], private=True)
    assert atom.memory.about("How is Meera?", cloud=True) == ["Meera designs Blue Kite."]
    assert all(kind == "local" for kind, _ in ai.requests)


def test_two_notes_that_say_the_same_become_one(atom, ai):
    first = note(atom, ai, "I like window seats.", [("window seats", "like")])
    second = note(atom, ai, "I really like window seats on trains.", [("window seats", "like")], same=first)
    assert [m["id"] for m in atom.memory.all()] == [second] and atom.map.things()[0]["notes"] == [second]
    atom.memory.forget(second)
    assert not atom.store.db.execute("SELECT * FROM memories").fetchall() and atom.map.things() == []


@pytest.mark.parametrize("old, new", [("I like window seats.", "I don't like window seats."), ("Rent is due on the 5th.", "Rent is due on the 7th."),
                                      ("Meera runs sales.", "Meera runs design.")])
def test_nothing_is_merged_when_something_would_be_lost(atom, ai, old, new):
    first = note(atom, ai, old)
    note(atom, ai, new, same=first)
    assert len(atom.memory.all()) == 2


def test_the_owner_can_rename_join_and_take_off(atom, ai):
    note(atom, ai, "Meera designs Blue Kite.", [("Meera", "person"), ("Blue Kite", "project")], [["Meera", "designs", "Blue Kite"]])
    note(atom, ai, "BK launches in March.", [("BK", "topic")])
    ids = {t["name"]: t["id"] for t in atom.map.things()}
    atom.map.rename(ids["BK"], "blue kite")
    assert {t["name"]: len(t["notes"]) for t in atom.map.things()} == {"Meera": 1, "Blue Kite": 2}
    atom.map.drop(ids["Meera"])
    assert list(names(atom)) == ["Blue Kite"] and not atom.map.look()["ties"] and len(atom.memory.all()) == 2
    with pytest.raises(ToolError):
        atom.map.rename(ids["Meera"], "Someone")


def test_filing_steps_aside_for_the_owner_and_waits_for_the_ai(atom, ai, settings):
    atom.memory.add("I like tea.", "fact", "test")
    asyncio.run(atom.map.catch_up(lambda: True))
    settings.update({"local": {"url": "http://127.0.0.1:9/v1"}})
    asyncio.run(atom.map.catch_up())
    assert len(atom.map.waiting()) == 1 and not ai.requests


def test_an_answer_in_a_call_is_meant_to_be_heard(atom, ai):
    ai.replies = ["Short.", "Long."]

    async def collect():
        return [e async for e in atom.ask("Explain tides", "local", call=True)]
    asyncio.run(collect())
    assert "This is a voice call" in json.dumps(ai.requests[0][1])
    ask(atom, "Explain tides")
    assert "This is a voice call" not in json.dumps(ai.requests[1][1])


def test_a_comparison_and_a_plan_are_asked_for_as_a_table(atom, ai):
    for number, text in enumerate(("Compare trains and flights", "Plan my week, I am away on Monday", "Explain tides")):
        ai.replies = ["Monday 9:00 and Tuesday 10:00."]
        ask(atom, text)
        assert ("Markdown table" in ai.requests[number][1]["messages"][-1]["content"]) == (number < 2)


def test_a_link_never_says_that_what_is_true_now_is_over(atom, ai):
    note(atom, ai, "Sara lives in Delhi now, no longer in Pune.", [("Sara", "person"), ("Delhi", "place")], [("Sara", "lived in", "Delhi")])
    note(atom, ai, "Omar works at Harbor.", [("Omar", "person"), ("Harbor", "place")], [("Omar", "works at", "Harbor")])
    assert sorted(t["word"] for t in atom.memory.map.look()["ties"]) == ["", "works at"]


@pytest.mark.parametrize("name, kind, text, right", [
    ("night", "place", "I work at night.", ("work at night", "like")), ("Night", "place", "When I think best: Night.", ("think best at night", "like")),
    ("Late at night, after eleven", "like", "When I think best: Late at night, after eleven.", ("think best late at night", "like")),
    ("night", "topic", "I prefer to work at night because it's quiet.", ("work at night", "like")), ("night", "place", "I think that I do my best work at night.", ("best work at night", "like")),
    ("nights", "project", "Nights are for editing.", ("editing at night", "like")), ("mornings", "like", "I like mornings.", ("mornings", "like")),
    ("night", "place", "Sam works late at night.", ("work late at night", "like")), ("Sunday", "place", "I post on Sunday.", ("post on Sunday", "like")),
    ("night", "place", "Miso cries at night.", None), ("night", "like", "My flight is at night.", None),  # not what the owner does
    ("silence", "place", "I work best in silence.", ("silence", "like")), ("window seats", "place", "I like window seats.", ("window seats", "like")), ("spring", "place", "I want to visit Japan in spring.", ("spring", "date")), ("Sunday", "place", "I want to see Sara on Sunday.", ("Sunday", "date")), ("12 March", "project", "Meera comes on 12 March.", ("12 March", "date")),
    ("winter", "like", "I love winter.", ("winter", "like")), ("March", "place", "Blue Kite launches in March.", ("March", "date")),
    ("Lisbon", "place", "I live in Lisbon.", ("Lisbon", "place")), ("goa", "place", "i live in goa", ("goa", "place")), ("the office", "place", "I like the office on Mondays.", ("the office", "place")),
    ("Midnight", "person", "My cat is called Midnight.", ("Midnight", "person")), ("Night Desk", "channel", "Night Desk is my channel.", ("Night Desk", "channel")), ("Sunday", "date", "I post on Sunday.", ("Sunday", "date")),
])
def test_the_note_decides_where_something_belongs(name, kind, text, right):
    assert placed(name, kind, to_you(text, "Sam")) == right


def test_night_is_never_filed_as_a_place(atom, ai):
    note(atom, ai, "I work at night.", [("night", "place")], [["I", "work at", "night"]])
    assert names(atom) == {"work at night": "like"} and atom.map.look()["kinds"]["like"] == "Preferences"


def test_what_was_filed_wrongly_is_put_right_once(atom, ai):
    c = atom.memory.db.execute
    ids = [atom.memory.add(t, "fact", "test") for t in ("I work at night.", "Miso cries at night.", "I work best in silence.", "I live in Lisbon.", "I like tea.")]
    for n, (name, kind, notes) in enumerate([("night", "place", ids[:2]), ("silence", "place", ids[2:3]), ("Lisbon", "place", ids[3:4]), ("My late hours", "place", ids[4:])], 1):
        c("INSERT INTO things VALUES (?,?,?)", (n, name, kind))
        for i in notes:
            c("INSERT INTO about VALUES (?,?)", (i, n))
            c("INSERT INTO mapped VALUES (?)", (i,))
    atom.map.put_right()
    now = {"work at night": "like", "silence": "like", "Lisbon": "place", "My late hours": "place"}  # the last is a name the owner gave
    assert names(atom) == now and [m["id"] for m in atom.map.waiting()] == [ids[1]]  # read once more
    atom.map.put_right()
    assert names(atom) == now and len(atom.memory.all()) == 5


@pytest.mark.parametrize("text, name, label", [
    ("I never drink coffee.", "drink coffee", "never drink coffee"), ("I never drink coffee.", "coffee", "never drink coffee"), ("I never drink coffee.", "drinking coffee", "never drink coffee"),
    ("I don’t like aisle seats.", "aisle seats", "don't like aisle seats"), ("I do not like aisle seats.", "like aisle seats", "do not like aisle seats"), ("I hate early meetings.", "early meetings", "hate early meetings"),
    ("I can't stand early meetings.", "early meetings", "can't stand early meetings"), ("I avoid dairy.", "dairy", "avoid dairy"), ("I stopped eating sugar last year.", "eating sugar", "stopped eating sugar"),
    ("I no longer eat meat.", "eat meat", "no longer eat meat"), ("I don't work at night.", "night", "don't work at night"), ("I don't like mornings.", "mornings", "don't like mornings"), ("I never work on Sundays.", "Sundays", "never work on Sundays"),
    ("I never drink coffee but I love tea.", "tea", "tea"), ("I love tea, never coffee.", "tea", "tea"), ("I avoid dairy and sugar.", "sugar", "avoid dairy and sugar"), ("I don't like tea, coffee or milk.", "milk", "don't like tea, coffee or milk"), ("I hate rain and love snow.", "snow", "snow"), ("I love football.", "football", "football"),
])
@pytest.mark.parametrize("kind", ["like", "topic"])
def test_a_label_never_says_the_opposite(atom, ai, text, name, label, kind):
    note(atom, ai, text, [(name, kind)])
    assert list(names(atom)) == [label]


NOTES = ["I never drink coffee.", "I don't like aisle seats.", "I hate early meetings in the office.", "I can't stand loud music at night.", "I avoid dairy and sugar.", "I stopped smoking last year.", "I no longer eat meat.", "I used to play chess every evening.",
         "I do not work on weekends.", "I rarely watch television in the morning.", "I'm not a morning person.", "I never ever let anyone else drive my old blue car in the city.", "I work without music.", "I'm allergic to peanuts."]


@pytest.mark.parametrize("text", NOTES)
def test_whatever_the_ai_picks_the_never_stays(text):
    """Every stretch of words the AI could pick, as every kind. What begins with what was denied keeps the denial."""
    said = to_you(text)
    words, turn = said.rstrip(".").split(), TURNS.search(said)
    for a in range(len(words)):
        for b in range(a + 1, len(words) + 1):
            name = " ".join(words[a:b])
            if len(name) < 2 or said.index(name) < turn.end() and not TURNS.match(name):
                continue
            for kind in KINDS:
                right = placed(name, kind, said)
                if right and right[1] in ("like", "topic", "work", "health"):
                    assert TURNS.search(right[0]) or " " not in right[0], (name, kind, right)


def test_a_bare_app_or_sister_goes_by_its_name(atom, ai):
    note(atom, ai, "My sister Meera designs the Blue Kite app.", [("sister", "person"), ("Meera", "person"), ("Blue Kite", "project"), ("app", "app")], [["Meera", "designs", "app"]])
    look = atom.map.look()
    assert names(atom) == {"Meera": "person", "Blue Kite": "project"}
    assert {look["ties"][0]["one"], look["ties"][0]["two"]} == {t["id"] for t in look["things"]}
    note(atom, ai, "I use Notion for my channel.", [("Notion", "app"), ("channel", "channel")])
    assert "channel" in names(atom)  # it has no name here


def test_a_label_filed_before_gets_its_never_back_and_a_bare_one_goes(atom):
    c = atom.memory.db.execute
    ids = [atom.memory.add(t, "fact", "test") for t in ("I never drink coffee.", "Meera designs the Blue Kite app.")]
    for n, (name, kind, of) in enumerate([("drink coffee", "like", 0), ("Blue Kite", "project", 1), ("app", "app", 1)], 1):
        c("INSERT INTO things VALUES (?,?,?)", (n, name, kind))
        c("INSERT INTO about VALUES (?,?)", (ids[of], n))
    [c("INSERT INTO mapped VALUES (?)", (i,)) for i in ids]
    for _ in range(2):
        atom.map.put_right()
        assert names(atom) == {"never drink coffee": "like", "Blue Kite": "project"} and not atom.map.waiting()


@pytest.mark.parametrize("text, name, kind, right", [
    ("I can't stand early meetings.", "early meetings", "health", ("can't stand early meetings", "like")), ("I no longer eat meat.", "meat", "health", ("no longer eat meat", "like")),
    ("I'm allergic to peanuts.", "peanuts", "health", ("allergic to peanuts", "health")), ("My knee hurts after running.", "knee", "health", ("knee", "health")), ("My teacher paints.", "teacher", "health", ("teacher", "topic")),
    ("I work at night.", "work", "topic", None), ("I love football.", "love", "like", None),
])
def test_health_is_health_and_a_bare_verb_is_nothing(text, name, kind, right):
    assert placed(name, kind, to_you(text)) == right


@pytest.mark.parametrize("name, kind, note, right", [
    ("everyone is asleep", "date", "You think best when everyone is asleep.", None), ("cannot be disturbed", "date", "You think best when you cannot be disturbed.", None),
    ("think best", "like", "You think best when everyone is asleep.", ("think best when everyone is asleep", "like")), ("think best", "like", "You think best.", None),
    ("12 May", "date", "Your birthday is 12 May.", ("12 May", "date")), ("quiet hours", "date", "You always like quiet hours.", ("quiet hours", "like")),
])
def test_half_a_sentence_is_no_date(name, kind, note, right):
    from atom.map import placed
    assert placed(name, kind, note) == right


@pytest.mark.parametrize("note, name, kind", [("I live in Lisbon.", "Lisbon", "place"), ("I usually cook for friends.", "cook for friends", "like"), ("I love window seats.", "window seats", "like"), ("I hate shopping.", "hate shopping", "like")])
def test_a_plain_note_is_on_the_map_even_if_the_ai_finds_nothing(atom, note, name, kind):
    n = atom.memory.add(note, "fact", "test")
    atom.map.keep(atom.memory.one(n), {"things": []}, [])
    assert [(t["name"], t["kind"]) for t in atom.map.things()] == [(name, kind)]
