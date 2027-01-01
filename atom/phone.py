"""Telegram: the same Atom on the owner's phones. It answers one person and ignores everyone else.

Private things never go through Telegram. Atom says that something is waiting, and shows it only on the Mac.
"""

import asyncio
import hmac
import io
import re
import secrets
from contextlib import suppress

import httpx
import numpy as np

from .ears import RATE, EarsError
from .gate import PHRASE
from .privacy import hide_secrets, looks_private
from .tools import ToolError

ON_THE_MAC = "This one is private, so it's only on your Mac. Open Atom there to see it."


def plain(text: str) -> str:
    return re.sub(r"\*\*([^*\n]+)\*\*|`([^`\n]+)`", lambda m: m[1] or m[2], text).strip()


def voice_samples(sound: bytes) -> bytes:
    """A Telegram voice note, turned into the plain sound the ears expect."""
    import soundfile  # slow to load, so only when a voice note arrives

    try:
        wave, rate = soundfile.read(io.BytesIO(sound), dtype="float32", always_2d=True)
    except RuntimeError as e:
        raise EarsError("I couldn't open that voice note.") from e
    wave = wave.mean(axis=1)
    if rate != RATE:
        width = max(1, rate // RATE)  # soften first, so high sounds don't fold into the speech
        wave = np.convolve(wave, np.ones(width) / width, "same")
        wave = np.interp(np.arange(0, len(wave), rate / RATE), np.arange(len(wave)), wave)
    return (np.clip(wave, -1, 1) * 32767).astype("<i2").tobytes()


class Phone:
    name = "Telegram"

    def __init__(self, atom, ears, host: str = "https://api.telegram.org"):
        self.atom, self.ears, self.host = atom, ears, host
        self.settings, self.keys, self.store = atom.settings, atom.keys, atom.store
        self.code, self.phrase_for = "", None
        self.first_contact = None  # called with the first message of the day
        self.waiting: asyncio.Queue = asyncio.Queue()
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(70, connect=8))

    @property
    def token(self) -> str:
        return self.keys.get("telegram-token") or ""

    @property
    def ready(self) -> bool:
        return bool(self.token and self.settings["telegram"]["owner"])

    async def _call(self, method: str, token: str = "", **body) -> object:
        try:
            response = await self.http.post(f"{self.host}/bot{token or self.token}/{method}", json=body)
            data = response.json()
        except (httpx.HTTPError, ValueError) as e:
            raise ToolError("I can't reach Telegram.") from e  # never repeat the address, because it holds the token
        if not data.get("ok"):
            raise ToolError("Telegram didn't accept the bot's token." if data.get("error_code") in (401, 404)
                            else "Telegram refused that.")
        return data["result"]

    async def connect(self, token: str) -> str:
        """Check the token, then wait for the owner to prove which Telegram account is theirs."""
        token = token.strip()
        if not re.fullmatch(r"\d+:[\w-]{30,}", token):
            raise ToolError("That doesn't look like a bot token from BotFather.")
        bot = await self._call("getMe", token)
        self.keys.set(token, "telegram-token")
        self.code = secrets.token_urlsafe(9)
        self.settings.update({"telegram": {"owner": 0, "bot": bot["username"]}})
        self.store.note("telegram-seen", "0")
        return self.link

    @property
    def link(self) -> str:
        """Opening this in Telegram sends the secret code that pairs the phone."""
        return f"https://t.me/{self.settings['telegram']['bot']}?start={self.code}" if self.code and self.token else ""

    def disconnect(self) -> None:
        self.keys.drop("telegram-token")
        self.code = ""
        self.settings.update({"telegram": {"owner": 0, "bot": ""}})

    # Out
    async def send(self, text: str, buttons: list | None = None) -> None:
        if not self.ready:
            return
        text = plain(text)
        parts = [text[i:i + 4000] for i in range(0, len(text), 4000)]
        for n, part in enumerate(parts):
            extra = {"reply_markup": {"inline_keyboard": [buttons]}} if buttons and n == len(parts) - 1 else {}
            await self._call("sendMessage", chat_id=self.settings["telegram"]["owner"], text=part,
                             link_preview_options={"is_disabled": True}, **extra)

    async def _card(self, approval: dict) -> None:
        if looks_private(approval["preview"]) or self._is_private(approval.get("task")):
            return await self.send("A private item needs your yes. Open Atom on your Mac.")
        await self.send(approval["preview"][:3500], [
            {"text": "Approve", "callback_data": f"y:{approval['id']}"}, {"text": "Reject", "callback_data": f"n:{approval['id']}"}])

    def _is_private(self, task: str | None) -> bool:
        row = self.store.task(task) if task else None
        return bool(row and row["private"])

    # In
    async def run(self) -> None:
        """Listen for as long as Atom runs. Telegram keeps messages for a day while the Mac is asleep."""
        worker = asyncio.create_task(self._work())
        try:
            while True:
                if not self.token or self.store.stopped:
                    await asyncio.sleep(2)
                    continue
                try:
                    await self.look()
                except ToolError:
                    await asyncio.sleep(15)
        finally:
            worker.cancel()

    async def look(self, wait: int = 50) -> None:
        seen = int(self.store.note("telegram-seen") or 0)
        for update in await self._call("getUpdates", offset=seen + 1, timeout=wait, allowed_updates=["message", "callback_query"]):
            self.store.note("telegram-seen", str(update["update_id"]))  # first, so nothing is ever done twice
            with suppress(KeyError, TypeError):
                await self._sort(update)

    async def _sort(self, update: dict) -> None:
        press, message = update.get("callback_query"), update.get("message")
        sender = (press or message)["from"]["id"]
        if message and message["chat"]["type"] != "private":
            return
        owner = self.settings["telegram"]["owner"]
        if message and not owner and self.code:
            given = message.get("text", "").removeprefix("/start").strip()
            if hmac.compare_digest(given.encode(), self.code.encode()):
                self.code = ""
                self.settings.update({"telegram": {"owner": sender}})
                await self.send("Hello. This phone is now connected to your Atom.")
            return
        if not owner or sender != owner:
            return
        if press:
            with suppress(ToolError):  # Telegram forgets old button presses
                await self._call("answerCallbackQuery", callback_query_id=press["id"])
            return await self._press(press.get("data", ""))
        text = message.get("text") or message.get("caption") or ""
        if text.strip().lower().strip("/.! ") in ("stop", "stop everything"):
            self.atom.stop()
            return await self.send("Stopped. Turn me back on from the Mac.")
        self.waiting.put_nowait(message)
        with suppress(ToolError):
            await self._call("sendChatAction", chat_id=owner, action="typing")

    async def _press(self, data: str) -> None:
        kind, _, approval_id = data.partition(":")
        approval = self.store.approval(approval_id)
        if not approval or approval["status"] != "pending":
            return await self.send("That request is no longer open.")
        if kind == "n":
            self.atom.reject(approval_id)
            return await self.send("Rejected. Nothing was done.")
        if approval["level"] == "confirm":
            self.phrase_for = approval_id
            return await self.send("This one is important. To go ahead, reply: Yes, I confirm")
        self.waiting.put_nowait({"approve": approval_id, "phrase": ""})

    async def _work(self) -> None:
        while True:
            message = await self.waiting.get()
            await self.atom.free()
            job = asyncio.create_task(self.answer(message))
            self.atom.jobs.add(job)
            job.add_done_callback(self.atom.jobs.discard)
            await asyncio.wait([job])
            if not job.cancelled() and (error := job.exception()):
                self.store.log("telegram", "failed", {"why": type(error).__name__})
                with suppress(ToolError):
                    await self.send("Something went wrong inside Atom. Nothing was repeated.")

    async def _hear(self, message: dict) -> str:
        sound = message.get("voice") or message.get("audio")
        if not sound:
            return ""
        if not self.ears.ready:
            await self.send("I can't understand voice notes yet. Press Talk on the Mac once to set that up.")
            return ""
        if sound.get("duration", 0) > 290:
            await self.send("That was over five minutes. Try it in shorter parts.")
            return ""
        found = await self._call("getFile", file_id=sound["file_id"])
        try:
            data = (await self.http.get(f"{self.host}/file/bot{self.token}/{found['file_path']}")).content
            heard = hide_secrets(await asyncio.to_thread(lambda: self.ears.hear(voice_samples(data))))
            text = await self.atom.tidy(heard) if heard else ""
        except (httpx.HTTPError, EarsError):
            text = ""
        await self.send(f"I heard: “{text}”" if text else "I couldn't make out that voice note.")
        return text

    async def answer(self, message: dict) -> None:
        phrase = message.get("text", "").strip()
        if self.phrase_for and phrase.rstrip(".!").lower() == PHRASE:
            message, self.phrase_for = {"approve": self.phrase_for, "phrase": phrase}, None
        if "approve" in message:
            events = self.atom.approve(message["approve"], message["phrase"])
        else:
            self.phrase_for = None
            text = message.get("text") or await self._hear(message)
            if not text or text.startswith("/start"):
                return
            if self.first_contact:
                await self.first_contact()
            events = self.atom.ask(text[:20_000])
        said, extra, cards, before = "", [], [], self.store.last_id()
        async for event in events:
            kind = event["type"]
            if kind == "text":
                said += event["text"]
            elif kind == "redo":
                said = ""
            elif kind == "held":
                extra.append("Part of this is private, so I kept it on your Mac. Open Atom there if you want to share it with " + event["to"].split(",")[0] + ".")
            elif kind == "approval":
                cards.append(event)
            elif kind in ("error", "note") or kind == "action" and event["text"]:
                extra.append(event["text"])
        private = any(m["private"] for m in self.store.messages_after(before))
        for text in ("\n".join(extra), said):
            if text.strip():
                await self.send(ON_THE_MAC if private or looks_private(text) else text)
        for card in cards:
            await self._card(self.store.approval(card["id"]))
