"""A short summary of the owner, for the Memory screen. It is written again whenever what Atom remembers changes.

Code holds the facts. It turns each note to the owner, "I love" into "You love". The AI on this Mac only sorts the notes into
parts and joins each part into flowing sentences. A joined part that adds, loses, mixes up or turns around anything
is thrown away, and the notes themselves stand in its place.
"""

import hashlib
import json
import re
import time

from .brains import START_AGAIN, BrainError
from .learn_words import DENIES, FILLER, GLUE, _words
from .memory import Memory

PARTS = {"you": "who they are, where they live, health, what they can't have", "people": "family, friends, pets, other people and their news",
         "work": "projects, channels, apps and tools for work", "likes": "what they like, dislike or prefer", "routine": "what they do regularly, where they keep things",
         "plans": "their own coming plans and dates"}
SORT = "Sort these notes into parts. They speak to a person as \"you\".\n" + "\n".join(f"- {k}: {v}" for k, v in PARTS.items()) + \
       "\nReply with JSON only: for each note's number, its part."
JOIN = """Join these sentences about a person into one or two flowing, natural sentences that speak to them as "you". Keep the order.
Keep every fact, name, date and number, in the same words. Add nothing: no reason, praise, guess or extra word. Keep words such as "never" and "can't" with what they belong to.
Example: "You play chess. You like trains." becomes "You play chess and like trains."
Reply with JSON only: {"text": "..."}"""
SHORTEN = """Write the main points of these sentences about a person in at most three flowing sentences that speak to them as "you".
Pick what says most about them. Use only the words given, and add nothing: no reason, praise, guess or detail. Keep words such as "never" with what they belong to.
Reply with JSON only: {"text": "..."}"""
TEXT = {"type": "object", "additionalProperties": False, "required": ["text"], "properties": {"text": {"type": "string"}}}
FEW, MANY = 5, 15  # notes joined at a time, and how many in one part before only the main points are told
JOINS = _words("you your yours yourself you're you've also both while and as well too then yet but")
OVER = re.compile(r"\b(?:no longer|used to|stopped|quit)\b|(?<=, )not\b", re.IGNORECASE)
# Some notes come first whatever the AI thinks: who the owner is, where they live, and health.
FIRST = re.compile(r"^(?:your (?:full )?(?:name|birthday|home|blood group)\b|you(?:['’]re| are| were)? (?:live in|from|born|allergic|diabetic|asthmatic|\d+ years old)\b"
                   r"|you can(?:['’]t|not) (?:eat|have|drink)\b|you have (?:asthma|diabetes|an? [\w ]*allergy)\b)", re.IGNORECASE)
CLAUSES = re.compile(r",? (?:and|but) |[,;] ")
NAMES = re.compile(r"\b[A-Z][\w-]+")
NOT_NAMES = set(re.findall(r"\S+", "You You're You've You'd You'll Your Yours January February March April May June July August September October November December "  
                "Monday Tuesday Wednesday Thursday Friday Saturday Sunday"))
DENIED = re.compile(r"\bno longer\b|" + DENIES.pattern, re.IGNORECASE)
TURN = {"i": "you", "me": "you", "my": "your", "mine": "yours", "myself": "yourself", "we": "you", "us": "you", "our": "your", "ours": "yours", "i'm": "you're",
        "i've": "you've", "i'll": "you'll", "i'd": "you'd", "we're": "you're", "we've": "you've", "we'll": "you'll", "we'd": "you'd"}
VERBS = {"is": "are", "has": "have", "was": "were", "does": "do", "goes": "go", "isn't": "aren't", "hasn't": "haven't", "wasn't": "weren't", "doesn't": "don't"}


def to_you(note: str, name: str = "") -> str:
    """A note in the owner's words, said back to the owner."""
    text = re.sub(r"(?i)^(?:honestly|actually|basically|well|so)\b[\s,]*", "", note.replace("’", "'"))
    if name := re.escape(name.strip()):
        def about(m: re.Match) -> str:
            verb = m[1]
            return "you " + (VERBS.get(verb) or (re.sub(r"ies$", "y", verb) if verb.endswith("ies") else re.sub(r"(?<=sh|ch|ss)es$|(?<!s)s$", "", verb)))
        text = re.sub(rf"(?i)\b(?:{name}|the owner)'s\b", "your", text)
        text = re.sub(rf"(?i)\b(?:{name}|the owner) ([a-z']+)\b", about, text, count=1)
        text = re.sub(rf"(?i)\b(?:{name}|the owner)\b", "you", text)
    text = re.sub(r"(?i)\bi (am|was)\b", lambda m: "you " + {"am": "are", "was": "were"}[m[1].lower()], text)
    text = re.sub(r"(?i)\b(?:i|we)'(?:m|ve|ll|d|re)\b|\b(?:i|me|my|mine|myself|we|us|our|ours)\b", lambda m: TURN[m[0].lower()], text)
    text = text.strip().rstrip(".") + "."
    return re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m[1] + m[2].upper(), text)


def _list(text: str) -> list[str]:
    """The words that carry meaning, in order."""
    return [next(iter(w)) for raw in re.findall(r"[a-z0-9']+", text.lower().replace("’", "'")) if raw not in GLUE and (w := _words(raw) - JOINS)]


def _denied(text: str) -> set[str]:
    """What each "never", "can't" or "no longer" belongs to."""
    return {(_list(text[m.end():]) or [""])[0] for m in DENIED.finditer(text.replace("’", "'"))}


def settle(lines: list[str]) -> list[str]:
    """Oldest first. Where a newer note says that something is over, both are cut down to what is true now."""
    lines = list(lines)
    for n, newer in enumerate(lines):
        for m in OVER.finditer(newer):
            phrase = set(_list(CLAUSES.split(newer[m.end():])[0]))
            about = set(_list(newer)) - phrase
            for i, old in enumerate(lines[:n]):
                parts = CLAUSES.split(old.rstrip("."))
                over = [c for c in parts if phrase and phrase <= set(_list(c))]
                if not over or OVER.search(old) or not (about & set(_list(old)) or old[:3] == newer[:3] == "You"):
                    continue
                left = [c for c in parts if c not in over]
                who = re.split(rf"(?i)\b(?:is|are|was|were|has|have)\b|\b(?:{'|'.join(map(re.escape, phrase))})", over[0])[0].strip()
                known = re.fullmatch(r"Your (\w+) ([A-Z]\w+)", who)
                if left and re.match(r"(?i)(?:he|she|they|it)\b", left[0]):
                    left[0] = re.sub(r"^\w+", who, left[0])
                lines[i] = " and ".join(left)[:1].upper() + " and ".join(left)[1:] + "." if left else f"{known[2]} is your {known[1]}." if known else ""
                kept = CLAUSES.split(newer[:m.start()])
                if len(kept) > 1:  # "Sara moved to Delhi, she no longer lives in Pune"
                    lines[n] = newer[:m.start()][:-len(kept[-1])].rstrip(" ,;") if kept[-1] else newer[:m.start()].rstrip(" ,;")
                    lines[n] = re.sub(r" (?:and|but)$", "", lines[n]) + "."
    return lines


def _whose(notes: list[str]) -> list[int]:
    """Notes that name the same person or thing belong together."""
    names, whose = [set(NAMES.findall(n)) - NOT_NAMES for n in notes], list(range(len(notes)))
    for i in range(len(notes)):
        for j in range(i):
            if names[i] & names[j]:
                old, new = whose[i], whose[j]
                whose = [new if w == old else w for w in whose]
    return whose


def true_to(text: str, notes: list[str], short: bool = False) -> bool:
    """Does this say what the notes say, no more, no less, and about the right person? `short` may leave notes out."""
    words, each, denied, told = _list(text), [set(_list(n)) for n in notes], [_denied(n) for n in notes], _denied(text)
    if set(words) - set().union(*each) or told - set().union(*denied):
        return False  # adds something, or denies what the notes don't
    there = [i for i, own in enumerate(each) if own - FILLER <= set(words)]
    if len(there) < (4 if short else len(notes)) or any(denied[i] - told for i in there):
        return False  # leaves something out, or a "never"
    # Words that belong to one person or thing alone stay together, so nobody gets another one's news.
    whose = _whose(notes)
    owners = [{whose[i] for i, own in enumerate(each) if w in own} for w in words]
    line = [next(iter(o)) for o in owners if len(o) == 1]
    runs = [o for i, o in enumerate(line) if not i or line[i - 1] != o]
    return len(runs) == len(set(runs))


class Portrait:
    def __init__(self, store, memory: Memory, local, settings):
        self.store, self.memory, self.local, self.settings, self.writing = store, memory, local, settings, False
        memory.portrait = self

    def _facts(self) -> list[dict]:
        return [m for m in self.memory.all() if m["kind"] == "fact"]

    @staticmethod
    def _key(facts: list[dict]) -> str:
        return hashlib.sha256(json.dumps([(m["id"], m["text"]) for m in facts]).encode()).hexdigest()[:16]

    def _saved(self) -> dict:
        return json.loads(self.store.note("portrait") or '{"key": "", "at": 0, "parts": []}')

    def _lines(self, facts: list[dict]) -> dict[int, str]:
        """What is true now, by note, oldest first. Nothing for a note that is over."""
        notes = sorted(facts, key=lambda m: m["id"])
        said = settle([to_you(m["text"], self.settings["name"]) for m in notes])
        return {m["id"]: line for m, line in zip(notes, said, strict=True) if line}

    def ended(self, pairs: list[tuple[int, dict]]) -> list[tuple[int, dict]]:
        """Which of these notes said something about that thing that a newer note has ended? "Sara no longer lives in Pune." """
        facts = self._facts()
        texts, lines = {m["id"]: m["text"].lower() for m in facts}, {n: line.lower() for n, line in self._lines(facts).items()}
        return [(n, t) for n, t in pairs if t["name"].lower() in texts.get(n, "") and t["name"].lower() not in lines.get(n, "")]

    def prune(self) -> None:
        """The moment a note goes, so does what it said here."""
        saved, now, parts, changed = self._saved(), {m["id"] for m in self._facts()}, [], False
        if all(set(part["from"]) <= now for part in saved["parts"]):
            return
        lines = self._lines(self._facts())
        for part in saved["parts"]:
            stays = [n for n in part["from"] if n in lines]
            if len(stays) < len(part["from"]):
                part, changed = {**part, "from": stays, "lines": [], "text": " ".join(lines[n] for n in stays)}, True
            if stays:
                parts.append(part)
        if changed:
            self.store.note("portrait", json.dumps({**saved, "key": "", "parts": parts}))

    def look(self) -> dict:
        self.prune()
        saved, facts = self._saved(), self._facts()
        return {"paragraphs": [p["text"] for p in saved["parts"]], "at": saved["at"], "facts": len(facts), "stale": bool(facts) and saved["key"] != self._key(facts)}

    async def catch_up(self, busy=lambda: False) -> None:
        """Writes it again if anything changed, and steps aside the moment the owner asks for something."""
        facts = self._facts()
        if self.writing or not facts or busy() or not self.look()["stale"]:
            return
        self.writing = True
        try:
            saved, lines = self._saved(), self._lines(facts[:120])  # the newest count if there are very many
            part_of = {n: part for n, line in lines.items() if (part := "you" if FIRST.match(line) else saved.get("sorted", {}).get(str(n))) in PARTS}
            if new := [n for n in lines if n not in part_of]:
                shape = {"type": "object", "additionalProperties": False, "required": [str(n) for n in new],
                         "properties": {str(n): {"type": "string", "enum": list(PARTS)} for n in new}}
                said = await self._ask(SORT, "\n".join(f"{n}. {lines[n]}" for n in new), shape, 60 + 12 * len(new), busy)
                part_of |= {n: part for n in new if (part := said.get(str(n))) in list(PARTS)}
            before, parts = {p["about"]: p for p in saved["parts"]}, []
            for about in PARTS:
                if group := [n for n in lines if part_of.get(n, "you") == about]:
                    told = [lines[n] for n in group]
                    same = before.get(about, {}).get("lines") == told  # only what changed is written again
                    parts.append({"about": about, "from": group, "lines": told, "text": before[about]["text"] if same else await self._tell(told, busy)})
            if self._key(self._facts()) == self._key(facts):  # nothing changed meanwhile
                self.store.note("portrait", json.dumps({"key": self._key(facts), "at": time.time(), "parts": parts, "sorted": part_of}))
        except (BrainError, InterruptedError):
            return  # the next look tries again
        finally:
            self.writing = False

    async def _tell(self, lines: list[str], busy) -> str:
        if len(lines) > MANY and (said := await self._join(lines, busy, short=True)):
            return said
        # People and things that belong together are joined together.
        whose = _whose(lines)
        lines = [lines[i] for i in sorted(range(len(lines)), key=lambda i: (whose.index(whose[i]), i))]
        size = -(-len(lines) // -(-len(lines) // FEW))  # 6 becomes 3 and 3, not 5 and 1
        some = [lines[i:i + size] for i in range(0, len(lines), size)]
        return " ".join([x[0] if len(x) == 1 else await self._join(x, busy) or " ".join(x) for x in some])

    async def _join(self, lines: list[str], busy, short: bool = False) -> str:
        for nudge in ("", "\n\nYour last try changed, mixed up or left out something. Stay closer to these sentences."):
            said = (await self._ask(SHORTEN if short else JOIN, "\n".join(lines) + nudge, TEXT, 500, busy)).get("text")
            if isinstance(said, str) and said.strip() and true_to(said, lines, short):
                return " ".join(said.split())
        return ""

    async def _ask(self, system: str, text: str, shape: dict, longest: int, busy) -> dict:
        session, out = await self.local.start(system, [{"role": "user", "content": text}], []), ""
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
