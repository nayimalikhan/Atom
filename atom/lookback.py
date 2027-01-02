"""Once a day, after the owner has gone quiet, Atom looks back over that day's talks with the free AI on this Mac.

It looks for one thing that needs the owner: two things they said that can't both hold. Code finds the pairs, by time or by
words they share, and the AI has to say twice, asked both ways round, that only one can be true. What comes of it is at most
one question on the home screen. Looking back finds consequences between what was said, never motives, and never changes
a memory, a decision or a page by itself.
"""

import json
import re
import time
from datetime import datetime, timedelta

from . import decisions, times
from .asking import answer
from .brains import BrainError
from .memory import stems
from .pages import QUIET, Pages
from .privacy import looks_private

EVENING = 18  # before this hour the day isn't over
PAIRS, KEEP = 6, 14 * 86_400
SCHEMA = """
CREATE TABLE IF NOT EXISTS clashes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, old TEXT NOT NULL, new TEXT NOT NULL, old_at REAL NOT NULL, new_at REAL NOT NULL,
  why TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'open', UNIQUE (old, new));
"""
SYSTEM = """Two things the same person said, at different moments. Can they both hold? Reply with JSON only.
- both: both can be true or done together, or the second only adds to the first
- one: they get in each other's way, so the person has to choose
- apart: they have nothing to do with each other
If you are not sure, say both."""
DID = re.compile(r"\b(?:did|was|were|went|had|yesterday|last (?:week|month|year|night)|ago)\b", re.IGNORECASE)
NUMBER = re.compile(r"\b(?:\d[\d.,:]*|one|two|three|four|five|six|seven|eight|nine|ten|twelve|fifteen|twenty|thirty|half|no|not|never|without)\b")
NEVER = re.compile(r"\b(?:health|doctor|hospital|pills?|tablets?|medicine|diet|mother|father|mom|mum|dad|parents?|sister|brother|wife|husband|partner|girlfriend|boyfriend|son|daughter|"
                   r"salary|loan|debt|rent|savings?|bank|invest\w*)\b", re.IGNORECASE)


class LookBack:
    def __init__(self, store, memory, diary: decisions.Decisions, pages: Pages, local, now=time.time):
        self.store, self.db, self.memory, self.diary, self.pages, self.local, self.now = store, store.db, memory, diary, pages, local, now
        self.db.executescript(SCHEMA)

    def _day(self) -> str:
        """The day to look back on, or nothing. Once the evening has come it is today. Before that, yesterday if it was missed."""
        now = datetime.fromtimestamp(self.now())
        day = now.date() if now.hour >= EVENING else now.date() - timedelta(days=1)
        return "" if (self.store.note("looked-back") or "") >= day.isoformat() else day.isoformat()

    async def catch_up(self, busy=lambda: False) -> None:
        last = [m for m in self.store.messages_before(self.store.last_id() + 1, 20) if m["role"] == "user"]
        day = self._day()
        if not day or self.pages.waiting() or last and last[-1]["at"] > self.now() - QUIET:
            return
        try:
            for old, new, why in self.pairs(day):
                if await self._only_one(old["text"], new["text"], busy) and await self._only_one(new["text"], old["text"], busy):
                    self.db.execute("INSERT OR IGNORE INTO clashes (at, old, new, old_at, new_at, why) VALUES (?,?,?,?,?,?)",
                                    (self.now(), old["text"], new["text"], old["at"], new["at"], why))
                    break  # one a day is enough
        except (BrainError, InterruptedError):
            return
        self.store.note("looked-back", day)

    async def _only_one(self, first: str, second: str, busy) -> bool:
        shape = {"type": "object", "additionalProperties": False, "required": ["it"], "properties": {"it": {"type": "string", "enum": ["both", "one", "apart"]}}}
        return (await answer(self.local, SYSTEM, f"First: {first}\nSecond: {second}", shape, 30, busy)).get("it") == "one"

    def pairs(self, day: str) -> list[tuple[dict, dict, str]]:
        """What was said that day beside what stands from before. Private things, health, family and money are left alone."""
        begin = datetime.fromisoformat(day).timestamp()
        end, rows = begin + 86_400, []

        def add(text, at, kind, due=None):
            text = " ".join(text.split()).rstrip(".")
            if not looks_private(text) and not NEVER.search(text) and not DID.search(text):
                rows.append({"text": text, "at": at, "kind": kind, "due": due})

        for page in self.pages.all():
            if not page["private"]:
                for kind in ("limit", "next", "decided"):
                    for e in page["body"].get(kind, []):
                        add(e["line"], e["at"], kind, self._moment(e["line"], e["at"]))
        for d in self.diary.all():
            if not d["private"] and not d["outcome"]:
                add(d["text"], d["at"], "decided")
        for item in self.memory.items():
            if not item["private"]:
                add(item["text"], item["at"], "item", item["due"])
        today = [r for r in rows if begin <= r["at"] < end]
        out, seen = [], set()
        for new in today:
            for old in rows:
                if old["at"] >= new["at"] or old["at"] < end - 60 * 86_400 or self._alike(old["text"], new["text"]) or {old["kind"], new["kind"]} == {"next"}:
                    continue
                together = bool(old["due"] and new["due"] and abs(old["due"] - new["due"]) < 1_800 and datetime.fromtimestamp(new["due"]).hour not in (times.MORNING, times.EVENING))
                shared = len((stems(old["text"]) & stems(new["text"])) - decisions.SMALL)
                if (together or shared > 1 and {old["kind"], new["kind"]} & {"limit", "decided"}) and (old["text"], new["text"]) not in seen:
                    seen.add((old["text"], new["text"]))
                    out.append((together, shared, old, new))
        known = {(r["old"], r["new"]) for r in self.store._rows("SELECT old, new FROM clashes")}
        out = [o for o in out if (o[2]["text"], o[3]["text"]) not in known]
        out.sort(key=lambda o: (-o[0], -o[1]))
        return [(old, new, "time" if together else "words") for together, _, old, new in out[:PAIRS]]

    @staticmethod
    def _moment(line: str, at: float) -> float | None:
        moment, _ = times.read(line, datetime.fromtimestamp(at))
        return moment.timestamp() if moment else None

    @staticmethod
    def _alike(one: str, two: str) -> bool:
        """The same thing, filed twice."""
        if NUMBER.findall(one.lower()) != NUMBER.findall(two.lower()):
            return False  # "under two minutes" and "four minutes" share nearly every word
        a, b = stems(one), stems(two)
        return not a or not b or len(a & b) >= 0.8 * min(len(a), len(b))

    # Asking the owner
    def to_ask(self) -> dict | None:
        rows = self.store._rows("SELECT * FROM clashes WHERE state='open' AND at>? ORDER BY id DESC LIMIT 1", self.now() - KEEP)
        if not rows:
            return None
        r = rows[0]
        if r["why"] == "time":
            text = f"These two seem to fall at the same time: “{r['old']}” and “{r['new']}”. Which one goes ahead?"
        else:
            at = datetime.fromtimestamp(r["old_at"])
            text = f"On {at.day} {at:%B} you said: “{r['old']}”. Later you said: “{r['new']}”. I don’t see how both can hold. Which one counts?"
        return {"key": f"clash-{r['id']}", "kind": "clash", "clash": r["id"], "text": text}

    def stands(self, number: int) -> bool:
        return bool(self.store._rows("SELECT 1 FROM clashes WHERE id=? AND state='open'", number))

    def settled(self, number: int, text: str) -> None:
        """The owner's words are kept as they are. Without any, it was skipped and isn't asked again."""
        row = self.store._rows("SELECT * FROM clashes WHERE id=?", number)[0]
        self.db.execute("UPDATE clashes SET state=? WHERE id=?", (json.dumps(text) if text else "skipped", number))
        if text:
            self.memory.add(f"Between “{row['old'][:150]}” and “{row['new'][:150]}”: {text.rstrip('.')}.", "fact", "You answered my question")
