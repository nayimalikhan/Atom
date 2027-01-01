"""The decision diary: what the owner decided, why, what would change their mind, and weeks later how it turned out.

A decision is an ordinary memory with a page of its own beside it, so it is on the map and goes when the owner forgets it.
"""

import re
import time
from datetime import datetime

from .memory import Memory, stems
from .privacy import hide_secrets, looks_private
from .tools import ToolError

WEEKS, AGAIN, TIMES = 3, 14, 3  # ask after three weeks, again after 14 days, and never more than three times
_I = r"\b(?:i|we)"
MADE = re.compile(
    rf"{_I}(?:['’]ve| have)? (?:(?:just|finally|now|also|already) )*(?:decided|chose|chosen|picked(?! up)|settled on|opted|made up my mind)\b"
    rf"|{_I}(?:['’]m| am|['’]re| are) (?:(?:now|definitely|just|finally) )*(?:going with|sticking with|switching to|moving to|dropping|giving up on|not going to)\b"
    rf"|(?:{_I}['’]ll|{_I} will|\blet['’]?s) (?:go|stick) with\b|\b(?:my|our|the) (?:final )?decision (?:is|was)\b", re.IGNORECASE)
NOT_MADE = re.compile(r"\b(?:not|never|yet to|before|until|if|unless|should|might|maybe|haven['’]t|hasn['’]t|can['’]t|almost)\b[^,.]*\b(?:deci|cho|pick|settl|go(?:ing)? with)",
                      re.IGNORECASE)
ABOUT_THE_CHAT = re.compile(r"\b(?:go|going|stick|sticking) with (?:it|that|this|(?:the |that |this )?(?:[\w-]+ )?(?:one|version|answer|reply))[\s.!]*$", re.IGNORECASE)
WHY = re.compile(r"\b(?:because|since|as it|so that|so i can|so we can|the reason (?:is|was)(?: that)?)\b\s*(?P<why>.+)$", re.IGNORECASE)
# What would change the owner's mind, as they say it beside the decision. "Until June" is only a date, so it doesn't count.
FLIP = re.compile(r"\b(?:i|we)(?:['’]d| would|['’]ll| will| might)? (?:only )?(?:change my mind|change our minds?|reconsider|rethink (?:it|this|that)|switch back|go back)"
                  r" (?:only )?(?:if|when|once)\b\s*(?P<flip>.+)$|\bunless\b\s*(?P<unless>.+)$", re.IGNORECASE)
NOTHING = re.compile(r"(?:no(?:thing)?|none|never)\b(?: (?:really|at all|would|could|will|much|can|change|my|mind|i can think of))*[\s.!]*", re.IGNORECASE)
CHOOSING = re.compile(r"\b(?:decid\w*|decision|choos\w*|choice|should (?:i|we)|which|or|versus|vs|switch\w*|better|worth|options?|considering|thinking (?:of|about))\b", re.IGNORECASE)
SMALL = {"decid", "decisi", "going", "chose", "picke", "settl", "final", "becau", "inste", "think", "thing", "choos", "optio", "consi", "bette", "worth", "switc", "stick"}


def spot(line: str) -> bool:
    return bool(MADE.search(line)) and not line.rstrip().endswith("?") and not NOT_MADE.search(line)


def reason(text: str, after: str = "") -> str:
    """Why, in the owner's own words: in the same sentence, or at the start of the next one."""
    if found := WHY.search(text):
        return found["why"].strip(" .")
    found = WHY.match(after.strip())
    return found["why"].strip(" .") if found else ""


def flip(text: str, after: str = "") -> str:
    """What would change the owner's mind, in their own words: in the same sentence, or the next one."""
    found = FLIP.search(text) or FLIP.match(after.strip())
    return (found["flip"] or found["unless"]).strip(" .!") if found else ""


def _meaning(text: str) -> set[str]:
    return stems(text) - SMALL


class Decisions:
    def __init__(self, memory: Memory, now=time.time):
        self.memory, self.db, self.now = memory, memory.db, now

    def all(self, cloud: bool = False) -> list[dict]:
        """Newest first."""
        pages = {r["memory"]: r for r in self.memory._rows("SELECT * FROM decisions")}
        blank = {"why": "", "check_at": None, "asked": 0, "outcome": "", "outcome_at": None, "flip": "", "raised": None}
        return [{**m, **(pages.get(m["id"]) or blank)} for m in self.memory.all() if m["kind"] == "decision" and not (cloud and m["private"])]

    def keep(self, line: str, after: str, named: str, message: dict) -> dict | None:
        text = (named or line).strip().rstrip(".") + "."
        why, turn = reason(text) or reason(line, after), flip(text) or flip(line, after) or self._said_apart(message.get("text", ""))
        why = FLIP.sub("", why).strip(" ,.") if turn else why
        if any(_meaning(text) and _meaning(text) <= _meaning(d["text"]) and message["at"] - d["at"] < 86_400 for d in self.all()):
            return None  # the same one, said again
        try:
            number = self.memory.add(text[:1].upper() + text[1:], "decision", "You decided it in chat", private=bool(message["private"]) or looks_private(f"{why} {turn}"))
        except ToolError:
            return None
        if self.memory.one(number)["kind"] != "decision":
            return None
        self.db.execute("UPDATE memories SET at=? WHERE id=?", (message["at"], number))  # when it was said, not when it was filed
        self.db.execute("INSERT OR IGNORE INTO decisions (memory, why, check_at, flip) VALUES (?,?,?,?)", (number, why, message["at"] + WEEKS * 7 * 86_400, turn))
        return next(d for d in self.all() if d["id"] == number)

    @staticmethod
    def _said_apart(whole: str) -> str:
        """"I'd change my mind if ..." further on in the message, when there is only one decision it can belong to."""
        parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", whole)]
        return next((f for p in parts if (f := flip("", p))), "") if sum(map(spot, parts)) == 1 else ""

    @staticmethod
    def line(d: dict) -> str:
        """The whole entry, as it is given to an AI or read out."""
        why = f" The reason: {d['why']}." if d["why"] and d["why"] not in d["text"] else ""
        how = f" How it turned out: {d['outcome'].rstrip('.')}." if d["outcome"] else ""
        turn = f" Worth another look if: {d['flip']}." if d["flip"] and d["flip"] not in d["text"] else ""
        return f"{datetime.fromtimestamp(d['at']):%d %b %Y}: {d['text']}{why}{turn}{how}"

    def near(self, asked: str, cloud: bool) -> list[str]:
        """Earlier decisions about the same thing. One shared word is enough only while the owner is choosing."""
        words, enough = _meaning(asked), 1 if CHOOSING.search(asked) else 2
        found = [(len(words & _meaning(f"{d['text']} {d['why']}")), d["at"], self.line(d)) for d in self.all(cloud)]
        return [line for shared, _, line in sorted(found, reverse=True) if shared >= enough][:3]

    # Looking back
    def due(self) -> dict | None:
        ready = [d for d in self.all() if not d["outcome"] and d["check_at"] and d["check_at"] <= self.now() and d["asked"] < TIMES]
        return min(ready, key=lambda d: d["check_at"]) if ready else None

    def without_why(self) -> dict | None:
        """Only while it is fresh. Nobody remembers the reason a month later."""
        return next((d for d in self.all() if not d["why"] and not d["asked"] and self.now() - d["at"] < 7 * 86_400 and not d["outcome"]), None)

    def without_flip(self, past: set[str]) -> dict | None:
        """Also only while it is fresh, and only once the reason is known."""
        return next((d for d in self.all() if d["why"] and not d["flip"] and not d["outcome"] and f"flip-{d['id']}" not in past
                     and self.now() - d["at"] < 7 * 86_400), None)

    def touched(self, text: str) -> list[dict]:
        """Decisions whose turning point shares a word with this. Whether it has really come true is for the AI on this Mac to say."""
        return [d for d in self.all() if d["flip"] and not d["raised"] and _meaning(text) & (_meaning(d["flip"]) or stems(d["flip"]))][:4]

    def reopen(self, d: dict) -> str:
        """Brought up once. It comes back only if the owner names a new turning point."""
        self.db.execute("UPDATE decisions SET raised=? WHERE memory=?", (self.now(), d["id"]))
        at = datetime.fromtimestamp(d["at"])
        if d["flip"] in d["text"]:
            return f"On {at.day} {at:%B} you told me: “{d['text'].rstrip('.')}”. That seems to have happened now. Does the decision still stand?"
        return f"On {at.day} {at:%B} you told me: “{d['text'].rstrip('.')}”. You’d change your mind if: “{d['flip'].rstrip('.')}”. That seems to have happened now. Does the decision still stand?"

    def write(self, number: int, column: str, text: str) -> None:
        text = hide_secrets(" ".join(text.split()))[:500]
        if looks_private(text):
            self.db.execute("UPDATE memories SET private=1 WHERE id=?", (number,))
        if column == "why":
            self.db.execute("UPDATE decisions SET why=? WHERE memory=?", (text, number))
        elif column == "flip":
            self.db.execute("UPDATE decisions SET flip=?, raised=NULL WHERE memory=?", ("" if NOTHING.fullmatch(text) else text, number))
        else:
            self.db.execute("UPDATE decisions SET outcome=?, outcome_at=? WHERE memory=?", (text, self.now(), number))

    def not_now(self, number: int) -> None:
        self.db.execute("UPDATE decisions SET asked=asked+1, check_at=MAX(check_at, ?) WHERE memory=?", (self.now() + AGAIN * 86_400, number))
