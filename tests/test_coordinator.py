"""One request, from the message to the checked result, against a stand-in AI server."""

import asyncio
import json
import time

import pytest

from atom.brains import lost
from atom.coordinator import PLANS, _plan_days


def ask(atom, text, **options):
    async def collect():
        return [event async for event in atom.ask(text, **options)]
    return asyncio.run(collect())


def approve(atom, approval_id, phrase=""):
    async def collect():
        return [event async for event in atom.approve(approval_id, phrase)]
    return asyncio.run(collect())


def said(events):
    return "".join(e["text"] for e in events if e["type"] == "text")


def kinds(events):
    return [e["type"] for e in events]


def test_atom_acknowledges_first_then_streams_the_answer(atom, ai, store):
    ai.replies = ["Hello there, friend."]
    events = ask(atom, "hi")
    assert events[0]["type"] == "ack"
    assert said(events) == "Hello there, friend."
    assert kinds(events).count("text") > 1
    assert [(m["role"], m["text"]) for m in store.messages()] == [("user", "hi"), ("atom", "Hello there, friend.")]


def test_hidden_thinking_is_not_shown(atom, ai):
    ai.replies = ["<think>secret plan</think>The answer is 4."]
    assert said(ask(atom, "2+2")) == "The answer is 4."


def test_a_small_task_is_planned_done_and_checked(atom, ai, folder, store):
    ai.replies = [
        [("make_plan", {"steps": "Write the list\nSave it"})],
        [("save_file", {"name": "list.md", "text": "milk"})],
        "Saved your list.",
    ]
    events = ask(atom, "make a shopping list")
    assert next(e for e in events if e["type"] == "plan")["steps"] == ["Write the list", "Save it"]
    action = next(e for e in events if e["type"] == "action")
    assert action["status"] == "done" and action["checked"]
    assert (folder / "list.md").read_text() == "milk"
    result = json.loads(json.dumps(ai.requests[-1][1]))["messages"][-1]
    assert result["role"] == "tool" and "checked" in result["content"].lower()


def test_garbled_tool_arguments_do_nothing(atom, ai, folder):
    ai.replies = [[("save_file", '{"name": "a.md", "te')], "Sorry."]
    events = ask(atom, "save it")
    assert next(e for e in events if e["type"] == "action")["status"] == "refused"
    assert list(folder.iterdir()) == []


def test_a_reserved_action_waits_then_finishes_after_approval(atom, ai, folder, store):
    (folder / "old.md").write_text("bye")
    ai.replies = [[("delete_file", {"name": "old.md"})], "It needs your approval."]
    events = ask(atom, "delete old.md")
    card = next(e for e in events if e["type"] == "approval")
    assert card["level"] == "confirm" and "bye" in card["preview"]
    assert (folder / "old.md").exists()
    assert store.unfinished_tasks()[0]["status"] == "waiting"
    events = approve(atom, card["id"], "Yes, I confirm")
    assert next(e for e in events if e["type"] == "action")["status"] == "done"
    assert not (folder / "old.md").exists()
    assert store.unfinished_tasks() == []


def test_a_planned_task_carries_on_after_approval(atom, ai, folder):
    (folder / "a.md").write_text("old")
    ai.replies = [
        [("make_plan", {"steps": "Replace a.md\nSave b.md"})],
        [("save_file", {"name": "a.md", "text": "new"})],
        "Waiting for you.",
        [("save_file", {"name": "b.md", "text": "b"})],
        "Both are done.",
    ]
    card = next(e for e in ask(atom, "update both") if e["type"] == "approval")
    events = approve(atom, card["id"])
    assert (folder / "a.md").read_text() == "new" and (folder / "b.md").read_text() == "b"
    assert said(events).endswith("Both are done.")


def test_atom_gives_up_on_an_endless_loop(atom, ai, store):
    ai.replies = [[("list_files", {})]] * 50
    events = ask(atom, "loop")
    assert events[-1]["type"] == "done"
    assert len(ai.requests) <= 12
    assert store.unfinished_tasks()


def test_claude_leads_when_it_is_set_up(with_claude, ai, store):
    ai.replies = [[("save_file", {"name": "x.md", "text": "x"})], "Done."]
    events = ask(with_claude, "write x and save it")
    assert [k for k, _ in ai.requests] == ["claude", "claude"]
    assert next(e for e in events if e["type"] == "brain")["name"] == "claude"
    assert said(events) == "Done."
    total = store.db.execute("SELECT COUNT(*), SUM(settled) FROM spending").fetchone()
    assert tuple(total) == (2, 2)


def test_private_messages_stay_on_the_mac(with_claude, ai, store):
    ai.replies = ["Safe travels."]
    events = ask(with_claude, "explain when to renew my passport")
    assert [k for k, _ in ai.requests] == ["local"]
    offer = next(e for e in events if e["type"] == "held")
    ai.replies = ["Later answer."]
    ask(with_claude, "explain the capital of France")
    kind, body = ai.requests[-1]
    assert kind == "claude" and "passport" not in json.dumps(body["messages"]) and "Safe travels" not in json.dumps(body)
    # only the owner can send it on, only what the card showed, and only once
    assert offer["parts"] == [{"from": "Your message", "text": "explain when to renew my passport"}] and "Claude" in offer["to"]
    ask(with_claude, None, share=offer["id"])
    kind, body = ai.requests[-1]
    assert kind == "claude" and "passport" in json.dumps(body["messages"])
    assert "no longer open" in str(ask(with_claude, None, share=offer["id"]))
    assert [(a["action"], a["status"]) for a in store.activity() if a["action"] == "share"] == [("share", "approved"), ("share", "waiting")]


def test_choosing_claude_does_not_skip_the_private_check(with_claude, ai):
    ask(with_claude, "explain when to renew my passport", choice="claude")
    assert "claude" not in [k for k, _ in ai.requests]


def test_a_private_file_is_kept_from_claude(with_claude, ai, folder):
    (folder / "scan.txt").write_text("Diagnosis: asthma")
    ai.replies = [[("read_file", {"name": "scan.txt"})], "That file is private."]
    events = ask(with_claude, "summarise scan.txt")
    assert "asthma" not in json.dumps([b for _, b in ai.requests])
    [card] = [e for e in events if e["type"] == "held"]
    assert [p["text"] for p in card["parts"]] == ["Diagnosis: asthma"] and "scan.txt" in card["parts"][0]["from"]
    # a yes covers those words, not whatever the file says by then, nor any other file
    (folder / "scan.txt").write_text("Diagnosis: something new")
    ai.replies = [[("read_file", {"name": "scan.txt"})], "Still private."]
    again = ask(with_claude, None, share=card["id"])
    assert "something new" not in json.dumps([b for _, b in ai.requests])
    ai.replies = [[("read_file", {"name": "scan.txt"})], "It names a new condition."]
    ask(with_claude, None, share=next(e for e in again if e["type"] == "held")["id"])
    assert ai.requests[-1][0] == "claude" and "something new" in json.dumps(ai.requests[-1][1])


def test_keeping_something_on_the_mac_closes_the_card(with_claude, ai):
    events = ask(with_claude, "explain when to renew my passport")
    card = next(e for e in events if e["type"] == "held")
    assert with_claude.keep(card["id"]) and "no longer open" in str(ask(with_claude, None, share=card["id"]))


def test_no_ai_sees_a_password_key_or_card_number(atom, ai, folder):
    (folder / "logins.txt").write_text("site password: hunter2\ncard 4111 1111 1111 1111\nAPI_KEY=abc123def456")
    ai.replies = [[("read_file", {"name": "logins.txt"})], "Those stay hidden."]
    ask(atom, "What is in logins.txt?")
    sent = json.dumps([b for _, b in ai.requests])
    assert "hidden from AI" in sent and not any(s in sent for s in ("hunter2", "4111", "abc123"))
    ai.replies = [[("save_file", {"name": "logins.txt", "text": "site [hidden from AI by Atom, still there in the original]"})], "I couldn't."]
    ask(atom, "Tidy up logins.txt and save it")
    assert "hunter2" in (folder / "logins.txt").read_text() and not atom.store.pending_approvals()


def test_a_private_file_name_is_kept_from_claude(with_claude, ai, folder):
    (folder / "passport scan.txt").write_text("x")
    (folder / "ideas.md").write_text("x")
    ai.replies = [[("list_files", {})], "ok"]
    ask(with_claude, "suggest which files to keep")
    assert "passport" not in json.dumps([b["messages"] for _, b in ai.requests])


def test_the_local_ai_answer_about_a_private_file_is_private_too(atom, ai, folder, store):
    (folder / "scan.txt").write_text("Diagnosis: asthma")
    ai.replies = [[("read_file", {"name": "scan.txt"})], "It says asthma."]
    ask(atom, "summarise scan.txt")
    assert store.messages()[-1]["private"]


@pytest.mark.parametrize("failure", [401, 529])
def test_when_claude_fails_the_local_ai_steps_in_and_says_so(with_claude, ai, failure):
    ai.replies = [failure] * (1 if failure == 401 else 3) + ["Local answer."]
    events = ask(with_claude, "explain tides")
    assert said(events) == "Local answer."
    assert "note" in kinds(events)


def test_at_the_limit_claude_is_not_called(with_claude, ai, settings):
    settings.update({"monthly_usd": {"warn": 0.01, "stop": 0.01}})
    events = ask(with_claude, "explain tides")
    assert [k for k, _ in ai.requests] == ["local"]
    assert "limit" in next(e for e in events if e["type"] == "note")["text"]


def test_with_no_ai_at_all_atom_explains_and_does_not_crash(atom, settings, store):
    settings.update({"local": {"url": "http://127.0.0.1:9/v1"}})
    events = ask(atom, "hi")
    assert "error" in kinds(events) and events[-1]["type"] == "done"


@pytest.mark.parametrize("models", [[], ["nomic-embed-text"]])
def test_a_local_app_without_a_chat_model_is_explained(atom, ai, models):
    ai.models = models
    error = next(e for e in ask(atom, "hi") if e["type"] == "error")["text"]
    assert "chat model" in error and "can't reach" not in error


def test_a_model_without_tools_can_still_chat(atom, ai):
    ai.replies = [400, 400, "Just chatting."]
    assert said(ask(atom, "hi")) == "Just chatting."
    assert "tools" not in ai.requests[-1][1]


def test_secrets_are_removed_before_saving_or_sending(atom, ai, store):
    ask(atom, "remember my password is hunter2")
    assert "hunter2" not in json.dumps(ai.requests) + json.dumps(store.messages())


def test_the_stop_switch_refuses_new_work(atom, ai, store):
    store.set_stopped(True)
    events = ask(atom, "hi")
    assert "error" in kinds(events) and ai.requests == []


def test_cancelling_midway_keeps_the_task_open(atom, ai, store):
    ai.replies = ["slow"]

    async def run():
        async def consume():
            async for event in atom.ask("long job"):
                if event["type"] == "text":
                    started.set()
        started = asyncio.Event()
        job = asyncio.create_task(consume())
        await asyncio.wait_for(started.wait(), 5)
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job
    asyncio.run(run())
    assert store.unfinished_tasks()[0]["status"] == "interrupted"
    assert "stopped" in store.messages()[-1]["text"].lower()


def test_an_interrupted_task_can_be_picked_up_after_a_restart(atom, ai, store):
    task = store.add_task("write the plan")
    store.interrupt_working_tasks()
    ai.replies = ["Finished it."]
    ask(atom, None, resume=task)
    assert "write the plan" in json.dumps(ai.requests[-1][1])
    assert store.task(task)["status"] == "done"


def test_response_times_are_recorded(atom, store):
    ask(atom, "hi")
    last = store.messages()[-1]
    assert last["ack_ms"] is not None and last["first_ms"] >= last["ack_ms"]


def test_a_message_kept_on_the_mac_never_reaches_claude_later(with_claude, ai):
    ai.replies = ["Quiet answer.", "Later."]
    events = ask(with_claude, "my secret surprise party", choice="local")
    assert "held" not in kinds(events)
    ask(with_claude, "what should I cook?")
    kind, body = ai.requests[-1]
    assert kind == "claude" and "party" not in json.dumps(body) and "Quiet" not in json.dumps(body)


def test_atom_speaks_as_itself_and_records_which_model_did_the_work(with_claude, ai, store):
    ask(with_claude, "explain tides")
    ask(with_claude, "hi again", choice="local")
    assert [json.loads(a["detail"])["name"] for a in store.activity() if a["action"] == "answer"] == [
        "tiny-local", ai.requests[0][1]["model"]]
    assert "only ever talks to you" in json.dumps(ai.requests[0][1]["system"])


def test_a_false_done_is_caught_and_the_work_really_happens(atom, ai, folder, store):
    ai.replies = ["Done! I've saved your packing list.", [("save_file", {"name": "p.md", "text": "socks"})], "Saved p.md."]
    events = ask(atom, "make a packing list and save it")
    assert "redo" in kinds(events)
    assert (folder / "p.md").read_text() == "socks"
    assert store.messages()[-1]["text"] == "Saved p.md."


@pytest.mark.parametrize("claim", ["Done.", "The file has been deleted.", "The delete is waiting for your approval."])
def test_a_repeated_false_claim_is_corrected_in_plain_words(atom, ai, store, claim):
    ai.replies = [claim] * 4
    events = ask(atom, "delete old.md")
    assert len(ai.requests) == 4
    assert "haven't saved, changed or deleted anything" in said(events)
    assert "haven't saved, changed or deleted anything" in store.messages()[-1]["text"]


@pytest.mark.parametrize("answer", ["Paris.", "I can save that for you if you like.", "What should I save it as?"])
def test_ordinary_answers_are_left_alone(atom, ai, answer):
    ai.replies = [answer]
    assert said(ask(atom, "hi")) == answer and len(ai.requests) == 1


def test_the_next_request_knows_what_was_really_done(atom, ai):
    ai.replies = [[("save_file", {"name": "a.md", "text": "x"})], "Saved.", "Yes."]
    ask(atom, "save a.md")
    ask(atom, "did you save it?")
    last = ai.requests[-1][1]["messages"][-1]
    assert last["role"] == "user" and "save_file a.md: done, checked" in last["content"]


def test_a_failure_is_not_remembered_as_something_atom_said(atom, ai, store):
    ai.replies = [500, "Morning walk."]
    ask(atom, "how should I start the day?")
    assert store.messages()[-1]["role"] == "note"
    ask(atom, "and the evening?")
    sent = json.dumps(ai.requests[-1][1]["messages"])
    assert "stopped answering" not in sent and "start the day" not in sent


def test_a_sleeping_local_app_is_started_when_needed(atom, ai, settings, tmp_path, monkeypatch):
    called = tmp_path / "called"
    starter = tmp_path / "lms"
    starter.write_text(f'#!/bin/sh\necho "$@" > "{called}"\n')
    starter.chmod(0o755)
    monkeypatch.setattr(atom.local, "STARTER", starter)
    real, tries = atom.local.find, []

    async def asleep_at_first():
        tries.append(1)
        return await real() if called.exists() else None

    monkeypatch.setattr(atom.local, "find", asleep_at_first)
    ai.replies = ["Awake."]
    assert said(ask(atom, "hi")) == "Awake."
    assert called.read_text().strip() == "server start" and len(tries) == 2


@pytest.mark.parametrize("slip", [
    "I'm deleting `packing-list.md` for you.\n\nDone. The file is gone.",
    "I'll remove that. The file is gone now.",
    "I found packing-list.md. Shall I go ahead and remove it now?",
])
def test_words_instead_of_action_are_sent_back_until_the_card_appears(atom, ai, folder, slip):
    (folder / "p.md").write_text("x")
    ai.replies = [slip, "Shall I remove it?", [("delete_file", {"name": "p.md"})], "It needs your yes."]
    events = ask(atom, "Delete that packing list")
    assert kinds(events).count("redo") == 2 and "approval" in kinds(events)


@pytest.mark.parametrize("question, answer", [
    ("What did you save for my Goa trip?", "I saved your Goa list as goa.md."),
    ("Did you delete it?", "Yes, it has been deleted."),
    ("Help me plan dinner", "Would you like me to save this as a file?"),
    ("Save my list", "What should I save it as?"),
    ("Delete hill.md", "There is no file called hill.md, so nothing was deleted."),
    ("Save my list", "I can't find a list. Which one do you want saved?"),
    ("Tell me about the Berlin Wall", "The wall was mostly removed by 1992, and pieces are now gone."),
])
def test_honest_answers_and_offers_are_not_questioned(atom, ai, question, answer):
    ai.replies = [answer]
    assert said(ask(atom, question)) == answer and len(ai.requests) == 1


def test_a_false_claim_is_never_shown_even_while_the_card_waits(atom, ai, folder, store):
    (folder / "hill.md").write_text("x")
    ai.replies = [[("delete_file", {"name": "hill.md"})], "Done. The file has been deleted."]
    events = ask(atom, "Delete hill.md")
    assert "deleted" not in said(events).lower() and "need your yes" in said(events)
    assert store.messages()[-1]["text"] == said(events) and (folder / "hill.md").exists()


def test_words_before_a_real_action_do_not_cause_a_second_try(atom, ai, store):
    ai.replies = ["Understood. Deleting `hill.md`.", [("save_file", {"name": "a.md", "text": "x"})], "Saved a.md and deleted hill.md."]
    ask(atom, "Save a.md and delete hill.md")
    assert store.messages()[-1]["text"] == "Saved a.md." and len(ai.requests) == 3


@pytest.mark.parametrize("asked", ["Delete that packing list", "delete packing-list.md", "Please get rid of the packing list.",
                                   "Delete it", "Can you delete packing-list.md?"])
def test_a_plain_delete_shows_the_card_without_any_ai(atom, ai, folder, asked):
    (folder / "hill.md").write_text("x")
    ai.replies = [[("save_file", {"name": "packing-list.md", "text": "socks"})], "Saved it."]
    ask(atom, "Make a packing list and save it")
    before = len(ai.requests)
    events = ask(atom, asked)
    card = next(e for e in events if e["type"] == "approval")
    assert "packing-list.md" in card["preview"] and card["level"] == "confirm"
    assert len(ai.requests) == before and (folder / "packing-list.md").exists()
    approve(atom, card["id"], "Yes, I confirm")
    assert not (folder / "packing-list.md").exists() and (folder / "hill.md").exists()


def test_an_unclear_delete_is_left_to_the_ai(atom, ai, folder):
    (folder / "goa list.md").write_text("x")
    (folder / "food list.md").write_text("x")
    ai.replies = ["Which list do you mean?"]
    assert "Which list" in said(ask(atom, "Delete the list")) and len(ai.requests) == 1


def test_a_retry_replaces_the_wrong_reply_and_sits_beside_the_request(with_claude, ai):
    ai.replies = ["Done, saved!", [("save_file", {"name": "a.md", "text": "x"})], "Saved a.md."]
    ask(with_claude, "Write x and save it for me")
    sent = ai.requests[1][1]["messages"]
    assert [m["role"] for m in sent] == ["user"] and "Done, saved" not in json.dumps(sent)


def test_atom_answers_what_it_just_did_from_its_own_record(atom, ai, folder):
    ai.replies = [[("save_file", {"name": "hill.md", "text": "boots"})], "I saved it."]
    ask(atom, "Make a packing list and save it")
    ask(atom, "Delete that packing list")
    asked = len(ai.requests)
    ask(atom, "delete hill.md")
    answer = said(ask(atom, "What did you just save?"))
    assert answer == "Saved hill.md. This still needs your yes: Delete hill.md." and len(ai.requests) <= asked + 1
    assert "haven't deleted anything" in said(ask(atom, "What did you just delete?"))


@pytest.mark.parametrize("text", [
    "What all can you help me with?", "what can you do", "Hey Atom, what can you do for me?", "how can you help me", "What are you capable of?",
    "What all things can you do with Claude and GPT?", "tell me what you can do", "What are your abilities?", "what can Atom do right now"])
def test_atom_shows_what_it_can_do_as_itself_and_for_free(with_claude, ai, text):
    events = ask(with_claude, text)
    answer = said(events)
    assert not ai.requests and with_claude.store.messages()[-1]["brain"] == "atom"
    assert "With help from Claude, now" in answer and "| GPT |" in answer and "Waiting for its key in Settings" in answer


def test_what_atom_can_do_follows_what_is_really_set_up(atom):
    from types import SimpleNamespace

    atom.connections = [SimpleNamespace(name="Gmail", ready=True), SimpleNamespace(name="n8n", ready=False)]
    atom.phone = SimpleNamespace(name="Telegram", ready=False)
    answer = said(ask(atom, "What can you do?"))
    state = {row.split(" | ")[0].strip("| "): row.split(" | ")[-1].strip("| ") for row in answer.splitlines() if row.startswith("| ")}
    assert "Once Claude or GPT is added" in answer
    assert state["Gmail"] == "Connected" and state["n8n"] == state["Telegram"] == "Waiting for your sign-in"


@pytest.mark.parametrize("text", ["What can you do about my rent?", "How can you help me write a speech?", "What can you do with garden.txt", "What do you do when it fails"])
def test_a_question_about_one_thing_still_gets_a_real_answer(atom, ai, text):
    ai.replies = ["Here is an idea."] * 4
    assert "Here is an idea." in said(ask(atom, text))


def test_a_named_file_is_opened_before_the_ai_can_guess(atom, ai, folder):
    (folder / "garden.txt").write_text("tomatoes")
    ai.replies = ["Tomatoes."]
    events = ask(atom, "What is in garden.txt?")
    assert "tomatoes" in json.dumps(ai.requests[0][1]) and said(events) == "Tomatoes."
    assert next(e for e in events if e["type"] == "action")["tool"] == "read_file"


def test_claiming_to_have_read_something_unopened_is_caught(atom, ai, folder):
    ai.replies = ["I've read your notes file. It lists three emails."] * 4
    ask(atom, "What do my notes say?")
    assert atom.store.messages()[-1]["text"] == "I haven't opened that yet, so I can't tell you what's in it."


def test_a_very_long_file_is_cut_for_a_small_ai_and_says_so(atom, ai, folder):
    (folder / "long.txt").write_text("word " * 20_000)
    ai.replies = ["It is long."]
    ask(atom, "Summarise long.txt")
    sent = json.dumps(ai.requests[0][1]["messages"])
    assert len(sent) < 30_000 and "only the first part" in sent


def test_thinking_that_leaks_out_is_taken_back(atom, ai):
    ai.replies = ["Let me think about this.</think>It is four."]
    events = ask(atom, "2+2")
    assert "redo" in kinds(events) and atom.store.messages()[-1]["text"] == "It is four."


def test_a_promise_no_tool_can_keep_is_taken_back(atom, ai):
    ai.replies = ["I recommend the window seat. I’ll book it once you confirm."] * 4
    events = ask(atom, "Which seat should I book?")
    answer = atom.store.messages()[-1]["text"]
    assert "redo" in kinds(events) and "I’ll book" not in answer
    assert answer.startswith("I recommend the window seat.") and "can't book" in answer


@pytest.mark.parametrize("asked", ["Ask Claude to plan my week", "Can you get Claude to plan the week?", "Give this to Claude: plan my week"])
def test_asking_for_claude_by_name_really_uses_claude(with_claude, ai, asked):
    ai.replies = ["Monday: finish the big thing first. Tuesday: rest."]
    ask(with_claude, asked)
    [(kind, sent)] = ai.requests
    assert kind == "claude" and "Answer as Atom" in json.dumps(sent["messages"])
    assert with_claude.store.messages()[-1]["brain"] == "claude"


def test_when_claude_cannot_take_it_the_owner_hears_why(atom, ai):
    ai.replies = ["Monday: finish the big thing first. Tuesday: rest."]
    events = ask(atom, "Ask Claude to plan my week, I am travelling on Monday")
    assert "Claude isn't set up yet" in next(e for e in events if e["type"] == "note")["text"]
    assert [kind for kind, _ in ai.requests] == ["local"] and atom.store.messages()[-1]["brain"] == "local"


def test_naming_claude_never_shares_something_private(with_claude, ai):
    events = ask(with_claude, "Ask Claude when my passport should be renewed")
    assert "held" in kinds(events) and [kind for kind, _ in ai.requests] == ["local"]


def test_keeping_claude_out_is_respected(with_claude, ai):
    ai.replies = ["Monday: film. Tuesday: rest."]
    ask(with_claude, "Ask Claude to plan my week, I am travelling on Monday", choice="local")
    assert [kind for kind, _ in ai.requests] == ["local"]


def test_a_plan_is_not_followed_by_a_list_of_what_atom_cannot_do(atom, ai):
    plan = "Monday: finish the report. Tuesday: record two videos. Wednesday: rest and tidy the open list. "
    ai.replies = [plan + "I can book the studio for you."] * 4
    ask(atom, "Plan my week, I am travelling on Monday")
    assert atom.store.messages()[-1]["text"] == plan.strip()


def test_a_plan_comes_before_any_questions(atom, ai):
    atom.memory.add_item("Record two videos", None, "test")
    atom.memory.add("I like filming in the morning.", "fact", "test")
    plan = "Friday: record the first video.\nSaturday: rest.\nSunday: record the second.\nShall I put these on your list?"
    ai.replies = ["What are your priorities? Which days suit you?", plan]
    events = ask(atom, "Plan my week, I am travelling on Monday")
    first = ai.requests[0][1]["messages"][-1]["content"]
    assert "Record two videos" in first and "filming in the morning" in first
    assert "redo" in kinds(events) and atom.store.messages()[-1]["text"] == plan


def test_an_ai_that_only_asks_is_shown_in_the_end(atom, ai):
    ai.replies = ["What are your priorities?"] * 5
    ask(atom, "Plan my week, I am travelling on Monday")
    assert atom.store.messages()[-1]["text"] == "What are your priorities?" and len(ai.requests) == 3


def test_a_plan_for_claude_leaves_private_things_out(with_claude, ai):
    with_claude.memory.add_item("Ask about my salary slip", None, "test")
    ai.replies = ["Friday: rest. Saturday: rest. Sunday: rest."]
    ask(with_claude, "Plan my week")
    assert ai.requests[0][0] == "claude" and "salary" not in json.dumps(ai.requests[0][1])


def test_a_plan_keeps_its_jobs_and_loses_only_a_false_line(atom, ai):
    plan = "Friday 09:00: Booking the venue.\nI've scheduled your filming.\nSaturday 10:00: Sending the invites.\nSunday: free."
    ai.replies = [plan]
    events = ask(atom, "Plan my week, I am travelling on Monday")
    assert "redo" not in kinds(events)
    assert atom.store.messages()[-1]["text"] == plan.replace("I've scheduled your filming.\n", "")


def test_saying_the_plan_is_ready_is_not_a_plan(atom, ai):
    ai.replies = ["The plan is ready.", "Friday 09:00: film.\nSaturday: free."]
    ask(atom, "Plan my week, I am travelling on Monday")
    assert atom.store.messages()[-1]["text"].startswith("Friday") and "make_plan" not in json.dumps(ai.requests[0][1]["tools"])


@pytest.mark.parametrize("asked, hour, exactly", [
    ("Plan my week", 18, ("Friday 01 January, Saturday 02 January, Sunday 03 January, Monday 04 January, Tuesday 05 January, "
                         "Wednesday 06 January, Thursday 07 January")),
    ("Plan my Saturday", 9, "Saturday 02 January"), ("Plan Monday for me", 18, "Monday 04 January"),
    ("Help me plan tomorrow morning", 9, "Friday 01 January"), ("Plan my morning", 18, "Friday 01 January"),
    ("Plan my weekend", 9, "Saturday 02 January, Sunday 03 January"),
    ("Plan my evening", 18, "Thursday 31 December. Today, only the time after 18:35 is left"),
    ("Plan the rest of my day", 11, "Thursday 31 December. Today, only the time after 11:35 is left"),
    ("Plan my month", 18, "Friday 01 January to Saturday 30 January, week by week")])
def test_a_plan_is_given_the_right_dates(asked, hour, exactly):
    assert PLANS.search(asked)
    assert _plan_days(asked, time.mktime((2026, 12, 31, hour, 35, 0, 0, 0, -1))) == exactly


def test_next_week_is_the_whole_next_week():
    days = _plan_days("Plan next week", time.mktime((2026, 12, 31, 9, 0, 0, 0, 0, -1)))
    assert days.startswith("Monday 04 January") and days.endswith("Sunday 10 January")


@pytest.mark.parametrize("mess", [
    "Thinking Process:\n1. **Analyze the Request:** plan the week.", "Sure. " + "Wait, I'll use Ali. Okay, I'll use you. " * 40,
    "Friday: film the video.\n" * 12, "Start. " + "Wait, use Ali. Okay, use you. Okay, use you. " * 9])
def test_an_ai_that_loses_its_way_is_taken_back_and_tried_once_more(atom, ai, mess):
    ai.replies = [mess, "Four."]
    events = ask(atom, "What is two plus two?")
    assert "redo" in kinds(events) and atom.store.messages()[-1]["text"] == "Four."
    assert ai.requests[0][1]["max_tokens"] == 2_500
    ai.replies = [mess] * 2
    ask(atom, "What is two plus two?")
    assert "lost its thread" in atom.store.messages()[-1]["text"]
    assert not any("Wait" in m["text"] or "Analyze" in m["text"] for m in atom.store.messages())


@pytest.mark.parametrize("normal", [
    "".join(f"{day}\n09:00 Film the first scene\n12:00 Lunch and a short walk\n15:00 Edit what was filmed\n" for day in "MTWTFSS"),
    "".join(f"Day {n}\n- 3 sets of 10 push-ups every time\n" for n in range(1, 8)),
    "| Day | Job |\n| --- | --- |\n" + "|                    |                    |\n" * 12, "Name: ____________________\n" * 6])
def test_an_answer_that_repeats_for_a_reason_is_left_alone(normal):
    assert not any(lost(normal[:n]) for n in range(1, len(normal) + 1))


def test_a_plan_that_never_ends_is_tried_again(atom, ai):
    ai.replies = [" ".join(f"Friday {n}: call number {n}." for n in range(200)), "Friday 09:00: film.\nSaturday: free."]
    ask(atom, "Plan my week, I am travelling on Monday")
    assert atom.store.messages()[-1]["text"].startswith("Friday 09:00")


def test_a_very_long_answer_stops_and_says_so(atom, ai):
    ai.replies = [" ".join(f"Point number {n} is new." for n in range(700))]
    events = ask(atom, "Tell me a long story")
    assert "too long" in next(e for e in events if e["type"] == "error")["text"]


@pytest.mark.parametrize("asked, who", [
    ("Remember to call mum about the video ideas", "local"), ("What's on my list?", "local"), ("Good morning", "local"), ("hi", "local"),
    ("Remind me to write the report on Friday", "local"), ("Make a packing list for Goa and save it", "local"),
    ("Which seat should I book?", "local"), ("Plan my week", "claude"), ("Explain how compound interest works", "claude"),
    ("Ask Claude what the time is in Tokyo", "claude"),
    ("Add a full marketing plan for my channel", "claude"), ("Read hill.md and rewrite it as a client proposal", "claude"),
    ("Show me how to grow my channel", "claude"), ("List ten video ideas about travel", "claude"), ("Help me film a better intro", "claude"),
    ("What is on my calendar and how should I reschedule it", "claude"), ("Give me ideas for morning videos", "claude"),
    ("Open plan.md", "local"), ("Add write the proposal to my list", "local"), ("Should I quit my job?", "claude"), ("word " * 41, "claude")])
def test_small_things_are_free_and_claude_gets_the_work_that_needs_it(with_claude, ai, asked, who):
    with_claude.memory.add("I like window seats.", "fact", "test")
    with_claude.memory.add("I like to film in the morning.", "fact", "test")
    ai.replies = ["Friday: film. Saturday: rest."]
    ask(with_claude, asked)
    assert [kind for kind, _ in ai.requests] == [who]


def test_a_follow_up_stays_with_claude(with_claude, ai):
    ai.replies = ["Tides follow the moon.", "Moon."]
    ask(with_claude, "Explain tides")
    ask(with_claude, "Make it shorter")
    assert [kind for kind, _ in ai.requests] == ["claude", "claude"]


def test_claude_steps_in_when_the_mac_has_no_ai(with_claude, ai, settings):
    settings.update({"local": {"url": "http://127.0.0.1:9/v1"}})
    ai.replies = ["Hello."]
    events = ask(with_claude, "hi")
    assert said(events) == "Hello." and "asking Claude" in next(e for e in events if e["type"] == "note")["text"]


def test_something_small_and_private_needs_no_sharing_card(with_claude, ai):
    assert "held" not in kinds(ask(with_claude, "Remind me to renew my passport")) and {k for k, _ in ai.requests} == {"local"}


def test_claude_is_not_asked_over_and_over(with_claude, ai):
    ai.replies = ["Done, saved!"] * 5
    ask(with_claude, "Write a list and save it")
    assert len(ai.requests) == 2


def test_with_nothing_to_plan_atom_says_so_instead_of_making_something_up(atom, ai):
    answer = said(ask(atom, "Plan my week"))
    assert "your list is empty" in answer and "|" not in answer and not ai.requests
