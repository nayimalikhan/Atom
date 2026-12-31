"""Spoken words are tidied before the owner sees them, and nothing that matters is ever changed."""

import asyncio
import json
import time

import pytest

from atom.tidy import merge, quick


@pytest.mark.parametrize("heard, clean", [
    ("um I I want to want to uh make a list", "I want to make a list"),
    ("Can you, can you check my calendar?", "Can you check my calendar?"),
    ("No no don't do that", "No no don't do that"),
    ("My code is five five two", "My code is five five two"),
    ("It was very very good", "It was very very good"),
    ("don't send it to Rohit. Until I I have checked the, the invoice", "Don't send it to Rohit until I have checked the invoice"),
    ("make a. Short list for the, trip", "Make a Short list for the trip"),
])
def test_stumbles_go_without_any_ai(heard, clean):
    assert quick(heard) == clean


@pytest.mark.parametrize("heard, better, clean", [
    ("Make a list. For the trip. To Goa", "Make a list for the trip to Goa.", "Make a list for the trip to Goa."),
    ("I like widow seats when I fly", "I like window seats when I fly.", "I like window seats when I fly."),
    ("So like I want to can you make a list", "Can you make a list?", "Can you make a list?"),
    ("What is on my list?", "What is on my list.", "What is on my list?"),
])
def test_safe_repairs_are_accepted(heard, better, clean):
    assert merge(heard, better) == clean


@pytest.mark.parametrize("heard, better", [
    ("Do not send the email", "Do send the email"),
    ("Do now send the email", "Do not send the email"),
    ("I can go there", "I can't go there"),
    ("Move it to Tuesday at five", "Move it to Thursday at nine"),
    ("Transfer $1.5 lakh", "Transfer 15 lakh"),
    ("Write to Sara about it", "Write to Sarah about it"),
    ("Sara is coming over", "Sarah is coming over"),
    ("On Monday no on Tuesday", "On Tuesday"),
    ("Please enable the alerts", "Please disable the alerts"),
    ("Pack everything except the garlic", "Pack everything"),
    ("Keep the draft", "Delete the draft"),
    ("Tell her I will be late", "Tell him I will be late"),
    ("What should I cook tonight", "Try a simple pasta with tomatoes and basil."),
    ("What should I cook tonight", ""),
])
def test_what_matters_stays_as_spoken(heard, better):
    words = lambda t: [w.strip(".,?!").lower() for w in t.split()]
    assert words(merge(heard, better)) == words(heard)


def tidy(atom, text, **more):
    return asyncio.run(atom.tidy(text, **more))


def test_the_ai_on_the_mac_tidies_and_claude_never_does(with_claude, ai):
    ai.replies = ["Make a packing list for the weekend."]
    assert tidy(with_claude, "um make a. Packing list for the the weekend") == "Make a packing list for the weekend."
    assert [kind for kind, _ in ai.requests] == ["local"] and "tools" not in ai.requests[0][1]


def test_the_approval_words_are_never_made_by_tidying(atom, ai):
    assert tidy(atom, "Yes, I confirm.") == "Yes, I confirm." and ai.requests == []
    ai.replies = ["Yes, I confirm."] * 3
    for said in ("Yes um I confirm", "Yes I I confirm", "Yes, I can firm"):
        assert tidy(atom, said) == said


def test_a_slow_or_missing_ai_never_holds_the_words_back(atom, ai, settings):
    ai.replies = ["slow"]
    began = time.monotonic()
    assert tidy(atom, "um make a list for me", slowest=0.5) == "Make a list for me"
    assert time.monotonic() - began < 2
    settings.update({"local": {"url": "http://127.0.0.1:9/v1"}})
    assert tidy(atom, "um make a list for me") == "Make a list for me"


def test_a_long_ramble_is_never_split_in_the_middle_of_a_sentence(atom, ai):
    tidy(atom, "We walked along the river and talked for a while. " * 7 + "Then I saw the old fence which is. Leaning on the left side.")
    assert any("which is. Leaning" in json.dumps(sent) for _, sent in ai.requests)
