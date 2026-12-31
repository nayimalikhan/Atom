"""Atom's window: a private page served only to this Mac's own browser."""

import argparse
import asyncio
import hmac
import json
import secrets
import socket
import sys
import threading
import webbrowser
from contextlib import suppress
from importlib.metadata import version
from pathlib import Path

import uvicorn
from keyring.errors import KeyringError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from starlette.routing import Route

from .coordinator import Coordinator
from .ears import LONGEST, RATE, Ears, EarsError
from .keys import Keychain
from .mac import InstallError, install
from .privacy import hide_secrets
from .settings import Settings, SettingsError
from .store import Store

PORT = 8765
PAGE = Path(__file__).parent / "page"
FILES = {"/": "index.html", "/page.css": "page.css", "/page.js": "page.js", "/atom.js": "atom.js"}
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
}


class Refused(Exception):
    pass


def build_app(atom: Coordinator, token: str, port: int = PORT, ears: Ears | None = None) -> Starlette:
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    store, settings = atom.store, atom.settings
    ears = ears or Ears(settings.data_dir)
    running: set[asyncio.Task] = set()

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
        return JSONResponse({
            "name": settings["name"], "stopped": store.stopped, "busy": bool(running),
            "messages": store.messages(), "approvals": store.pending_approvals(),
            "tasks": [t for t in store.unfinished_tasks() if t["status"] == "interrupted"],
            "activity": store.activity(),
            "claude": {"key": bool(atom.keys.get()), "model": settings["claude"]["model"]},
            "local": found[1] if (found := await atom.local.find()) else "",
            "local_asleep": not found and atom.local.STARTER.exists(),
            "speech": {"ready": ears.ready, "size_mb": ears.size_mb},
            "spending": {"month": atom.spending.month_total(), "warning": atom.spending.warning(),
                         **settings["monthly_usd"]},
        })

    async def chat(request: Request):
        data = await body(request)
        choice = data.get("choice", "auto")
        if choice not in ("auto", "local", "claude"):
            raise Refused("Atom doesn't know that choice.")
        if type(data.get("resend")) is int:
            return stream(atom.ask(None, resend=data["resend"]))
        if isinstance(data.get("resume"), str):
            return stream(atom.ask(None, choice, resume=data["resume"]))
        text = data.get("text")
        if not isinstance(text, str) or not text.strip():
            raise Refused("There was no message.")
        if len(text) > 50_000:
            raise Refused("That message is too long. Save it as a file in the Atom folder and ask me to read it.")
        return stream(atom.ask(text.strip(), choice))

    async def approve(request: Request):
        data = await body(request)
        return stream(atom.approve(str(data.get("id", "")), str(data.get("phrase", ""))))

    async def reject(request: Request):
        return JSONResponse({"ok": atom.reject(str((await body(request)).get("id", "")))})

    async def dismiss(request: Request):
        atom.dismiss(str((await body(request)).get("id", "")))
        return JSONResponse({"ok": True})

    def can_listen() -> None:
        if store.stopped:
            raise Refused("The stop switch is on, so I'm not listening. Turn it off first.")
        if not ears.ready:
            raise Refused("I can't turn speech into text yet. Press Talk to set it up.")

    async def hear(request: Request):
        """Speech in, text out. The sound stays in memory, and no AI answers here."""
        can_listen()
        sound = bytearray()
        async for piece in request.stream():
            sound += piece
            if len(sound) > LONGEST * RATE * 2:
                raise Refused("That was over five minutes. Try it in shorter parts.")
        return JSONResponse({"text": hide_secrets(await asyncio.to_thread(ears.hear, bytes(sound)))})

    async def listen(request: Request):
        can_listen()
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
        store.set_stopped(on)
        if on:
            for job in list(running):
                job.cancel()
        return JSONResponse({"stopped": on})

    async def save_settings(request: Request):
        data = await body(request)
        changes = {k: data[k] for k in ("name", "monthly_usd") if k in data}
        if "limits" in data:
            raise Refused("Atom was updated and now counts in dollars. Reload this window first.")
        try:
            settings.update(changes)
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

    async def refused(request: Request, error: Exception):
        return JSONResponse({"error": str(error)}, 400)

    app = Starlette(
        routes=[
            *[Route(path, page) for path in FILES],
            Route("/api/state", state),
            *[Route(f"/api/{name}", handler, methods=["POST"]) for name, handler in {
                "chat": chat, "approve": approve, "reject": reject, "dismiss": dismiss, "stop": stop,
                "settings": save_settings, "new-chat": new_chat,
                "hear": hear, "listen": listen, "get-speech": get_speech,
            }.items()],
        ],
        exception_handlers={Refused: refused, EarsError: refused},
    )

    async def guarded(scope, receive, send):
        """Turn away anything that isn't the owner's own browser window, before any page code runs."""
        if scope["type"] != "http":
            return await app(scope, receive, send)
        request = Request(scope)
        signing_in = request.url.path == "/" and request.method == "GET" and same(request.query_params.get("t", ""))

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message["headers"], *[(k.lower().encode(), v.encode()) for k, v in HEADERS.items()]]
            await send(message)

        if request.headers.get("host") not in hosts or not (signing_in or allowed(request)):
            refusal = PlainTextResponse("This page is private. Open Atom from the Mac it runs on.", 403)
            return await refusal(scope, receive, send_with_headers)
        await app(scope, receive, send_with_headers)

    return guarded


def own_token(settings: Settings) -> str:
    path = settings.data_dir / "window-token"
    if not path.exists():
        path.touch(mode=0o600)
        path.write_text(secrets.token_urlsafe(32))
    return path.read_text().strip()


def main() -> None:
    options = argparse.ArgumentParser(prog="atom", description="Atom, your personal assistant on this Mac.")
    options.add_argument("--install-app", action="store_true", help="put an Atom app in your Applications folder")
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
    if already_open:
        if chosen.serve:
            print(address, flush=True)
        else:
            print("Atom is already running. Opening its window.")
            webbrowser.open(address)
        return
    atom = Coordinator(settings, Store(settings.data_dir / "atom.db"), Keychain())
    atom.recover()

    async def serve():
        server = uvicorn.Server(uvicorn.Config(
            build_app(atom, token), host="127.0.0.1", port=PORT, log_level="warning", timeout_graceful_shutdown=2,
        ))
        job = asyncio.create_task(server.serve())
        while not server.started and not job.done():
            await asyncio.sleep(0.05)
        if server.started and chosen.serve:
            print(address, flush=True)  # only the app that started Atom can read this

            def leave_with_the_app():
                sys.stdin.buffer.read()
                server.should_exit = True

            threading.Thread(target=leave_with_the_app, daemon=True).start()
        elif server.started:
            print(f"Atom is running. Your files are in {settings.folder}.\nKeep this window open. Press Control-C to quit.")
            webbrowser.open(address)
        await job

    with suppress(KeyboardInterrupt):
        asyncio.run(serve())
