"""How sure Atom is of what it heard. Code decides, never the AI's own opinion of itself.

A plain statement becomes a fact at once. Anything less clear waits as a "maybe", which is never used in an answer. It becomes a fact when
the owner says it again on another day or answers yes, and is dropped after 60 days. Jokes, moods and other people's words are not kept.
"""

import re
import time
from datetime import datetime, timedelta

from . import times
from .learn_words import DENIES, FILLER, _words
from .memory import Memory, stems
from .privacy import hide_secrets, looks_private
from .tools import ToolError

KEEP_DAYS, A_WHILE = 60, 30
# Never kept, not even as a maybe.
NOT_MEANT = re.compile(
    r"\b(?:lol|haha\w*|hehe|jk|just kidding|kidding|joking|as a joke|sarcas\w*|imagine|pretend|let['’]?s say|suppose|hypothetical\w*|in a parallel|if i (?:were|was|had)|i wish|what if|"
    r"(?:my|the|a) (?:character|hero|villain|narrator|protagonist)|in (?:the|my) (?:story|novel|script|film|game|dream|song)|dreamt|dreamed|a million|a thousand times|billion|kill(?:s|ing|ed)? me|to death|"
    r"could (?:eat|sleep|kill|cry|scream)|king of|queen of|married to (?:my|the) (?:job|work|laptop|phone)|world['’]?s (?:best|worst))\b|[😂🤣😜😉🙃]|;\)|\b/s\b", re.IGNORECASE)
NOT_THEIRS = re.compile(
    r"[\"“”]|\b(?:(?:(?i:he|she|they|people|everyone|someone|somebody|my \w+)|[A-Z]\w+) (?:says?|said|thinks?|thought|claims?|claimed|told|tells|believes?|reckons?|keeps? saying|insists?|swears?|swore|decided|calls?|lists?)|(?i:according to|apparently)|"
    r"(?i:i)(?:['’]ve)? (?:read|heard|was told|saw) (?:that|on|in|about|somewhere)|the (?:article|book|email|report|review|post) says?|[Tt]he \w+ says|[Ii]t says)\b")
PASSING = re.compile(
    r"\b(?:right now|today|tonight|this (?:morning|afternoon|evening|second|minute)|just now|at last|finally|already|yesterday|raining|snowing|waiting for|last night|so far|for a (?:second|minute|moment|bit))\b"
    r"|\b(?:i|we)(?:['’]m|['’]re| am| are| feel| was| were|['’]ve been| have been)? (?:(?:so|very|really|too|a bit|a little|kind of|quite|pretty|just|still|feeling) )*(?:tired|hungry|thirsty|bored|stressed|sleepy|angry|annoyed|upset|sad|happy|"
    r"excited|nervous|worried|anxious|busy|late|lost(?! (?:my|our|the|an?)\b)|stuck|done|back|ready|sick|ill|cold|hot|exhausted|confused|sorry|glad|fine|okay|ok|good|great|here|home|better|worse|proud|lonely|curious|impressed|surprised|broke|free)\b"
    r"|\b(?:an?|the|this|another) (?:headache|cold|fever|meeting|call|idea|question|feeling|problem|deadline|minute|moment|favou?r|look|point|lot|break|nap|hunch|hangover|crush|craving)\b"
    r"|\bhave (?:to|got to|no idea|no clue|enough|nothing|time|been)\b|\b(?:i|we) (?:\w+ )?(?:like|love|hate|prefer|want|need|use|own|play|have|speak|enjoy) (?:it|this|that|these|those|them|how|what|when|your?|the (?:first|second|third|last|new|old|other|way|idea|sound|look|one)|both|one)\b", re.IGNORECASE)
UNSURE = re.compile(
    r"\b(?:maybe|perhaps|possibly|probably|presumably|might|may|could|would|should|seems?|sort of|kind of|kinda|i guess|i suppose|i think (?:i|we|my|it|he|she|they|that|the)\b|i believe|not (?:really )?(?:sure|certain)|unsure|i hope|hoping|"
    r"thinking (?:of|about)|considering|tempted|planning to|trying to|want(?:ed)? to|used to|almost|nearly|or something|or so|if i remember|supposed to|more or less|roughly|i feel like|going to|gonna|i['’]ll|we['’]ll|i['’]d|we['’]d|were i|lately|recently)\b|\?", re.IGNORECASE)
CONDITION = re.compile(r"\b(?:when|whenever|if|unless|except|only|while|until|till|because|since|after|before|but|as long as|without|instead|although|though|for (?:work|now)|at work|at home|on holiday)\b", re.IGNORECASE)
# It points at something in the chat, compares, or plays with words, so it may not mean much on its own.
POINTS = re.compile(
    r"\b(?:this(?! (?:week|month|year))|that|these|those|here|there|it|you|your|yours|option|version|better than|worse than|more than|(?:like|love|hate|prefer) to (?:think|say|hate|admit|ask|break|tell|see)|"
    r"(?:love|like|enjoy|hate) an? (?:good |bad )?\w+|obviously|clearly|of course|sometimes|classic|literally|basically|crazy|mad|nuts|insane|dust|fool|hell|heaven)\b", re.IGNORECASE)
_HOW = r"(?:(?:really|also|always|never|usually|often|absolutely|do|don['’]t|can['’]?t|cannot|mostly|only|both|mainly|normally|generally|have (?:always|never)|(?:have|['’]ve)) )*"
_PEOPLE = r"(?:sisters?|brothers?|mother|father|mum|mom|dad|sons?|daughters?|wife|husband|partner|friends?|boss|neighbou?r|cousins?|uncle|aunt|teacher|client|editor|kids?|children|twins?|nephews?|nieces?)"
_OWNED = rf"(?:(?:\w+ ){{0,2}}?{_PEOPLE}|(?:\w+ ){{0,2}}?(?:dogs?|cats?|pets?|birds?|horses?|fish|cars?|bikes?|motorbikes?|boats?|gardens?|flats?|houses?|studios?|shops?|channels?|websites?|blogs?|podcasts?|cameras?|pianos?|guitars?|laptops?|phones?|tablets?|allergy|allergies|degrees?|diabetes|asthma))\b"
ROUTINE = re.compile(r"\b(?:every (?:\w+ )?(?:day|morning|evening|night|week|weekend|month|year|(?:mon|tues|wednes|thurs|fri|satur|sun)day)|(?:mon|tues|wednes|thurs|fri|satur|sun)days|once a \w+|twice a \w+)\b"
                     r"|\b(?:always|never|usually) \w+ (?:\w+ )?(?:at|in|on|with|without|before|after|by) \w+", re.IGNORECASE)
# Said outright, about something that lasts.
PLAIN = re.compile(
    rf"(?:and |also |so )?(?:(?:i|we) {_HOW}(?:(?:like|love|hate|prefer|enjoy|dislike|adore|liked|stand|study|teach|collect) \w+|live in (?-i:[A-Z])|live (?:alone|with|near)\b|work (?:at|in|as|from|on) \w+|use (?-i:(?:an? |the )?[A-Z])|use my\b|"
    rf"speak (?-i:[A-Z])|play (?:the )?(?:\w+)|drive an? \w+|(?:have|own) (?:an?|no|two|three|four|five|six|one|\d+) {_OWNED}|run an? (?:\w+ )?(?:studio|shop|channel|business|company|podcast|blog|newsletter|agency|cafe|farm|club|school)\b)"
    r"|i(?:['’]m| am) (?:allergic to|(?:a )?(?:vegetarian|vegan)\b|from (?-i:[A-Z])|left-?handed|\d+ years old|diabetic|asthmatic|not a fan of)|i was born\b"
    r"|(?:my|our) (?:[\w'’-]+ ){1,5}?(?:lives? (?:in (?-i:[A-Z])\w+|with|near|alone)|works? (?:at|in|as|for)|likes?|loves?|hates?|prefers?|studies|plays|teaches|speaks|(?:is|are|['’]s) (?:called|named|allergic to|from (?-i:[A-Z])\w+|(?:a )?(?:vegetarian|vegan)|married to)|was born)\b"
    r"|(?:my|our) (?:(?:full |first |last |middle )?name(?: is|['’]s) (?-i:[A-Z])|(?:birthday|anniversary|home ?town|mother tongue|blood group|favou?rite (?!part|bit|one|thing|line|section|version)[\w ]{2,25})(?: is|['’]s)\b)"
    rf"|(?-i:[A-Z])\w+ (?:is|are) (?:my|our) (?:\w+ ){{0,2}}?{_PEOPLE}\b)", re.IGNORECASE)
FOR_A_TIME = re.compile(r"\b(?:this (?P<span>week(?:end)?|month|year)|(?:until|till) (?P<end>[\w :]{2,25})|(?P<soon>tomorrow|next week)|for now|these days|at the moment|currently|temporarily|for the (?:next )?(?:few|time) \w+)\b", re.IGNORECASE)

# Where someone is or what is going on. It can sound as settled as an address, so no reading by an AI makes it a fact.
NOW = re.compile(
    r"\b(?:i|we)(?:['’]m|['’]re| am| are) (?:(?:still|just|also|only|both|\w+ly) )*(?:\w+ing\b|(?:in|at|on|off|away|out|down|up|with|near|over|between)\b)"
    r"|\b(?:i|we) (?:just )?(?:keep|kept) (?:on )?\w+ing\b"  # "I keep adding scenes" is about the work in hand
    r"|\b(?:is|are|['’]s|['’]re) (?:being|getting|going|coming|staying|visiting|about to|on (?:the|its|his|her|their) way|away|out of)\b"
    r"|\b(?:is|are|['’]s) (?:still )?(?:in|at|with|on) (?:the|a|an|my|his|her|for)\b|\b(?:i|we) (?:lost|found|broke|left|started|stopped)\b(?!.*\b(?:years ago|when i was|in (?:19|20)\d\d)\b)", re.IGNORECASE)


def grade(line: str) -> str:
    """"fact" if it is said outright, "maybe" if it could be one, or "" if it isn't worth keeping."""
    line = line.strip()
    if OF_THE_WORK.search(line) or NOT_MEANT.search(line) or NOT_THEIRS.search(line) or PASSING.search(line):
        return ""
    if UNSURE.search(line):
        return "maybe"
    if FOR_A_TIME.search(line) and re.match(r"(?:i['’]m|i am|we['’]re|we are|my|our)\b", line, re.IGNORECASE):
        return "fact"  # it ends by itself
    if POINTS.search(line):
        return "maybe"
    return "fact" if PLAIN.match(line) or re.match(r"(?:i|we|my|our)\b", line, re.IGNORECASE) and ROUTINE.search(line) else "maybe"


def level(line: str, question: str = "") -> str:
    """What the AI's readings may make of a line: a fact ("could"), no more than a "maybe", or nothing at all ("")."""
    if not grade(line):
        return ""
    if question:  # a straight answer to a straight question
        return "maybe" if UNSURE.search(line) else "could"
    return "maybe" if _now(line) or UNSURE.search(line) or POINTS.search(line) or FOR_A_TIME.search(line) and not ROUTINE.search(line) else "could"

# What a piece of work has to be, or a choice still to make. It belongs to that work, on its page, and says nothing about the owner.
OF_THE_WORK = re.compile(
    rf"^(?!.*\b(?:i|me|my|mine|we|us|our|ours)\b)(?!the (?:\w+ )?(?:{_PEOPLE}|baby|dogs?|cats?|pets?)\b)(?:the|its|each|every|an?|no|all)\b.*\b(?:must|ha(?:s|ve) to|needs? to|should|shall|is supposed to)\b"
    r"|^(?:it|this|that|these|those)(?: \w+)? (?:must|ha(?:s|ve) to|needs?(?: to)?|should|shall|can['’]?t|cannot)\b"
    r"|\b(?:i|we) (?:still |really |also )*(?:need|have|want|ought|got) to (?:choose|decide|pick|settle|figure out|work out|find out)\b", re.IGNORECASE)


def _now(line: str) -> bool:
    """ "When I'm in Lisbon I drink coffee" is a habit, not where they are."""
    found = NOW.search(line)
    return bool(found) and not ROUTINE.search(line) and not re.search(r"\b(?:when|whenever|if|while)\b", line[:found.start() + 1], re.IGNORECASE)


def short(line: str) -> bool:
    """ "I snore." says as much as a longer line. "Thank you." doesn't."""
    return bool(re.match(r"(?:i|i['’]m|my)\s+[\w'’-]{3,}", line, re.IGNORECASE))


def clear_part(line: str) -> str:
    """The first part of a line, if that is said outright and only what follows is open. What an "I think" or an "if" covers is never cut loose."""
    if not grade(line) or CONDITION.search(line):
        return ""
    parts = re.split(r"(,? and |; )", line)
    kept = 0
    while kept < len(parts) and grade(parts[kept]) == "fact":
        kept += 2
    return "" if kept == 0 or kept >= len(parts) else "".join(parts[:kept - 1]).strip()


def ends(line: str, at: float) -> float | None:
    """When something that is only true for a time stops being true."""
    found = FOR_A_TIME.search(line)
    if not found or ROUTINE.search(line):
        return None
    now = datetime.fromtimestamp(at)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if span := (found["span"] or found["soon"] or "").lower():
        if span == "tomorrow":
            return (midnight + timedelta(days=2)).timestamp()
        if span == "month":
            return ((midnight.replace(day=1) + timedelta(days=32)).replace(day=1)).timestamp()
        if span == "year":
            return midnight.replace(year=now.year + 1, month=1, day=1).timestamp()
        return (midnight + timedelta(days=7 - now.weekday() + 7 * (span == "next week"))).timestamp()
    if found["end"] and (day := times.read("on " + found["end"], now, end=True)[0] or times.read(found["end"], now, end=True)[0]):
        return (day.replace(hour=0, minute=0) + timedelta(days=1)).timestamp()
    return (now + timedelta(days=A_WHILE)).timestamp()


def _core(text: str) -> set[str]:
    return _words(UNSURE.sub(" ", text)) - FILLER


def same(a: str, b: str) -> bool:
    """Do two lines say the same? They share most of their words, every number and name, and what they deny."""
    one, two = _core(a), _core(b)
    marks = [set(re.findall(r"\d+|(?<=[a-z,] )[A-Z]\w+", t)) for t in (a, b)]
    return bool(one and two) and len(one & two) >= max(2, 0.6 * max(len(one), len(two))) and marks[0] == marks[1] and len(DENIES.findall(a)) == len(DENIES.findall(b))


class Sure:
    def __init__(self, memory: Memory, now=time.time):
        self.memory, self.db, self.now = memory, memory.db, now
        self.db.execute("CREATE TABLE IF NOT EXISTS known (memory INTEGER PRIMARY KEY, first REAL NOT NULL, last REAL NOT NULL, days INTEGER NOT NULL DEFAULT 1, until REAL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS maybes (id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, text TEXT NOT NULL, private INTEGER NOT NULL DEFAULT 0, against INTEGER, until REAL)")

    def _rows(self, sql: str, *args) -> list[dict]:
        return [dict(r) for r in self.db.execute(sql, args)]

    # Facts
    def fact(self, number: int, at: float, until: float | None = None) -> None:
        self.db.execute("INSERT OR IGNORE INTO known (memory, first, last, until) VALUES (?,?,?,?)", (number, at, at, until))

    def heard_again(self, number: int, at: float) -> None:
        note = self.memory.one(number)
        self.fact(number, note["at"])
        row = self._rows("SELECT * FROM known WHERE memory=?", number)[0]
        if at > row["last"]:
            another = datetime.fromtimestamp(at).date() != datetime.fromtimestamp(row["last"]).date()
            self.db.execute("UPDATE known SET last=?, days=days+? WHERE memory=?", (at, int(another), number))

    def pages(self) -> dict[int, dict]:
        return {r["memory"]: {"days": r["days"], "last": r["last"], "until": r["until"]} for r in self._rows("SELECT * FROM known")}

    # Maybes
    def maybes(self) -> list[dict]:
        """Newest first. None of these is ever given to an AI as something that is true."""
        return self._rows("SELECT * FROM maybes ORDER BY at DESC, id DESC")

    def maybe(self, text: str, at: float, private: bool, against: int | None = None, until: float | None = None) -> int | None:
        """Keeps it as a maybe, or makes it a fact if the owner already said so on another day. Gives back the number of the new fact."""
        if older := next((m for m in self.maybes() if same(m["text"], text)), None):
            if datetime.fromtimestamp(older["at"]).date() != datetime.fromtimestamp(at).date():
                return self._promote({**older, "text": text, "until": until, "private": older["private"] or private}, at, 2)
            return None
        if at > self.now() - KEEP_DAYS * 86_400:
            self.db.execute("INSERT INTO maybes (at, text, private, against, until) VALUES (?,?,?,?,?)", (at, text, int(private or looks_private(text)), against, until))
        return None

    def settled(self, text: str) -> None:
        """Said outright, so nothing is left to wonder about."""
        for m in self.maybes():
            if same(m["text"], text):
                self.db.execute("DELETE FROM maybes WHERE id=?", (m["id"],))

    def _promote(self, m: dict, at: float, days: int = 1) -> int | None:
        live = {r["id"] for r in self.memory.all()}
        try:
            number = self.memory.add(m["text"], "fact", "You said it in chat", m["against"] if m["against"] in live else None, bool(m["private"]))
        finally:
            self.db.execute("DELETE FROM maybes WHERE id=?", (m["id"],))
        self.db.execute("INSERT OR REPLACE INTO known VALUES (?,?,?,?,?)", (number, m["at"], max(at, m["at"]), days, m["until"]))
        return number

    def _one(self, number: int) -> dict:
        found = next((m for m in self.maybes() if m["id"] == number), None)
        if not found:
            raise ToolError("That is no longer there.")
        return found

    def yes(self, number: int, added: str = "") -> None:
        m = self._one(number)
        self._promote({**m, "text": f"{m['text'].rstrip('.')} ({hide_secrets(added)})." if added else m["text"]}, self.now())

    def no(self, number: int) -> None:
        self.db.execute("DELETE FROM maybes WHERE id=?", (self._one(number)["id"],))

    def tidy_up(self) -> None:
        """What was only true for a time goes when that time is over, and a maybe that nobody confirmed goes too."""
        now = self.now()
        self.db.execute("DELETE FROM maybes WHERE at<? OR until<=?", (now - KEEP_DAYS * 86_400, now))
        live = {m["id"] for m in self.memory.all()}
        for row in self._rows("SELECT * FROM known"):
            if row["memory"] in live and row["until"] and row["until"] <= now:
                self.memory.forget(row["memory"])
            if row["memory"] not in live or row["until"] and row["until"] <= now:
                self.db.execute("DELETE FROM known WHERE memory=?", (row["memory"],))

    def to_ask(self, past: set[str]) -> dict | None:
        """The maybe whose answer would help most with what is open now."""
        open_ = stems(" ".join(i["text"] for i in self.memory.items()))
        waiting = [m for m in self.maybes() if f"maybe-{m['id']}" not in past and not m["private"]]
        if not waiting:
            return None
        m = max(waiting, key=lambda m: (bool(m["against"]), len(open_ & stems(m["text"])), m["at"]))
        old = next((r["text"] for r in self.memory.all() if r["id"] == m["against"]), "")
        said = m["text"].rstrip(".")
        return {"key": f"maybe-{m['id']}", "kind": "maybe", "maybe": m["id"],
                "text": f"You told me “{old.rstrip('.')}”, and later “{said}”. Is the second one right now?" if old else f"You mentioned this: “{said}”. Is it still so?"}
