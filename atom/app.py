"""Atom's window: a private page served only to this Mac's own browser."""

import asyncio
import hmac
import json
import secrets
import socket
import sys
import webbrowser
from contextlib import suppress
from pathlib import Path

import uvicorn
from keyring.errors import KeyringError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from starlette.routing import Route

from .coordinator import Coordinator
from .keys import Keychain
from .settings import Settings, SettingsError
from .store import Store

PORT = 8765
PAGE = Path(__file__).parent / "page"
FILES = {"/": "index.html", "/page.css": "page.css", "/page.js": "page.js"}
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
}


class Refused(Exception):
    pass


def build_app(atom: Coordinator, token: str, port: int = PORT) -> Starlette:
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    store, settings = atom.store, atom.settings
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
            "local": (found := await atom.local.find()) and found[1],
            "spending": {"month": atom.spending.month_total(), "warning": atom.spending.warning(),
                         **settings["limits"]},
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
        changes = {k: data[k] for k in ("name", "limits") if k in data}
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
            }.items()],
        ],
        exception_handlers={Refused: refused},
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
    try:
        settings = Settings()
    except SettingsError as e:
        sys.exit(str(e))
    token = own_token(settings)
    address = f"http://127.0.0.1:{PORT}/?t={token}"
    with socket.socket() as probe:
        already_open = probe.connect_ex(("127.0.0.1", PORT)) == 0
    if already_open:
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
        if server.started:
            print(f"Atom is running. Your files are in {settings.folder}.\nKeep this window open. Press Control-C to quit.")
            webbrowser.open(address)
        await job

    with suppress(KeyboardInterrupt):
        asyncio.run(serve())
