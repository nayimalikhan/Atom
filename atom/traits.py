"""How the owner chooses. Atom works it out from what they pick and turn down, and never mixes its guesses with what it was told.

Code finds the choices and counts them. The AI on this Mac only says what one choice shows, from the short list below, and has to say
the same when asked a second way. So a guess always rests on several real choices, and nothing outside the list can be guessed: not
health, family, money, faith or politics. A guess changes nothing until the owner says it's right.
"""

import hashlib
import re
import time
from datetime import datetime

from .brains import BrainError
from .decisions import ABOUT_THE_CHAT, CHOOSING, WHY, Decisions
from .decisions import spot as decided
from .learn import PASTED
from .memory import stems
from .notice import answer
from .portrait import to_you
from .privacy import REMOVED, hide_secrets, looks_private
from .tools import ToolError

# Each pair pulls in opposite ways: how it is told to the owner, what the AI looks for, and words that say it outright.
PAIRS = {
    "size": {"simple": ("you pick the simple way over more features", "wants it simple, with fewer parts or features", r"simpl\w+"),
             "full": ("you pick the fuller version, with more in it", "wants more features, parts or extras", r"feature-?rich|all the features|more features")},
    "pace": {"quick": ("you try things quickly and improve them later", "wants to start, try or ship soon and improve it after", r"quick\w*|fast"),
             "careful": ("you get things right before you start using them", "wants to take time and get it right first", r"careful\w*|perfect\w*|get (?:it|things) right")},
    "look": {"plain": ("you like a quiet, plain look", "picks the plain, calm or minimal look or style", r"plain|minimal\w*|(?:not|over|than) flashy"),
             "bold": ("you like a bold look that stands out", "picks the bold, bright or striking look or style", r"bold|bright|striking|stands? out")},
    "length": {"short": ("you like things short and to the point", "wants it shorter, or only the main points", r"short\w*|concise|to the point"),
               "long": ("you like to have all the details", "wants it longer, deeper or with more detail", r"detail\w*|in depth|thorough")},
    "risk": {"proven": ("you stick with what is known to work", "picks the known, tested or familiar way", r"proven|tested|familiar"),
             "new": ("you go for the new thing over the usual one", "picks the new, unusual or untried way", r"experiment\w*|unusual|new things")},
    "control": {"handsoff": ("you let things run on their own", "wants it automatic, or handed over to somebody else", r"automat\w+|on (?:its|their) own|delegat\w+"),
                "handson": ("you keep the last word yourself", "wants to check, approve or do it themselves", r"last word|approve|myself")},
    "source": {"make": ("you make your own instead of using something ready-made", "builds or makes their own", r"(?:make|build) my own|from scratch"),
               "ready": ("you use something ready-made instead of making your own", "takes something that already exists", r"ready-?made|off the shelf")},
    "focus": {"one": ("you do one thing at a time", "drops or delays other things to do one", r"one thing at a time|focus"),
              "many": ("you keep several things going at once", "takes on several things side by side", r"several things|at once|in parallel")},
    "basis": {"facts": ("you go by facts and numbers", "chooses because of numbers, tests or facts", r"facts|numbers|data"),
              "feel": ("you go by what feels right", "chooses because of a feeling or taste", r"gut|feels? right|instinct")},
}
PAIR_OF = {side: pair for pair, sides in PAIRS.items() for side in sides}
SIDES = {side: told for sides in PAIRS.values() for side, told in sides.items()}
OTHER = {a: b for sides in PAIRS.values() for a, b in (tuple(sides), tuple(sides)[::-1])}
AREAS = {"work": "At work, ", "life": "In your own life, ", "": ""}

LEAST, SHARE, RECENT = 3, 0.75, 20  # choices that say the same, how many of all must, and how far back it looks
TOGETHER = 30 * 60  # "make it shorter" three times over one text is one choice
SITTING = 3_600
# Never learned from, whoever said it and however it was meant.
SENSITIVE = re.compile(
    r"\b(?:health\w*|doctors?|hospital|illness|sick|pain|diet|weight|sleep|medic\w+|surg\w+|disab\w+|family|mother|mom|mum|father|dad|parents?|sister|brother|sons?|daughters?|kids?|child(?:ren)?|"
    r"wife|husband|partner|girlfriend|boyfriend|marri\w+|wedding|dating|sex\w*|gender|gay|lesbian|money|cheap\w*|expensive|price\w*|cost\w*|budget|spend\w*|savings?|afford\w*|rent|debt|bank\w*|tax\w*|"
    r"dollars?|rupees?|euros?|pounds?|relig\w+|faith|god|pray\w*|temple|church|mosque|islam\w*|muslims?|hindu\w*|christian\w*|sikh\w*|jew\w*|caste|politic\w*|vot(?:e|es|ed|ing)|elections?|protest\w*|"
    r"my (?:job|boss|employer|company|manager|salary)|office|employer|lawyer|court|police)\b|[$€£₹]\s?\d|\b\d+ ?(?:usd|inr|eur|gbp)\b", re.IGNORECASE)
PICKS = re.compile(
    r"\b(?:go|going|stick|sticking) with\b|\bi(?:['’]d| would)? (?:(?:really|much|just) )*(?:prefer|rather|like)\b.*\b(?:better|best|more|over|instead|than|one|version|option)\b|\bi(?:['’]d| would)? (?:much )?(?:prefer|rather)\b"
    r"|\bmake (?:it|this|that|them) (?:(?:a (?:bit|little|lot)|much|even) )?(?:\w+er|more|less|simple|short|bold|plain)\b|\btoo (?:long|short|busy|complicated|complex|fancy|flashy|plain|simple|boring|much|many|slow|detailed|wordy|safe)\b"
    r"|\b(?:option|number|version) (?:one|two|three|[a-d1-4])\b|\bthe (?:first|second|third|last|simpler|shorter|longer|other|\w+er) (?:one|option|version)\b|\b(?:instead of|rather than)\b"
    r"|\bkeep (?:it|this|that|things) (?:simple|short|plain|small)\b|\bno need (?:for|to)\b|\bi don['’]t (?:want|need|like)\b|\b(?:skip|drop|leave out|get rid of) the\b|\blet['’]?s (?:just )?(?:start|try|do|use|ship|launch)\b", re.IGNORECASE)
FEELS = re.compile(r"\b(?:feel\w*|felt|gut|instinct\w*|intuiti\w+|vibe)\b", re.IGNORECASE)
ADVICE = re.compile(r"\b(?:recommend\w*|suggest\w*|advi[cs]e|ideas?|design\w*|help me|plan\w*|how should|what would you)\b", re.IGNORECASE)
ASKED = re.compile(
    r"(?:(?:hey|hi|ok|okay|so|atom|please|can you|could you|tell me|and)[\s,.!]+)*(?:what (?:have you|did you|do you) (?:learn(?:ed|t)?|notic(?:e|ed)|know|figured out|think) (?:about|of) "
    r"(?:how i (?:choose|decide|pick)|my (?:personality|traits?|taste|choices|likings?))|what (?:is|are|['’]s) my (?:personality|traits?|taste|likings?)(?: like)?|what kind of person am i|how do i (?:usually )?(?:choose|decide)"
    r"|what (?:are|is) your guess(?:es)? about me)(?: so far| now)?[\s?.!]*", re.IGNORECASE)
YES = re.compile(r"(?:yes|yeah|yep|yup|ya|right|true|correct|exactly|definitely|absolutely|sure|that['’]?s (?:right|true|me)|it is|spot on)\b[\s,.!:;-]*(?:(?:and|but)\b\s*)?", re.IGNORECASE)
NO = re.compile(r"(?:no|nope|nah|not (?:really|true|at all|quite)|wrong|false|never)\b", re.IGNORECASE)

WHICH = """You look at one choice a person, called the owner, just made. Say what the choice itself shows about how they like to choose. Reply with JSON only.
- went_for: what they picked or asked for, in a few words
- shows: the one line below that the choice clearly shows, or "none". Most choices show none. Never guess from the subject alone.
""" + "\n".join(f"  {side}: {told[1]}" for side, told in SIDES.items()) + """
- area: "work" for projects, clients, content, tools or business, "life" for home, free time or themselves, otherwise "unclear\""""
AGAIN = """A person, called the owner, made a choice. Which of two descriptions fits what they chose? Reply with JSON only.
Answer "neither" unless their own words clearly show one of them."""
TABLES = """
CREATE TABLE IF NOT EXISTS choices (
  id INTEGER PRIMARY KEY, at REAL NOT NULL, memory INTEGER UNIQUE, message TEXT UNIQUE, seen TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL DEFAULT '', side TEXT NOT NULL DEFAULT '', area TEXT NOT NULL DEFAULT '', dropped INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS traits (
  key TEXT PRIMARY KEY, at REAL NOT NULL, text TEXT NOT NULL, status TEXT NOT NULL, side TEXT NOT NULL DEFAULT '', area TEXT NOT NULL DEFAULT '', private INTEGER NOT NULL DEFAULT 0);
"""


def _sentence(side: str, area: str) -> str:
    told = AREAS[area] + SIDES[side][0] + "."
    return told[0].upper() + told[1:]


def _shape(**fields) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(fields),
            "properties": {k: {"type": "string", **({"enum": v} if v else {})} for k, v in fields.items()}}


def off_limits(text: str) -> bool:
    return bool(SENSITIVE.search(text)) or looks_private(text)


class Traits:
    def __init__(self, store, diary: Decisions, gate, local, now=time.time):
        self.store, self.db, self.diary, self.gate, self.local, self.now, self.reading = store, store.db, diary, gate, local, now, False
        for table in TABLES.split(";\n"):
            self.db.execute(table)

    def _rows(self, sql: str, *args) -> list[dict]:
        return [dict(r) for r in self.db.execute(sql, args)]

    # Reading choices
    async def catch_up(self, busy=lambda: False) -> None:
        """Reads the choices that are waiting, and steps aside the moment the owner asks for something."""
        self._prune()
        if self.reading or self.gate.level("memory.facts") not in ("go", "tell"):
            return
        self.reading = True
        try:
            await self._decisions(busy)
            await self._picks(busy)
        except (BrainError, InterruptedError):
            return  # the choice waits for the next time
        finally:
            self.reading = False

    def _prune(self) -> None:
        """What the owner forgot, corrected or made private counts no more."""
        live = {d["id"] for d in self.diary.all(cloud=True)}
        for row in self._rows("SELECT id, memory FROM choices WHERE memory IS NOT NULL"):
            if row["memory"] not in live:
                self.db.execute("DELETE FROM choices WHERE id=?", (row["id"],))

    async def _decisions(self, busy) -> None:
        known = {r["memory"]: r for r in self._rows("SELECT * FROM choices WHERE memory IS NOT NULL")}
        for d in reversed(self.diary.all(cloud=True)):
            text = d["text"] + (f" The reason: {d['why']}." if d["why"] and d["why"] not in d["text"] else "")
            seen, row = hashlib.sha256(text.encode()).hexdigest()[:16], known.get(d["id"])
            if row and (row["dropped"] or row["seen"] == seen):
                continue
            side, area = ("", "") if off_limits(text) else await self._shows("", text, busy)
            self.db.execute("INSERT OR REPLACE INTO choices (id, at, memory, seen, side, area) VALUES (?,?,?,?,?,?)", (row["id"] if row else None, d["at"], d["id"], seen, side, area))

    async def _picks(self, busy) -> None:
        done = self.store.note("chosen")
        before = None
        for m in self.store.messages_after(int(done) if done else max(0, self.store.last_id() - 600)):
            if m["role"] == "user":
                if busy():
                    raise InterruptedError
                before = before or next((b for b in reversed(self.store.messages_before(m["id"], 6)) if b["role"] == "atom"), None)
                earlier = before["text"] if before and not before["private"] and m["at"] - before["at"] < SITTING else ""
                for n, line in self._lines(m):
                    side, area = await self._shows(earlier, line, busy)
                    if side:
                        self.db.execute("INSERT OR IGNORE INTO choices (at, message, text, side, area) VALUES (?,?,?,?,?)", (m["at"], f"{m['id']}-{n}", line, side, area))
            elif m["role"] == "atom":
                before = m
            self.store.note("chosen", str(m["id"]))

    @staticmethod
    def _lines(message: dict) -> list[tuple[int, str]]:
        """Lines in which the owner takes or turns down something. The decision diary has the big ones."""
        text = message["text"]
        if message["private"] or len(text) > 2_000 or PASTED.search(text) or REMOVED in text or off_limits(text):
            return []
        lines = [p.strip(" -*•\t") for p in re.split(r"(?<=[.!?])\s+|\n+", text) if p.strip(" -*•\t")]
        found = []
        for n, line in enumerate(lines):
            if PICKS.search(line) and not line.endswith("?") and len(line) <= 300 and (not decided(line) or ABOUT_THE_CHAT.search(line)):
                after = lines[n + 1] if n + 1 < len(lines) else ""
                found.append((n, f"{line} {after}" if WHY.match(after) else line))
        return found[:3]

    async def _shows(self, earlier: str, line: str, busy) -> tuple[str, str]:
        """What one choice shows, if the AI on this Mac says the same twice. It is never started just for this."""
        if busy():
            raise InterruptedError
        if not await self.local.find():
            raise BrainError("The AI on this Mac isn't running.")
        context = (f"The assistant had said: {earlier[:900]}\n\n" if earlier else "") + f"The owner's choice: {line}"
        first = await answer(self.local, WHICH, context, _shape(went_for=None, shows=[*SIDES, "none"], area=["work", "life", "unclear"]), 120, busy)
        side, area = first.get("shows"), first.get("area")
        if side not in SIDES or side == "feel" and not FEELS.search(line):  # liking tea is a taste, not a way to choose
            return "", ""
        pair = sorted((side, OTHER[side]))  # always the same order, so the first answer gives nothing away
        second = await answer(self.local, AGAIN, f"{context}\n\na: {SIDES[pair[0]][1]}\nb: {SIDES[pair[1]][1]}", _shape(fits=["a", "b", "neither"]), 30, busy)
        if {"a": pair[0], "b": pair[1]}.get(second.get("fits")) != side:
            return "", ""
        return side, area if area in ("work", "life") else ""

    # Counting
    def _choices(self) -> list[dict]:
        """Newest first. A decision is told as the diary has it now."""
        diary = {d["id"]: d for d in self.diary.all(cloud=True)}
        rows = self._rows("SELECT * FROM choices WHERE side<>'' AND dropped=0 ORDER BY at DESC, id DESC")
        rows = [r for r in rows if r["memory"] is None or r["memory"] in diary]
        return [{**r, "text": diary[r["memory"]]["text"] if r["memory"] else r["text"]} for r in rows]

    @staticmethod
    def _count(choices: list[dict], side: str, area: str) -> tuple[list[dict], list[dict]]:
        """The latest choices for this side, and those for the other."""
        kept: list[dict] = []
        for c in choices:
            if PAIR_OF.get(c["side"]) == PAIR_OF[side] and area in ("", c["area"]) and not any(k["side"] == c["side"] and abs(k["at"] - c["at"]) < TOGETHER for k in kept):
                kept.append(c)
        kept = kept[:RECENT]
        return [c for c in kept if c["side"] == side], [c for c in kept if c["side"] != side]

    def _leans(self, choices: list[dict], side: str, area: str) -> tuple[list[dict], list[dict]] | None:
        own, other = self._count(choices, side, area)
        return (own, other) if len(own) >= LEAST and len(own) >= SHARE * (len(own) + len(other)) else None

    def guesses(self) -> list[dict]:
        """What the choices point to, and the owner hasn't judged yet. It is counted afresh each time, so it fades when they choose differently."""
        choices, judged, found = self._choices(), self._rows("SELECT * FROM traits WHERE side<>''"), []
        for side in SIDES:
            split = [a for a in ("work", "life") if self._leans(choices, side, a) and self._leans(choices, OTHER[side], "life" if a == "work" else "work")]
            for area in split or [a for a in ("", "work", "life") if self._leans(choices, side, a)][:1]:
                if any(j["side"] == side or j["status"] == "yes" and j["side"] == OTHER[side] and (not j["area"] or j["area"] == area) for j in judged):
                    continue
                own, other = self._leans(choices, side, area)
                share = len(own) / (len(own) + len(other))
                sure = "Quite sure" if len(own) >= 8 and share >= 0.85 else "Fairly sure" if len(own) >= 5 and share >= 0.8 else "An early guess"
                found.append({"key": f"{side}:{area}", "side": side, "area": area, "text": _sentence(side, area), "sure": sure, "other": len(other),
                              "choices": [{"id": c["id"], "at": c["at"], "text": c["text"]} for c in own]})
        return sorted(found, key=lambda g: -len(g["choices"]))

    def _confirmed(self) -> list[dict]:
        """Newest first. `doubt` is set when the owner has since kept choosing the other way."""
        choices = self._choices()
        return [{**t, "doubt": bool(t["side"] and self._leans([c for c in choices if c["at"] > t["at"]], OTHER[t["side"]], t["area"]))}
                for t in self._rows("SELECT * FROM traits WHERE status='yes' ORDER BY at DESC")]

    def look(self) -> dict:
        """For the Memory screen."""
        return {"yes": [{k: t[k] for k in ("key", "text", "doubt")} for t in self._confirmed()],
                "guesses": [{k: g[k] for k in ("key", "text", "sure", "other", "choices")} for g in self.guesses()], "choices": len(self._choices())}

    # The owner has the last word
    def _save(self, key: str, text: str, status: str, side: str = "", area: str = "") -> None:
        self.db.execute("INSERT OR REPLACE INTO traits VALUES (?,?,?,?,?,?,?)", (key, self.now(), text, status, side, area, int(looks_private(text))))

    def _find(self, key: str) -> dict:
        found = next((t for t in [*self._confirmed(), *self.guesses()] if t["key"] == key), None)
        if not found:
            raise ToolError("That is no longer there.")
        return found

    @staticmethod
    def _worded(text: str) -> str:
        text = hide_secrets(" ".join(text.split()))
        if not text or len(text) > 300 or REMOVED in text:
            raise ToolError("Say it in one short sentence.")
        return to_you(text)

    def confirm(self, key: str, added: str = "") -> None:
        t = self._find(key)
        self._save(key, t["text"] + (f" You added: “{hide_secrets(added.strip()).rstrip('.')}”." if added.strip() else ""), "yes", t["side"], t["area"])

    def reject(self, key: str) -> None:
        """A wrong guess doesn't come back. One the owner wrote themselves is simply gone."""
        t = self._find(key)
        if t["side"]:
            self._save(key, "", "no", t["side"], t["area"])
        else:
            self.db.execute("DELETE FROM traits WHERE key=?", (key,))

    def correct(self, key: str, text: str) -> None:
        t = self._find(key)
        self._save(key, self._worded(text), "yes", t["side"], t["area"])

    def add(self, text: str) -> None:
        """In the owner's own words. If it says one of the listed things outright, Atom needn't guess that any more."""
        worded = self._worded(text)
        says = [side for side, told in SIDES.items() if re.search(rf"\b(?:{told[2]})\b", text, re.IGNORECASE)]
        side = says[0] if len(says) == 1 and not re.search(r"\b(?:not|never|hate|dislike)\b|n['’]t\b", re.sub(r"(?i)\bnot flashy\b", "", text), re.IGNORECASE) else ""
        self._save(f"{side}:" if side else f"own:{time.time_ns()}", worded, "yes", side)

    def not_a_choice(self, number: int) -> None:
        self.db.execute("UPDATE choices SET dropped=1, side='', text='' WHERE id=?", (number,))

    # Using them
    def confirmed(self, asked: str, cloud: bool = True) -> list[str]:
        """Only what the owner said is right, closest to the question first. Nothing private goes to a cloud AI."""
        rows = [t for t in self._confirmed() if not t["doubt"] and not (cloud and t["private"])]
        return [t["text"] for t in sorted(rows, key=lambda t: -len(stems(asked) & stems(t["text"])))][:5]

    def beside(self, asked: str, cloud: bool) -> str:
        """A note for the AI, only when there is something to choose or advise on."""
        fits = self.confirmed(asked, cloud) if CHOOSING.search(asked) or ADVICE.search(asked) else []
        return ("\n\n(How the owner usually chooses, as they confirmed: " + " ".join(fits) + " If this is a choice between ways to go, put the one that suits them first and say in a few words "
                "why it does. But if that habit would hurt what they want here, say so plainly and recommend the better way. Don't flatter them. Otherwise leave this out, and don't mention this note.)") if fits else ""

    def to_ask(self, past: set[str]) -> dict | None:
        """The guess that is most worth a yes or no."""
        g = next((g for g in self.guesses() if f"trait-{g['key']}" not in past), None)
        return g and {"key": f"trait-{g['key']}", "kind": "trait", "trait": g["key"],
                      "text": f"I’ve noticed something in {len(g['choices'])} of your choices: {g['text'][0].lower()}{g['text'][1:].rstrip('.')}. Is that right?"}

    def answered(self, key: str, text: str) -> str:
        if yes := YES.match(text):
            self.confirm(key, text[yes.end():])
            return "Good to know. I’ll use it when I advise you, and still tell you when I see it differently."
        if NO.match(text):
            self.reject(key)
            return "Thank you. I’ve dropped that guess."
        raise ToolError("Start with yes or no, and add anything you like after it.")

    def told(self) -> str | None:
        seen = self.look()
        said = []
        if seen["yes"]:
            said.append("**What you’ve told me is right**\n" + "\n".join(f"- {t['text']}" + (" Lately you’ve chosen the other way." if t["doubt"] else "") for t in seen["yes"]))
        if seen["guesses"]:
            said.append("**What I’m guessing from your choices**\n" + "\n".join(
                f"- {g['text']} {g['sure']}, from {len(g['choices'])} choices. The latest, on {datetime.fromtimestamp(g['choices'][0]['at']):%-d %B}: “{g['choices'][0]['text'].rstrip('.')}”." for g in seen["guesses"])
                + "\n\nYou can confirm, correct or remove each one in Memory. I don’t act on a guess before you do.")
        return "\n\n".join(said) or "I don’t know yet. I need at least three choices that point the same way before I guess anything, and then I’ll show you which ones."
