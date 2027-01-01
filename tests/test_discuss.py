"""GPT and Claude work something out together, only when asked, and only as long as it helps."""

import asyncio
import json

import pytest

from atom import discuss
from tests.test_coordinator import ask, said

ASK = "Discuss with GPT and Claude how I should name my pottery channel"
GOAL = json.dumps({"goal": "Pick a name for the pottery channel", "good": "Short and easy to say"})
END = "**My recommendation:** Blue Kite.\n\n**Next step:** say it out loud."


def view(answer):
    return json.dumps({"answer": answer, "why": ["It is short."], "risk": "It may be taken."})


def reply(answer, agree=False, moved=True, differ="Short or clear?"):
    return json.dumps({"fails": f"{answer} is hard to spell.", "agree": agree, "moved": moved, "differ": "" if agree else differ, "answer": answer})


def script(ai, **lines):
    """The two speak at the same time, so each has its own list of lines."""
    original = ai._next

    async def following(request, kind):
        if not lines.get(kind):
            return await original(request, kind)
        ai.requests.append((kind, await request.json()))
        return lines[kind].pop(0)
    ai._next = following


def kinds(ai):
    return [k for k, _ in ai.requests]


@pytest.mark.parametrize("text", [ASK, "Have a discussion with Claude and GPT about my launch", "Let's ideate a channel name together with ChatGPT and Claude",
                                  "Can you ask both Claude and GPT to come up with a solution for my sleep?", "Get both of them to debate this",
                                  "What do Claude and GPT think about a podcast?"])
def test_plain_words_start_a_discussion(text):
    assert discuss.asked(text)


@pytest.mark.parametrize("text", ["What is the difference between Claude and GPT?", "How do Claude and GPT work together?", "Ask GPT to brainstorm names",
                                  "Discuss my launch", "I need to come up with gift ideas for both of them", "Let's discuss the two models of the camera",
                                  "Help me talk to both of them about the rent", "Write a post about how Claude and GPT work together", "Should I use Claude and GPT together?", "Don't discuss this with GPT and Claude",
                                  "Add discuss names with Claude and GPT to my list", "I had a discussion with Claude and GPT yesterday"])
def test_nothing_else_does(text):
    assert not discuss.asked(text)


def test_they_start_apart_meet_once_and_end_with_one_answer(with_both, ai, store):
    with_both.memory.add("I like short names for my channel", "fact", "test")
    with_both.memory.add("My passport name is on the pottery channel", "fact", "test")
    script(ai, local=['{}', GOAL], claude=[view("Blue Kite"), reply("Blue Kite", agree=True), END], gpt=[view("Red Pan"), reply("Blue Kite", agree=True)])
    events = ask(with_both, ASK)
    sent = {k: [b for kind, b in ai.requests if kind == k] for k in ("claude", "gpt")}
    first = json.dumps([sent["claude"][0]["messages"], sent["gpt"][0]["input"]])
    assert sorted(kinds(ai)) == ["claude"] * 3 + ["gpt"] * 2 + ["local"] * 2
    assert "Red Pan" not in json.dumps(sent["claude"][0]) and "Red Pan" in json.dumps(sent["claude"][1]["messages"][-1])
    assert "Pick a name for the pottery channel" in first and "I like short names" in first and "passport" not in json.dumps([r for r in ai.requests if r[0] != "local"])
    assert all(not b["tools"] for b in (*sent["claude"], *sent["gpt"])) and sent["claude"][0]["max_tokens"] == 4_000
    last = store.messages()[-1]
    assert last["text"].startswith(END) and "cost about $0.0" in last["text"] and last["brain"] == "both"
    talk = [(e["who"], e["text"]) for e in events if e["type"] == "talk"]
    assert talk == [("goal", "Pick a name for the pottery channel"), ("claude", "Blue Kite"), ("gpt", "Red Pan"), ("round", "They now agree on one plan.")]


def test_a_second_exchange_only_if_the_first_moved_something(with_both, ai):
    same = reply("Blue Kite", moved=False)
    script(ai, claude=[view("Blue Kite"), same, END], gpt=[view("Red Pan"), same])
    ask(with_both, ASK)
    assert kinds(ai).count("gpt") == 2
    ai.requests.clear()
    script(ai, claude=[view("Blue Kite"), reply("A"), reply("B"), END], gpt=[view("Red Pan"), reply("C"), reply("D")])
    ask(with_both, ASK)
    ending = [b for k, b in ai.requests if k == "claude"][-1]["messages"][-1]["content"]
    assert kinds(ai).count("gpt") == 3 and "Where they differed" in json.dumps(ending) and "Short or clear?" in json.dumps(ending)


def test_it_stays_inside_its_own_limit(with_both, ai, settings):
    settings.update({"discussion": {"usd": 0.14}})
    script(ai, claude=[view("Blue Kite"), END], gpt=[view("Red Pan")])
    answer = said(ask(with_both, ASK))
    assert kinds(ai).count("claude") == 2 and kinds(ai).count("gpt") == 1 and "Blue Kite" in answer
    settings.update({"discussion": {"usd": 0.001}})
    ai.requests.clear()
    assert "no discussion" in str(ask(with_both, ASK)) and set(kinds(ai)) == {"local"}


def test_if_one_cannot_join_the_answer_says_so(with_both, ai):
    script(ai, claude=[view("Blue Kite"), END], gpt=[500])
    answer = said(ask(with_both, ASK))
    assert "Blue Kite" in answer and "GPT couldn't join" in answer


def test_if_nobody_can_finish_both_views_are_shown(with_both, ai):
    agreed = reply("Kite", agree=True)
    script(ai, claude=[view("Blue Kite"), agreed, 400], gpt=[view("Red Pan"), agreed, 400])
    answer = said(ask(with_both, ASK))
    assert "**Claude:** Kite" in answer and "**GPT:** Kite" in answer


def test_a_line_that_claims_something_was_done_is_left_out(with_both, ai):
    agreed = reply("Kite", agree=True)
    script(ai, claude=[view("Kite"), agreed, "**My recommendation:** Kite.\nI've sent the email to the designer.\n**Next step:** sleep on it."], gpt=[view("Pan"), agreed])
    answer = said(ask(with_both, ASK))
    assert "sent the email" not in answer and "sleep on it" in answer


def test_the_owner_can_step_in(with_both, ai):
    assert "just finished" in with_both.step_in("Make it funny")
    agreed = reply("Kite", agree=True)
    script(ai, claude=[view("Kite"), agreed, END], gpt=[view("Pan"), agreed])

    async def talk():
        seen = []
        async for event in with_both.ask(ASK):
            seen.append(event)
            if event.get("who") == "gpt":
                assert "private" in with_both.step_in("My passport says otherwise") and not with_both.step_in("It must be funny")
        return seen
    import asyncio
    asyncio.run(talk())
    replies = [b for k, b in ai.requests if k == "gpt"][1]
    assert "It must be funny" in json.dumps(replies) and "passport" not in json.dumps([r for r in ai.requests if r[0] != "local"])


def test_it_needs_both_keys_and_something_to_discuss(with_claude, with_both, ai, keys):
    assert "Tell me the goal" in said(ask(with_both, "Have a discussion with GPT and Claude"))
    keys.drop("openai-api-key")
    assert "GPT has no key" in said(ask(with_both, ASK)) and not ai.requests


def test_a_private_subject_needs_a_yes_for_both_and_the_lock_wins(with_both, ai):
    private = "Discuss with GPT and Claude how I should handle my income tax"
    events = ask(with_both, private)
    card = next(e for e in events if e["type"] == "held")
    assert card["to"] == "Claude and GPT" and set(kinds(ai)) == {"local"}
    agreed = reply("File early", agree=True)
    script(ai, claude=[view("File early"), agreed, END], gpt=[view("File early"), agreed])
    ask(with_both, None, share=card["id"])
    assert kinds(ai).count("gpt") == 2 and with_both.store.messages()[-1]["private"]
    ai.requests.clear()
    ask(with_both, ASK, choice="local")
    assert set(kinds(ai)) == {"local"}


def test_this_brings_the_last_answers_along(with_both, ai):
    ai.replies = ["Call it Blue Kite, maybe."]
    ask(with_both, "Brainstorm a name")
    agreed = reply("Kite", agree=True)
    script(ai, claude=[view("Kite"), agreed, END], gpt=[view("Pan"), agreed])
    ask(with_both, "Discuss this with GPT and Claude")
    assert "Blue Kite, maybe" in json.dumps(next(b for k, b in ai.requests if k == "claude"))


@pytest.mark.parametrize(("asked", "plain"), [
    ("Discuss with GPT and Claude how I should price my course", "How I should price my course"),
    ("Get GPT and Claude to discuss whether I should film in the morning or the evening", "Whether I should film in the morning or the evening"),
    ("Discuss with Claude and GPT which AI model I should buy a course about", "Which AI model I should buy a course about")])
def test_a_goal_about_the_ais_is_replaced_by_the_owners_own_words(atom, ai, asked, plain):
    for reply_, goal, good in (('{"goal": "Compare GPT and Claude on filming times", "good": "one line: what a good answer must have"}', plain, ""),
                             ('{"goal": "Decide which laptop to buy", "good": ""}' if "buy" not in asked else '{"goal": "", "good": ""}', plain, ""),
                             (json.dumps({"goal": f"Decide {plain}", "good": "It names one and says why"}), f"Decide {plain}", "It names one and says why")):
        ai.replies = [reply_]
        talk = discuss.Discussion(atom, asked, [])
        asyncio.run(talk.set_goal())
        if "AI model" not in asked or good:
            assert (talk.goal, talk.good) == (goal, good)


# What Atom asks before it spends anything

GROW = "Discuss with GPT and Claude how I should grow my YouTube channels"


def needs(**found):
    return json.dumps({"target": "", "by": "", "limits": "", "ask": "", **found})


def test_a_missing_target_is_asked_for_before_anything_is_spent(with_both, ai, store):
    ai.replies = [needs(ask="Which channel matters most to you?")]
    first = said(ask(with_both, GROW))
    assert discuss.TARGET in first and discuss.TODAY in first and "Which channel" not in first and kinds(ai) == ["local"]
    agreed = reply("One series", agree=True)
    ai.requests.clear()
    script(ai, local=[needs(target="10k subscribers", by="June", limits="5 hours a week", ask="Anything else?"), json.dumps({"goal": "Grow the YouTube channels", "good": "x"})],
           claude=[view("One series"), agreed, END], gpt=[view("Many"), agreed])
    answer = "10k subscribers by June. n8n makes the videos and I have 5 hours a week"
    events = ask(with_both, answer)
    goal = next(e for e in events if e.get("who") == "goal")
    assert (goal["target"], goal["by"], goal["limits"]) == ("10k subscribers", "June", "5 hours a week")
    sent = json.dumps(next(b for k, b in ai.requests if k == "gpt"))
    assert "n8n makes the videos" in sent and "Target: 10k subscribers" in sent and "grow my YouTube channels" in sent
    kept = [m["text"] for m in with_both.memory.all()]
    assert len(kept) == 1 and "n8n makes the videos" in kept[0] and "remember" in store.messages()[-1]["record"]
    # The next one on the same subject starts with the answer, and asks nothing again.
    ai.requests.clear()
    script(ai, claude=[view("One series"), agreed, END], gpt=[view("Many"), agreed])
    events = ask(with_both, GROW)
    assert "n8n makes the videos" in str(next(e for e in events if e.get("who") == "goal")["facts"])


def test_go_ahead_starts_with_what_is_known_and_saves_nothing(with_both, ai):
    ask(with_both, GROW)
    agreed = reply("One", agree=True)
    script(ai, claude=[view("One"), agreed, END], gpt=[view("Two"), agreed])
    assert "My recommendation" in said(ask(with_both, "Go ahead")) and not with_both.memory.all()


@pytest.mark.parametrize("later", ["I love football", "Go ahead"])
def test_after_other_talk_nothing_starts_a_paid_discussion_by_surprise(with_both, ai, later):
    ask(with_both, GROW)
    ask(with_both, "What is on my list?")
    ask(with_both, later, choice="local")
    ask(with_both, later)
    assert not with_both.before_talk and all("working discussion" not in json.dumps(r) for _, r in ai.requests)


def test_an_answer_can_be_private_or_end_it(with_both, ai):
    ask(with_both, GROW)
    assert "looks private" in said(ask(with_both, "My salary is the limit")) and with_both.before_talk
    assert said(ask(with_both, "Never mind")) == "Okay, no discussion." and not with_both.before_talk and "gpt" not in kinds(ai)


def test_a_choice_gets_at_most_the_one_question_that_fits(with_both, ai):
    ai.replies = [needs(ask="Who watches it?")]
    first = said(ask(with_both, ASK))
    assert "one quick question" in first and "Who watches it?" in first and discuss.TARGET not in first
    with_both.before_talk = None
    ai.replies = [needs(ask="Which of Claude and GPT do you prefer?")]
    assert "quick question" not in said(ask(with_both, ASK))


def test_a_target_the_owner_never_named_is_dropped(atom, ai):
    ai.replies = [needs(target="100k subscribers", by="December", limits="5 hours")]
    talk = discuss.Discussion(atom, "How do I grow by December", [])
    asyncio.run(talk.questions())
    assert (talk.target, talk.by, talk.limits) == ("", "December", "")


def test_agreeing_counts_only_after_looking_for_what_is_wrong(with_both, ai):
    lazy = json.dumps({"fails": "", "agree": True, "moved": True, "differ": "", "answer": "Kite"})
    script(ai, claude=[view("Kite"), lazy, reply("Kite", agree=True), END], gpt=[view("Pan"), lazy, reply("Kite", agree=True)])
    rounds = [e for e in ask(with_both, ASK) if e.get("who") == "round"]
    assert [r["number"] for r in rounds] == [1, 2] and "Claude on GPT’s plan: Kite is hard to spell." in rounds[1]["doubts"]
    assert "GPT: Kite is hard to spell." in json.dumps([b for k, b in ai.requests if k == "claude"][-1]["messages"][-1])


def test_a_difference_says_whose_it_is(with_both, ai):
    script(ai, claude=[view("A"), reply("A", moved=False, differ="One channel first."), END], gpt=[view("B"), reply("B", moved=False, differ="Every channel at once.")])
    last = [e for e in ask(with_both, ASK) if e.get("who") == "round"][-1]
    assert last["text"] == "Still open. Claude: One channel first. GPT: Every channel at once."


def test_what_is_plainly_written_is_never_asked_for(atom):
    talk = discuss.Discussion(atom, "how I can grow my newsletter to 2,000 readers by March with 3 hours a week", [])
    assert asyncio.run(talk.questions()) == [] and (talk.by, talk.limits) == ("March", "3 hours a week")
    camera = discuss.Discussion(atom, "which camera I should buy for under $600", [])
    assert asyncio.run(camera.questions()) == [] and camera.limits == "under $600"
    vague = discuss.Discussion(atom, "how I can earn more with 3 hours a week", [])
    assert asyncio.run(vague.questions()) == [discuss.TARGET]


@pytest.mark.parametrize("asked, facts, answer, found, want", [  # what the AI on the Mac really gave back
    ("how I should grow my YouTube channels", [], "10k subscribers on the main one by June. n8n makes the videos, 5 hours a week",
     {"target": "grow my YouTube channels", "by": "10k subscribers on the main one by June", "limits": "10k subscribers on the main one, 5 hours a week"}, ("", "June", "5 hours a week")),
    ("how I should grow my YouTube channels", [], "10k subscribers on the main one by June", {"target": "10k subscribers on the main one", "by": "June", "limits": "10k subscribers"},
     ("10k subscribers on the main one", "June", "")),
    ("how I should learn Spanish", ["For “Learn Spanish”: to chat on a trip in May, 20 minutes a day."], "", {"target": "Learn Spanish", "by": "chat on a trip"}, ("", "in May", "20 minutes a day")),
    ("which camera I should buy for under $600", [], "", {"target": "which camera"}, ("", "", "under $600")),
])
def test_each_thing_the_owner_named_lands_in_its_own_place(atom, ai, asked, facts, answer, found, want):
    ai.replies = [needs(**found)]
    talk = discuss.Discussion(atom, f"Discuss with GPT and Claude {asked}", facts, answer=answer)
    asyncio.run(talk.questions())
    assert (talk.target, talk.by, talk.limits) == want


def test_a_question_that_sounds_like_a_form_is_not_asked(atom, ai):
    ai.replies = [needs(ask="What are your specific constraints or preferences regarding filming?")]
    assert asyncio.run(discuss.Discussion(atom, "Discuss with GPT and Claude whether I should film in the morning", []).questions()) == []


def test_how_the_owner_chooses_goes_along_but_is_not_obeyed_blindly(with_both, ai):
    from types import SimpleNamespace
    with_both.traits = SimpleNamespace(confirmed=lambda text: ["You usually pick the simple way."])
    agreed = reply("Kite", agree=True)
    script(ai, claude=[view("Kite"), agreed, END], gpt=[view("Pan"), agreed])
    ask(with_both, ASK)
    sent = json.dumps(next(b for k, b in ai.requests if k == "claude"))
    assert "You usually pick the simple way." in sent and "would hurt the goal, say so plainly" in sent
