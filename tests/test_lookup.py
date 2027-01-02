"""An answer about the owner's email, calendar or files always rests on a real look."""

import dataclasses

import pytest

from atom import lookup
from tests.test_coordinator import ask, said
from tests.test_inbox import links, web  # noqa: F401
from tests.test_truth import shown

INVENTED = "Three emails need you: Alex Chen about the Q4 budget, Jane Doe about a review, and your bank."


@pytest.mark.parametrize(("text", "about"), [
    ("What's in my inbox?", ["email"]), ("Did Meera email me?", ["email"]), ("Am I free on Friday?", ["calendar"]), ("Find the script in my Drive.", ["Drive"]),
    ("Did any workflow fail today?", ["n8n workflows"]), ("How are my channels doing?", ["YouTube channels"]), ("Write an email to my landlord", []), ("How do I write a good email?", []),
    ("How should I grow my YouTube channels?", []), ("My hard drive is full", []), ("My schedule is packed today", []), ("What is the best email app?", []), ("Add lunch to my calendar", []),
    ("Anything I've forgotten to answer?", ["email"]), ("Did anything urgent arrive this morning?", ["email"]), ("Has Sana got back to me about the thumbnail?", ["email"]),
    ("Who wrote to me today?", ["email"]), ("Did the client reply?", ["email"]), ("What have I got on tomorrow?", ["calendar"]), ("When am I meeting Meera?", ["calendar"]),
    ("Who wrote Hamlet?", []), ("Did you reply?", []), ("Is there anything I forgot?", []), ("What did I ask for?", []), ("What do I need to do today?", [])])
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


def test_what_someone_wanted_is_looked_up_only_if_there_is_a_mailbox():
    assert not lookup.topics("What did Sana want?") and list(lookup.topics("What did Sana want?", connected=True)) == ["email"]


@pytest.mark.parametrize("reply", ["No urgent messages have arrived this morning.", "Nobody has replied yet.", "You have three new emails.", "Sana has emailed you twice.",
                                   "Your calendar is clear.", "You have no meetings tomorrow.", "Nothing has come in."])
def test_an_answer_about_the_mailbox_or_calendar_needs_a_look_however_it_was_asked(reply):
    assert shown("Is it a quiet morning?", reply)[1]
    assert not shown("Is it a quiet morning?", reply, [("find_email", "", "done"), ("see_calendar", "", "done")])[1]


@pytest.mark.parametrize("reply", ["You have a meeting with Meera on Friday.", "You're free to change it later.", "If you have three new emails, answer the oldest first.", "I can't see whether anyone has emailed you.",
                                   "You said Sana has emailed you twice.", "A newsletter of three emails from one writer works well.", "Nothing is waiting on your list."])
def test_ordinary_answers_are_left_alone(reply):
    assert shown("Is it a quiet morning?", reply) == (reply, False)


def test_its_own_thinking_is_left_out():
    asked, did = "Who wrote to me today?", [("find_email", "", "done")]
    assert shown(asked, "The owner is asking who wrote to them today. I need to search the inbox. Sana wrote about the thumbnail.", did) == ("Sana wrote about the thumbnail.", False)


@pytest.mark.parametrize(("text", "query", "used"), [
    ("Any new emails in my inbox?", "needs me", "in:inbox"), ("Who wrote to me this week?", "needs me", "in:inbox newer_than:7d"),
    ("Has Sana got back to me?", "from:sana needs me", "from:sana"), ("Which emails need me?", "needs me", "needs me"),
    ("Who wrote to me today?", "from:sana newer_than:2d", "from:sana newer_than:2d")])
def test_the_needs_me_pile_is_only_used_for_what_needs_the_owner(text, query, used):
    assert lookup.mail_query(text, query) == used


def test_today_means_since_midnight(links, atom, ai):  # noqa: F811
    assert lookup.mail_query("Who wrote to me today?", "needs me").startswith("in:inbox after:1")
    ai.replies = [[("find_email", {"query": "needs me", "account": ""})], "Sana wrote to you."]
    assert "Sana wrote" in said(ask(atom, "Any new emails in my inbox?", choice="local"))
    assert atom.store.messages()[-1]["text"] == "Sana wrote to you."


def test_a_quiet_morning_and_a_free_day_need_a_connection(atom, settings, keys, ai):
    from atom.links import Links
    atom.connections = Links(settings, keys).all
    atom.refresh_tools()
    ai.requests = []
    assert "Gmail isn’t connected yet" in said(ask(atom, "Is it a quiet morning for messages?"))
    assert "Google Calendar isn’t connected yet" in said(ask(atom, "Am I free on Monday?")) and ai.requests == []


@pytest.mark.parametrize(("text", "side"), [
    ("What's in my business inbox?", "business"), ("What's on my personal calendar?", "personal"), ("And in my business?", "business"),
    ("Did Sana write about the business plan?", ""), ("What did Sana want?", ""), ("Compare my business inbox and my personal inbox", "")])
def test_only_a_named_account_narrows_the_search(text, side):
    assert lookup.side(text) == side


def test_a_guess_by_the_ai_never_hides_an_account(links, atom, ai):  # noqa: F811
    asked = []
    tool = atom.tools["find_email"]
    atom.tools["find_email"] = dataclasses.replace(tool, run=lambda args: asked.append(args) or "id: x\nFrom: Sana")
    atom.gate.tools["find_email"] = atom.tools["find_email"]
    ai.replies = [[("find_email", {"query": "from:sana", "account": "personal"})], "She wrote about the thumbnail."]
    ask(atom, "Any new emails from Sana?", choice="local")
    assert [a["account"] for a in asked] == [""]


def test_an_offer_nobody_can_keep_is_left_out_and_the_answer_stands():
    did = [("find_email", "", "done"), ("read_email", "", "done")]
    reply = "Sana is waiting for your choice. Shall I send her your answer? She needs it by Friday."
    assert shown("Who wrote to me today?", reply, did) == ("Sana is waiting for your choice. She needs it by Friday.", False)
    assert shown("Who wrote to me today?", "The approval card is ready.", did)[1]
