"""The night shift: what starts it, who does which step, what it may spend, and when it has to stop."""

import asyncio
import json
import time
from datetime import datetime, timedelta

import pytest

from atom import night as night_file
from atom.night import _pieces, wanted
from atom.tools import ToolError

GOOD = '{"ok": true, "problems": []}'


def step(title="Part", do="Write about the topic in 100 words.", files=(), uses=(), need="mac", keep=True):
    return {"title": title, "do": do, "files": list(files), "uses": list(uses), "need": need, "keep": keep}


def plan(*steps, title="Ten video scripts"):
    return json.dumps({"title": title, "guesses": ["English only."], "steps": list(steps)})


def review(**more):
    return json.dumps({"summary": "The scripts are ready.", "fixes": [], "check": [], "next": [], **more})


def words(about):
    return f"Here is a finished piece of text about {about} that says what it should."


@pytest.fixture
def night(atom):
    shift = atom.night
    shift.clock = datetime.now().replace(hour=23, minute=30, second=0, microsecond=0)
    shift.now = lambda: shift.clock
    shift.power, shift.squeezed, shift.held, shift.said = lambda: True, lambda: False, [], []
    shift.keep = shift.held.append

    async def tell(text):
        shift.said.append(text)
    shift.tell = tell
    return shift


def tick(night, times=1):
    async def go():
        for _ in range(times):
            night._again = 0.0
            await night.tick()
    asyncio.run(go())


def sent(ai, kind):
    return [body for k, body in ai.requests if k == kind]


@pytest.mark.parametrize(("said", "job"), [
    ("Turn ideas.md into ten video scripts overnight", "Turn ideas.md into ten video scripts"),
    ("Tonight: sort my notes into a course outline", "Sort my notes into a course outline"),
    ("Can you write the launch plan while I sleep?", "Write the launch plan"),
    ("Atom, please write three blog drafts by morning.", "Write three blog drafts"),
    ("Work on this overnight: compare the three course ideas", "Compare the three course ideas"),
])
def test_a_night_job_is_understood(said, job):
    assert wanted(said).rstrip(".?") == job or job in wanted(said)


@pytest.mark.parametrize("said", [
    "What did you do overnight?", "Write an email about overnight shipping", "I slept badly overnight", "Remind me to call home by morning",
    "How did the night shift go?", "Plan my evening tonight", "Tonight, what should I cook?", "I finished the report before morning",
    "Write a poem about the night shift workers"])
def test_other_talk_about_the_night_is_not_a_job(said):
    assert wanted(said) is None


def test_a_whole_night(with_claude, night, ai, folder, store):
    (folder / "ideas.md").write_text("Idea one: why the sky is blue.")
    ai.replies = [plan(step("Hook", files=["ideas.md", "made-up.md"]), step("Script", uses=[1, 7]), step("Plan", need="claude")),
                  words("hooks"), GOOD, words("scripts"), GOOD, words("strategy"), review(next=["Record the first one."])]
    job = night.add("Turn ideas.md into scripts")
    tick(night)
    done = night.job(job)
    assert done["status"] == "done", done["note"]
    assert [s["by"] for s in done["plan"]["steps"]] == ["local", "local", "claude"]
    asked = sent(ai, "local")[0]["messages"][1]["content"]
    assert "sky is blue" in asked and "made-up" not in asked
    assert "about hooks" in sent(ai, "local")[2]["messages"][1]["content"]
    saved = folder / done["plan"]["report"]["file"]
    assert saved.parent.name == "Night shift" and "## Hook" in saved.read_text() and "about strategy" in saved.read_text()
    assert night.held == ["Night shift: “Ten video scripts” is done. Open Night Shift to read it."] and night.said == []
    assert all("tools" not in body or not body["tools"] for _, body in ai.requests)  # no AI can act at night


def test_it_waits_for_the_night_the_owner_and_the_charger(night, ai, store):
    night.clock = night.clock.replace(hour=15)
    ai.replies = [plan(step())]
    job = night.add("Write something long for me")
    tick(night, 2)
    assert night.job(job)["status"] == "ready" and "23:00" in night.job(job)["note"] and len(ai.requests) == 1
    night.clock = night.clock.replace(hour=23)
    store.add_message("user", "one more thing")
    store.db.execute("UPDATE messages SET at=?", (night.clock.timestamp() - 60,))
    tick(night)
    assert "still using me" in night.job(job)["note"]
    night.clock += timedelta(minutes=15)
    night.power = lambda: False
    tick(night)
    assert "plugged in" in night.job(job)["note"] and len(ai.requests) == 1
    night.power = lambda: True
    ai.replies = [words("it"), GOOD]
    tick(night)
    assert night.job(job)["status"] == "done"


def test_start_now_works_by_day_and_tells_the_owner(night, ai):
    night.clock = night.clock.replace(hour=15)
    ai.replies = [plan(step()), words("it"), GOOD]
    job = night.add("Write something long for me")
    asyncio.run(night.plan(job))
    assert night.begin_now(job)
    tick(night)
    assert night.job(job)["status"] == "done" and len(night.said) == 1 and night.held == []


def test_a_private_job_never_reaches_a_cloud_ai(with_claude, night, ai):
    ai.replies = [plan(step(need="claude")), words("it"), '{"ok": false, "problems": ["Too thin."]}', words("it"), '{"ok": false, "problems": ["Too thin."]}']
    job = night.add("Write up my blood test notes for the year")
    tick(night)
    done = night.job(job)
    assert done["status"] == "done" and sent(ai, "claude") == [] and done["plan"]["steps"][0]["flag"] == "Too thin."
    assert "blood" not in night.held[0] and done["plan"]["title"] not in night.held[0]


def test_private_files_and_what_comes_from_them_stay_on_the_mac(with_claude, night, ai, folder):
    (folder / "money.md").write_text("My salary is 100 a month.")
    ai.replies = [plan(step("Notes", files=["money.md"], need="claude"), step("Advice", uses=[1], need="claude"), step("Other")),
                  words("earnings"), GOOD, words("saving"), GOOD, words("parks"), GOOD, review()]
    job = night.add("Make a guide from my notes")
    tick(night)
    assert night.job(job)["status"] == "done"
    cloud = json.dumps(sent(ai, "claude"))
    assert len(sent(ai, "claude")) == 2 and "about parks" in cloud
    assert "salary" not in cloud and "about earnings" not in cloud and "about saving" not in cloud


def test_a_step_that_fails_twice_gets_help(with_claude, night, ai):
    bad = '{"ok": false, "problems": ["It leaves out the ending."]}'
    ai.replies = [plan(step()), words("one"), bad, words("two"), bad, words("three"), review()]
    job = night.add("Write something long for me")
    tick(night)
    only = night.job(job)["plan"]["steps"][0]
    assert only["by"] == "claude" and "about three" in only["text"] and not only["flag"]
    assert "leaves out the ending" in sent(ai, "local")[2]["messages"][1]["content"]


def test_the_nightly_limit_holds(with_claude, night, ai, settings):
    settings.update({"night": {"usd": 0.08}})
    ai.replies = [plan(step("A", need="claude"), step("B"), step("C")), words("a"), words("b"), GOOD, words("c"), GOOD]
    job = night.add("Write something long for me")
    with_claude.store.db.execute("INSERT INTO spending (at, month, model, usd, night) VALUES (?,?,?,?,1)", (night.clock.timestamp(), time.strftime("%Y-%m"), "x", 0.07))
    ai.replies = [plan(step("A", need="claude")), words("a"), GOOD]
    tick(night)
    done = night.job(job)
    assert done["status"] == "done" and sent(ai, "claude") == [] and "Tonight's limit" in done["plan"]["report"]["held"][0]


def test_what_it_spends_counts_for_the_month_too(with_claude, night, ai):
    ai.replies = [plan(step()), words("it"), GOOD, review()]
    night.add("Write something long for me")
    night.clock = datetime.now()
    night.settings.update({"night": {"hours": [(datetime.now().hour) % 24, (datetime.now().hour + 2) % 24]}})
    tick(night)
    assert 0 < night.spending.used_tonight() == pytest.approx(with_claude.spending.month_total())


def test_claude_and_gpt_check_each_other_and_the_writer_makes_the_change(with_both, night, ai):
    fix = review(fixes=[{"step": 1, "problem": "Say who it is for."}, {"step": 3, "problem": "Not mine to change."}])
    ai.replies = [plan(step("Build", need="claude"), step("Feel", need="gpt"), step("C"), step("D"), step("E"), step("F")),
                  words("build"), words("feel"), *[words("rest"), GOOD] * 4, review(), fix, words("better build")]
    job = night.add("Write the code guide for my app")
    tick(night)
    done = night.job(job)
    assert [kind for kind, _ in ai.requests if kind != "local"] == ["claude", "claude", "gpt", "claude", "gpt", "claude"]
    assert "better build" in done["plan"]["steps"][0]["text"] and done["plan"]["report"]["fixed"] == 1
    assert [s["by"] for s in done["plan"]["steps"]][:3] == ["claude", "gpt", "local"] and done["plan"]["report"]["reviewed"] == ["claude", "gpt"]
    read_by_gpt = json.dumps(sent(ai, "gpt")[1])
    assert "about build" in read_by_gpt and "about feel" not in read_by_gpt and "Say who it is for" in json.dumps(sent(ai, "claude")[-1])


def test_gpt_leads_what_is_about_the_owner(with_both, night, ai):
    ai.replies = [plan(step()), words("it"), GOOD, review()]
    job = night.add("Write me a guide to my own life goals and how I feel about them")
    tick(night)
    assert night.job(job)["status"] == "done" and [kind for kind, _ in ai.requests] == ["gpt", "local", "local", "gpt"]


def test_a_restart_goes_on_from_the_same_step(atom, night, ai):
    ai.replies = [plan(step("A"), step("B")), words("a"), GOOD, 500, 500]
    job = night.add("Write something long for me")

    async def cut_off():
        asyncio.get_running_loop().call_later(0.4, night.halt)
        ai.replies[3:] = ["slow"]
        await night.tick()
    asyncio.run(cut_off())
    half = night.job(job)
    assert half["status"] == "ready" and [s["by"] for s in half["plan"]["steps"]] == ["local", ""]
    ai.replies, before = [words("b"), GOOD], len(ai.requests)
    tick(night)
    assert night.job(job)["status"] == "done" and len(ai.requests) == before + 2


def test_the_stop_switch_and_the_owner_come_first(atom, night, ai):
    ai.replies = [plan(step()), "slow"]
    job = night.add("Write something long for me")

    async def stop():
        asyncio.get_running_loop().call_later(0.4, atom.stop)
        await night.tick()
        await night.tick()
    began = time.monotonic()
    asyncio.run(stop())
    assert time.monotonic() - began < 5 and night.job(job)["status"] == "ready" and night.doing() is None


def test_a_cancelled_job_stays_cancelled(atom, night, ai):
    ai.replies = [plan(step()), "slow"]
    job = night.add("Write something long for me")

    async def cancel():
        asyncio.get_running_loop().call_later(0.4, night.cancel, job)
        await night.tick()
        await night.tick()
    asyncio.run(cancel())
    assert night.job(job)["status"] == "cancelled" and night.look() == [] and len(ai.requests) == 2


def test_a_long_file_is_read_piece_by_piece(night, ai, folder):
    text = "\n\n".join(f"Paragraph {n} " + "word " * 60 for n in range(60))
    (folder / "long.md").write_text(text)
    pieces = len(_pieces(text, night_file.CHUNK))
    assert pieces > 2 and "".join(_pieces(text, night_file.CHUNK)).replace("\n", "") == text.replace("\n", "")
    ai.replies = [plan(step(files=["long.md"])), *[f"Note {n}" for n in range(pieces)], words("it"), GOOD]
    job = night.add("Sum up long.md for me")
    tick(night)
    assert night.job(job)["status"] == "done"
    written = sent(ai, "local")[1 + pieces]["messages"][1]["content"]
    assert all(f"Note {n}" in written for n in range(pieces)) and len(written) < 12_000


def test_no_ai_means_it_waits_and_says_so(night, ai, atom, monkeypatch, tmp_path):
    ai.replies = [plan(step())]
    job = night.add("Write something long for me")
    asyncio.run(night.plan(job))
    ai.models = []
    atom.settings.update({"local": {"url": "http://127.0.0.1:9/v1"}})
    monkeypatch.setattr(type(atom.local), "STARTER", tmp_path / "none")
    tick(night)
    assert night.job(job)["status"] == "ready" and "can't reach a local AI" in night.job(job)["note"]
    night.clock = (night.clock + timedelta(days=1)).replace(hour=9)
    tick(night, 2)
    assert len(night.held) == 1 and "0 of 1 steps" in night.held[0]


def test_an_unusable_plan_still_becomes_work(night, ai):
    ai.replies = ["I would love to help!", words("it"), GOOD]
    job = night.add("Write something long for me")
    tick(night)
    assert night.job(job)["status"] == "done" and len(night.job(job)["plan"]["steps"]) == 1


def test_an_older_file_is_never_replaced(night, ai, folder):
    for _ in range(2):
        ai.replies = [plan(step()), words("it"), GOOD]
        night.add("Write something long for me")
        tick(night)
    assert len(list((folder / "Night shift").iterdir())) == 2


def test_handed_over_in_chat(atom, night, ai, store):
    ai.replies = [plan(step("First"), step("Second"))]

    async def ask():
        return [e async for e in atom.ask("Write a long guide to gardening overnight")]
    out = "".join(e["text"] for e in asyncio.run(ask()) if e["type"] == "text")
    assert "1. First" in out and "2. Second" in out and "plugged in" in out
    assert len(night.look()) == 1 and store.messages()[-1]["text"] == out


def test_the_page_can_hand_over_start_and_clear_a_job(atom, night, ai):
    from starlette.testclient import TestClient

    from atom.app import build_app
    url = "http://127.0.0.1:8765"
    with TestClient(build_app(atom, token="t", port=8765), base_url=url, headers={"origin": url}) as page:
        page.get("/?t=t")
        assert page.get("/night.js").status_code == 200
        assert page.post("/api/night", json={"what": "add", "text": "hm"}).status_code == 400
        assert page.post("/api/night", json={"what": "now", "id": "nope"}).status_code == 400
        page.post("/api/night", json={"what": "add", "text": "Write something long for me", "private": True})
        job = page.get("/api/night").json()["jobs"][0]
        assert job["status"] == "new" and job["private"]
        assert page.post("/api/night", json={"what": "now", "id": job["id"]}).status_code == 200
        ai.replies = [plan(step()), words("it"), GOOD]
        tick(night)
        assert "about it" in page.get("/api/night", params={"id": job["id"]}).json()["parts"][0]["text"]
        page.post("/api/night", json={"what": "cancel", "id": job["id"]})
        assert page.get("/api/night").json()["jobs"] == [] and len(page.get("/api/night").json()["earlier"]) == 1
        assert page.post("/api/night", json={"what": "forget", "id": job["id"]}).status_code == 200
        assert page.get("/api/night").json()["earlier"] == []
        assert page.post("/api/night", json={"what": "hours", "hours": [22, 6], "usd": 0.5}).status_code == 200
        assert atom.settings["night"] == {"hours": [22, 6], "usd": 0.5}
        assert page.post("/api/night", json={"what": "hours", "hours": [22, 22], "usd": 0.5}).status_code == 400


def rows(job):
    return [{"was": n, "title": s["title"], "do": s["do"], "need": s["need"]} for n, s in enumerate(job["plan"]["steps"])]


def test_pausing_keeps_what_is_done_and_waits_for_the_owner(night, ai):
    ai.replies = [plan(step("A"), step("B")), words("a"), GOOD, "slow"]
    job = night.add("Write something long for me")

    async def pause():
        asyncio.get_running_loop().call_later(0.5, night.pause, job)
        await night.tick()
        await night.tick()
    asyncio.run(pause())
    half = night.job(job)
    assert half["status"] == "paused" and [s["by"] for s in half["plan"]["steps"]] == ["local", ""] and len(ai.requests) == 4
    assert night.carry_on(job) and not night.carry_on(job)
    ai.replies = [words("b"), GOOD]
    tick(night)
    assert night.job(job)["status"] == "done"


def test_the_owner_changes_the_plan(night, ai, folder):
    (folder / "facts.md").write_text("The launch is in May.")
    ai.replies = [plan(step("A"), step("B", uses=[1]), step("C"), step("D", uses=[3])), *[words(w) if n % 2 == 0 else GOOD for w in "abcd" for n in range(2)]]
    job = night.add("Write something long for me")
    asyncio.run(night.plan(job))
    night.pause(job)
    done = night.job(job)
    for s in done["plan"]["steps"]:
        s.update(text=words(s["title"]), by="local")
    night.store.db.execute("UPDATE night SET plan=? WHERE id=?", (json.dumps(done["plan"]), job))
    mine = rows(night.job(job))
    mine[0]["do"] = "Write a new beginning with facts.md."
    mine = [mine[2], mine[0], mine[1], mine[3], {"was": None, "title": "", "do": "Sum up step 1 in one line.", "need": "mac"}]
    night.edit(job, mine)
    after = night.job(job)["plan"]["steps"]
    assert [s["title"] for s in after] == ["C", "A", "B", "D", "Sum up step 1 in one"]
    assert [bool(s["by"]) for s in after] == [True, False, False, True, False]  # B was built on A, which changed
    assert after[1]["files"] == ["facts.md"] and after[2]["uses"] == [1] and after[3]["uses"] == [0] and after[4]["uses"] == [0]
    for bad in ([], [{"was": 0, "do": " "}], "no", [{"do": "x"}] * 17):
        with pytest.raises(ToolError):
            night.edit(job, bad)


def test_a_plan_cannot_change_under_running_work(night, ai):
    ai.replies = [plan(step())]
    job = night.add("Write something long for me")
    asyncio.run(night.plan(job))
    night.store.db.execute("UPDATE night SET status='working'")
    with pytest.raises(ToolError, match="Pause"):
        night.edit(job, rows(night.job(job)))


def test_a_change_after_reading_goes_to_whoever_wrote_it(with_both, night, ai, folder):
    ai.replies = [plan(step("A", need="claude"), step("B")), words("a"), words("b"), GOOD, review(), review()]
    job = night.add("Write the code guide for my app")
    tick(night)
    assert night.job(job)["status"] == "done"
    before = len(ai.requests)
    night.clock = night.clock.replace(hour=15)  # by day too, because the owner asked
    night.ask_for_change(job, 0, "Make it shorter")
    ai.replies = [words("less")]
    tick(night)
    after = night.job(job)
    assert after["status"] == "done" and [k for k, _ in ai.requests[before:]] == ["claude"]
    assert "about less" in after["plan"]["steps"][0]["text"] and "about b" in after["plan"]["steps"][1]["text"]
    assert len(list((folder / "Night shift").iterdir())) == 2
    night.ask_for_change(job, 0, "Mention my salary of 100")  # private words stay on this Mac, so this AI does it
    ai.replies, before = [words("pay"), GOOD], len(ai.requests)
    tick(night)
    assert [k for k, _ in ai.requests[before:]] == ["local", "local"] and night.job(job)["status"] == "done"


def test_asking_how_the_night_went_needs_no_ai(atom, night, ai):
    async def ask(text):
        return "".join([e["text"] async for e in atom.ask(text) if e["type"] == "text"])
    assert "nothing on the night shift" in asyncio.run(ask("How did the night shift go?"))
    ai.replies = [plan(step()), words("it"), GOOD]
    night.add("Write something long for me")
    tick(night)
    before = len(ai.requests)
    assert "“Ten video scripts” is done" in asyncio.run(ask("What did you do overnight?")) and len(ai.requests) == before
    assert night.answer("How did the night go for the team in the final?") is None
