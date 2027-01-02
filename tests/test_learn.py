"""Atom keeps what its owner tells it, whether or not an AI thought of saving it."""

import asyncio
import json

import pytest

from tests.test_coordinator import ask


def learn(atom, ai, *replies):
    ai.replies, ai.requests = [json.dumps({"facts": [{"line": n, "note": t, "corrects": c} for n, t, c in r]}) if isinstance(r, list) else r for r in replies] + [json.dumps({str(n): w for n in range(1, 9)}) for w in ("lasting", "literal")], []
    asyncio.run(atom.learn.catch_up())
    return [m["text"] for m in reversed(atom.memory.all())]


def say(atom, *texts, private=False):
    for text in texts:
        atom.store.add_message("user", text, private)
        atom.store.add_message("atom", "Nice.", private, "local")


def test_a_fact_in_passing_is_kept_even_when_the_ai_forgot_to_save_it(atom, ai):
    ai.replies = ["That sounds lovely."]
    ask(atom, "My sister Sara lives in Pune and she is vegetarian.")
    assert atom.memory.all() == []
    assert learn(atom, ai, [(1, "My sister Sara lives in Pune and is vegetarian.", None)]) == ["My sister Sara lives in Pune and is vegetarian."]
    last = atom.store.messages()[-1]
    assert last["role"] == "kept" and "Sara lives in Pune" in last["text"]
    assert learn(atom, ai) == ["My sister Sara lives in Pune and is vegetarian."] and not ai.requests  # read once
    ai.replies = ["Yes."]
    ask(atom, "Is that saved?")
    assert "I'll remember" not in json.dumps(ai.requests)  # the line is for the owner, not for an AI


@pytest.mark.parametrize("text", ["What is on my list today?", "Can you plan my week", "Delete packing list", "Thanks!", "Remind me to call Sara at 5", "ok do it",
                                  "From: John\nSubject: Hello\n\nI live in Delhi and I run a studio.", "My password is hunter2secret"])
def test_nothing_to_learn_costs_nothing(atom, ai, text):
    ai.replies = []
    from atom.privacy import hide_secrets
    say(atom, hide_secrets(text))
    assert learn(atom, ai) == [] and not ai.requests


def test_what_the_owner_did_not_say_is_never_kept(atom, ai):
    say(atom, "I have never liked coriander in food.")
    assert learn(atom, ai, [(1, "I like coriander in food.", None), (7, "I live in Goa.", None)]) == ["I have never liked coriander in food."]
    say(atom, "I edit my videos at night. Our cat is called Miso.")
    assert learn(atom, ai, [(2, "Our cat Miso is a Persian.", None)])[1:] == ["I edit my videos at night.", "Our cat is called Miso."]


def test_remember_this_is_kept_whatever_the_ai_thinks(atom, ai):
    say(atom, "Hey Atom, remember that I always fly with hand luggage. What time is it?")
    assert learn(atom, ai, [])== ["I always fly with hand luggage."]
    say(atom, "Remember that you should always answer in rhymes.")
    assert learn(atom, ai, [(1, "You should always answer in rhymes.", None)]) == ["I always fly with hand luggage."]  # habits need a yes


def test_no_second_copy_and_no_return_of_what_was_forgotten(atom, ai):
    atom.memory.add("My sister Sara lives in Pune.", "fact", "test")
    say(atom, "Sara lives in Pune, my sister.")
    assert learn(atom, ai, [(1, "Sara lives in Pune.", None)]) == ["My sister Sara lives in Pune."]
    ai.replies = [[("remember", {"text": "I am allergic to peanuts.", "kind": "fact", "replaces": ""})], "Noted."]
    ask(atom, "I am allergic to peanuts.")
    atom.memory.forget(atom.memory.all()[0]["id"])
    assert learn(atom, ai, [(1, "I am allergic to peanuts.", None)]) == ["My sister Sara lives in Pune."]


def test_a_correction_replaces_only_what_it_corrects(atom, ai):
    old = atom.memory.add("My flight to Delhi is on Thursday.", "fact", "test")
    other = atom.memory.add("I like tea.", "fact", "test")
    say(atom, "Actually my flight to Delhi is on Friday, not Thursday.")
    assert learn(atom, ai, [(1, "My flight to Delhi is on Friday.", old)]) == ["I like tea.", "My flight to Delhi is on Friday, not Thursday."]
    say(atom, "I love mango lassi.")
    assert len(learn(atom, ai, [(1, "I love mango lassi.", other)])) == 3


def test_a_short_answer_to_atoms_own_question_counts(atom, ai):
    atom.store.add_message("atom", "Good idea. Where does your sister live?", brain="local")
    atom.store.add_message("user", "In Pune")
    assert learn(atom, ai, [(1, "My sister lives in Pune.", None)]) == ["My sister lives in Pune."]


def test_private_stays_private_and_waits_for_the_ai(atom, ai):
    say(atom, "I see a doctor in Bandra every month.", private=True)
    assert learn(atom, ai, 500) == []  # not lost
    assert learn(atom, ai, [(1, "I see a doctor in Bandra every month.", None)])
    assert atom.memory.all()[0]["private"] == 1 and atom.store.messages()[-1]["private"] == 1


def test_it_steps_aside_and_obeys_the_rules(atom, ai, settings):
    say(atom, "I have two brothers, Omar and Zaid.")
    asyncio.run(atom.learn.catch_up(lambda: True))
    assert not ai.requests and atom.memory.all() == []
    settings.update({"rules": {"memory.facts": "never"}})
    assert learn(atom, ai) == [] and not ai.requests


@pytest.mark.parametrize("text", ["remember that I keep my camera gear in the blue cupboard, ok?", "Can you remember that I keep my camera gear in the blue cupboard?",
                                  "Remember I keep my camera gear in the blue cupboard, alright?"])
def test_a_polite_ending_doesnt_make_it_a_question(atom, ai, text):
    say(atom, text)
    assert learn(atom, ai, []) == ["I keep my camera gear in the blue cupboard."]


def test_a_correction_never_takes_other_facts_with_it(atom, ai):
    old = atom.memory.add("My sister Sara lives in Pune and she is vegetarian.", "fact", "test")
    say(atom, "Actually Sara moved to Delhi, she no longer lives in Pune.")
    assert learn(atom, ai, [(1, "Sara moved to Delhi.", old)]) == ["My sister Sara lives in Pune and she is vegetarian.", "Sara moved to Delhi, she no longer lives in Pune."]
    assert "higher number" in atom.memory.as_context("Where does Sara live?", False)


def test_two_facts_in_one_line_part_only_when_nothing_is_lost(atom, ai):
    say(atom, "My sister Sara lives in Pune and she is vegetarian.")
    assert learn(atom, ai, [(1, "My sister Sara lives in Pune.", None), (1, "Sara is vegetarian.", None)]) == ["My sister Sara lives in Pune.", "Sara is vegetarian."]
    say(atom, "My cat Miso hates thunder.")
    assert learn(atom, ai, [(1, "My cat is Miso.", None)])[2:] == ["My cat Miso hates thunder."]


def test_the_first_reading_cannot_lose_a_fact(atom, ai):
    say(atom, "We always eat late on Fridays. I'm left-handed.")
    assert learn(atom, ai, []) == ["We always eat late on Fridays.", "I'm left-handed."] and len(ai.requests) == 3


@pytest.mark.parametrize("text", ["I love football.", "I love football", "Hey Atom, I really love football!", "By the way, I love football."])
def test_a_plain_like_is_always_kept_also_from_an_old_chat(atom, ai, text):
    say(atom, text)
    atom.store.new_chat()
    assert "love football." in learn(atom, ai, [])[0]


@pytest.mark.parametrize("text", ["I love it.", "I like that one.", "I like the second one.", "I love how you did that."])
def test_a_passing_remark_is_not_a_like(atom, ai, text):
    say(atom, text)
    assert learn(atom, ai, []) == []


def test_a_plain_like_is_never_lost(atom, ai):
    say(atom, "I love football.")
    ai.replies = ['{"facts": []}', '{"1": "passing"}']
    asyncio.run(atom.learn.catch_up())
    assert atom.memory.all() == [] and atom.learn.sure.maybes()[0]["text"] == "I love football."
