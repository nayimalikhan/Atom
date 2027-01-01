"""GPT beside Claude: who leads, how each checks the other, and the rules that cover both."""

import json

import pytest

from atom import review
from tests.test_coordinator import ask, said

LONG = "Start with the one thing that matters most to you this month. " * 25
FINE = json.dumps({"points": []})
POINTS = json.dumps({"points": [{"problem": "It has no first step.", "change": "Add one for today."}]})


def edits(find, new, disagree=""):
    return json.dumps({"edits": [{"find": find, "replace": new}], "disagree": disagree})


def kinds(ai):
    return [kind for kind, _ in ai.requests]


@pytest.mark.parametrize("text, who", [
    ("Write Python code that renames my files", "claude"), ("Build me a small app for my family", "claude"), ("Write a proposal for the client", "claude"),
    ("Debug this n8n workflow", "claude"), ("Plan my launch", "claude"),
    ("Help me plan my weekend", "gpt"), ("I feel overwhelmed and need advice", "gpt"), ("Suggest a birthday gift for my sister", "gpt"),
    ("Brainstorm video ideas", "gpt"), ("Write a script for my next video", "gpt"), ("Research the best tripods", "gpt"),
    ("Research which Python library reads PDFs best", "gpt")])
def test_gpt_works_inwards_and_claude_works_outwards(with_both, text, who):
    assert with_both.leads(text) == who


def test_gpt_answers_and_uses_tools(with_both, ai, folder, store):
    ai.replies = [[("save_file", {"name": "trip.md", "text": "boots"})], "I saved it."]
    events = ask(with_both, "Suggest a packing list for my weekend trip and save it")
    first, second = (body for _, body in ai.requests)
    assert kinds(ai) == ["gpt", "gpt"] and (folder / "trip.md").read_text() == "boots" and "saved" in said(events).lower()
    assert first["store"] is False and all(t["strict"] for t in first["tools"]) and not any(t["type"] == "web_search" for t in first["tools"])
    call, result = second["input"][-2:]
    assert call["type"] == "function_call" and result["type"] == "function_call_output" and result["call_id"] == call["call_id"]
    assert store.messages()[-1]["brain"] == "gpt"


def test_money_for_both_is_counted_together_and_apart(with_both, ai):
    ai.replies = ["Rest."]
    ask(with_both, "I feel overwhelmed")
    used = with_both.spending.used()
    # 200 plain, 600 remembered, 200 written to memory and 100 out, at $2, $0.10, $2.50 and $10 a million
    assert used["month"] == used["each"]["gpt"] == pytest.approx((200 * 2 + 600 * 0.1 + 200 * 2.5 + 100 * 10) / 1e6)
    assert used["each"]["claude"] == 0 and used["read"] == 1000


def test_at_the_limit_neither_is_called(with_both, ai, settings):
    settings.update({"monthly_usd": {"warn": 0, "stop": 0.001}})
    ai.replies = ["Breathe."]
    events = ask(with_both, "I feel overwhelmed")
    assert kinds(ai) == ["local"] and sum(e["type"] == "note" for e in events) == 1


def test_when_gpt_fails_claude_takes_over_and_says_so(with_both, ai):
    ai.replies = [{"status": 429, "error": {"code": "insufficient_quota", "message": "no"}}, "Breathe."]
    events = ask(with_both, "I feel overwhelmed")
    note = next(e["text"] for e in events if e["type"] == "note")
    assert kinds(ai) == ["gpt", "claude"] and "credit has run out" in note and "asking Claude" in note
    assert with_both.spending.used()["each"]["gpt"] == 0


def test_without_a_gpt_key_claude_does_its_work(with_claude, ai):
    ask(with_claude, "Brainstorm video ideas")
    assert kinds(ai) == ["claude"]
    events = ask(with_claude, "Ask GPT to brainstorm names")
    assert "GPT isn't set up yet" in str(events) and kinds(ai) == ["claude", "claude"]


def test_asking_for_one_by_name(with_both, ai):
    for text in ("Ask GPT to write some Python code", "Use Chat GPT to debug this code", "Ask Claude to brainstorm names"):
        ask(with_both, text)
    assert kinds(ai) == ["gpt", "gpt", "claude"]


def test_an_unverified_account_still_gets_answers(with_both, ai):
    refusal = {"status": 400, "error": {"code": "unsupported_value", "message": "Your organization must be verified to stream this model."}}
    ai.replies = [refusal, "Rest first.", "Then walk."]
    assert said(ask(with_both, "I feel overwhelmed")) == "Rest first."
    ask(with_both, "I feel stressed again")
    assert [body["stream"] for _, body in ai.requests] == [True, False, False]


def test_private_words_need_a_yes_that_names_gpt(with_both, ai):
    ai.replies = ["Locally.", "With care."]
    events = ask(with_both, "I feel stressed since my therapist left")
    card = next(e for e in events if e["type"] == "held")
    assert kinds(ai) == ["local"] and card["to"].startswith("GPT")
    ask(with_both, None, share=card["id"])
    assert kinds(ai) == ["local", "gpt"]


def test_the_lock_keeps_it_from_both(with_both, ai):
    ask(with_both, "Ask GPT to brainstorm names", choice="local")
    assert kinds(ai) == ["local"]


# Research

def test_research_uses_the_web_and_shows_every_source(with_both, ai):
    notes = [{"type": "url_citation", "url": "https://a.example/x_(y)", "title": "Tripod [test]"}, {"type": "url_citation", "url": "javascript:alert(1)", "title": "no"}]
    ai.replies = [{"output": [{"type": "web_search_call", "id": "ws_1", "action": {"type": "search"}},
                              {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Get the light one.", "annotations": notes}]}]}]
    with_both.memory.add("Meera told me her tripods are the best", "fact", "test")
    answer = said(ask(with_both, "Research the best tripods"))
    body = ai.requests[0][1]
    assert {"type": "web_search"} in body["tools"] and body["max_tool_calls"] == 8 and "Meera" not in json.dumps(body)
    assert "[Tripod test](https://a.example/x_%28y%29)" in answer and "javascript" not in answer
    assert with_both.spending.month_total() == pytest.approx(0.01 + 0.00196)


# Checking each other

def test_the_checker_only_gives_points_and_the_worker_changes_only_those_passages(with_both, ai, store):
    draft = LONG + "Then tell a friend."
    ai.replies = [draft, POINTS, edits("Then tell a friend.", "Today, write that one thing down.")]
    events = ask(with_both, "I feel overwhelmed. Should I cancel the trip?")
    assert kinds(ai) == ["gpt", "claude", "gpt"]
    check, change = ai.requests[1][1], ai.requests[2][1]
    assert not check["tools"] and len(check["messages"]) == 1 and check["max_tokens"] == 4_000 and "cache_control" not in check
    assert "It has no first step." in change["input"][-1]["content"]
    final = store.messages()[-1]
    assert final["text"] == (LONG + "Today, write that one thing down.") and final["brain"] == "gpt+claude"
    assert [e["type"] for e in events if e["type"] in ("checking", "checked", "redo")] == ["checking", "checked", "redo"]


def test_good_work_costs_one_short_look(with_both, ai, store):
    ai.replies = [LONG, FINE]
    events = ask(with_both, "Write a proposal for the client")
    assert kinds(ai) == ["claude", "gpt"] and store.messages()[-1]["brain"] == "claude+gpt" and not any(e["type"] == "redo" for e in events)


@pytest.mark.parametrize("broken", [[500], ["no idea"], [POINTS, 500], [POINTS, "not json"], [POINTS, edits("not in it", "x")],
                                    [POINTS, edits("Start with the one thing", "x")], [POINTS, [("list_files", {})]]])
def test_if_the_check_goes_wrong_the_first_answer_stands(with_both, ai, store, broken):
    ai.replies = [LONG, *broken]
    events = ask(with_both, "I feel overwhelmed. Should I cancel the trip?")
    assert store.messages()[-1]["text"] == LONG.strip() and not any(e["type"] in ("redo", "error") for e in events)


def test_a_change_that_claims_something_untrue_is_left_out(with_both, ai, store):
    ai.replies = [LONG + "Bye.", POINTS, edits("Bye.", "I've sent the email to your boss.")]
    ask(with_both, "I feel overwhelmed. Should I cancel the trip?")
    assert "sent the email" not in store.messages()[-1]["text"]


def test_what_they_cannot_agree_on_goes_to_the_owner(with_both, ai):
    ai.replies = [LONG + "Bye.", POINTS, edits("Bye.", "Soon.", "One view is to start today, the other is to rest first.")]
    assert "**Your call:** One view is to start today" in said(ask(with_both, "I feel overwhelmed. Should I cancel the trip?"))


def test_a_file_is_checked_before_it_is_saved_once(with_both, ai, folder, store):
    ai.replies = [[("save_file", {"name": "plan.md", "text": LONG + "End."})], POINTS, edits("End.", "Call today."), "I saved it in plan.md."]
    events = ask(with_both, "Write a proposal for the client and save it")
    assert kinds(ai) == ["claude", "gpt", "claude", "claude"]
    assert (folder / "plan.md").read_text() == LONG + "Call today." and not store.pending_approvals()
    assert "saved" in said(events).lower() and '"edits"' not in said(events) and store.messages()[-1]["brain"] == "claude+gpt"


@pytest.mark.parametrize("how", ["short", "call", "private", "warned"])
def test_no_check_when_it_is_not_worth_it_or_not_allowed(with_both, ai, settings, how):
    if how == "warned":
        with_both.spending.reserve("claude-sonnet-5-6", 0, 510_000)
    ai.replies = ["Rest." if how == "short" else LONG + ("My passport is there." if how == "private" else "")]
    ask(with_both, "I feel overwhelmed. Should I cancel the trip?", call=how == "call")
    assert kinds(ai) == ["gpt"]


def test_the_owner_can_ask_for_the_others_opinion(with_both, ai):
    ai.replies = ["Call it Blue Kite.", POINTS, edits("Blue Kite", "Red Kite"), FINE]
    ask(with_both, "Brainstorm a name for my channel")
    assert said(ask(with_both, "Have Claude check that")) .endswith("Call it Red Kite.")
    assert kinds(ai) == ["gpt", "claude", "gpt"]
    assert "stands as it is" in said(ask(with_both, "What does Claude think of it?"))


def test_edits_touch_nothing_else():
    assert review.put_in("one two two", [{"find": "two", "replace": "x"}, {"find": "one", "replace": "1"}, {"find": ""}, 7]) == "1 two two"


@pytest.mark.parametrize(("asked", "length", "worth"), [
    ("Reply to the sponsor that we accept", 200, True), ("Should I take the second offer?", 300, True), ("Draft an email to Tom", 40, False),
    ("Plan my week", 400, False), ("Plan my week", 1_300, True), ("Write a script that sorts my files", 1_300, True),
    ("Tell me a story about a kite", 3_000, False), ("Tell me a story about a kite", 4_100, True)])
def test_what_is_at_stake_decides_whether_it_is_checked(asked, length, worth):
    assert review.worth(asked, "x" * length) is worth


def test_a_short_email_is_checked_but_a_long_chat_is_not(with_both, ai):
    ai.replies = ["Hi Tom, thank you for the kind offer and the clear terms. " * 4, FINE]
    ask(with_both, "Write a short email that thanks the sponsor")
    assert sorted(kinds(ai)) == ["claude", "gpt"]
    ai.requests.clear()
    ai.replies = [LONG]
    ask(with_both, "I feel overwhelmed")
    assert kinds(ai) == ["gpt"]
