""" "Where was I?" Atom answers from its own record: where the owner left off, what is undecided and what is open.

Code finds all of that. The AI on this Mac then says which doubts still stand and suggests one small next step, and
when its answer doesn't hold up, the record decides.
"""

import re
import time
from collections.abc import AsyncIterator
from datetime import datetime

from . import decisions, promises
from .asking import answer
from .brains import BrainError
from .learn_words import GLUE, _words
from .memory import Memory, stems, told
from .privacy import looks_private

ASKED = re.compile(
    r"(?:(?:hey|hi|hello|ok|okay|so|atom|please|can you|could you|tell me|remind me|wait|now)[\s,.!]+)*"
    r"(?:where (?:was|were) (?:i|we)(?: (?:at|up to))?|where (?:i|we) (?:was|were|left off|stopped)|where (?:did|had) (?:i|we) (?:leave off|left off|stop|stopped|get to|leave it|leave things)"
    r"|what (?:was|were) (?:i|we) (?:doing|working on|up to|in the middle of)|where (?:are|do) (?:we|i) (?:stand|(?=with|on))"
    r"|(?:catch me up|bring me up to speed|get me up to speed)|(?:let['’]?s )?pick up where (?:i|we) left off|what['’]?s (?:still )?(?:open|undecided|left to do)(?= (?:on|with|for)))"
    r"(?: again| last| last time| now| yesterday| last night| before)*(?:\s*(?:with|on|about|for|in)\s+(?P<topic>.+?))?(?: again| last time| please)*[\s?.!]*", re.IGNORECASE)
NOT_A_TOPIC = re.compile(r"(?:the )?(?:\d{4}|mon|tues|wednes|thurs|fri|satur|sun|yester|to)?(?:day|\d{4}|january|february|march|april|may|june|july|august|september|october|november|"
                         r"december|last (?:week|month|year|night)|this morning|time|life|my life)(?: \w+)?", re.IGNORECASE)
DOUBT = re.compile(r"\b(?:not sure|unsure|haven['’]t decided|can['’]t decide|undecided|torn between|don['’]t know (?:if|whether|which|what|how)|still (?:need|have) to decide|"
                   r"no idea (?:if|whether|which|how)|should (?:i|we)|wondering|stuck on|can['’]t (?:choose|pick))\b", re.IGNORECASE)
PICKS = re.compile(r"(?:choose|pick|select|decide|go with|settle|use|finali[sz]e)\b", re.IGNORECASE)
BETWEEN = re.compile(r"\bbetween (.+? (?:and|or) .+?)[\s.!?]*$", re.IGNORECASE)
GAP, LONG, BACK = 3 * 3600, 600, 1_500  # a new sitting begins after three hours. What follows within ten minutes belongs to it
SYSTEM = """You help a person, called the owner, pick up where they left off. Reply with JSON only.
- open: the numbers of the doubts that the later lines have not settled
- next: one small, concrete step the owner can do now, in under 15 words, starting with a verb. Use only what is in the lines, never a new name, tool, date or number. \
Don't say that anything is done."""


def _quote(text: str, longest: int = 180) -> str:
    text = " ".join(re.sub(r"[#*|`>_]+", " ", text).split())
    return text if len(text) <= longest else re.sub(r"\s+\S*$", "", text[:longest]) + "…"


def _ago(at: float, now: float) -> str:
    day, today = datetime.fromtimestamp(at), datetime.fromtimestamp(now)
    days = (today.date() - day.date()).days
    return f"{'today' if days == 0 else 'yesterday' if days == 1 else f'on {day:%A}' if days < 7 else f'on {day.day} {day:%B}'} at {day:%H:%M}"


class Recall:
    def __init__(self, store, memory: Memory, diary: decisions.Decisions, local, now=time.time, pages=None):
        self.store, self.memory, self.diary, self.local, self.now, self.pages = store, memory, diary, local, now, pages

    def asked(self, text: str) -> str | None:
        """None if this is something else. Otherwise what it is about, or "" for whatever was last."""
        found = ASKED.fullmatch(text.strip())
        if not found:
            return None
        topic = (found["topic"] or "").strip(" .?!\"“”")
        return None if topic and NOT_A_TOPIC.fullmatch(topic) or len(topic.split()) > 8 else topic

    def _about(self, topic: str):
        """A test for whether a text speaks of the topic."""
        words, plain = stems(topic), re.compile(rf"\b{re.escape(topic)}\b", re.IGNORECASE)
        enough = len(words) if len(words) < 3 else len(words) - 1
        return lambda text: bool(plain.search(text) or words and len(words & stems(text)) >= enough)

    def gather(self, topic: str, before: int | None) -> dict:
        shown = re.sub(r"(?i)^(?:my|our)\b", "your", topic)
        topic = re.sub(r"^(?:the|my|our|this|that)\s+", "", topic, flags=re.IGNORECASE)
        rows = [m for m in self.store.messages_before(before or self.store.last_id() + 1, BACK) if m["role"] in ("user", "atom")]
        skip = {m["task"] for m in rows if m["role"] == "user" and m["task"] and (self.asked(m["text"]) is not None or len(_words(m["text"])) < 2)}
        rows = [m for m in rows if m["task"] not in skip or not m["task"] and len(_words(m["text"])) >= 2]
        own = [m for m in rows if m["role"] == "user"]
        about = self._about(topic) if topic else None
        if about:
            on, last = [], None
            others = [self._about(t["name"]) for t in self.memory.map.things() if t["kind"] in ("project", "channel") and not about(t["name"])]
            for m in own:
                if about(m["text"]) or last and m["at"] - last < LONG and not any(other(m["text"]) for other in others):
                    on.append(m)
                    last = m["at"]
            own = on
        else:
            sitting = own[-1:]
            for m in reversed(own[:-1]):
                if sitting[0]["at"] - m["at"] > GAP or len(sitting) >= 12:
                    break
                sitting.insert(0, m)
            own = sitting
        own = own[-12:]
        reply = next((m for m in reversed(rows) if own and m["role"] == "atom" and m["id"] > own[-1]["id"] and (m["task"] == own[-1]["task"] or not own[-1]["task"])), None)
        items = self.memory.items()
        if about:
            items = [i for i in items if about(i["text"])]
            decided = [d for d in self.diary.all() if about(f"{d['text']} {d['why']}")][:2]
            notes = self.memory.map.near(topic)[0]
            known = [m for m in self.memory.all() if m["kind"] == "fact" and (m["id"] in notes or about(m["text"]))][:3]
        else:
            said = set().union(*(stems(m["text"]) for m in own))
            items = [i for i in items if promises.waiting(i) or i["due"] and i["due"] < self.now() + 2 * 86_400 or len(stems(i["text"]) & said) > 1][:4]
            decided, known = [d for d in self.diary.all() if own and d["at"] >= own[0]["at"]][:2], []
        found = {"topic": shown, "own": own, "reply": reply, "items": items[:5], "decided": decided, "known": known, "doubts": self._doubts(own, decided, topic),
                 "also": self._also(own) if not about else [], "unfinished": self.store.unfinished_tasks() if not about else [], "helped": False, "ruled": []}
        if page := self.pages and topic and self.pages.about(topic):
            found["ruled"] = page["body"].get("ruled out", [])[-3:]
        found["private"] = any(m["private"] for m in [*own, *([reply] if reply else []), *found["items"], *decided, *known]) or bool(found["ruled"] and page["private"])
        return found

    def _doubts(self, own: list[dict], decided: list[dict], topic: str) -> list[str]:
        """The owner's own words of doubt, unless a later decision is about the same thing."""
        out, enough = [], 1 if topic else 2  # the topic itself is in all of them, so it proves nothing
        for m in own:
            for line in re.split(r"(?<=[.!?])\s+|\n+", m["text"]):
                settled = any(d["at"] >= m["at"] and len((_words(line) & _words(d["text"])) - decisions.SMALL - _words(topic)) >= enough for d in decided)
                if DOUBT.search(line) and not settled and len(line) < 300 and line.strip() not in out:
                    out.append(line.strip())
        return out[-4:]

    def _also(self, own: list[dict]) -> list[tuple[str, float]]:
        """Other projects the owner spoke of in the last two weeks."""
        since, here, out = self.now() - 14 * 86_400, " ".join(m["text"] for m in own), []
        recent = [m for m in self.store.messages_before(self.store.last_id() + 1, 400) if m["role"] == "user" and m["at"] > since and not m["private"]]
        for thing in self.memory.map.things():
            if thing["kind"] not in ("project", "channel") or looks_private(thing["name"]):
                continue
            about = self._about(thing["name"])
            if not about(here) and (last := next((m for m in reversed(recent) if about(m["text"])), None)):
                out.append((thing["name"], last["at"]))
        return sorted(out, key=lambda t: -t[1])[:3]

    async def tell(self, found: dict, call: bool) -> AsyncIterator[str]:
        """First what is certain, at once. Then what is still open, with a next step."""
        own, now = found["own"], self.now()
        if not own and not found["items"] and not found["decided"] and not found["known"]:
            yield f"I can’t find anything about {found['topic']} yet. Tell me where it stands and I’ll keep track from here." if found["topic"] else \
                "We haven’t started on anything yet. Tell me what you’re working on, and I’ll keep your place."
            return
        if own:
            said = _quote(own[-1]["text"])
            first = f"You left off{' with ' + found['topic'] if found['topic'] else ''} {_ago(own[-1]['at'], now)}. " + (f"You said: “{said}”" if not call else f"You’d said: {said.rstrip('.')}.")
            if found["reply"] and not call:
                first += f"\n\nI answered: “{_quote(found['reply']['text'])}”"
            yield first
        elif found["known"]:
            yield f"We haven’t talked about {found['topic']} lately. What I know: {' '.join(m['text'] for m in found['known'])}"
        else:
            yield f"We haven’t talked about {found['topic']} lately, but it isn’t finished."
        open_, step = await self._next(found)
        if call:
            parts = [f"Still undecided: {_quote(open_[-1], 120)}" if open_ else "", f"On your list: {found['items'][0]['text'].rstrip('.')}." if found["items"] else "", f"Next small step: {step}" if step else ""]
            yield " " + " ".join(p for p in parts if p)
            return
        blocks = [self._block("Still undecided", [f"“{_quote(line)}”" for line in open_]),
                  self._block("Decided", [re.sub(r"^.*?: ", "", self.diary.line(d)) for d in found["decided"]]),
                  self._block("Ruled out", [f"“{_quote(e['line'])}”" for e in found["ruled"]]),
                  self._block("On your list", [i["text"] + (f", {told(i['due'])}" if i["due"] else "") for i in found["items"]]),
                  self._block("Unfinished", [_quote(t["goal"], 120) for t in found["unfinished"][:2]]),
                  f"**Next small step:** {step}" if step else "",
                  "Also in motion: " + ", ".join(f"{name} ({_ago(at, now).rsplit(' at ', 1)[0].removeprefix('on ')})" for name, at in found["also"]) + "." if found["also"] else ""]
        if rest := "\n\n".join(b for b in blocks if b):
            yield "\n\n" + rest

    @staticmethod
    def _block(title: str, rows: list[str]) -> str:
        return f"**{title}**\n" + "\n".join(f"- {r}" for r in rows) if rows else ""

    async def _next(self, found: dict) -> tuple[list[str], str]:
        """Which doubts still stand, and one small step. Without a good answer from the AI, the oldest open thing is the step."""
        doubts, items = found["doubts"], found["items"]
        material = [_quote(m["text"], 300) for m in found["own"][-8:]]
        if found["reply"]:
            material.append("Assistant: " + _quote(found["reply"]["text"], 500))
        material += [f"On the list: {i['text']}" for i in items] + [f"Decided: {d['text']}" for d in found["decided"]] + [f"Known: {m['text']}" for m in found["known"]]
        shape = {"type": "object", "additionalProperties": False, "required": ["open", "next"], "properties": {
            "open": {"type": "array", "items": {"type": "integer"}, "maxItems": 4}, "next": {"type": "string"}}}
        asked = "Lines, oldest first:\n" + "\n".join(material) + "\n\nDoubts:\n" + ("\n".join(f"{n}. {d}" for n, d in enumerate(doubts, 1)) or "none")
        try:
            said = await answer(self.local, SYSTEM, asked, shape, 120)
        except BrainError:
            said = {}
        if isinstance(said.get("open"), list):
            doubts = [d for n, d in enumerate(doubts, 1) if n in said["open"]]
        step = " ".join(str(said.get("next") or "").split()).strip(" .\"“”")
        if doubts and PICKS.match(step) and not re.search(r"\b(?:or|between)\b", step):  # the choice is the owner's
            between = BETWEEN.search(doubts[-1])
            return doubts, f"Decide between {between[1]}." if between else f"Settle this one: “{_quote(doubts[-1], 120)}”."
        if self._sound(step, " ".join(material)):
            found["helped"] = True
            return doubts, step[:1].upper() + step[1:] + "."
        fallback = items[0]["text"] if items else f"settle this one: “{_quote(doubts[-1], 120)}”" if doubts else ""
        return doubts, fallback and fallback[:1].upper() + fallback[1:].rstrip(".") + "."

    @staticmethod
    def _sound(step: str, material: str) -> bool:
        """A step has to come from the record: no new names or numbers, and nothing claimed as done."""
        if not step or len(step.split()) > 20 or "?" in step or not stems(step) & stems(material) or looks_private(step) and not looks_private(material):
            return False
        names = set(re.findall(r"(?<=\s)[A-Z][\w-]+", step)) | set(re.findall(r"\b\d[\d:.,]*\b", step))
        if any(n.lower() not in material.lower() for n in names if n.lower() not in GLUE):
            return False
        return not re.search(r"\b(?:done|finished|already|completed|I|assistant|atom|owner)\b", step)
