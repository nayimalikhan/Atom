"""An answer about the owner's email, calendar or files always rests on a real look."""

import pytest

from atom import lookup
from tests.test_coordinator import ask, said
from tests.test_inbox import links, web  # noqa: F401

INVENTED = "Three emails need you: Alex Chen about the Q4 budget, Jane Doe about a review, and your bank."


@pytest.mark.parametrize(("text", "about"), [
    ("What's in my inbox?", ["email"]), ("Did Meera email me?", ["email"]), ("Am I free on Friday?", ["calendar"]), ("Find the script in my Drive.", ["Drive"]),
    ("Did any workflow fail today?", ["n8n workflows"]), ("How are my channels doing?", ["YouTube channels"]), ("Write an email to my landlord", []), ("How do I write a good email?", []),
    ("How should I grow my YouTube channels?", []), ("My hard drive is full", []), ("My schedule is packed today", []), ("What is the best email app?", []), ("Add lunch to my calendar", [])])
def test_what_has_to_be_looked_at(text, about):
    assert list(lookup.topics(text)) == about


def test_what_needs_the_owner_is_told_without_an_ai(links, atom, ai, web):  # noqa: F811
    web.add_mail("q1", "Sana <sana@x.com>", "Thumbnail", "Which one do you want?")
    ai.requests = []
    answer = said(ask(atom, "Which emails need me?"))
    assert "**Sana**: Thumbnail" in answer and "I looked at the last 7 days" in answer and ai.requests == []
    assert atom.store.messages()[-1]["private"]
    assert "Sana, about Thumbnail" in said(ask(atom, "Which emails need me?", call=True))


def test_an_invented_inbox_is_never_shown(links, atom, ai):  # noqa: F811
    ai.replies = [INVENTED, [("find_email", {"query": "in:inbox", "account": ""})], "I found one from Sana."]
    events = ask(atom, "What's new in my inbox?", choice="local")
    assert "Alex Chen" not in "".join(e.get("text", "") for e in events) and said(events) == "I found one from Sana."


def test_it_says_so_if_the_ai_never_looks(links, atom, ai):  # noqa: F811
    ai.replies = [INVENTED] * 6
    events = ask(atom, "What's new in my inbox?", choice="local")
    assert "Alex" not in "".join(e.get("text", "") for e in events) and "won’t guess" in said(events)


def test_without_a_connection_nothing_is_guessed(atom, settings, keys, ai):
    from atom.links import Links
    atom.connections = Links(settings, keys).all
    atom.refresh_tools()
    ai.requests = []
    assert "Gmail isn’t connected yet" in said(ask(atom, "Any new emails from Sana?")) and ai.requests == []
