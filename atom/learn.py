"""Keeps what the owner tells Atom, so nothing true is lost because an AI didn't think of saving it.

After each message, the AI on this Mac reads the owner's own words once more and points at the lines worth keeping.
Code does the rest: a note may only use words the owner really said, never a secret, never a new rule for Atom.
"""

import json
import re
import time

from . import sure
from .asking import answer
from .brains import START_AGAIN, BrainError
from .learn_words import DENIES, FILLER, _words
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
CHECK = """You are a careful second reader. For each numbered line that a person, called the owner, said to their assistant, answer with the one word that fits. Reply with JSON only.
- lasting: it plainly says something about the owner, their people, things, habits or plans that will still be true in a month
- passing: a mood, or only true now, such as where they are or what they are doing at the moment
- unsure: a guess, a wish, an idea, or something they may do
- joking: a joke, an exaggeration or make-believe
- others: what somebody else says or thinks, or about somebody the owner has no tie to
- talk: a remark, request or question about this chat, the assistant or its answer
If two fit, never choose lasting."""
LITERAL = """For each numbered line that a person said about themselves or their people, say how it is meant. Reply with JSON only.
- literal: every word is simply true, as on a form somebody fills in
- figure of speech: an exaggeration or an image, such as "I'm allergic to Mondays"
- ironic: they mean the opposite, such as "I love waiting in line"
If in doubt, never choose literal."""
MEANINGS = ["literal", "figure of speech", "ironic"]
VERDICTS = ["lasting", "passing", "unsure", "joking", "others", "talk"]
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
PLAINLY = re.compile(r"i (?:(?:really|also|absolutely|just|do|always) )*(?:love|like|enjoy|prefer|hate|dislike|adore|can['’]?t stand|(?:am|['’]m) allergic to) "
                     r"(?!it\b|this\b|that\b|these\b|those\b|them\b|how\b|what\b|when\b|the\b|your\b|you\b|both\b|one\b)[^,;]{3,80}", re.IGNORECASE)
CORRECTS = re.compile(r"\b(?:actually|instead|no longer|any ?more|not|now|changed|moved|wrong|correction|used to|stopped)\b|n['’]t\b", re.IGNORECASE)


def _neat(text: str) -> str:
    text = " ".join(text.split()).strip(" ,;:-").rstrip(".!")
    return text[:1].upper() + text[1:] + "." if text else ""


class Learn:
    def __init__(self, store, memory: Memory, gate, local):
        self.store, self.memory, self.gate, self.local, self.reading = store, memory, gate, local, False
        self.sure = sure.Sure(memory)
        memory.sure = self.sure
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
        """The sentences that could hold a fact, and whether each is kept whatever the AI thinks, because the owner asked for it."""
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
            if len(line.split()) >= 3 or sure.short(line) or question and stems(line):
                lines.append((line, bool(asked)))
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
        # What decides is a second reading, asked another way, and a third that looks for irony. Code can overrule them, never the other way round.
        levels = {n: "could" if asked else sure.level(line, question) for n, (line, asked) in enumerate(lines, 1)}
        unread = {n: lines[n - 1][0] for n, level in levels.items() if level and not lines[n - 1][1]}
        verdicts = await self._check(context, unread, busy) if unread else {}
        # "My sister lives in Pune, and I might visit her": the first part is clear, so that part can be a fact.
        clear = {n: part for n in unread if levels[n] == "maybe" and verdicts.get(n) in ("lasting", "unsure") and (part := sure.clear_part(unread[n]))}
        lasting = {n: unread[n] for n in unread if verdicts.get(n) == "lasting" and levels[n] == "could"} | clear
        meant = await self._meant(lasting, busy) if lasting else {}
        kept = []
        for n, (line, asked) in enumerate(lines, 1):
            verdict, notes = verdicts.get(n), picked.get(n, [])
            if not levels[n]:
                continue
            grade = "fact" if asked or meant.get(n) == "literal" else "maybe"
            if grade == "maybe" and not PLAINLY.fullmatch(line.rstrip(" .!")) and (
                    verdict in ("joking", "talk") or verdict == "others" and not sure.PLAIN.match(line) or verdict == "passing" and not sure.ends(line, message["at"]) or meant.get(n) == "ironic"):
                continue
            if grade == "fact" and n in clear:
                line, notes = clear[n], []
            kept += self._keep(line, notes, message, question, {r["id"]: r for r in known}, grade)
        return kept

    async def _meant(self, lines: dict[int, str], busy) -> dict[int, str]:
        shape = {"type": "object", "additionalProperties": False, "required": [str(n) for n in lines], "properties": {str(n): {"type": "string", "enum": MEANINGS} for n in lines}}
        said = await answer(self.local, LITERAL, "\n".join(f"{n}. {line}" for n, line in lines.items()), shape, 40 + 15 * len(lines), busy)
        return {n: said.get(str(n)) for n in lines}

    async def _check(self, context: str, lines: dict[int, str], busy) -> dict[int, str]:
        shape = {"type": "object", "additionalProperties": False, "required": [str(n) for n in lines], "properties": {str(n): {"type": "string", "enum": VERDICTS} for n in lines}}
        said = await answer(self.local, CHECK, context + "\n".join(f"{n}. {line}" for n, line in lines.items()), shape, 40 + 15 * len(lines), busy)
        return {n: said.get(str(n)) for n in lines}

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

    def _keep(self, line: str, facts: list[dict], message: dict, question: str, known: dict[int, dict], grade: str = "fact") -> list[int]:
        notes = [n for f in facts if isinstance(f.get("note"), str) and (n := _neat(f["note"]))]
        said, heard, together = _words(message["text"] + " " + question), _words(line), set().union(*map(_words, notes))
        # The owner's own sentence stands whenever the AI's notes add a word or leave one out.
        if (not notes or sure.CONDITION.search(line) or sure.UNSURE.search(line) or not together <= said or not together & heard or heard - together - FILLER
                or sum(len(DENIES.findall(n)) for n in notes) != len(DENIES.findall(line))):
            if len(line.split()) < 3 and not sure.short(line):
                return []
            notes = [_neat(line)]
        wrong = next((f["corrects"] for f in facts if isinstance(f.get("corrects"), int) and f["corrects"] in known), None)
        until = sure.ends(line, message["at"])
        kept = [self._save(note, known.get(wrong), message, grade, until) for note in notes]
        return [n for n in kept if n]

    def in_their_words(self, text: str) -> str:
        """What an AI wants to remember during a chat, backed by what the owner really said. Their own sentence takes the place of a looser one."""
        said = [m["text"] for m in self.store.messages()[-16:] if m["role"] == "user"][::-1]
        lines = [(OPENING.sub("", p.strip(" -*•\t")), m) for m in said for p in re.split(r"(?<=[.!?])\s+|\n+", m) if p.strip()]
        wanted = _words(text)
        best = max(lines, key=lambda pair: len(wanted & _words(pair[0])), default=("", ""))
        if not wanted or len(wanted & _words(best[0])) < min(2, len(wanted)):
            raise ToolError("The owner didn't say that, so it isn't saved. Only save what they really told you.")
        asked = REMEMBER.match(best[0])
        line = TAG.sub("", best[0][asked.end():] if asked else best[0])
        if not asked and sure.grade(line) != "fact" and not CORRECTS.search(line) and not re.search(r"\bremember\b", best[1], re.IGNORECASE):
            raise ToolError("The owner didn't say that plainly enough to save it as a fact. Atom keeps an eye on it, so don't say it is saved.")
        exact = wanted <= _words(line) and len(DENIES.findall(text)) == len(DENIES.findall(line)) and not sure.CONDITION.search(line) and not sure.UNSURE.search(line)
        return text if exact else _neat(line)

    def _save(self, note: str, old: dict | None, message: dict, grade: str = "fact", until: float | None = None) -> int | None:
        if ABOUT_ATOM.search(note) or not _words(note):
            return None  # how Atom should behave needs the owner's yes
        if until and until <= time.time():
            return None
        if twin := next((r for r in self.memory.all() if _words(note) <= _words(r["text"]) and len(DENIES.findall(note)) == len(DENIES.findall(r["text"]))), None):
            self.sure.heard_again(twin["id"], message["at"])
            return None
        # It goes against an older note without saying that something changed, so the owner is asked which one is right.
        unclear = old and old["kind"] == "fact" and not CORRECTS.search(message["text"]) and len(_words(note) & _words(old["text"])) >= 2
        plain = old and not unclear and CORRECTS.search(message["text"]) and not sure.UNSURE.search(note)
        if grade == "maybe" and not plain or unclear:
            return self.sure.maybe(note, message["at"], bool(message["private"]), old["id"] if unclear else None, until)
        # An older note goes only if the new one says all that it said. Otherwise both stay, and the newer one counts.
        if old and not (old["kind"] == "fact" and CORRECTS.search(message["text"]) and _words(old["text"]) <= _words(note)
                        and any(r["id"] == old["id"] for r in self.memory.all())):
            old = None
        try:
            new = self.memory.add(note, "fact", "You said it in chat", old["id"] if old else None, bool(message["private"]))
        except ToolError:
            return None
        self.sure.fact(new, message["at"], until)
        self.sure.settled(note)
        self.store.log("remember", "done", {})
        return new
