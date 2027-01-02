"""Claude sorts what the owner said about themselves and writes the summary. Code checks it, and everything can be undone."""

import asyncio
import json

import pytest

from atom.mind import A_DAY

ANSWER = "The story with you and chess: Given I have asthma, chess is the only time, I sit still. Its calming. ALso, I am good at it."
FOUR = [("I have asthma.", "asthma", "health"), ("Chess is the only time I sit still.", "chess", "like"), ("I find chess calming.", "chess", "like"), ("I am good at chess.", "good at chess", "skill")]


def facts(number, *given, ties=()):
    return {"id": number, "facts": [{"text": t, "things": [{"name": n, "kind": k}]} for t, n, k in given], "ties": [dict(zip(("one", "how", "two"), t, strict=True)) for t in ties]}


def read(*notes):
    return json.dumps({"notes": list(notes)})


def written(*sentences):
    return json.dumps({"sentences": [{"text": t, "notes": list(n)} for t, *n in sentences]})


def answer(atom, text=ANSWER):
    return atom.memory.add(text, "fact", "You answered my question")


def texts(atom):
    return [m["text"] for m in reversed(atom.memory.all())]


def go(atom, **given):
    asyncio.run(atom.mind.catch_up(**given))


def asked(ai, kind="claude"):
    return [body for k, body in ai.requests if k == kind]


SUMMARY = "You have asthma, and chess, which you find calming, is the only time you sit still."


@pytest.fixture
def sorted_(with_claude, ai):
    atom = with_claude
    n = answer(atom)
    ai.replies = [read(facts(n, *FOUR, ties=[("chess", "calming", "asthma")])), written((SUMMARY, n, n + 2, n + 3), ("You are good at it too.", n + 4))]
    go(atom)
    return atom, n


def test_one_answer_becomes_the_things_it_says_each_in_its_own_place(sorted_, ai):
    atom, n = sorted_
    assert texts(atom) == [f[0] for f in FOUR] and atom.memory.one(n)["text"] == "I have asthma."
    on_map = {t["name"]: (t["kind"], len(t["notes"])) for t in atom.map.things()}
    assert on_map == {"asthma": ("health", 1), "chess": ("like", 2), "good at chess": ("skill", 1)}
    look = atom.map.look()
    names = {t["id"]: t["name"] for t in look["things"]}
    assert [(names[t["one"]], t["word"], names[t["two"]]) for t in look["ties"]] == [("chess", "calming", "asthma")]
    assert [bool(m["private"]) for m in reversed(atom.memory.all())] == [True, False, False, False]  # only the illness
    assert not atom.map.waiting() and not atom.mind.waiting()
    sent = asked(ai)[0]
    assert sent["output_config"]["format"]["type"] == "json_schema" and "tools" not in sent


def test_the_summary_is_claudes_and_is_written_once(sorted_, ai):
    atom, _ = sorted_
    look = atom.portrait.look()
    assert look["text"] == SUMMARY + " You are good at it too." and look["by"] == "claude"
    assert not atom.mind.due()
    go(atom)
    assert len(asked(ai)) == 2  # looking again costs nothing


def test_undo_brings_the_owners_words_back_and_leaves_them_alone(sorted_, ai):
    atom, n = sorted_
    assert atom.mind.sorted_last() == {"notes": 1, "facts": 4}
    atom.mind.undo()
    assert texts(atom) == [ANSWER] and atom.memory.one(n)["text"] == ANSWER
    assert not atom.mind.waiting() and atom.mind.sorted_last() is None and atom.portrait.look()["by"] == ""
    assert not atom.store._rows("SELECT * FROM memories WHERE replaced_by IS NOT NULL")


def test_forgetting_one_of_them_leaves_no_trace_of_it(sorted_):
    atom, n = sorted_
    atom.memory.forget(n)
    everything = json.dumps([atom.store._rows(f"SELECT * FROM {t}") for t in ("memories", "state", "things", "understood")])
    assert "asthma" not in everything and len(texts(atom)) == 3
    assert "asthma" not in atom.portrait.look()["text"] and "good" in atom.portrait.look()["text"]
    assert not atom.map.look()["ties"] and atom.mind.sorted_last() is None


def test_what_claude_makes_up_is_sent_back_once_and_then_dropped(with_claude, ai):
    atom = with_claude
    n = answer(atom)
    bad = read(facts(n, ("I am a chess champion.", "chess", "skill")))
    ai.replies = [bad, bad]
    go(atom)
    assert texts(atom) == [ANSWER] and len(asked(ai)) == 2
    assert "champion" in json.dumps(asked(ai)[1]["messages"]) and not atom.mind.waiting()


def test_a_lost_never_is_not_accepted(with_claude, ai):
    atom = with_claude
    n = answer(atom, "What you drink: Tea. I never drink coffee, nor milk.")
    ai.replies = [read(facts(n, ("I drink tea.", "tea", "like"), ("I drink coffee and milk.", "coffee", "like"))),
                  read(facts(n, ("I drink tea.", "tea", "like"), ("I never drink coffee, nor milk.", "coffee", "like")))]
    go(atom)
    assert texts(atom) == ["I drink tea.", "I never drink coffee, nor milk."]


def test_money_and_passwords_never_reach_claude(with_claude, ai):
    atom = with_claude
    atom.memory.add("I earn 90,000 rupees a month and I like tea.", "fact", "You said it in chat")
    atom.memory.add("I like rain.", "fact", "You said it in chat")
    kept = atom.memory.add("My plan with Sam is a surprise.", "fact", "You said it in chat", private=True)  # from a message kept on this Mac
    atom.memory.add("I like trains.", "fact", "You said it in chat")
    ai.replies = [read(facts(2, ("I like rain.", "rain", "like")), facts(4, ("I like trains.", "trains", "like"))),
                  read(facts(1, ("I earn 90,000 rupees a month.", "earn", "topic"), ("I like tea.", "tea", "like"))), read(facts(kept, ("My plan with Sam is a surprise.", "Sam", "person"))),
                  written(("You like rain, trains and tea.", 2, 4, 6))]
    go(atom)
    sent = json.dumps(asked(ai))
    assert "rain" in sent and not any(w in sent for w in ("90,000", "rupees", "surprise", "Sam"))
    assert len(asked(ai, "local")) == 2 and "I like tea." in texts(atom)
    assert "90,000" in (said := atom.portrait.look()["text"]) and said.startswith("You like rain, trains and tea.")  # the rest is added on this Mac


def test_the_switch_keeps_everything_on_this_mac(with_claude, settings, ai):
    atom = with_claude
    settings.update({"memory": {"claude": False}})
    n = answer(atom)
    ai.replies = [read(facts(n, *FOUR))]
    go(atom)
    assert not asked(ai) and len(texts(atom)) == 4 and atom.portrait.look()["by"] == ""


def test_trouble_is_not_tried_again_at_each_opening(with_claude, ai):
    atom = with_claude
    answer(atom)
    ai.replies = [400]
    go(atom)
    go(atom)
    assert len(asked(ai)) == 1 and not asked(ai, "local") and not atom.mind.due() and texts(atom) == [ANSWER]
    atom.mind.now = lambda: __import__("time").time() + 4_000
    assert atom.mind.due()


def test_there_is_a_most_for_each_day(with_claude, ai, store):
    atom = with_claude
    answer(atom)
    count = atom.mind._counted()
    store.note("memory-claude", json.dumps({**count, "n": A_DAY}))
    assert not atom.mind.due()
    go(atom)
    assert not ai.requests


def test_a_wrong_sentence_in_the_summary_is_put_right_or_left_to_code(with_claude, ai):
    atom = with_claude
    a, b = (atom.memory.add(t, "fact", "You said it in chat") for t in ("I like tea.", "My sister Meera lives in Lisbon."))
    same = read(facts(a, ("I like tea.", "tea", "like")), facts(b, ("My sister Meera lives in Lisbon.", "Meera", "person")))
    ai.replies = [same, written(("You love tea and Meera.", a, b)), written(("You like tea.", a), ("Meera is a famous painter.", b))]
    go(atom)
    assert "didn't" not in atom.portrait.look()["text"] and atom.portrait.look()["text"] == "You like tea. Your sister Meera lives in Lisbon."
    assert "famous" not in (atom.store.note("about-owner") or "") and len(asked(ai)) == 3


def test_a_correction_is_left_as_the_owner_put_it_and_the_old_text_goes(sorted_, ai):
    atom, n = sorted_
    atom.memory.add("I have hay fever, not asthma.", "fact", "Corrected by you", n)
    assert not atom.mind.waiting() and SUMMARY not in atom.portrait.look()["text"] and atom.mind.due()


def test_a_note_changed_while_claude_reads_is_not_touched(with_claude, ai, monkeypatch):
    atom = with_claude
    n = answer(atom)

    async def meanwhile(*_):
        atom.memory.forget(n)
        return json.loads(read(facts(n, *FOUR)))
    monkeypatch.setattr("atom.asking.claude", meanwhile)
    go(atom)
    assert texts(atom) == []


def test_what_was_too_hard_for_this_mac_waits_for_claude(with_claude, settings, ai):
    atom = with_claude
    settings.update({"memory": {"claude": False}})
    n = answer(atom)
    ai.replies = ["{}", "{}"]
    go(atom)
    go(atom)
    assert texts(atom) == [ANSWER] and len(ai.requests) == 2 and not atom.mind.waiting()
    settings.update({"memory": {"claude": True}})
    assert [m["id"] for m in atom.mind.waiting()] == [n] and atom.mind.due()
    ai.replies = [read(facts(n, *FOUR)), written((SUMMARY, n, n + 2, n + 3))]
    go(atom)
    assert len(texts(atom)) == 4


def test_a_piece_of_a_sentence_is_no_fact(with_claude, ai):
    atom = with_claude
    n = answer(atom, "When you think best: At nite. When everyone is asleep and i cant be disturbed.")
    whole = "I think best at night, when everyone is asleep and I can't be disturbed."
    ai.replies = [read(facts(n, ("I think best at night.", "think best", "like"), ("When everyone is asleep and I can't be disturbed.", "everyone is asleep", "date"))), read(facts(n, (whole, "think best", "like")))]
    go(atom)
    assert texts(atom) == [whole] and [(t["name"], t["kind"]) for t in atom.map.things()] == [("think best at night", "like")]


def test_what_the_question_asked_is_asked_for_once(with_claude, ai):
    atom = with_claude
    n = answer(atom, "What you do on Sundays: I usually cook for freinds.")
    ai.replies = [read(facts(n, ("I usually cook for friends.", "friends", "like"))), read(facts(n, ("On Sundays I usually cook for friends.", "nothing said", "like")))]
    go(atom)
    assert texts(atom) == ["On Sundays I usually cook for friends."] and [(t["name"], t["kind"]) for t in atom.map.things()] == [("cook for friends", "like")]
