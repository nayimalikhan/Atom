"""After each message, notices a promise or a decision the owner made in passing.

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
                elif kind == "promise" and promises.spot(line) and not listed and self._may("list.change"):
                    job = promises.spot(named) if named else ""
                    if promises.only_a_job(line):
                        done.add(line)
                    if text := self.promises.keep(line, job, message):
                        said.append(f"I’ll hold you to it: {text}")
        self.store.note("noticed", str(message["id"]))
        if said:
            self.store.add_message("kept", "\n".join(said) if len(said) == 1 else "\n".join("- " + s for s in said), bool(message["private"]))
        return done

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
    session.extras = {"response_format": {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": shape}}, **session.extras}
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
