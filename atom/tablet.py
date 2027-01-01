"""The door for the owner's own tablet: off until switched on, encrypted, and closed to everything not paired.

Pairing uses a short code shown on the Mac. Neither side sends the code. Each proves that it knows it, together with
the certificate it sees, so a stranger in between learns nothing useful and can't pose as Atom. After that the tablet
holds its own key, of which the Mac keeps only a fingerprint. A tablet can use Atom, but never its keys or settings.
"""

import asyncio
import hashlib
import hmac
import ipaddress
import json
import secrets
import socket
import ssl
import subprocess
import sys
import threading
import time
from contextlib import nullcontext, suppress
from datetime import UTC, datetime, timedelta

import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from starlette.requests import Request
from starlette.responses import JSONResponse

from .tools import ToolError

PORT = 8766
KEY = "tablet-certificate"
LETTERS = "23456789ABCDEFGHJKMNPQRSTVWXYZ"  # none that look alike
MINUTES, TRIES, ROUNDS = 5, 5, 600_000
MAY_GET = {"/", "/page.css", "/page.js", "/more.js", "/atom.js", "/tablet.js", "/home.js", "/words.js", "/call.js", "/listen.js",
           "/map.js", "/night.js", "/api/night", "/api/map", "/api/state", "/api/usage", "/api/day", "/api/earlier"}
MAY_POST = {f"/api/{name}" for name in (
    "step-in", "chat", "approve", "reject", "keep", "dismiss", "stop", "new-chat", "hello", "memory", "question", "mail", "hear", "listen", "night")}


def fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def stretch(code: str, salt: str) -> bytes:
    """Slow on purpose, so that a code can't be worked out from a proof before it runs out."""
    return hashlib.pbkdf2_hmac("sha256", code.encode(), salt.encode(), ROUNDS)


def proof(key: bytes, *parts: str) -> str:
    return hmac.new(key, "\n".join(parts).encode(), hashlib.sha256).hexdigest()


def address() -> str:
    """This Mac's own address on the Wi-Fi. Choosing a route sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
            return probe.getsockname()[0]
        except OSError:
            return ""


class _Server(uvicorn.Server):
    def capture_signals(self):  # the main window's server handles quitting
        return nullcontext()


class Tablets:
    def __init__(self, settings, store, keys, port: int = PORT):
        self.settings, self.store, self.keys, self.port = settings, store, keys, port
        self.dir = settings.data_dir / "tablet"
        self._list = self.dir / "devices.json"
        self._cert = self.dir / "certificate.pem"
        self._lock = threading.RLock()
        self._code: dict | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._changed = asyncio.Event()
        self.trouble = ""
        self.devices: list[dict] = json.loads(self._list.read_text()) if self._list.exists() else []

    # What the owner's window shows and changes

    @property
    def on(self) -> bool:
        return self.settings["tablet"]["on"]

    def state(self) -> dict:
        code = self._live()
        return {"on": self.on, "trouble": self.trouble, "code": f"{code['code'][:4]} {code['code'][4:]}" if code else "",
                "address": address() if code else "", "devices": [{k: d[k] for k in ("id", "name", "added")} for d in self.devices]}

    def change(self, what: str, given: dict) -> dict:
        with self._lock:
            if what == "tablet":  # turn on if needed, and show a new code
                if not self.on:
                    self._certificate()
                    self.settings.update({"tablet": {"on": True}})
                self.trouble = ""
                self._code = {"code": "".join(secrets.choice(LETTERS) for _ in range(8)), "salt": secrets.token_hex(16),
                              "until": time.monotonic() + MINUTES * 60, "tries": TRIES}
            elif what == "tablet-off":
                self._code = None
                self.settings.update({"tablet": {"on": False}})
            elif what == "tablet-remove":
                self.devices = [d for d in self.devices if d["id"] != str(given.get("id", ""))]
                self._save()
            else:
                raise ToolError("Atom doesn't know that change.")
        if self._loop:
            self._loop.call_soon_threadsafe(self._changed.set)
        return {}

    def _live(self) -> dict | None:
        code = self._code
        return code if code and code["tries"] > 0 and time.monotonic() < code["until"] else None

    def _write(self, path, data: bytes) -> None:
        self.dir.mkdir(mode=0o700, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.touch(mode=0o600)
        temp.write_bytes(data)
        temp.replace(path)

    def _save(self) -> None:
        self._write(self._list, json.dumps(self.devices).encode())

    # The certificate. Its private key is saved encrypted, and what opens it is in the Keychain.

    def _certificate(self) -> None:
        if self._cert.exists() and self.keys.get(KEY):
            return
        key, name = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Atom")])
        now = datetime.now(UTC)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
                .not_valid_after(now + timedelta(days=3650))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName("atom.local")]), False).sign(key, hashes.SHA256()))
        opener = secrets.token_urlsafe(32)
        self.keys.set(opener, KEY)
        self._write(self._cert, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                  serialization.BestAvailableEncryption(opener.encode()))
                    + cert.public_bytes(serialization.Encoding.PEM))
        self.devices = []  # a tablet trusts one certificate, so an old pairing can't carry over
        self._save()

    @property
    def print(self) -> str:
        """The certificate's fingerprint, which the tablet remembers."""
        cert = x509.load_pem_x509_certificate(self._cert.read_bytes().split(b"-----END ENCRYPTED PRIVATE KEY-----")[1].strip())
        return cert.fingerprint(hashes.SHA256()).hex()

    # Pairing

    def _finish(self, given: dict) -> dict | None:
        with self._lock:
            code = self._live()
            if not code:
                return None
            code["tries"] -= 1  # counted before checking, so guesses sent together can't slip through
        key, nonce, seen = stretch(code["code"], code["salt"]), str(given.get("nonce", "")), self.print
        if len(nonce) < 16 or not hmac.compare_digest(proof(key, "tablet", nonce, seen), str(given.get("proof", ""))):
            return None
        with self._lock:
            if self._code is not code or not self.on:
                return None
            self._code = None
            token = secrets.token_urlsafe(32)
            name = "".join(c for c in str(given.get("name", "")) if c.isprintable())[:40].strip() or "Tablet"
            self.devices.append({"id": secrets.token_hex(6), "name": name, "key": fingerprint(token), "added": time.time()})
            self._save()
        self.store.log("paired a tablet", "done", {"name": name})
        return {"token": token, "proof": proof(key, "mac", nonce, seen, token)}

    async def _pair(self, request: Request) -> JSONResponse:
        code = self._live()
        if request.method != "POST" or not code:
            return JSONResponse({"error": "That code has run out. Make a new one on your Mac."}, 403)
        if request.scope["path"] == "/pair/start":
            return JSONResponse({"salt": code["salt"]})
        sent = bytearray()
        async for piece in request.stream():
            sent += piece
            if len(sent) > 2000:
                return JSONResponse({"error": "That was too long."}, 400)
        try:
            given = json.loads(sent)
        except ValueError:
            given = None
        answer = await asyncio.to_thread(self._finish, given) if isinstance(given, dict) else None
        return JSONResponse(answer or {"error": "That code didn't match. Check it on your Mac and try again."}, 200 if answer else 403)

    # The door itself

    def known(self, token: str) -> bool:
        mark = fingerprint(token)
        return self.on and any(hmac.compare_digest(mark, d["key"]) for d in self.devices)

    def door(self, app, token: str, window_port: int):
        """Let a paired tablet through to the same app as the window, as far as the lists above allow."""
        async def guarded(scope, receive, send):
            if scope["type"] != "http":
                return
            request = Request(scope, receive)
            try:
                near = ipaddress.ip_address(request.client.host).is_private
            except (ValueError, AttributeError):
                near = False
            path, host = scope["path"], request.headers.get("host", "")
            if near and self.on and path in ("/pair/start", "/pair/finish"):
                return await (await self._pair(request))(scope, receive, send)
            if not near or not self.known(request.cookies.get("atom", "")):
                return await JSONResponse({"error": "This tablet isn't paired with Atom."}, 403)(scope, receive, send)
            if request.method == "POST" and request.headers.get("origin") != f"https://{host}":
                return await JSONResponse({"error": "Atom said no."}, 403)(scope, receive, send)
            if path not in {"GET": MAY_GET, "POST": MAY_POST}.get(request.method, ()):
                return await JSONResponse({"error": "That can only be done on your Mac."}, 403)(scope, receive, send)
            inside = f"127.0.0.1:{window_port}"
            headers = [(k, v) for k, v in scope["headers"] if k not in (b"host", b"origin", b"cookie")]
            headers += [(b"host", inside.encode()), (b"origin", f"http://{inside}".encode()), (b"cookie", f"atom={token}".encode())]
            query = scope["query_string"] if path.startswith("/api/") else b""
            await app({**scope, "scheme": "http", "query_string": query, "headers": headers, "tablet": True}, receive, send)

        return guarded

    async def run(self, app, token: str, window_port: int) -> None:
        """Open while switched on. The port doesn't exist otherwise."""
        self._loop = asyncio.get_running_loop()
        while True:
            self._changed.clear()
            if self.on:
                await self._open(self.door(app, token, window_port))
            await self._changed.wait()

    async def _open(self, door) -> None:
        opener = self.keys.get(KEY)
        try:
            if not opener:
                raise OSError
            config = uvicorn.Config(door, host="0.0.0.0", port=self.port, log_level="critical", lifespan="off", server_header=False,
                                    timeout_graceful_shutdown=2, ssl_certfile=self._cert, ssl_keyfile_password=opener)
            config.load()
            config.ssl.minimum_version = ssl.TLSVersion.TLSv1_2
        except (OSError, ValueError):
            self.trouble = "Atom couldn't open the tablet's certificate. Turn tablet access off, then on again."
            return
        try:  # opened here, because uvicorn would end all of Atom if the port is taken
            place = socket.create_server(("0.0.0.0", self.port))
        except OSError:
            self.trouble = "Something else on this Mac is using the tablet's port."
            return
        server = _Server(config)
        job, shout = asyncio.create_task(server.serve([place])), None
        try:
            self.trouble, shout = "", self._announce()
            while self.on:
                await self._changed.wait()
                self._changed.clear()
        finally:
            server.should_exit = True
            if shout:
                shout.terminate()
            await asyncio.wait({job})
            place.close()

    def _announce(self) -> subprocess.Popen | None:
        """Tell the Wi-Fi where Atom is, with the Mac's own tool, so nobody has to type an address."""
        if sys.platform != "darwin":
            return None
        with suppress(OSError):
            return subprocess.Popen(["/usr/bin/dns-sd", "-R", "Atom", "_atom._tcp", "local", str(self.port), f"id={self.print[:16]}"],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return None
