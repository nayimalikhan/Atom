"""The private page: only this Mac's own browser gets in, and the page drives the whole flow."""

import json

import pytest
from starlette.testclient import TestClient

from atom.app import build_app

URL = "http://127.0.0.1:8765"


@pytest.fixture
def app(atom):
    return build_app(atom, token="t0ken", port=8765)


@pytest.fixture
def page(app):
    with TestClient(app, base_url=URL, headers={"origin": URL}) as client:
        client.get("/?t=t0ken")
        yield client


def events(response):
    return [json.loads(line) for line in response.text.splitlines()]


def test_strangers_are_turned_away(app):
    with TestClient(app, base_url=URL) as client:
        assert client.get("/").status_code == 403
        assert client.get("/?t=wrong").status_code == 403
        assert client.get("/api/state").status_code == 403


def test_another_website_cannot_drive_atom(page):
    assert page.post("/api/chat", json={"text": "hi"}, headers={"origin": "http://evil.example"}).status_code == 403
    assert page.get("/api/state", headers={"host": "evil.example"}).status_code == 403


def test_a_whole_conversation_through_the_page(page, ai, folder):
    (folder / "old.md").write_text("bye")
    assert "Atom" in page.get("/").text and all(
        page.get(f"/{name}.js").status_code == 200 for name in ("atom", "words", "call", "listen", "map"))
    ai.replies = [[("delete_file", {"name": "old.md"})], "Waiting for you."]
    card = next(e for e in events(page.post("/api/chat", json={"text": "delete old.md"})) if e["type"] == "approval")
    assert page.get("/api/state").json()["approvals"][0]["id"] == card["id"]
    out = events(page.post("/api/approve", json={"id": card["id"], "phrase": "Yes, I confirm"}))
    assert next(e for e in out if e["type"] == "action")["status"] == "done"
    assert not (folder / "old.md").exists()


def test_rejecting_from_the_page(page, ai, folder):
    (folder / "old.md").write_text("bye")
    ai.replies = [[("delete_file", {"name": "old.md"})], "Waiting."]
    card = next(e for e in events(page.post("/api/chat", json={"text": "delete"})) if e["type"] == "approval")
    page.post("/api/reject", json={"id": card["id"]})
    state = page.get("/api/state").json()
    assert state["approvals"] == [] and state["tasks"] == []
    assert (folder / "old.md").exists()


def test_the_key_is_stored_and_never_shown_again(page, keys):
    assert page.post("/api/settings", json={"key": "sk-ant-test-1234567890"}).status_code == 200
    assert keys.get() == "sk-ant-test-1234567890"
    state = page.get("/api/state").text
    assert "1234567890" not in state and page.get("/api/state").json()["claude"]["key"] is True


def test_settings_from_the_page_cannot_touch_the_rules(page, settings):
    page.post("/api/settings", json={"name": "Sam", "rules": {"files.save": "never"}, "monthly_usd": {"warn": 1, "stop": 2}})
    assert settings["name"] == "Sam" and settings["monthly_usd"]["stop"] == 2
    assert settings["rules"]["files.save"] == "tell"
    bad = page.post("/api/settings", json={"monthly_usd": {"warn": 9, "stop": 2}})
    assert bad.status_code == 400 and "warning" in bad.json()["error"]


def test_stop_and_resume(page, store):
    page.post("/api/stop", json={"on": True})
    assert "error" in [e["type"] for e in events(page.post("/api/chat", json={"text": "hi"}))]
    page.post("/api/stop", json={"on": False})
    assert "error" not in [e["type"] for e in events(page.post("/api/chat", json={"text": "hi"}))]


@pytest.mark.parametrize("body", [{}, {"text": 5}, {"text": ""}, {"text": "x" * 200_000}, [1]])
def test_odd_requests_get_a_clear_no(page, body):
    assert page.post("/api/chat", json=body).status_code == 400


def test_a_new_chat_hides_the_old_one_but_keeps_it_and_what_is_waiting(page, ai, folder, store):
    (folder / "old.md").write_text("bye")
    ai.replies = ["Hello."]
    page.post("/api/chat", json={"text": "delete old.md"})
    assert page.post("/api/new-chat", json={}).status_code == 200
    state = page.get("/api/state").json()
    assert state["messages"] == [] and len(state["approvals"]) == 1
    assert store.message(1)["text"] == "delete old.md"
    page.post("/api/chat", json={"text": "hello"})
    assert [m["text"] for m in page.get("/api/state").json()["messages"]] == ["hello", "Hello."]
    assert "delete old.md" not in json.dumps(ai.requests[-1])


class FakeEars:
    ready, size_mb = True, 460

    def __init__(self):
        self.heard = []

    def warm(self):
        pass

    def hear(self, sound):
        self.heard.append(sound)
        return "what is on my list"

    def install(self, progress):
        progress(50)
        self.ready = True


@pytest.fixture
def ears():
    return FakeEars()


@pytest.fixture
def talking(atom, ears):
    with TestClient(build_app(atom, "t0ken", ears=ears), base_url=URL, headers={"origin": URL}) as client:
        client.get("/?t=t0ken")
        yield client


def test_speech_becomes_clean_text_and_is_not_answered_yet(talking, ears, ai, store):
    out = talking.post("/api/hear", content=b"\x00\x01" * 8000)
    assert out.json() == {"text": "What is on my list"}
    assert ears.heard == [b"\x00\x01" * 8000]
    assert [kind for kind, _ in ai.requests] == ["local"] and store.messages() == []


def test_speech_is_refused_when_it_should_be(talking, ears, store):
    assert talking.post("/api/hear", content=b"\x00" * (32_000 * 301)).status_code == 400
    assert talking.post("/api/hear", content=b"\x00\x01", headers={"origin": "http://evil.example"}).status_code == 403
    store.set_stopped(True)
    assert talking.post("/api/hear", content=b"\x00\x01").status_code == 400
    store.set_stopped(False)
    ears.ready = False
    assert talking.post("/api/hear", content=b"\x00\x01").status_code == 400
    assert ears.heard == []


def test_the_speech_model_downloads_only_when_asked(talking, ears):
    ears.ready = False
    assert talking.get("/api/state").json()["speech"] == {"ready": False, "size_mb": 460}
    assert events(talking.post("/api/get-speech", json={}))[-1] == {"type": "ready"}
    assert talking.get("/api/state").json()["speech"]["ready"] is True


def test_the_owner_can_correct_and_forget_memories(page, atom):
    one = atom.memory.add("Likes tea", "fact", "test")
    page.post("/api/memory", json={"what": "correct", "id": one, "text": "Likes coffee"})
    [memory] = page.get("/api/state").json()["memories"]
    assert memory["text"] == "Likes coffee" and memory["source"] == "Corrected by you"
    page.post("/api/memory", json={"what": "forget", "id": memory["id"]})
    assert page.get("/api/state").json()["memories"] == []
    assert "no memory" in page.post("/api/memory", json={"what": "forget", "id": 99}).json()["error"]


def test_google_can_bring_the_owner_back_but_opens_nothing_else(app):
    with TestClient(app, base_url=URL) as client:
        back = client.get("/google/done?state=made-up&code=x")
        assert back.status_code == 200 and "Not connected" in back.text
        assert client.get("/api/state").status_code == 403


def test_connections_are_changed_only_from_the_page(page):
    links = page.get("/api/state").json()["links"]
    assert not links["google"]["files"] and not links["telegram"]["on"]
    assert "Desktop app" in page.post("/api/connect", json={"what": "google-file", "file": "{}"}).json()["error"]
    assert page.post("/api/connect", json={"what": "nonsense"}).status_code == 400
    page.post("/api/connect", json={"what": "reports", "morning": False, "evening": "20:00"})
    assert page.get("/api/state").json()["links"]["reports"]["evening"] == "20:00"
    assert page.post("/api/connect", json={"what": "reports", "evening": "soon"}).status_code >= 400


def test_the_gpt_key_is_tried_then_stored_and_never_shown_again(page, keys):
    for bad in ("sk-ant-test-12345678901234567", "sk-admin-12345678901234567", "hello", "sk-proj-wrong-1234567890123"):
        assert page.post("/api/settings", json={"gpt_key": bad}).status_code == 400
    assert keys.get("openai-api-key") is None
    assert page.post("/api/settings", json={"gpt_key": " sk-proj-test_1234567890123 "}).status_code == 200
    assert keys.get("openai-api-key") == "sk-proj-test_1234567890123"
    state = page.get("/api/state")
    assert "1234567890" not in state.text and state.json()["gpt"]["key"] is True and state.json()["claude"]["key"] is False
