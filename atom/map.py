"""The map of what Atom remembers: people, projects and other things, and how the notes tie them together.

The notes stay the only truth. Every thing and every tie comes from a note, and goes when that note goes. The AI on this
Mac reads each new note once and suggests what it is about. Code keeps only what the note really says, and merges
two notes only when nothing in either would be lost.
"""

import json
import re

from .brains import START_AGAIN, BrainError
from .memory import Memory, stems
from .portrait import OVER, to_you
from .privacy import AILMENTS
from .tools import ToolError

KINDS = {"person": "People", "project": "Projects", "work": "Work", "channel": "Channels", "app": "Apps and tools", "place": "Places",
         "like": "Preferences", "skill": "Strengths", "health": "Health", "date": "Dates", "topic": "Topics"}
OWNER = {"i", "me", "my", "mine", "myself", "owner", "the owner", "user"}
SYSTEM = f"""You file one note about a person called the owner. "I" and "my" in a note mean the owner.
Reply with JSON only, in this shape:
{{"things": [{{"name": "...", "kind": "..."}}], "ties": [["first name", "two or three words", "second name"]], "same_as": null}}
- things: one to four real things the note names, such as a person, project, channel, app, place or what the owner likes. Short names, copied \
from the note. Include every person, app and tool it names. Never the owner. Use a known name if it is the same thing.
- kind: one of {", ".join(KINDS)}.
- like: anything the owner likes, dislikes, prefers or usually does, such as window seats. For how or when they do something, the name says it whole: "I work at night" is "work at night", never only "night".
- skill: what the owner is good at, said whole: "I am good at chess" is "good at chess". Also give the thing itself, here "chess", as like.
- place: only somewhere one can go, such as a city, a country or an office. A time, such as night or Sunday, is never a place.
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


# Times are never a place, a person or a project. What counts is what the owner does then.
DAYPART = re.compile(r"\b(?:nights?|midnight|mornings?|evenings?|afternoons?|noon|dawn|dusk|sunrise|sunset|nighttime|daytime|weekends?|weekdays?|tonight)\b", re.IGNORECASE)
WHEN = re.compile(rf"(?:(?:{DAYPART.pattern}|\b(?:mon|tues|wednes|thurs|fri|satur|sun)days?|\b(?:january|february|march|april|may|june|july|august|september|october|november|december)"
                  r"|\b(?:springs?|summers?|autumns?|fall|winters?|monsoons?|seasons?|christmas|easter|diwali|eid|holi|new year(?:['’]s)?|st|nd|rd|th)\b"
                  r"|\b\d+(?:st|nd|rd|th)\b"
                  r"|\b(?:today|tomorrow|yesterday|days?|weeks?|months?|years?|hours?|minutes?|oclock|am|pm|late|early|until|till|past|half|quarter|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|every|each|at|in|on|the|during|after|before|around|very|all|next|last|\d+))\W*)+", re.IGNORECASE)
WEEKDAY = re.compile(r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)days?\b", re.IGNORECASE)
CALENDAR = re.compile(WEEKDAY.pattern + r"|\b(?:january|february|march|april|may|june|july|august|september|october|november|december|springs?|summers?|autumns?|fall|winters?|monsoons?|christmas|easter|diwali|eid|holi|new year(?:['’]s)?|\d{4})\b", re.IGNORECASE)
AHEAD = re.compile(r"\b(?:want|would like|['’]d like|will|['’]ll|going to|plan\w*|hope|next|this|coming)\b", re.IGNORECASE)
LEAD = re.compile(r"(?:(?:think(?= that\b| you\b)|that(?= you\b)|you(?:['’](?:m|re|ll|d))?|your|are|do|does|can|will|would|should|have to|usually|always|often|mostly|generally|normally|typically|really|sometimes|only|just|tend to|try to"
                  r"|get|(?:like|love|prefer|enjoy|want)(?= \w+ing\b| to\b)|to)\s+)+", re.IGNORECASE)
LIKES = re.compile(r"\b(?:like|love|prefer|enjoy|hate|adore|favou?rite)\w*\b", re.IGNORECASE)
HABIT = re.compile(LIKES.pattern + r"|\b(?:always|usually|often|never|every|mostly|best|when you)\b", re.IGNORECASE)
SOMEWHERE = re.compile(r"\b(?:home|house|flat|apartment|office|studio|city|town|village|country|beach|mountains?|hills?|caf[eé]|gym|park|school|college|university|library|airport|station|room|bedroom"
                       r"|kitchen|garden|balcony|terrace|shop|store|restaurant|hotel|market|mall|farm|street|road|desk|sea|lake|river|island|coast|forest|temple|church|mosque|museum|cinema|stadium|court|ground|hospital|clinic|bar|pub)s?\b", re.IGNORECASE)
GO = r"\b(?:liv\w+|born|mov\w+|visit\w*|fly\w*|flew|flight|travel\w*|trips?|went|go|goes|going|gone|been|stay\w*|based|back|grew up|from|drive|driv\w+|holiday\w*|settled?|meet\w*|near|around)\s+(?:\w+\s+)?(?:in |to |at |from |near |around )?(?:the |a |an |my |our |your )?"


# What turns a note around. A label that lost it would say the opposite: "I never drink coffee" is not "drink coffee".
TURNS = re.compile(r"(?i)\b(?:(?:(?:do|does|did|am|are|is|was|were|can|could|will|would|have|has|had|should) )?not(?! only)|cannot|(?:do|does|did|are|is|was|were|ca|could|wo|would|have|has|had|should|need)n't"
                   r"|never|no longer|no more|no|hardly|rarely|seldom|barely|hate[ds]?|hating|dislike[ds]?|detest|loathe|avoid(?:s|ed|ing)?|stop(?:ped|s)?|quit|g[ai]ve(?:n)? up|used to|refuse[ds]?|without|except"
                   r"|(?:tired|sick|bored|scared|afraid|allergic)(?= (?:of|to)))\b")
# "I avoid dairy and sugar" and "I don't like tea, coffee or milk" turn all of it around, so a list stays in one piece.
OWN = r"(?:you\b|he\b|she\b|it\b|they\b|[A-Z]|(?:like|love|prefer|enjoy|always|usually|often)\b)"
STRETCH = re.compile(rf"[.;:!?]+(?:\s+|$)|,\s+(?={OWN})|,?\s(?:because|but|so|while|though|although)\s|,?\s(?:and|or)\s(?={OWN})")
# A bare kind of thing says nothing beside its own name: the app called Blue Kite is "Blue Kite".
BARE = frozenset(["app", "apps", "application", "tool", "website", "site", "channel", "channels", "project", "projects", "podcast", "newsletter", "blog", "shop", "studio", "company", "business", "brand", "game", "book", "film", "show", "series", "band", "team", "video", "videos", "person", "people", "friend", "sister", "brother", "mother", "father", "mum", "mom", "dad", "cousin", "uncle", "aunt", "wife", "husband", "partner", "son", "daughter", "colleague", "boss", "teacher", "neighbour", "neighbor", "cat", "dog", "pet", "city", "town", "country", "place"])


# A word on its own that says nothing about the owner.
EMPTY = frozenset(["work", "working", "works", "live", "lives", "like", "likes", "love", "use", "uses", "go", "best", "thing", "things", "time", "times", "way", "day", "days", "life", "lot", "something", "want", "edit", "listen", "prefer", "think", "start", "stop", "make", "people", "owner"])
AILING = re.compile(rf"(?i){AILMENTS}|" r"allerg|intoleran|asthma|diabet|\bpain(?:s|ful)?\b|aches?\b|migraine|medic|doctor|dentist|clinic|hospital|therap|illness|\bill\b|\bsick\b|injur|surger|operation|vitamin|insulin|blood|pressure|cholesterol|heart|\bback\b|knee|sleep"
                    r"|insomnia|anxi|depress|stress|diet|vegan|vegetarian|gluten|lactose|weight|health|fever|symptom|disease|disorder|\bcan(?:'t|not| not) (?:eat|have|drink|tolerate)\b|glasses|hearing|pregnan")


def whole(name: str, kind: str, note: str) -> tuple[str, str] | None:
    """The label with the "never", "don't" or "hate" that belongs to it. Nothing if it can't be said in few words."""
    wanted = stems(name) or {name.lower()}
    if kind not in KINDS or TURNS.match(name):
        return name, kind
    for clause in STRETCH.split(note):
        words = [(m.start(), m.end()) for m in re.finditer(r"[\w'-]+", clause) if stems(m[0]) & wanted or m[0].lower() in name.lower().split()]
        if at := re.search(rf"(?i)(?<!\w){re.escape(name)}(?!\w)", clause):
            first, last = at.span()
        elif len(words) >= len(name.split()):
            first, last = words[0][0], words[-1][1]
        else:
            continue
        turn = next((m for m in TURNS.finditer(clause) if m.start() < last and m.end() != last), None)
        if not turn or turn.start() >= first and at:
            return name, kind
        straight = first <= turn.end() + 1
        if kind not in ("like", "topic", "work", "health") and not (straight and clause[first].islower()):
            return name, kind  # "I stopped using Notion" still speaks of Notion
        label = clause[turn.start():last]
        if len(label) <= 40:
            return label[:1].lower() + label[1:], "health" if kind == "health" else "like"
        return None if straight or " " in name else (name, kind)
    return name, kind


def unnamed(name: str, others: list[str], note: str) -> str:
    """The name that a bare "app" or "my sister" goes by in this note, if it has one: "the Blue Kite app", "My sister Meera"."""
    own = re.sub(r"(?i)^(?:my|our|the|your|an?)\s+", "", name)
    if own.lower() not in BARE:
        return ""
    for other in others:
        named = re.escape(other)
        if other.lower() != name.lower() and re.sub(r"(?i)^(?:my|our|the|your|an?)\s+", "", other).lower() not in BARE and re.search(
                rf"(?i)\b{named},?\s+(?:is\s+)?(?:(?:my|our|the|your|an?)\s+)?{re.escape(own)}\b|\b{re.escape(own)},?\s+(?:(?:is\s+)?(?:called|named)\s+|is\s+)?{named}\b", note):
            return other
    return ""


def habit(name: str, note: str) -> str:
    """What the owner does at that time, in the note's own words: "I work at night" is "work at night". The note speaks to the owner."""
    when = re.escape(DAYPART.search(name)[0] if DAYPART.search(name) else name)
    if m := re.match(rf"(?i)when you ([^:]+):\W*(?:(?:i|you|mostly|usually|at|in|on|the)\s+)*((?:late |early )*(?:at |in the )?{when})\b", note):  # an answer to a question
        what, time = LEAD.sub("", m[1], count=1) if LEAD.match(m[1]) else m[1], m[2].lower()
    elif m := re.search(rf"(?i)\b{when}s? (?:is|are|is for|are for) (?:when you|for|the best time (?:to|for)|your time (?:to|for)) ([^.,;:!?]+)", note):
        what, time = m[1], name.lower()
    else:
        clause = next((c for c in re.split(r"[.,;:!?]\s*|\s(?:because|but|and|when|so|since|while|if|than|over)\s", note) if re.search(rf"(?i)\b{when}\b", c)), "")
        m = re.search(rf"(?i)^(.*?)\b((?:(?:late|early|only|at|in|on|during|every|the|until|till|into)\s+)*{when})\b", clause)
        if not m:
            return ""
        before = re.sub(r"(?i)^(?:when|that)\s+", "", m[1].strip())
        if re.search(rf"{LIKES.pattern}$", before):
            return m[2].strip().lower()  # "I like mornings"
        if not re.match(r"(?i)you\b|your\b", before):
            return ""  # somebody else's night
        what, time = LEAD.sub("", before + " ", count=1).strip(), m[2].lower()
    if not re.search(r"(?i)\b(?:at|in|on|during|every|until|till|into)\b", time):
        time = re.sub(r"^(?:the )?((?:late |early )*)", lambda x: x[1] + {"n": "at ", "w": "on "}.get(when.lower()[0], "in the "), time) if "late" not in time and "early" not in time else \
            re.sub(r"^((?:late|early) )", r"\1" + {"n": "at ", "w": "on "}.get(when.lower()[0], "in the "), time)
    time = re.sub(r"(night|morning|evening|afternoon)s$", r"\1", time)
    time = re.sub(r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)day|\b(?:january|february|march|april|may|june|july|august|september|october|november|december)$", lambda x: x[0].capitalize(), time)
    words = what.split()
    if words and words[-1].lower() in ("is", "are", "was", "were", "am"):
        return ""  # "My flight is at night" says nothing about the owner
    if TURNS.match(what) and len(" ".join([*words, time])) > 40:
        return ""
    while words and len(" ".join([*words, time])) > 40:
        words.pop(0)
    return " ".join([*words, time]) if words else ""


def placed(name: str, kind: str, note: str) -> tuple[str, str] | None:
    """Where something really belongs on the map and what it is called there, judged by the note and not by the AI."""
    right = _placed(name, kind, note)
    right = whole(*right, note) if right and right[1] != "date" else right
    if right and re.search(r"(?i)\b(?:best|better|worst)$", right[0]):  # "think best" says too little without when or how
        more = re.search(rf"(?i)\b{re.escape(right[0])}((?:,? (?:late|early))?,? (?:at|in|on|when|while|after|before|with|without|during|alone)\b[^.;:!?,]*)", note)
        if not more or len(right[0] + more[1]) > 48:
            return None
        right = right[0] + more[1], "like"
    if not right or right[0].lower() in EMPTY:
        return None
    name, kind = right
    if kind == "health" and not AILING.search(note):  # early meetings are no illness
        kind = "like" if HABIT.search(note) or TURNS.search(note) else "topic"
    return name, kind


def _placed(name: str, kind: str, note: str) -> tuple[str, str] | None:
    if re.match(r"(?i)(?:when|while|if|because)\b", name) or re.search(r"(?i)\b(?:is|are|am|was|were|can|cannot|can't|be)\b", name) and kind in ("date", "place", "topic", "like"):
        return None  # "everyone is asleep" is half a sentence and no thing
    if kind == "date" and (CALENDAR.search(name) or re.search(r"\d", name)):
        return name, kind
    if kind == "date" and not WHEN.fullmatch(name):
        return name, "like" if HABIT.search(note) else "topic"
    if WHEN.fullmatch(name):
        called = name[:1].isalpha() and kind in ("person", "project", "channel", "app") and re.search(rf"(?<=[a-z,] ){re.escape(name[:1].upper() + name[1:])}\b", note)
        if called:  # a cat called Midnight
            return name, kind
        daily = DAYPART.search(name)
        # "I post on Sunday" is what the owner does. "I want to go in spring" is only when.
        loved = re.search(rf"{LIKES.pattern}\s+(?:the )?{re.escape(name)}\b", note, re.IGNORECASE)
        if (daily or loved or WEEKDAY.search(name) and not AHEAD.search(note)) and (said := habit(name, note)):
            return said, "like"
        return (name, "date") if CALENDAR.search(name) and not daily else None  # "after eleven" alone says nothing
    if kind != "place":
        return name, kind
    own = re.escape(name)
    if re.match(rf"{own}\b", note) and name[:1].isupper() or re.search(rf"(?<=[\w,] ){re.escape(name[:1].upper() + name[1:])}\b", note) and name[:1].isupper() or SOMEWHERE.search(name) or re.search(rf"(?i){GO}{own}\b", note):
        return name, kind
    return name, "like" if DAYPART.search(name) or HABIT.search(note) else "topic"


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
        self.db.execute("DELETE FROM ties WHERE one NOT IN (SELECT id FROM things) OR two NOT IN (SELECT id FROM things)")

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

    def _to_owner(self, text: str) -> str:
        return to_you(text, self.memory.portrait.settings["name"] if self.memory.portrait else "")

    def put_right(self) -> None:
        """What was filed wrongly before, such as "night" as a place, goes where it belongs. A name the owner gave stays."""
        notes = {m["id"]: self._to_owner(m["text"]) for m in self.memory.all()}
        for thing in self.things():
            with_it = [[t["name"] for t in self.things() if n in t["notes"]] for n in thing["notes"]]
            if all(unnamed(thing["name"], names, notes[n]) for n, names in zip(thing["notes"], with_it, strict=True)):
                self._clear(thing["id"])
                continue
            about = [n for n in thing["notes"] if thing["name"].lower() in notes[n].lower()]
            rights = {n: placed(thing["name"], thing["kind"], notes[n]) for n in about}
            if not about or any(right == (thing["name"], thing["kind"]) for right in rights.values()):
                continue  # at least one note bears it out
            if all(right and right[0] == thing["name"] for right in rights.values()):
                self.db.execute("UPDATE things SET kind=? WHERE id=?", (rights[about[0]][1], thing["id"]))
                continue
            for n, right in rights.items():
                if right:
                    self.db.execute("INSERT OR IGNORE INTO things (name, kind) VALUES (?,?)", right)
                    self.db.execute("INSERT OR IGNORE INTO about SELECT ?, id FROM things WHERE name=?", (n, right[0]))
            self._clear(thing["id"])
            for n in thing["notes"]:  # a note that is on nothing now is read once more
                if not self._rows("SELECT 1 FROM about WHERE memory=?", n):
                    self.db.execute("DELETE FROM mapped WHERE memory=?", (n,))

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
        note_said, same = self._to_owner(note["text"]), {}
        names = [_plain(t.get("name")) for t in things]
        for thing in things:
            name, kind = _plain(thing.get("name")), thing.get("kind")
            # Only what the note names. "Window seats" may be filed as "window seat".
            if not 2 <= len(name) <= 40 or name.lower() in OWNER or not (name.lower() in text or stems(name) and stems(name) <= stems(text)):
                continue
            said_as = name.lower()
            if own := unnamed(name, [n for n in names if len(n) > 1 and n.lower() in text], note_said):
                same[said_as] = own.lower()
                continue
            if not (right := placed(name, kind if isinstance(kind, str) and kind in KINDS else "topic", note_said)):
                continue
            name, kind = right
            if name.lower() not in known:
                known[name.lower()] = self.db.execute("INSERT INTO things (name, kind) VALUES (?,?)", (name, kind)).lastrowid
            ids[name.lower()] = ids[said_as] = known[name.lower()]
            self.db.execute("INSERT OR IGNORE INTO about VALUES (?,?)", (note["id"], ids[name.lower()]))
        if not ids:  # the AI found nothing in it, or nothing that holds
            for name, kind in self._plainly(note_said):
                known[name.lower()] = known.get(name.lower()) or self.db.execute("INSERT INTO things (name, kind) VALUES (?,?)", (name, kind)).lastrowid
                self.db.execute("INSERT OR IGNORE INTO about VALUES (?,?)", (note["id"], known[name.lower()]))
        for one, word, two in ties:
            a, b = (ids.get(same.get(end.lower(), end.lower())) for end in (one, two))
            if a and b and a != b and 0 < len(word) <= 30:
                self.db.execute("INSERT INTO ties VALUES (?,?,?,?)", (note["id"], a, word, b))
        self.db.execute("INSERT OR IGNORE INTO mapped VALUES (?)", (note["id"],))
        twin = next((r for r in like if r["id"] == said.get("same_as")), None)
        if twin and note["kind"] == "fact" and twin["private"] == note["private"]:
            self._merge(note, twin)

    @staticmethod
    def _plainly(note: str) -> list[tuple[str, str]]:
        """What code can tell from a plain sentence: where the owner lives, or what they usually do, like or never do."""
        if m := re.match(r"You (?:live|grew up|were born) (?:in|near) ([A-Z][\w'-]+(?: [A-Z][\w'-]+)*)", note):
            return [(m[1], "place")]
        m = re.match(r"(?i)(?:on \w+,? |every \w+,? )?you (?:(?:usually|always|often|mostly|really) )*((?:never |hate |don't |can't )?[a-z][^.;:!?,]*)", note)
        if not m or not (HABIT.search(note) or TURNS.search(note)):
            return []
        name = re.sub(r"(?i)^(?:like|love|enjoy|prefer) (?!to\b)", "", m[1].strip())
        right = placed(name, "like", note) if 2 <= len(name) <= 48 else None
        return [right] if right else []

    def tie(self, note: int, one: str, word: str, two: str) -> None:
        """How things from two notes belong together, such as two halves of one answer. It goes when either of them goes."""
        a, b = (next((t["id"] for t in self._rows("SELECT id FROM things WHERE name=?", _plain(end))), 0) for end in (one, two))
        if a and b and a != b and len(word) <= 30 and not self._rows("SELECT 1 FROM ties WHERE one=? AND two=? OR one=? AND two=?", a, b, b, a):
            self.db.execute("INSERT INTO ties VALUES (?,?,?,?)", (note, a, _plain(word), b))

    def again(self, note: int) -> None:
        """Its words have changed, so it is filed anew."""
        for table in ("about", "ties", "mapped"):
            self.db.execute(f"DELETE FROM {table} WHERE memory=?", (note,))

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
