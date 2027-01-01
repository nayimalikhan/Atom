"""How the owner chooses: guesses from real choices, counted by code."""

import asyncio
import json
import time

import pytest
from starlette.testclient import TestClient

from atom.app import build_app
from atom.tools import ToolError
from atom.traits import AREAS, OTHER, PICKS, SIDES, off_limits
from tests.test_coordinator import ask, said

DAY = 86_400


def shows(side, area="work"):
    """The AI says the same thing twice."""
    first = json.dumps({"went_for": "it", "shows": side, "area": area})
    return [first] if side == "none" else [first, json.dumps({"fits": "ab"[sorted((side, OTHER[side])).index(side)]})]


def choose(atom, side, n=1, area="work", ago=10, text="Keep it simple"):
    for i in range(n):
        atom.store.db.execute("INSERT INTO choices (at, message, text, side, area) VALUES (?,?,?,?,?)",
                              (time.time() - (ago - i / 10) * DAY, f"{side}{area}{ago}{i}", f"{text} {i}.", side, area))


def read(atom, ai, *replies):
    ai.replies, ai.requests = list(replies), []
    asyncio.run(atom.traits.catch_up())


def texts(atom):
    return [g["text"] for g in atom.traits.guesses()]


@pytest.mark.parametrize(("line", "picks"), [
    ("I'll go with the shorter one.", True), ("Make it simpler.", True), ("That's too flashy.", True), ("I'd rather start today.", True), ("Option 2.", True),
    ("Let's just try it.", True), ("No need for a menu.", True), ("What is the time in Oslo?", False), ("Remind me at five.", False), ("Meera called.", False)])
def test_what_counts_as_a_pick(line, picks):
    assert bool(PICKS.search(line)) is picks


def test_a_pick_is_read_with_what_atom_offered(atom, ai):
    atom.store.add_message("atom", "One has a menu and search. Two is a single page.", False, "local")
    atom.store.add_message("user", "Thanks! I'll go with the second one. Because there's less to look after.", False)
    read(atom, ai, *shows("simple"))
    row, = atom.traits._choices()
    assert (row["side"], row["area"]) == ("simple", "work") and row["text"].endswith("less to look after.")
    assert "single page" in ai.requests[0][1]["messages"][-1]["content"]
    read(atom, ai)
    assert ai.requests == []  # each choice is read once


def test_both_answers_must_agree(atom, ai):
    atom.store.add_message("user", "Make it simpler.", False)
    read(atom, ai, shows("simple")[0], '{"fits": "neither"}')
    assert atom.traits._choices() == []


def test_private_and_sensitive_choices_are_never_read(atom, ai):
    for text, private in (("I'd rather skip the gym, my doctor said so.", False), ("I prefer the cheaper one.", False), ("I prefer the temple over the church.", False), ("Make it simpler.", True)):
        atom.store.add_message("user", text, private)
    atom.memory.add("I decided to change my diet.", "decision", "test")
    atom.memory.add("I decided on the small logo.", "decision", "test", private=True)
    read(atom, ai)
    assert ai.requests == [] and atom.traits._choices() == []


def test_nothing_sensitive_is_on_the_list():
    assert not [s for s, told in SIDES.items() if off_limits(" ".join(told[:2]))]


def test_a_decision_counts_until_it_is_forgotten_or_private(atom, ai):
    number = atom.decisions.keep("I decided on one page for the site.", "", "", {"at": time.time(), "private": 0})["id"]
    read(atom, ai, *shows("simple"))
    assert len(atom.traits._choices()) == 1
    atom.decisions.write(number, "why", "less to look after")
    read(atom, ai, *shows("simple"))
    assert len(ai.requests) == 2 and len(atom.traits._choices()) == 1  # the reason says more, so it is read again
    atom.memory.forget(number)
    assert atom.traits._choices() == []
    read(atom, ai)
    assert atom.store.db.execute("SELECT COUNT(*) FROM choices").fetchone()[0] == 0


def test_a_guess_needs_three_choices_and_fades(atom):
    choose(atom, "simple", 2)
    assert texts(atom) == []
    choose(atom, "simple", 1, ago=5)
    guess, = atom.traits.guesses()
    assert guess["text"] == "You pick the simple way over more features." and guess["sure"] == "An early guess" and len(guess["choices"]) == 3
    choose(atom, "full", 2, ago=3)
    assert texts(atom) == []


def test_asking_three_times_over_one_text_is_one_choice(atom):
    for i in range(5):
        atom.store.db.execute("INSERT INTO choices (at, message, text, side) VALUES (?,?,'Shorter.','short')", (time.time() - i * 60, str(i)))
    assert texts(atom) == []


def test_work_and_own_life_can_differ(atom):
    choose(atom, "simple", 3)
    choose(atom, "full", 3, area="life", ago=8)
    assert sorted(texts(atom)) == ["At work, you pick the simple way over more features.", "In your own life, you pick the fuller version, with more in it."]
    assert set(AREAS) == {"work", "life", ""}


def test_a_guess_is_used_only_after_a_yes(atom, with_claude, ai):
    choose(atom, "simple", 3)
    ask(atom, "Which layout should I use, a grid or a list?")
    assert "usually chooses" not in str(ai.requests)
    atom.traits.confirm("simple:")
    assert texts(atom) == [] and atom.traits.confirmed("anything") == ["You pick the simple way over more features."]
    ai.requests = []
    ask(atom, "Which layout should I use, a grid or a list?")
    assert "You pick the simple way" in str(ai.requests) and "say so plainly" in str(ai.requests)
    ai.requests = []
    ask(atom, "Say hello.")
    assert "usually chooses" not in str(ai.requests)


def test_a_confirmed_one_is_doubted_when_choices_turn(atom):
    choose(atom, "simple", 3)
    atom.traits.confirm("simple:")
    atom.store.db.execute("UPDATE traits SET at=at-?", (9 * DAY,))
    choose(atom, "full", 3, ago=3)
    assert atom.traits.look()["yes"][0]["doubt"] and atom.traits.confirmed("") == [] and texts(atom) == []
    atom.traits.confirm("simple:")
    assert len(atom.traits.confirmed("")) == 1


def test_a_wrong_guess_stays_away_and_a_choice_can_be_taken_out(atom):
    choose(atom, "simple", 4)
    atom.traits.reject("simple:")
    choose(atom, "simple", 4, ago=2)
    assert texts(atom) == []
    choose(atom, "quick", 3)
    atom.traits.not_a_choice(next(g for g in atom.traits.guesses() if g["side"] == "quick")["choices"][0]["id"])
    assert texts(atom) == []


def test_the_owner_can_reword_and_add(atom):
    choose(atom, "simple", 3)
    atom.traits.correct("simple:", "I like it simple, except for video")
    assert atom.traits.confirmed("") == ["You like it simple, except for video."]
    atom.traits.add("I like to try things quickly and improve after")
    choose(atom, "quick", 3)
    assert texts(atom) == []  # already said, so not guessed
    atom.traits.add("I don't waste my salary")
    assert not any("salary" in t for t in atom.traits.confirmed("")) and any("salary" in t for t in atom.traits.confirmed("", cloud=False))
    with pytest.raises(ToolError):
        atom.traits.add(" ")


def test_the_question_of_the_day_asks_about_a_guess(atom):
    choose(atom, "simple", 3)
    day = time.strftime("%Y-%m-%d")
    q = atom.questions.today(day)
    assert q["kind"] == "trait" and "you pick the simple way" in q["text"]
    with pytest.raises(ToolError):
        atom.questions.answer(q["key"], "sometimes", day)
    atom.questions.answer(q["key"], "Yes, but not for games", day)
    assert atom.traits.confirmed("") == ["You pick the simple way over more features. You added: “not for games”."]
    assert atom.questions.today(day) is None


def test_atom_says_what_it_has_noticed_and_keeps_it_on_the_mac(atom, with_claude, ai):
    assert "three choices" in said(ask(atom, "What have you learned about how I choose?"))
    choose(atom, "simple", 3)
    answer = said(ask(atom, "what is my personality?"))
    assert "guessing" in answer and "simple way" in answer and ai.requests == []
    ask(atom, "Write a poem about rain in four lines, and explain why it works")
    assert "simple way" not in str([r for r in ai.requests if r[0] != "local"])


def test_the_memory_screen_can_change_them(atom):
    choose(atom, "simple", 3)
    choose(atom, "quick", 3)
    with TestClient(build_app(atom, "t0ken"), base_url="http://127.0.0.1:8765", headers={"origin": "http://127.0.0.1:8765"}) as page:
        page.get("/?t=t0ken")
        for change in ({"what": "trait-yes", "key": "simple:"}, {"what": "trait-no", "key": "quick:"}, {"what": "trait-add", "text": "I like calm colours"}):
            assert page.post("/api/memory", json=change).json() == {"ok": True}
        assert "no longer there" in page.post("/api/memory", json={"what": "trait-yes", "key": "gone"}).json()["error"]
        seen = page.get("/api/map").json()["traits"]
    assert {t["text"] for t in seen["yes"]} == {"You pick the simple way over more features.", "You like calm colours."} and seen["guesses"] == []


def test_a_plain_taste_is_not_a_way_to_choose(atom, ai):
    atom.store.add_message("user", "I'd rather have tea.", False)
    read(atom, ai, shows("feel")[0])
    assert atom.traits._choices() == []
    atom.store.add_message("user", "I'd rather go with what my gut says.", False)
    read(atom, ai, *shows("feel"))
    assert [c["side"] for c in atom.traits._choices()] == ["feel"]
