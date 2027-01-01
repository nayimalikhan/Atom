import asyncio
import hashlib
import secrets
import socket
import ssl

import httpx
import pytest

from atom.app import build_app
from atom.links import Links
from atom.tablet import MAY_POST, Tablets, proof, stretch


@pytest.fixture
def links(atom, settings, keys):
    links = Links(settings, keys)
    links.attach(atom, None)
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        links.tablets.port = free.getsockname()[1]
    return links


class Mac:
    """A running Atom, reached the way a tablet reaches it."""

    def __init__(self, atom, links):
        self.tablets, self.url = links.tablets, f"https://127.0.0.1:{links.tablets.port}"
        self.app = build_app(atom, "t0ken", 8765, links=links)

    async def __aenter__(self):
        self.job = asyncio.create_task(self.tablets.run(self.app, "t0ken", 8765))
        self.web = httpx.AsyncClient(verify=False, base_url=self.url, trust_env=False, headers={"origin": self.url}, timeout=15)
        return self

    async def __aexit__(self, *_):
        await self.web.aclose()
        self.job.cancel()
        await asyncio.gather(self.job, return_exceptions=True)

    async def change(self, what, **given):
        await asyncio.to_thread(self.tablets.change, what, given)
        await asyncio.sleep(0.4)

    def seen(self):
        return hashlib.sha256(ssl.PEM_cert_to_DER_cert(ssl.get_server_certificate(("127.0.0.1", self.tablets.port)))).hexdigest()

    async def pair(self, code=None, seen=None):
        code = code or self.tablets.state()["code"].replace(" ", "")
        seen = seen or await asyncio.to_thread(self.seen)
        start = await self.web.post("/pair/start")
        if start.status_code != 200:
            return start, None
        key, nonce = await asyncio.to_thread(stretch, code, start.json()["salt"]), secrets.token_hex(16)
        done = await self.web.post("/pair/finish", json={"nonce": nonce, "proof": proof(key, "tablet", nonce, seen), "name": "Pad\n2"})
        if done.status_code == 200:
            token = done.json()["token"]
            assert done.json()["proof"] == proof(key, "mac", nonce, seen, token)
            self.web.cookies.set("atom", token)
        return done, seen


def test_nothing_is_open_until_it_is_switched_on(atom, links):
    async def go():
        async with Mac(atom, links) as mac:
            await asyncio.sleep(0.2)
            with pytest.raises(httpx.ConnectError):
                await mac.web.get("/")
            await mac.change("tablet")
            assert (await mac.web.get("/")).status_code == 403
            await mac.change("tablet-off")
            await asyncio.sleep(0.5)
            with pytest.raises(httpx.ConnectError):
                await mac.web.get("/")
    asyncio.run(go())


def test_a_paired_tablet_can_talk_but_not_change_settings(atom, links, ai, keys):
    async def go():
        async with Mac(atom, links) as mac:
            await mac.change("tablet")
            done, seen = await mac.pair()
            assert done.status_code == 200 and seen == mac.tablets.print
            assert mac.tablets.state()["code"] == "" and mac.tablets.state()["devices"][0]["name"] == "Pad2"
            assert "Atom" in (await mac.web.get("/")).text
            state = (await mac.web.get("/api/state")).json()
            assert state["links"] == {} and "approvals" in state
            ai.replies = ["Hello from the Mac."]
            assert "Hello" in (await mac.web.post("/api/chat", json={"text": "hi there"})).text
            for path in ("settings", "connect", "get-speech"):
                assert (await mac.web.post(f"/api/{path}", json={"key": "sk-ant-x", "what": "tablet"})).status_code == 403
            assert (await mac.web.get("/google/done")).status_code == 403
            assert (await mac.web.post("/api/chat", json={"text": "x"}, headers={"origin": "https://evil.example"})).status_code == 403
            assert keys.get() is None
            await mac.change("tablet-remove", id=mac.tablets.devices[0]["id"])
            assert (await mac.web.get("/api/state")).status_code == 403
    asyncio.run(go())


def test_a_tablet_still_needs_the_phrase_for_important_things(atom, links, ai, folder):
    (folder / "old.md").write_text("bye")

    async def go():
        async with Mac(atom, links) as mac:
            await mac.change("tablet")
            await mac.pair()
            ai.replies = [[("delete_file", {"name": "old.md"})], "Waiting for you."]
            await mac.web.post("/api/chat", json={"text": "delete old.md"})
            card = (await mac.web.get("/api/state")).json()["approvals"][0]
            await mac.web.post("/api/approve", json={"id": card["id"], "phrase": "yes"})
            assert (folder / "old.md").exists()
    asyncio.run(go())


def test_codes_are_used_once_run_out_and_stop_guessing(atom, links):
    async def go():
        async with Mac(atom, links) as mac:
            await mac.change("tablet")
            code = mac.tablets.state()["code"].replace(" ", "")
            assert (await mac.pair())[0].status_code == 200
            assert (await mac.pair(code))[0].status_code == 403
            await mac.change("tablet")
            for _ in range(5):
                assert (await mac.pair("22222222"))[0].status_code == 403
            assert mac.tablets.state()["code"] == ""
            await mac.change("tablet")
            mac.tablets._code["until"] = 0
            assert (await mac.pair("22222222"))[0].status_code == 403
            assert len(mac.tablets.devices) == 1
    asyncio.run(go())


def test_someone_in_between_with_another_certificate_gets_nothing(atom, links):
    async def go():
        async with Mac(atom, links) as mac:
            await mac.change("tablet")
            assert (await mac.pair(seen="0" * 64))[0].status_code == 403
            assert mac.tablets.devices == []
    asyncio.run(go())


def test_the_mac_keeps_no_usable_key_in_its_files(atom, links, settings, store, keys):
    async def go():
        async with Mac(atom, links) as mac:
            await mac.change("tablet")
            await mac.pair()
            return mac.web.cookies["atom"]
    token = asyncio.run(go())
    saved = "".join(p.read_text() for p in (settings.data_dir / "tablet").iterdir())
    assert token not in saved and "ENCRYPTED PRIVATE KEY" in saved and keys.get("tablet-certificate") not in saved
    assert Tablets(settings, store, keys).known(token)


def test_a_taken_port_is_explained_and_atom_carries_on(atom, links):
    async def go():
        with socket.create_server(("0.0.0.0", links.tablets.port)):
            async with Mac(atom, links) as mac:
                await mac.change("tablet")
                assert "using the tablet's port" in mac.tablets.state()["trouble"] and not mac.job.done()
    asyncio.run(go())


def test_only_known_paths_are_open():
    assert not MAY_POST & {"/api/settings", "/api/connect", "/api/get-speech"}


def test_a_made_up_host_name_opens_no_other_door(atom, links):
    async def go():
        async with Mac(atom, links) as mac:
            await mac.change("tablet")
            await mac.pair()
            host = "x/api/state?y="
            sent = await mac.web.post("/api/settings", json={"name": "Mallory"}, headers={"host": host, "origin": f"https://{host}"})
            assert sent.status_code == 403 and atom.settings["name"] != "Mallory"
    asyncio.run(go())
