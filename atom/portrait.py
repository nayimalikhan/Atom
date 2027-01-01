"""A short summary of the owner, for the Memory screen. It is written again whenever what Atom remembers changes.

The AI on this Mac writes it, sentence by sentence, and says which notes each one comes from. Code drops any sentence that
says more than its notes do, and takes a sentence out the moment one of its notes is forgotten or corrected.
"""

import hashlib
import json
import re
import time

from .brains import START_AGAIN, BrainError
from .learn import CORRECTS, DENIES, _words
from .memory import Memory

PARTS = ["you", "people", "work", "likes", "routine", "plans"]
SYSTEM = f"""You write a short, warm summary of a person from the notes their assistant keeps. It speaks to them: "You love football."
In a note, "I" and "my" mean this person, and so does their own name.
Reply with JSON only: {{"sentences": [{{"about": "likes", "text": "...", "from": [3, 8]}}]}}
- about: one of {", ".join(PARTS)}.
- text: one natural sentence that starts with "You" or "Your". Bring notes that belong together into one sentence. Leave small details out when there are many notes.
- from: the numbers of the notes it comes from. All of them.
- Say only what the notes say, in their words. Never guess, praise, give a reason or add a detail.
- If two notes disagree, the higher number is newer. Say only what is true now.
- Few notes, few sentences. Never more than ten."""
ANSWER = {"type": "json_schema", "json_schema": {"name": "summary", "strict": True, "schema": {
    "type": "object", "additionalProperties": False, "required": ["sentences"], "properties": {"sentences": {"type": "array", "maxItems": 10, "items": {
        "type": "object", "additionalProperties": False, "required": ["about", "text", "from"], "properties": {
            "about": {"type": "string", "enum": PARTS}, "text": {"type": "string"}, "from": {"type": "array", "items": {"type": "integer"}, "minItems": 1}}}}}}}}
# Words that only join things up. Any other word must come from the notes.
JOINS = _words("you your yours yourself also both while when whenever often usually still currently including such well together there then than more most other "
               "into over between during after before about around these those one two three who whose where keep keeps")
LIKING = _words("like likes love loves enjoy enjoys prefer prefers favorite favourite fan fond into")
PLAIN = _words("live lives work works use uses include includes")


class Portrait:
    def __init__(self, store, memory: Memory, local):
        self.store, self.memory, self.local, self.writing = store, memory, local, False
        memory.portrait = self

    def _facts(self) -> list[dict]:
        return [m for m in self.memory.all() if m["kind"] == "fact"]

    @staticmethod
    def _key(facts: list[dict]) -> str:
        return hashlib.sha256(json.dumps([(m["id"], m["text"]) for m in facts]).encode()).hexdigest()[:16]

    def _saved(self) -> dict:
        return json.loads(self.store.note("portrait") or '{"key": "", "at": 0, "sentences": []}')

    def prune(self) -> None:
        """A sentence goes with any note it came from."""
        saved, now = self._saved(), {m["id"] for m in self._facts()}
        stays = [s for s in saved["sentences"] if set(s["from"]) <= now]
        if len(stays) < len(saved["sentences"]):
            self.store.note("portrait", json.dumps({**saved, "key": "", "sentences": stays}))

    def look(self) -> dict:
        self.prune()
        saved, facts = self._saved(), self._facts()
        parts = [[{"text": s["text"], "from": s["from"]} for s in saved["sentences"] if s["about"] == part] for part in PARTS]
        return {"paragraphs": [p for p in parts if p], "at": saved["at"], "facts": len(facts), "stale": bool(facts) and saved["key"] != self._key(facts)}

    async def catch_up(self, busy=lambda: False) -> None:
        """Writes it again if anything changed, and steps aside the moment the owner asks for something."""
        facts = self._facts()
        if self.writing or not facts or busy() or not self.look()["stale"]:
            return
        self.writing = True
        try:
            notes, room = [], 7_000
            for m in facts:  # the newest first, if there are too many to read at once
                room -= len(m["text"]) + 8
                if room < 0:
                    break
                notes.insert(0, m)
            known = {m["id"]: m["text"] for m in notes}
            asked = "The notes:\n" + "\n".join(f"{n}. {text}" for n, text in known.items())
            kept, wrong = self._check(await self._ask(asked, busy), known)
            if wrong or not kept:
                told = "".join(f"- {t}\n" for t in wrong)
                again, _ = self._check(await self._ask(asked + ("\n\nThese said something the notes don't say. Write it all again without that:\n" + told if told else ""), busy), known)
                used = {n for s in kept for n in s["from"]}
                kept += [s for s in again if not used & set(s["from"])]
            if self._key(self._facts()) == self._key(facts):  # nothing changed meanwhile
                self.store.note("portrait", json.dumps({"key": self._key(facts), "at": time.time(), "sentences": kept}))
        except (BrainError, InterruptedError):
            return  # the next look tries again
        finally:
            self.writing = False

    async def _ask(self, text: str, busy) -> list:
        session, out = await self.local.start(SYSTEM, [{"role": "user", "content": text}], []), ""
        session.longest = 900
        session.extras = {"response_format": ANSWER, **session.extras}
        async for piece in session.step():
            if busy():
                raise InterruptedError
            out = "" if piece == START_AGAIN else out + piece if isinstance(piece, str) else out
        found = re.search(r"\{.*\}", out, re.DOTALL)
        try:
            said = json.loads(found[0]).get("sentences") if found else []
        except ValueError:
            said = []
        return said if isinstance(said, list) else []

    @staticmethod
    def _check(said: list, known: dict[int, str]) -> tuple[list[dict], list[str]]:
        kept, wrong = [], []
        for s in said[:10]:
            if not isinstance(s, dict) or not isinstance(s.get("text"), str) or not isinstance(s.get("from"), list) or not s["text"].strip():
                continue
            text, source = " ".join(s["text"].split())[:400], [n for n in s["from"] if isinstance(n, int) and n in known]
            notes = " ".join(known[n] for n in source)
            have, words = _words(notes), _words(text)
            allowed = have | JOINS | PLAIN | (LIKING if LIKING & have else set())
            turned = bool(DENIES.search(text)) != bool(DENIES.search(notes)) and (bool(DENIES.search(text)) or not CORRECTS.search(re.sub(r"(?i)\bnot\b|n['’]t\b", "", notes)))
            if not source or len(source) < len(s["from"]) or words - allowed or turned:
                wrong.append(text)
            else:
                kept.append({"about": s["about"] if s.get("about") in PARTS else "you", "text": text, "from": source})
        return kept, wrong
