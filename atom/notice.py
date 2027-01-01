"""After each message, notices a promise or a decision the owner made in passing, and when an old decision should be looked at again.

Code finds the lines that could be one, so most messages cost nothing. The AI on this Mac only says which they are, and
what "it" or "them" stands for. Its words count only if the owner or Atom really used them.
"""

import json
import re
import time

from . import decisions, promises
from .brains import START_AGAIN, BrainError
from .learn import DENIES, FILLER, PASTED, _words
from .privacy import REMOVED

SYSTEM = """You sort lines a person, called the owner, just said to their assistant. Reply with JSON only.
For each line give kind:
- promise: the owner really means to do a job in the real world later, such as calling, sending, buying, writing or finishing something
- decision: the owner has made up their mind between ways to go in their life or work
- neither: talk about this chat, a wish, a guess, a feeling, a story about the past, somebody else's job, or a job for the assistant
Also give named: the same words again, but with "it", "them", "that" or "the second one" replaced by what it stands for in the earlier lines. Change nothing else."""
TURNED = """A person, called the owner, once decided something and said what would change their mind. Now they said something new. Reply with JSON only.
For each numbered decision, say if that turning point has really happened:
- happened: the new message plainly says that it is true now
- not: it is about something else, or says it has not happened, or it is only a plan, a wish, a worry, a question or a maybe
If you are not sure, say not."""
SAME = """Two sentences. Do they speak of the same thing, or of two different things? Reply with JSON only.
- same: both are about the same thing, even if one names it in other words or more closely
- different: what happened in the second sentence happened to another thing, person or place
Example: "I will keep the red bike, unless it breaks." and "The washing machine broke." gives {"things": "different"}
Example: "I will keep the red bike, unless it breaks." and "The bike's chain broke today." gives {"things": "same"}"""
MAYBE = re.compile(r"\b(?:if|unless|whether|might|maybe|perhaps|would|could|hope|hopefully|wish|imagine|suppose)\b", re.IGNORECASE)
LAST = 2 * 86_400  # what was said longer ago is no longer followed up


def trusted(named: str, line: str, context: str) -> str:
    """The AI's version only fills in names: nothing new, nothing lost, nothing turned around."""
    named = " ".join(str(named).split()).strip(" .\"“”")
    own, new = _words(promises.VAGUE.sub(" ", line)), _words(named)
    if not named or len(named) > 300 or new - _words(line) - _words(context) or own - new - FILLER - {"first", "secon", "last"}:
        return ""
    return "" if len(DENIES.findall(named)) != len(DENIES.findall(line)) or promises.VAGUE.search(named) and named.lower() != line.lower().strip(" .") else named


class Notice:
    def __init__(self, store, gate, local, kept: promises.Promises, diary: decisions.Decisions):
        self.store, self.gate, self.local, self.promises, self.decisions = store, gate, local, kept, diary

    def _may(self, rule: str) -> bool:
        return self.gate.level(rule) in ("go", "tell")

    def _candidates(self, message: dict) -> dict[int, tuple[str, str]]:
        """Lines worth asking about, each with the line that follows it."""
        text = message["text"]
        if len(text) > 2_000 or PASTED.search(text) or REMOVED in text:
            return {}
        lines = [p.strip(" -*•\t") for p in re.split(r"(?<=[.!?])\s+|\n+", text) if p.strip(" -*•\t")]
        pairs = zip(lines, [*lines[1:], ""], strict=True)
        return {n: (line, after) for n, (line, after) in enumerate(pairs, 1) if len(line) <= 400 and (promises.spot(line) or decisions.spot(line))}

    async def read(self, message: dict, before: dict | None, busy=lambda: False) -> set[str]:
        """Called for each message, oldest first. Returns the lines that need no note of their own. Raises BrainError if the AI isn't there, so the message waits."""
        if message["id"] <= int(self.store.note("noticed") or 0):
            return set()
        found = self._candidates(message) if time.time() - message["at"] < LAST else {}
        said, done = [], set()
        reopened = await self._turned(message, busy) if time.time() - message["at"] < LAST else []
        if found:
            earlier = "\n".join(f"{'Owner' if m['role'] == 'user' else 'Assistant'}: {m['text'][:400]}"
                                for m in self.store.messages_before(message["id"], 6) if m["role"] in ("user", "atom") and message["at"] - m["at"] < 3_600)
            sorted_out = await self._ask(earlier, message["text"], {n: line for n, (line, _) in found.items()}, busy)
            listed = any("add_to_list" in (m["record"] or "") for m in self.store.messages_after(message["id"])[:6] if m["task"] and m["task"] == message["task"])
            for n, (line, after) in found.items():
                kind, named = sorted_out.get(n, ("neither", ""))
                named = trusted(named, line, f"{earlier} {message['text']}")
                # The wording has to agree with the AI, so neither can make one up alone.
                if kind == "decision" and decisions.spot(line) and not decisions.ABOUT_THE_CHAT.search(named or line) and self._may("memory.facts"):
                    if entry := self.decisions.keep(line, after, named, message):
                        said.append(f"In your decision diary: {entry['text']}")
                        if decisions.WHY.match(after):
                            done.add(after)
                        if entry["flip"]:  # it is in the diary, so it isn't a fact as well
                            done |= {p.strip(" -*•\t") for p in re.split(r"(?<=[.!?])\s+|\n+", message["text"]) if decisions.FLIP.match(p.strip()) and entry["flip"] in p}
                elif kind == "promise" and promises.spot(line) and not listed and self._may("list.change"):
                    job = promises.spot(named) if named else ""
                    if promises.only_a_job(line):
                        done.add(line)
                    if text := self.promises.keep(line, job, message):
                        said.append(f"I’ll hold you to it: {text}")
        self.store.note("noticed", str(message["id"]))
        private = bool(message["private"]) or any(d["private"] for d in reopened)
        said += [self.decisions.reopen(d) for d in reopened]
        if said:
            self.store.add_message("kept", "\n".join(said) if len(said) == 1 else "\n".join("- " + s for s in said), private)
        return done

    async def _turned(self, message: dict, busy) -> list[dict]:
        """Decisions whose turning point this message says has come. Questions and maybes never count."""
        text = message["text"]
        if len(text) > 2_000 or PASTED.search(text) or REMOVED in text:
            return []
        plain = " ".join(p for p in re.split(r"(?<=[.!?])\s+|\n+", text) if not p.rstrip().endswith("?") and not MAYBE.search(p))
        near = {n: d for n, d in enumerate(self.decisions.touched(plain), 1) if message["at"] > d["at"]}
        if not near:
            return []
        if not await self.local.find():
            raise BrainError("The AI on this Mac isn't running.")
        row = {"type": "string", "enum": ["happened", "not"]}
        shape = {"type": "object", "additionalProperties": False, "required": [str(n) for n in near], "properties": {str(n): row for n in near}}
        asked = "\n".join(f"{n}. Decided: {d['text']} Would change their mind if: {d['flip']}" for n, d in near.items()) + f"\n\nThe owner now says: {plain}"
        said = await answer(self.local, TURNED, asked, shape, 20 + 15 * len(near), busy)
        # Asked apart, because the small AI gets both wrong when it has to think of them at once.
        one = {"type": "object", "additionalProperties": False, "required": ["things"], "properties": {"things": {"type": "string", "enum": ["same", "different"]}}}
        return [d for n, d in near.items() if said.get(str(n)) == "happened" and
                (await answer(self.local, SAME, f"1. {d['text'].rstrip('.')}, unless {d['flip'].rstrip('.')}.\n2. {plain}", one, 20, busy)).get("things") == "same"]

    async def _ask(self, earlier: str, whole: str, lines: dict[int, str], busy) -> dict[int, tuple[str, str]]:
        if not await self.local.find():
            raise BrainError("The AI on this Mac isn't running.")  # it is never started just for this
        row = {"type": "object", "additionalProperties": False, "required": ["kind", "named"],
               "properties": {"kind": {"type": "string", "enum": ["promise", "decision", "neither"]}, "named": {"type": "string"}}}
        shape = {"type": "object", "additionalProperties": False, "required": [str(n) for n in lines], "properties": {str(n): row for n in lines}}
        asked = (f"Earlier:\n{earlier}\n\n" if earlier else "") + f"The owner's whole message: {whole}\n\nLines to sort:\n" + "\n".join(f"{n}. {line}" for n, line in lines.items())
        said = await answer(self.local, SYSTEM, asked, shape, 60 + 90 * len(lines), busy)
        return {n: (r.get("kind"), r.get("named") or "") for n in lines if isinstance(r := said.get(str(n)), dict)}


async def answer(local, system: str, text: str, shape: dict, longest: int, busy=lambda: False) -> dict:
    """One small JSON answer from the AI on this Mac, or nothing if it makes no sense."""
    session, out = await local.start(system, [{"role": "user", "content": text}], []), ""
    session.longest = longest
    session.extras = {"response_format": {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": shape}}, **session.extras, "temperature": 0}  # the same question gets the same answer
    async for piece in session.step():
        if busy():
            raise InterruptedError
        out = "" if piece == START_AGAIN else out + piece if isinstance(piece, str) else out
    found = re.search(r"\{.*\}", out, re.DOTALL)
    try:
        said = json.loads(found[0]) if found else {}
    except ValueError:
        said = {}
    return said if isinstance(said, dict) else {}
