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
from .learn import DENIES, FILLER, GLUE, _words
from .memory import Memory

PARTS = {"you": "who they are, where they live, health, what they can't have", "people": "family, friends, pets, other people and their news",
         "work": "projects, channels, apps and tools for work", "likes": "what they like, dislike or prefer", "routine": "what they do regularly, where they keep things",
         "plans": "their own coming plans and dates"}
SORT = "Sort notes about a person, called the owner, into parts. \"I\" in a note is the owner.\n" + "\n".join(f"- {k}: {v}" for k, v in PARTS.items()) + \
       "\nReply with JSON only: for each note's number, its part."
JOIN = """Join these sentences about a person into one or two flowing, natural sentences that speak to them as "you". Keep the order.
Keep every fact, name, date and number, in the same words. Add nothing: no reason, praise, guess or extra word. Keep words such as "never" and "can't" with what they belong to.
If a later sentence says that something in an earlier one is no longer true, leave the old thing out.
Example: "You play chess. You like trains." becomes "You play chess and like trains."
Reply with JSON only: {"text": "..."}"""
SHORTEN = """Write the main points of these sentences about a person in at most three flowing sentences that speak to them as "you".
Pick what says most about them. Use only the words given, and add nothing: no reason, praise, guess or detail. Keep words such as "never" with what they belong to.
Reply with JSON only: {"text": "..."}"""
TEXT = {"type": "object", "additionalProperties": False, "required": ["text"], "properties": {"text": {"type": "string"}}}
MANY = 6  # more notes than this in one part, and only the main points are told
JOINS = _words("you your yours yourself you're you've also both while and as well too then")
ENDED = re.compile(r"\b(?:no longer|not|used to|stopped|quit)\b|n['’]t\b", re.IGNORECASE)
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


def true_to(text: str, notes: list[str], short: bool = False) -> bool:
    """Does this say what the notes say, no more, no less, and about the right person? `short` may leave notes out."""
    words, each, denied = _list(text), [set(_list(n)) for n in notes], [_denied(n) for n in notes]
    ended: set[str] = set()  # said in an older note, and ended by a newer one
    spare = set(FILLER)  # what may be left out
    for n, newer in enumerate(notes):
        for m in ENDED.finditer(newer):
            if over := set(_list(re.split(r"[,;.]", newer[m.end():])[0])) & set().union(*each[:n]):
                ended |= over
                spare |= over | set(_list(m[0]))
    told = _denied(text)
    if set(words) - set().union(*each) or told - set().union(*denied):
        return False  # adds something, or denies what the notes don't
    if ended & set(words) and not ended & told:
        return False  # tells what is over as if it were still so
    there = [i for i, own in enumerate(each) if own - spare <= set(words)]
    if len(there) < (3 if short else len(notes)) or any(denied[i] - told - ended for i in there):
        return False  # leaves something out, or a "never"
    # Words that belong to one note alone stay together, so nobody gets another one's news.
    whose = [next(i for i, own in enumerate(each) if w in own) for w in words if sum(w in own for own in each) == 1]
    runs = [o for i, o in enumerate(whose) if not i or whose[i - 1] != o]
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

    def _plain(self, notes: list[dict]) -> str:
        return " ".join(to_you(m["text"], self.settings["name"]) for m in notes[-MANY:])

    def prune(self) -> None:
        """The moment a note goes, so does what it said here."""
        saved, now, parts, changed = self._saved(), {m["id"]: m for m in self._facts()}, [], False
        for part in saved["parts"]:
            stays = [now[n] for n in part["from"] if n in now]
            if len(stays) < len(part["from"]):
                part, changed = {**part, "from": [m["id"] for m in stays], "text": self._plain(stays)}, True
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
            notes = list(reversed(facts[:120]))  # oldest first. The newest count if there are very many
            shape = {"type": "object", "additionalProperties": False, "required": [str(m["id"]) for m in notes],
                     "properties": {str(m["id"]): {"type": "string", "enum": list(PARTS)} for m in notes}}
            said = await self._ask(SORT, "\n".join(f"{m['id']}. {m['text']}" for m in notes), shape, 60 + 12 * len(notes), busy)
            groups = {part: [m for m in notes if (said.get(str(m["id"])) if said.get(str(m["id"])) in PARTS else "you") == part] for part in PARTS}
            parts = [{"about": part, "from": [m["id"] for m in group], "text": await self._tell(group, busy)} for part, group in groups.items() if group]
            if self._key(self._facts()) == self._key(facts):  # nothing changed meanwhile
                self.store.note("portrait", json.dumps({"key": self._key(facts), "at": time.time(), "parts": parts}))
        except (BrainError, InterruptedError):
            return  # the next look tries again
        finally:
            self.writing = False

    async def _tell(self, group: list[dict], busy) -> str:
        lines, short = [to_you(m["text"], self.settings["name"]) for m in group], len(group) > MANY
        if len(lines) == 1:
            return lines[0]
        for nudge in ("", "\n\nYour last try changed, mixed up or left out something. Stay closer to these sentences."):
            said = (await self._ask(SHORTEN if short else JOIN, "\n".join(lines) + nudge, TEXT, 500, busy)).get("text")
            if isinstance(said, str) and said.strip() and true_to(said, lines, short):
                return " ".join(said.split())
        return self._plain(group)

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
