"""Atom's window: a private page served only to this Mac's own browser."""

import argparse
import asyncio
import getpass
import hmac
import html
import json
import re
import secrets
import socket
import sys
import threading
import time
import webbrowser
from contextlib import suppress
from importlib.metadata import version
from pathlib import Path

import uvicorn
from keyring.errors import KeyringError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    StreamingResponse,
)
from starlette.routing import Route

from .backup import BackupError, restore
from .coordinator import Coordinator
from .day import Day
from .ears import LONGEST, RATE, Ears, EarsError
from .keys import GPT, Keychain
from .links import Links
from .mac import InstallError, install
from .privacy import hide_secrets
from .settings import Settings, SettingsError
from .store import Store
from .tidy import quick
from .tools import ToolError
from .usage import Usage

PORT = 8765
PAGE = Path(__file__).parent / "page"
FILES = {"/": "index.html", "/page.css": "page.css", "/page.js": "page.js", "/more.js": "more.js", "/home.js": "home.js",
         "/atom.js": "atom.js",
         "/tablet.js": "tablet.js", "/words.js": "words.js", "/call.js": "call.js", "/listen.js": "listen.js", "/map.js": "map.js", "/night.js": "night.js"}
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
}


class Refused(Exception):
    pass


def build_app(atom: Coordinator, token: str, port: int = PORT, ears: Ears | None = None,
              links: Links | None = None) -> Starlette:
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    store, settings = atom.store, atom.settings
    ears = ears or Ears(settings.data_dir)
    running = atom.jobs
    greeting: set[asyncio.Task] = set()
    using = Usage(atom.spending)
    if links is None:
        links = Links(settings, atom.keys)
        links.attach(atom, ears)
    today = Day(links)

    def same(given: str) -> bool:
        return hmac.compare_digest(given.encode(), token.encode())

    def allowed(request: Request) -> bool:
        if request.method == "POST" and request.headers.get("origin") not in {f"http://{h}" for h in hosts}:
            return False
        return same(request.cookies.get("atom", ""))

    async def body(request: Request) -> dict:
        try:
            data = await request.json()
        except ValueError as e:
            raise Refused("Atom couldn't read that.") from e
        if not isinstance(data, dict):
            raise Refused("Atom couldn't read that.")
        return data

    def stream(events) -> StreamingResponse:
        """Work carries on even if the window closes. Only the stop switch or quitting ends it."""
        if running:
            raise Refused("I'm still on the last one. Give me a moment, or press Stop.")
        queue: asyncio.Queue = asyncio.Queue()

        async def work():
            try:
                async for event in events:
                    queue.put_nowait(event)
            except asyncio.CancelledError:
                queue.put_nowait({"type": "stopped", "text": "Stopped."})
            except Exception as e:
                store.log("atom", "failed", {"why": type(e).__name__})
                queue.put_nowait({"type": "error", "text": "Something went wrong inside Atom. Nothing was repeated."})
                raise
            finally:
                queue.put_nowait(None)

        job = asyncio.create_task(work())
        running.add(job)
        job.add_done_callback(running.discard)

        async def lines():
            while (event := await queue.get()) is not None:
                yield json.dumps(event) + "\n"

        return StreamingResponse(lines(), media_type="application/x-ndjson")

    async def page(request: Request):
        if "t" in request.query_params:
            response = RedirectResponse("/", 303)
            response.set_cookie("atom", token, httponly=True, samesite="strict", max_age=31_536_000)
            return response
        return FileResponse(PAGE / FILES[request.url.path])

    async def state(request: Request):
        sure = atom.memory.sure.pages()
        pages = {d["id"]: {k: d[k] for k in ("why", "flip", "outcome")} for d in atom.decisions.all()}
        return JSONResponse({
            "name": settings["name"], "stopped": store.stopped, "busy": bool(running),
            "messages": store.messages(), "approvals": store.pending_approvals(), "shares": list(atom.shares.values()),
            "tasks": [t for t in store.unfinished_tasks() if t["status"] == "interrupted"],
            "activity": store.activity(),
            **{b.name: {"key": b.ready, "model": settings[b.name]["model"]} for b in (atom.claude, atom.gpt)},
            "local": found[1] if (found := await atom.local.find()) else "",
            "local_asleep": not found and atom.local.STARTER.exists(),
            "memories": [{**m, **sure.get(m["id"], {}), **pages.get(m["id"], {})} for m in atom.memory.all()], "items": atom.memory.items(),
            "memory_claude": settings["memory"]["claude"],
            "links": {} if request.scope.get("tablet") else links.state(),
            "speech": {"ready": ears.ready, "size_mb": ears.size_mb},
            "spending": {"month": atom.spending.month_total(), "warning": atom.spending.warning(),
                         **settings["monthly_usd"]},
        })

    async def usage(request: Request):
        return JSONResponse(await asyncio.to_thread(using.look))

    async def day(request: Request):
        """Everything the home screen shows, without asking any AI."""
        interrupted = sum(t["status"] == "interrupted" for t in store.unfinished_tasks())
        needs = len(store.pending_approvals()) + len(atom.shares) + interrupted
        return JSONResponse(await asyncio.to_thread(today.look, needs, bool(running), "again" in request.query_params, "opened" in request.query_params))

    async def whole_map(request: Request):
        """Looking at the map is also a reason to finish it."""
        if (atom.map.waiting() or atom.mind.waiting() or atom.mind.due()) and not store.stopped and not atom.jobs:
            filing = asyncio.create_task(atom.sort_memories())
            greeting.add(filing)
            filing.add_done_callback(greeting.discard)
        seen = atom.map.look()
        seen["waiting"] = max(seen["waiting"], len(atom.mind.waiting()))
        return JSONResponse({**seen, "summary": {**atom.portrait.look(), "writing": not seen["waiting"] and atom.mind.due(), "sorted": atom.mind.sorted_last()}, "traits": atom.traits.look(), "maybes": [{k: m[k] for k in ("id", "text", "at")} for m in atom.memory.sure.maybes()[:20]]})

    async def earlier(request: Request):
        before = request.query_params.get("before", "")
        return JSONResponse({"messages": store.messages_before(int(before) if before.isdecimal() and len(before) < 16 else 0)})

    async def chat(request: Request):
        data = await body(request)
        choice = data.get("choice", "auto")
        if choice not in ("auto", "local", "claude"):
            raise Refused("Atom doesn't know that choice.")
        if isinstance(data.get("share"), str):
            return stream(atom.ask(None, share=data["share"]))
        if isinstance(data.get("resume"), str):
            return stream(atom.ask(None, choice, resume=data["resume"]))
        text = data.get("text")
        if not isinstance(text, str) or not text.strip():
            raise Refused("There was no message.")
        if len(text) > 50_000:
            raise Refused("That message is too long. Save it as a file in the Atom folder and ask me to read it.")
        return stream(atom.ask(text.strip(), choice, call=data.get("call") is True))

    async def step_in(request: Request):
        text = (await body(request)).get("text")
        if not isinstance(text, str) or not text.strip():
            raise Refused("There was no message.")
        if why := atom.step_in(hide_secrets(text.strip())):
            raise Refused(why)
        return JSONResponse({"ok": True})

    async def approve(request: Request):
        data = await body(request)
        return stream(atom.approve(str(data.get("id", "")), str(data.get("phrase", ""))))

    async def reject(request: Request):
        return JSONResponse({"ok": atom.reject(str((await body(request)).get("id", "")))})

    async def keep(request: Request):
        return JSONResponse({"ok": atom.keep(str((await body(request)).get("id", "")))})

    async def dismiss(request: Request):
        atom.dismiss(str((await body(request)).get("id", "")))
        return JSONResponse({"ok": True})

    def can_listen() -> None:
        if store.stopped:
            raise Refused("The stop switch is on, so I'm not listening. Turn it off first.")
        if not ears.ready:
            raise Refused("I can't turn speech into text yet. Press Talk to set it up.")

    async def hear(request: Request):
        """Speech in, clean text out. The sound stays in memory, and only the AI on this Mac tidies the words."""
        can_listen()
        sound = bytearray()
        async for piece in request.stream():
            sound += piece
            if len(sound) > LONGEST * RATE * 2:
                raise Refused("That was over five minutes. Try it in shorter parts.")
        heard = hide_secrets(await asyncio.to_thread(ears.hear, bytes(sound)))
        if "call" in request.query_params:  # in a call every moment counts, so only the quick clean-up runs
            return JSONResponse({"text": quick(heard) if heard else ""})
        return JSONResponse({"text": await atom.tidy(heard) if heard else ""})

    async def listen(request: Request):
        can_listen()
        waking = asyncio.create_task(atom.tidy.warm())
        greeting.add(waking)
        waking.add_done_callback(greeting.discard)
        await asyncio.to_thread(ears.warm)
        return JSONResponse({"ok": True})

    async def get_speech(request: Request):
        if store.stopped:
            raise Refused("The stop switch is on. Turn it off first.")

        async def progress():
            loop, steps = asyncio.get_running_loop(), asyncio.Queue()
            job = asyncio.create_task(asyncio.to_thread(
                ears.install, lambda percent: loop.call_soon_threadsafe(steps.put_nowait, percent)))
            job.add_done_callback(lambda _: steps.put_nowait(None))
            while (percent := await steps.get()) is not None:
                yield {"type": "progress", "percent": percent}
            if not (error := job.exception()):
                yield {"type": "ready"}
            else:
                store.log("speech", "failed", {"why": type(error).__name__})
                known = isinstance(error, EarsError)
                yield {"type": "error", "text": str(error) if known else "I couldn't set up speech."}

        return stream(progress())

    async def new_chat(request: Request):
        if running:
            raise Refused("I'm still on the last one. Give me a moment, or press Stop.")
        store.new_chat()
        return JSONResponse({"ok": True})

    async def stop(request: Request):
        on = (await body(request)).get("on") is not False
        atom.stop() if on else store.set_stopped(False)
        return JSONResponse({"stopped": on})

    async def save_settings(request: Request):
        data = await body(request)
        changes = {k: data[k] for k in ("name", "monthly_usd", "memory") if k in data}
        if "limits" in data:
            raise Refused("Atom was updated and now counts in dollars. Reload this window first.")
        try:
            settings.update(changes)
            if data.get("gpt_key"):
                new = str(data["gpt_key"]).strip()
                if not re.fullmatch(r"sk-(?!ant-|admin-)[A-Za-z0-9_-]{16,}", new):
                    raise Refused("That doesn't look like an OpenAI API key. It starts with sk-proj- or sk-.")
                if await atom.gpt.refuses(new):
                    raise Refused("OpenAI didn't accept that GPT key, so I haven't saved it. Copy it again, or make a new one.")
                atom.keys.set(new, GPT)
            if data.get("key"):
                key = str(data["key"]).strip()
                if not key.isascii() or not key.startswith("sk-ant-") or " " in key:
                    raise Refused("That doesn't look like a Claude API key. It starts with sk-ant-.")
                atom.keys.set(key)
        except SettingsError as e:
            raise Refused(str(e)) from e
        except KeyringError as e:
            raise Refused("The Mac's Keychain didn't accept the key.") from e
        return JSONResponse({"ok": True})

    async def hello(request: Request):
        """The owner is here. The first time each day, that brings the morning report."""
        job = asyncio.create_task(links.watch.first_contact())
        greeting.add(job)
        job.add_done_callback(greeting.discard)
        return JSONResponse({"ok": True})

    async def connect(request: Request):
        data = await body(request)
        what = str(data.get("what", ""))
        try:
            if what == "telegram":
                answer = {"link": await links.phone.connect(str(data.get("token", "")))}
            else:
                answer = await asyncio.to_thread(links.change, what, data, f"http://127.0.0.1:{port}/google/done")
        except KeyringError as e:
            raise Refused("The Mac's Keychain didn't accept that.") from e
        atom.refresh_tools()
        store.log(f"settings: {what}"[:60], "done", {})
        return JSONResponse(answer)

    async def google_done(request: Request):
        """Google sends the owner back here. The one-time code from `begin` proves that Atom started it."""
        try:
            if request.query_params.get("error"):
                raise ToolError("Google says you didn't allow it, so nothing was connected.")
            account = await asyncio.to_thread(links.google.finish, request.query_params.get("state", ""), request.query_params.get("code", ""))
            atom.refresh_tools()
            links.watch.look_again("mail")
            title, text = "Connected", f"Atom can now read {account['name']}. It can’t send or change anything there."
        except (ToolError, KeyringError) as e:
            title, text = "Not connected", str(e)
        return HTMLResponse(f'<!doctype html><meta charset="utf-8"><title>Atom</title><link rel="stylesheet" href="/page.css">'
                            f'<body class="plain"><h2>{title}</h2><p>{html.escape(text)}</p><p>You can close this and go back to Atom.</p>')

    async def memory(request: Request):
        """The owner's own changes to what Atom knows. These need no gate, because the owner is making them."""
        data = await body(request)
        what, number = data.get("what"), data.get("id")
        if str(what).startswith("trait-"):
            key, text = str(data.get("key", "")), str(data.get("text", ""))
            if what == "trait-yes":
                atom.traits.confirm(key)
            elif what == "trait-no":
                atom.traits.reject(key)
            elif what == "trait-correct":
                atom.traits.correct(key, text)
            elif what == "trait-add":
                atom.traits.add(text)
            else:
                raise Refused("Atom doesn't know that change.")
            return JSONResponse({"ok": True})
        if what == "undo-sorting":
            atom.mind.undo()
            return JSONResponse({"ok": True})
        if type(number) is not int:
            raise Refused("Atom couldn't read that.")
        if what == "forget":
            atom.memory.forget(number)
        elif what == "correct":
            old = atom.memory.one(number)
            atom.memory.add(str(data.get("text", "")), old["kind"], "Corrected by you", number)
        elif what == "finish":
            atom.memory.finish(number)
        elif what == "drop-item":
            atom.memory.drop_item(number)
        elif what == "reword":
            atom.memory.reword(number, str(data.get("text", "")))
        elif what in ("why", "flip", "outcome"):
            if atom.memory.one(number)["kind"] != "decision":
                raise Refused("That isn't a decision.")
            atom.decisions.write(number, what, str(data.get("text", "")))
        elif what == "later":
            atom.memory.later(number, time.time() + 600)
        elif what == "rename":
            atom.map.rename(number, str(data.get("text", "")))
        elif what == "maybe-yes":
            atom.memory.sure.yes(number)
        elif what == "maybe-no":
            atom.memory.sure.no(number)
        elif what == "not-a-choice":
            atom.traits.not_a_choice(number)
        elif what == "drop":
            atom.map.drop(number)
        else:
            raise Refused("Atom doesn't know that change.")
        return JSONResponse({"ok": True})

    async def night(request: Request):
        """The Night Shift screen, or what one job has written."""
        if "id" in request.query_params:
            return JSONResponse({"parts": atom.night.parts(request.query_params["id"])})
        return JSONResponse({"jobs": atom.night.look(), "earlier": atom.night.look(earlier=True), **settings["night"], "night": atom.night.is_night,
                             "most": settings["monthly_usd"]["stop"], "helpers": list(atom.night.helpers())})

    async def change_night(request: Request):
        data = await body(request)
        what, job, text, shift = data.get("what"), str(data.get("id", "")), data.get("text"), atom.night
        simple = {"now": shift.begin_now, "pause": shift.pause, "carry-on": shift.carry_on, "cancel": shift.cancel, "forget": shift.forget}
        if what == "add":
            if not isinstance(text, str) or len(text.split()) < 3:
                raise Refused("Tell me a little more about the job.")
            if len(text) > 8_000:
                raise Refused("That is too long. Save it as a file in the Atom folder and name the file here.")
            if store.stopped:
                raise Refused("The stop switch is on. Turn it off first.")
            shift.add(text, data.get("private") is True)
        elif what == "plan":
            shift.edit(job, data.get("steps"))
        elif what == "change":
            shift.ask_for_change(job, data.get("step"), str(text or ""))
        elif what == "hours":
            if request.scope.get("tablet"):
                raise Refused("That can only be changed on your Mac.")
            shift.set_hours(data.get("hours"), data.get("usd"))
        elif what not in simple or not simple[what](job):
            raise Refused("That job is no longer open.")
        return JSONResponse({"ok": True})

    async def question(request: Request):
        """An answer to the question at the side, or a skip."""
        data = await body(request)
        key, text = str(data.get("key", "")), data.get("text")
        if data.get("skip") is True:
            atom.questions.skip(key, links.watch.day)
            return JSONResponse({"text": ""})
        if not isinstance(text, str) or len(text) > 400:
            raise Refused("Keep that answer under 400 letters, or tell me in the chat.")
        return JSONResponse({"text": atom.questions.answer(key, text, links.watch.day)})

    async def mail(request: Request):
        """What the owner taps about an email or a group. It only changes Atom's own piles, never Gmail."""
        data, teach = await body(request), links.inbox.teach
        said, one = str(data.get("said", "")), str(data.get("id", ""))
        if isinstance(undo := data.get("undo"), int):
            return JSONResponse(teach.undo(undo))
        if said == "looked":
            teach.looked(str(data.get("key", "")))
            return JSONResponse({"ok": True})
        return JSONResponse(teach.say(one, said) if one else teach.answer(str(data.get("key", "")), said))

    async def refused(request: Request, error: Exception):
        return JSONResponse({"error": str(error)}, 400)

    app = Starlette(
        routes=[
            *[Route(path, page) for path in FILES],
            Route("/api/state", state), Route("/api/usage", usage), Route("/api/day", day), Route("/api/earlier", earlier),
            Route("/api/map", whole_map), Route("/api/night", night), Route("/api/night", change_night, methods=["POST"]), Route("/google/done", google_done),
            *[Route(f"/api/{name}", handler, methods=["POST"]) for name, handler in {
                "chat": chat, "step-in": step_in, "approve": approve, "reject": reject, "keep": keep, "dismiss": dismiss, "stop": stop,
                "settings": save_settings, "new-chat": new_chat,
                "hello": hello, "connect": connect, "memory": memory, "question": question, "mail": mail, "hear": hear, "listen": listen, "get-speech": get_speech,
            }.items()],
        ],
        exception_handlers={Refused: refused, EarsError: refused, ToolError: refused, SettingsError: refused},
    )

    async def guarded(scope, receive, send):
        """Turn away anything that isn't the owner's own browser window, before any page code runs."""
        if scope["type"] != "http":
            return await app(scope, receive, send)
        request = Request(scope)
        signing_in = request.url.path == "/" and request.method == "GET" and same(request.query_params.get("t", ""))
        # Google's page sends the owner back without the cookie. The page's look holds no data.
        open_page = request.method == "GET" and request.url.path in ("/google/done", "/page.css")

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message["headers"], *[(k.lower().encode(), v.encode()) for k, v in HEADERS.items()]]
            await send(message)

        if request.headers.get("host") not in hosts or not (signing_in or open_page or allowed(request)):
            refusal = PlainTextResponse("This page is private. Open Atom from the Mac it runs on.", 403)
            return await refusal(scope, receive, send_with_headers)
        await app(scope, receive, send_with_headers)

    return guarded


def tell_the_app(text: str, item: int | None = None) -> None:
    """The Mac app shows this as Atom's own notification. Only the app reads what Atom prints here."""
    with suppress(OSError, ValueError):
        print(json.dumps({"notify": text[:300], "item": item}), flush=True)


def own_token(settings: Settings) -> str:
    path = settings.data_dir / "window-token"
    if not path.exists():
        path.touch(mode=0o600)
        path.write_text(secrets.token_urlsafe(32))
    return path.read_text().strip()


def main() -> None:
    options = argparse.ArgumentParser(prog="atom", description="Atom, your personal assistant on this Mac.")
    options.add_argument("--install-app", action="store_true", help="put an Atom app in your Applications folder")
    options.add_argument("--restore", metavar="BACKUP", type=Path, help="bring back an Atom backup")
    options.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)  # how the app starts Atom
    chosen = options.parse_args()
    if chosen.install_app:
        try:
            print(f"Atom is now an app: {install(version('atom-assistant'))}")
        except InstallError as e:
            sys.exit(str(e))
        return
    try:
        settings = Settings()
    except SettingsError as e:
        sys.exit(str(e))
    token = own_token(settings)
    address = f"http://127.0.0.1:{PORT}/?t={token}"
    with socket.socket() as probe:
        already_open = probe.connect_ex(("127.0.0.1", PORT)) == 0
    if chosen.restore:
        if already_open:
            sys.exit("Quit Atom first, then restore.")
        try:
            print(restore(settings, chosen.restore, getpass.getpass("Recovery key: ")))
        except (BackupError, OSError, ValueError, KeyError) as e:
            sys.exit(str(e) if isinstance(e, BackupError) else "I couldn't restore that backup.")
        return
    if already_open:
        if chosen.serve:
            print(address, flush=True)
        else:
            print("Atom is already running. Opening its window.")
            webbrowser.open(address)
        return
    keys = Keychain()
    links, ears = Links(settings, keys), Ears(settings.data_dir)
    atom = Coordinator(settings, Store(settings.data_dir / "atom.db"), keys, connections=links.all)
    atom.recover()
    links.attach(atom, ears)

    async def serve():
        window = build_app(atom, token, PORT, ears, links)
        server = uvicorn.Server(uvicorn.Config(
            window, host="127.0.0.1", port=PORT, log_level="warning", timeout_graceful_shutdown=2,
        ))
        job = asyncio.create_task(server.serve())
        extra = [asyncio.create_task(links.phone.run()), asyncio.create_task(links.watch.run()),
                 asyncio.create_task(links.tablets.run(window, token, PORT)), asyncio.create_task(atom.night.run())]
        while not server.started and not job.done():
            await asyncio.sleep(0.05)
        if server.started and chosen.serve:
            print(address, flush=True)  # only the app that started Atom can read this

            links.watch.notify = tell_the_app

            def leave_with_the_app():
                sys.stdin.buffer.read()
                server.should_exit = True

            threading.Thread(target=leave_with_the_app, daemon=True).start()
        elif server.started:
            print(f"Atom is running. Your files are in {settings.folder}.\nKeep this window open. Press Control-C to quit.")
            webbrowser.open(address)
        await job
        for task in extra:
            task.cancel()
        await asyncio.gather(*extra, return_exceptions=True)

    with suppress(KeyboardInterrupt):
        asyncio.run(serve())
