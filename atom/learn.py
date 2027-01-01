"""Keeps what the owner tells Atom, so nothing true is lost because an AI didn't think of saving it.

After each message, the AI on this Mac reads the owner's own words once more and points at the lines worth keeping.
Code does the rest: a note may only use words the owner really said, never a secret, never a new rule for Atom.
"""

import json
import re

from .brains import START_AGAIN, BrainError
from .memory import Memory, stems
from .privacy import REMOVED
from .tools import ToolError

SYSTEM = """You pick out what is worth remembering for years from what a person, called the owner, just said to their assistant.
Reply with JSON only: {"facts": [{"line": 1, "note": "...", "corrects": null}]}. Most messages have nothing, then reply {"facts": []}.
- Keep: who the people in the owner's life are, where they live and work, what they like, dislike or can't have, health, birthdays and other \
fixed dates, pets, belongings, routines, projects, the tools they use, plans and decisions they have made.
- Skip: questions, requests, jobs for a list, moods, small talk, what is only true right now, remarks about the assistant, guesses, and anything in "Already known".
- line: the number of the line the fact is in. If a line holds two facts, give two notes with the same line, and leave nothing out.
- note: one short complete sentence using only the owner's own words, with "I" and "my" kept as they are. Use the person's name instead of he or she if another line gives it.
- corrects: the number of an already known note that this line says is no longer true, or null."""
ANSWER = {"type": "json_schema", "json_schema": {"name": "facts", "strict": True, "schema": {
    "type": "object", "additionalProperties": False, "required": ["facts"], "properties": {"facts": {"type": "array", "maxItems": 6, "items": {
        "type": "object", "additionalProperties": False, "required": ["line", "note", "corrects"], "properties": {
            "line": {"type": "integer"}, "note": {"type": "string"}, "corrects": {"type": ["integer", "null"]}}}}}}}}
OPENING = re.compile(r"^(?:(?:hey|hi|hello|ok|okay|so|and|well|also|oh|please|atom|by the way|btw|actually|just so you know|fyi)\b[\s,.!:-]*)+", re.IGNORECASE)
REMEMBER = re.compile(r"^(?:(?:can|could|will) you |please |i (?:want|need) you to )*(?:remember|note|keep in mind|don['’]t forget)(?: that| this)?\b[\s:,]*"
                      r"(?!to\b|when\b|what\b|how\b|where\b|who\b|why\b|if\b|me\b|it\b)", re.IGNORECASE)
NOT_A_FACT = re.compile(
    r"(?:can|could|would|will|should|shall|may|do|does|did|is|are|was|were|am|have you|has|what|when|where|which|who|whose|why|how|remind|add|delete|remove|open|read|"
    r"list|show|save|write|draft|make|create|plan|tell|give|help|find|search|look|check|explain|compare|summari[sz]e|translate|forget|tick|mark|stop|"
    r"start|try|use|ask|send|book|call|play|let['’]?s|go ahead|carry on|thanks?|thank you|yes|no|sure|great|good|nice|cool|perfect)\b", re.IGNORECASE)
PASTED = re.compile(r"^(?:from|to|subject|sent|date):|^>|```|^dear\b|^(?:kind |best |warm )?regards\b|https?://\S+\s*\n", re.IGNORECASE | re.MULTILINE)
ABOUT_ATOM = re.compile(r"\b(?:you|your|yours|yourself|atom)\b", re.IGNORECASE)
TAG = re.compile(r"[\s,]+(?:ok|okay|alright|all right|right|please|yeah|yes|will you|can you|got it)\s*\?+$", re.IGNORECASE)
LIKELY = re.compile(r"\b(?:i|i['’]m|my|we|our)\b.*\b(?:like|love|hate|enjoy|prefer|favou?rite|always|never|every|usually|allergic|live|work|born|birthday|married|sister|brother|"
                    r"mother|father|wife|husband|son|daughter|friend|called|named)\b|\b(?:can['’]?t|cannot|don['’]?t) (?:stand|eat|drink|have|like)\b", re.IGNORECASE)
PLAINLY = re.compile(r"i (?:(?:really|also|absolutely|just|do|always) )*(?:love|like|enjoy|prefer|hate|dislike|adore|can['’]?t stand|(?:am|['’]m) allergic to) "
                     r"(?!it\b|this\b|that\b|these\b|those\b|them\b|how\b|what\b|when\b|the\b|your\b|you\b|both\b|one\b)[^,;]{3,80}", re.IGNORECASE)
FILLER = {"hones", "actua", "reall", "just", "also", "anywa", "basic", "think", "gues", "know", "well", "so", "very", "much", "then", "now", "too"}
CORRECTS = re.compile(r"\b(?:actually|instead|no longer|any ?more|not|now|changed|moved|wrong|correction|used to|stopped)\b|n['’]t\b", re.IGNORECASE)
DENIES = re.compile(r"\b(?:no|not|never|none|stopped|quit|used to|hate|dislike|except|unless|only|without|former|ex)\b|n['’]t\b", re.IGNORECASE)
GLUE = frozenset(re.findall(r"\S+", "i me my mine we our us a an the and or but is are am was were be been has have had do does of to in on at for with by from as it its this that who "
           "which he she they his her their him them s ali ali's named called name"))


def _words(text: str) -> set[str]:
    return {w if len(w) < 4 else w[:5].rstrip("s") for w in re.findall(r"[a-z0-9]+", text.lower().replace("’", "'")) if w not in GLUE}


def _neat(text: str) -> str:
    text = " ".join(text.split()).strip(" ,;:-").rstrip(".!")
    return text[:1].upper() + text[1:] + "." if text else ""


class Learn:
    def __init__(self, store, memory: Memory, gate, local):
        self.store, self.memory, self.gate, self.local, self.reading = store, memory, gate, local, False
        self.notice = None  # reads each message first for promises and decisions, once attached

    def _unread(self) -> list[dict]:
        """The first time, this goes back through what was said before Atom could do this."""
        done = self.store.note("learned")
        return self.store.messages_after(int(done) if done else max(0, self.store.last_id() - 600))

    async def catch_up(self, busy=lambda: False) -> None:
        """Reads what is waiting, oldest first, and steps aside the moment the owner asks for something."""
        if self.reading or self.gate.level("memory.facts") not in ("go", "tell"):
            return
        self.reading, kept = True, []
        try:
            before = None
            for message in self._unread():
                if message["role"] == "user":
                    if busy():
                        return
                    done = await self.notice.read(message, before, busy) if self.notice else set()
                    kept += await self._read(message, before, busy, done)
                if message["role"] == "atom":
                    before = message
                self.store.note("learned", str(message["id"]))
        except (BrainError, InterruptedError):
            return  # the message waits for the next time
        finally:
            self.reading = False
            if kept:
                notes = [self.memory.one(i) for i in dict.fromkeys(kept) if any(r["id"] == i for r in self.memory.all())]
                text = f"I'll remember: {notes[0]['text']}" if len(notes) == 1 else "I'll remember:\n" + "\n".join("- " + n["text"] for n in notes)
                if notes:
                    self.store.add_message("kept", text, any(n["private"] for n in notes))

    def _lines(self, text: str, question: str) -> list[tuple[str, bool]]:
        """The sentences that could hold a fact, and whether each is kept whatever the AI thinks: the owner asked for it, or plainly said what they like."""
        if len(text) > 2_000 or PASTED.search(text) or text.startswith("Please carry on with this unfinished task"):
            return []
        lines = []
        for part in re.split(r"(?<=[.!?])\s+|\n+", text):
            line = OPENING.sub("", part.strip(" -*•\t")).strip()
            asked = REMEMBER.match(line)
            line = TAG.sub("", line[asked.end():] if asked else line)
            line = line.rstrip("?") if asked else line
            if REMOVED in line or line.endswith("?") or NOT_A_FACT.match(line) or len(line) > 400:
                continue
            if len(line.split()) >= 3 or question and stems(line):
                lines.append((line, bool(asked or PLAINLY.fullmatch(line.rstrip(" .!")))))
        return lines[:12]

    async def _read(self, message: dict, before: dict | None, busy, done: set[str] = frozenset()) -> list[int]:
        reply = [m for m in self.store.messages_after(message["id"])[:6] if m["role"] == "atom" and m["task"] and m["task"] == message["task"]]
        if any(re.search(r"\bremember\b[^;]*: ", m["record"] or "") for m in reply):
            return []  # saved at the time. If it is gone now, the owner wanted it gone
        asked = re.findall(r"[^.!?\n]+\?", before["text"][-300:]) if before and message["at"] - before["at"] < 900 else []
        question = asked[-1].strip() if asked and before["text"].rstrip().endswith("?") and len(message["text"].split()) <= 12 else ""
        lines = [(line, must) for line, must in self._lines(message["text"], question) if not any(d.endswith(line) for d in done)]
        if not lines:
            return []
        known = [r for r in self.memory.all() if stems(r["text"]) & stems(message["text"])][:8]
        context = ("".join(f"Already known {r['id']}: {r['text']}\n" for r in known) + (f"The assistant had asked: {question}\n" if question else "")
                   + "The owner said:\n")
        picked = await self._ask(context, dict(enumerate((line for line, _ in lines), 1)), busy)
        # The AI on this Mac sometimes misses one, so a line that sounds like a fact is asked about once more.
        missed = {n: line for n, (line, must) in enumerate(lines, 1) if n not in picked and not must and LIKELY.search(line) and not ABOUT_ATOM.search(line)}
        if missed:
            picked |= await self._ask(context, missed, busy)
        kept = []
        for n, (line, must) in enumerate(lines, 1):
            if n in picked or must:
                kept += self._keep(line, picked.get(n, []), message, question, {r["id"]: r for r in known})
        return kept

    async def _ask(self, context: str, lines: dict[int, str], busy) -> dict[int, list[dict]]:
        """What the AI would keep, by line."""
        if not await self.local.find():
            raise BrainError("The AI on this Mac isn't running.")  # it is never started just for this
        session, out = await self.local.start(SYSTEM, [{"role": "user", "content": context + "\n".join(f"{n}. {line}" for n, line in lines.items())}], []), ""
        session.longest = 400
        session.extras = {"response_format": ANSWER, **session.extras}
        async for piece in session.step():
            if busy():
                raise InterruptedError
            out = "" if piece == START_AGAIN else out + piece if isinstance(piece, str) else out
        found = re.search(r"\{.*\}", out, re.DOTALL)
        try:
            facts = json.loads(found[0]).get("facts") if found else []
        except ValueError:
            facts = []
        picked: dict[int, list[dict]] = {}
        for fact in facts if isinstance(facts, list) else []:
            if isinstance(fact, dict) and isinstance(fact.get("line"), int) and fact["line"] in lines:
                picked.setdefault(fact["line"], []).append(fact)
        return picked

    def _keep(self, line: str, facts: list[dict], message: dict, question: str, known: dict[int, dict]) -> list[int]:
        notes = [n for f in facts if isinstance(f.get("note"), str) and (n := _neat(f["note"]))]
        said, heard, together = _words(message["text"] + " " + question), _words(line), set().union(*map(_words, notes))
        # The owner's own sentence stands whenever the AI's notes add a word or leave one out.
        if (not notes or not together <= said or not together & heard or heard - together - FILLER
                or sum(len(DENIES.findall(n)) for n in notes) != len(DENIES.findall(line))):
            if len(line.split()) < 3:
                return []
            notes = [_neat(line)]
        wrong = next((f["corrects"] for f in facts if isinstance(f.get("corrects"), int) and f["corrects"] in known), None)
        kept = [self._save(note, known.get(wrong), message) for note in notes]
        return [n for n in kept if n]

    def _save(self, note: str, old: dict | None, message: dict) -> int | None:
        if ABOUT_ATOM.search(note) or not _words(note):
            return None  # how Atom should behave needs the owner's yes
        if any(_words(note) <= _words(r["text"]) and len(DENIES.findall(note)) == len(DENIES.findall(r["text"])) for r in self.memory.all()):
            return None
        # An older note goes only if the new one says all that it said. Otherwise both stay, and the newer one counts.
        if old and not (old["kind"] == "fact" and CORRECTS.search(message["text"]) and _words(old["text"]) <= _words(note)
                        and any(r["id"] == old["id"] for r in self.memory.all())):
            old = None
        try:
            new = self.memory.add(note, "fact", "You said it in chat", old["id"] if old else None, bool(message["private"]))
        except ToolError:
            return None
        self.store.log("remember", "done", {})
        return new
