"""The map of what Atom remembers: people, projects and other things, and how the notes tie them together.

The notes stay the only truth. Every thing and every tie comes from a note, and goes when that note goes. The AI on this
Mac reads each new note once and suggests what it is about. Code keeps only what the note really says, and merges
two notes only when nothing in either would be lost.
"""

import json
import re

from .brains import START_AGAIN, BrainError
from .memory import Memory, stems
from .portrait import OVER
from .tools import ToolError

KINDS = {"person": "People", "project": "Projects", "work": "Work", "channel": "Channels", "app": "Apps and tools", "place": "Places",
         "like": "Likes and habits", "health": "Health", "date": "Dates", "topic": "Topics"}
OWNER = {"i", "me", "my", "mine", "myself", "owner", "the owner", "user"}
SYSTEM = f"""You file one note about a person called the owner. "I" and "my" in a note mean the owner.
Reply with JSON only, in this shape:
{{"things": [{{"name": "...", "kind": "..."}}], "ties": [["first name", "two or three words", "second name"]], "same_as": null}}
- things: one to four real things the note names, such as a person, project, channel, app, place or what the owner likes. Short names, copied \
from the note. Include every person, app and tool it names. Never the owner. Use a known name if it is the same thing.
- kind: one of {", ".join(KINDS)}.
- like: anything the owner likes, dislikes or prefers, such as window seats.
- ties: how two things in this note belong together, such as ["Meera", "designs", "Blue Kite"]. Leave it empty if the note doesn't say. Every name in a tie is also in things.
- same_as: the number of an older note that says the same thing, or null."""
ANSWER = {"type": "json_schema", "json_schema": {"name": "filed", "strict": True, "schema": {
    "type": "object", "additionalProperties": False, "required": ["things", "ties", "same_as"], "properties": {
        "things": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["name", "kind"], "properties": {
            "name": {"type": "string"}, "kind": {"type": "string", "enum": list(KINDS)}}}},
        "ties": {"type": "array", "items": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 3}},
        "same_as": {"type": ["integer", "null"]}}}}}
SHAPE = """
CREATE TABLE IF NOT EXISTS things (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL COLLATE NOCASE UNIQUE, kind TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS about (memory INTEGER NOT NULL, thing INTEGER NOT NULL, UNIQUE (memory, thing));
CREATE TABLE IF NOT EXISTS ties (memory INTEGER NOT NULL, one INTEGER NOT NULL, word TEXT NOT NULL, two INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS mapped (memory INTEGER PRIMARY KEY);
"""


def _plain(text) -> str:
    return " ".join(str(text).split()).strip(" .,:;\"'“”‘’") if isinstance(text, str) else ""


class Map:
    def __init__(self, memory: Memory, local):
        self.memory, self.db, self.local = memory, memory.db, local
        self.db.executescript(SHAPE)
        memory.map, self.filing = self, False

    def _rows(self, sql, *args) -> list[dict]:
        return [dict(r) for r in self.db.execute(sql, args)]

    def tidy_up(self) -> None:
        """Whatever no note speaks of any more is gone."""
        now = "SELECT id FROM memories WHERE replaced_by IS NULL"
        for table in ("about", "ties", "mapped"):
            self.db.execute(f"DELETE FROM {table} WHERE memory NOT IN ({now})")
        self.db.execute("DELETE FROM things WHERE id NOT IN (SELECT thing FROM about)")

    def things(self) -> list[dict]:
        self.tidy_up()
        notes: dict[int, list[int]] = {}
        for row in self._rows("SELECT * FROM about ORDER BY memory DESC"):
            notes.setdefault(row["thing"], []).append(row["memory"])
        return [{**t, "notes": notes[t["id"]]} for t in self._rows("SELECT * FROM things ORDER BY name")]

    def look(self) -> dict:
        """What the owner's own page draws."""
        things, ties = self.things(), self._rows("SELECT * FROM ties")
        past = set()  # what a newer note ended still has its notes, but is no longer drawn as belonging together
        if self.memory.portrait:
            past = {(n, t["id"]) for n, t in self.memory.portrait.ended([(n, t) for t in things for n in t["notes"]])}
        things = [{**t, "past": [n for n in t["notes"] if (n, t["id"]) in past]} for t in things]
        ties = [t for t in ties if not {(t["memory"], t["one"]), (t["memory"], t["two"])} & past]
        texts = {m["id"]: m["text"] for m in self.memory.all()}
        ties = [{**t, "word": "" if self._misleads(t["word"], texts.get(t["memory"], "")) else t["word"]} for t in ties]
        return {"things": things, "ties": ties, "kinds": KINDS, "waiting": len(self.waiting())}

    @staticmethod
    def _misleads(word: str, note: str) -> bool:
        """Where a note says that something ended, or the AI made it past, "lived in" may be said of the wrong half."""
        past = re.match(r"(?:\w+ed|was|were|had)\b", word, re.IGNORECASE)
        return bool(OVER.search(note) or past and not re.search(rf"\b{re.escape(past[0])}\b", note, re.IGNORECASE))

    def waiting(self) -> list[dict]:
        return self.memory._rows("SELECT * FROM memories WHERE replaced_by IS NULL AND id NOT IN (SELECT memory FROM mapped) ORDER BY id")

    def near(self, asked: str) -> tuple[set[int], set[int]]:
        """Notes about the things a question names, and notes one step further along the map."""
        words, things = stems(asked), self._rows("SELECT * FROM things")
        named = {t["id"] for t in things if (own := stems(t["name"]) or {t["name"].lower()}) and (
            own <= words or re.search(rf"\b{re.escape(t['name'].lower())}\b", asked.lower()))}
        if not named:
            return set(), set()
        beside = {end for t in self._rows("SELECT one, two FROM ties") if named & {t["one"], t["two"]} for end in (t["one"], t["two"])}
        about = self._rows("SELECT * FROM about")
        direct = {a["memory"] for a in about if a["thing"] in named}
        beside = (beside | {a["thing"] for a in about if a["memory"] in direct}) - named
        return direct, {a["memory"] for a in about if a["thing"] in beside} - direct

    # Filing
    async def file(self, note: dict) -> None:
        """Read one note, once. A reply that makes no sense leaves the note as it is, unfiled but remembered."""
        names = [t["name"] for t in self._rows("SELECT name FROM things ORDER BY id DESC LIMIT 60")]
        like = [r for r in self.memory.all() if r["id"] != note["id"] and r["kind"] == note["kind"] and stems(r["text"]) & stems(note["text"])][:6]
        asked = (f"Known names: {', '.join(names) or 'none yet'}\n"
                 + "".join(f"Older note {r['id']}: {r['text']}\n" for r in like) + f"\nThe note to file: {note['text']}")
        session = await self.local.start(SYSTEM, [{"role": "user", "content": asked}], [])
        session.longest, out = 400, ""
        session.extras = {"response_format": ANSWER, **session.extras}  # the first to go when an AI app doesn't know it
        try:
            async for piece in session.step():
                out = "" if piece == START_AGAIN else out + piece if isinstance(piece, str) else out
        except BrainError:
            out = ""
        found = re.search(r"\{.*\}", out, re.DOTALL)
        try:
            said = json.loads(found[0]) if found else {}
        except ValueError:
            said = {}
        if any(r["id"] == note["id"] for r in self.memory.all()):  # it may have been forgotten meanwhile
            self.keep(note, said if isinstance(said, dict) else {}, like)

    def keep(self, note: dict, said: dict, like: list[dict]) -> None:
        text, known = note["text"].lower(), {t["name"].lower(): t["id"] for t in self._rows("SELECT * FROM things")}
        ids: dict[str, int] = {}
        ties = [list(map(_plain, t)) for t in (said.get("ties") if isinstance(said.get("ties"), list) else [])[:6] if isinstance(t, list) and len(t) == 3]
        things = [t if isinstance(t, dict) else {"name": t} for t in (said.get("things") if isinstance(said.get("things"), list) else [])[:5]]
        things += [{"name": end} for one, _, two in ties for end in (one, two)]  # small AIs forget to list what they tie
        for thing in things:
            name, kind = _plain(thing.get("name")), thing.get("kind")
            # Only what the note names. "Window seats" may be filed as "window seat".
            if not 2 <= len(name) <= 40 or name.lower() in OWNER or not (name.lower() in text or stems(name) and stems(name) <= stems(text)):
                continue
            if name.lower() not in known:
                known[name.lower()] = self.db.execute("INSERT INTO things (name, kind) VALUES (?,?)", (name, kind if isinstance(kind, str) and kind in KINDS else "topic")).lastrowid
            ids[name.lower()] = known[name.lower()]
            self.db.execute("INSERT OR IGNORE INTO about VALUES (?,?)", (note["id"], ids[name.lower()]))
        for one, word, two in ties:
            a, b = ids.get(one.lower()), ids.get(two.lower())
            if a and b and a != b and 0 < len(word) <= 30:
                self.db.execute("INSERT INTO ties VALUES (?,?,?,?)", (note["id"], a, word, b))
        self.db.execute("INSERT OR IGNORE INTO mapped VALUES (?)", (note["id"],))
        twin = next((r for r in like if r["id"] == said.get("same_as")), None)
        if twin and note["kind"] == "fact" and twin["private"] == note["private"]:
            self._merge(note, twin)

    def _merge(self, new: dict, old: dict) -> None:
        """Two notes that say the same become one. The fuller one stays, and the other is kept as its older version."""
        def says(row):
            words = set(re.findall(r"[a-z0-9]+(?:['’]t)?", row["text"].lower()))
            return words - {"i", "a", "an", "the", "my", "is", "am", "are", "to", "of", "and", "that", "really", "also", "ali", "owner", "s"}

        a, b = says(new), says(old)
        if any(re.search(r"n['’]t$|^(no|not|never|stopped|used|former|except|unless|only)$", word) for word in a ^ b):
            return
        if b <= a:
            stays, goes = new, old
        elif a <= b:
            stays, goes = old, new
        else:
            return
        self.db.execute("UPDATE memories SET replaced_by=? WHERE id=?", (stays["id"], goes["id"]))
        self.tidy_up()

    async def catch_up(self, busy=lambda: False) -> None:
        """Files what is waiting, and steps aside the moment the owner asks for something."""
        if self.filing:
            return
        self.filing = True
        try:
            for note in self.waiting():
                if busy():
                    return
                await self.file(note)
        except BrainError:
            return  # it waits for the AI
        finally:
            self.filing = False

    # The owner's own changes
    def rename(self, thing: int, name: str) -> None:
        """A name already in use joins the two."""
        name = _plain(name)
        if not 2 <= len(name) <= 40:
            raise ToolError("A name needs 2 to 40 letters.")
        self._one(thing)
        other = self._rows("SELECT id FROM things WHERE name=? AND id<>?", name, thing)
        if not other:
            self.db.execute("UPDATE things SET name=? WHERE id=?", (name, thing))
            return
        into = other[0]["id"]
        self.db.execute("UPDATE OR IGNORE about SET thing=? WHERE thing=?", (into, thing))
        self.db.execute("UPDATE ties SET one=? WHERE one=?", (into, thing))
        self.db.execute("UPDATE ties SET two=? WHERE two=?", (into, thing))
        self.db.execute("DELETE FROM ties WHERE one=two")
        self._clear(thing)

    def drop(self, thing: int) -> None:
        """Take it off the map. The notes stay."""
        self._one(thing)
        self._clear(thing)

    def _clear(self, thing: int) -> None:
        self.db.execute("DELETE FROM about WHERE thing=?", (thing,))
        self.db.execute("DELETE FROM ties WHERE one=? OR two=?", (thing, thing))
        self.db.execute("DELETE FROM things WHERE id=?", (thing,))

    def _one(self, thing: int) -> dict:
        rows = self._rows("SELECT * FROM things WHERE id=?", thing)
        if not rows:
            raise ToolError("That isn't on the map any more.")
        return rows[0]
