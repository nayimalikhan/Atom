"""The decision diary: what the owner decided, why, and weeks later how it turned out.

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


def _meaning(text: str) -> set[str]:
    return stems(text) - SMALL


class Decisions:
    def __init__(self, memory: Memory, now=time.time):
        self.memory, self.db, self.now = memory, memory.db, now

    def all(self, cloud: bool = False) -> list[dict]:
        """Newest first."""
        pages = {r["memory"]: r for r in self.memory._rows("SELECT * FROM decisions")}
        blank = {"why": "", "check_at": None, "asked": 0, "outcome": "", "outcome_at": None}
        return [{**m, **(pages.get(m["id"]) or blank)} for m in self.memory.all() if m["kind"] == "decision" and not (cloud and m["private"])]

    def keep(self, line: str, after: str, named: str, message: dict) -> dict | None:
        text = (named or line).strip().rstrip(".") + "."
        why = reason(text) or reason(line, after)
        if any(_meaning(text) and _meaning(text) <= _meaning(d["text"]) and message["at"] - d["at"] < 86_400 for d in self.all()):
            return None  # the same one, said again
        try:
            number = self.memory.add(text[:1].upper() + text[1:], "decision", "You decided it in chat", private=bool(message["private"]) or looks_private(why))
        except ToolError:
            return None
        if self.memory.one(number)["kind"] != "decision":
            return None
        self.db.execute("UPDATE memories SET at=? WHERE id=?", (message["at"], number))  # when it was said, not when it was filed
        self.db.execute("INSERT OR IGNORE INTO decisions (memory, why, check_at) VALUES (?,?,?)", (number, why, message["at"] + WEEKS * 7 * 86_400))
        return next(d for d in self.all() if d["id"] == number)

    @staticmethod
    def line(d: dict) -> str:
        """The whole entry, as it is given to an AI or read out."""
        why = f" The reason: {d['why']}." if d["why"] and d["why"] not in d["text"] else ""
        how = f" How it turned out: {d['outcome'].rstrip('.')}." if d["outcome"] else ""
        return f"{datetime.fromtimestamp(d['at']):%d %b %Y}: {d['text']}{why}{how}"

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

    def write(self, number: int, column: str, text: str) -> None:
        text = hide_secrets(" ".join(text.split()))[:500]
        if looks_private(text):
            self.db.execute("UPDATE memories SET private=1 WHERE id=?", (number,))
        if column == "why":
            self.db.execute("UPDATE decisions SET why=? WHERE memory=?", (text, number))
        else:
            self.db.execute("UPDATE decisions SET outcome=?, outcome_at=? WHERE memory=?", (text, self.now(), number))

    def not_now(self, number: int) -> None:
        self.db.execute("UPDATE decisions SET asked=asked+1, check_at=MAX(check_at, ?) WHERE memory=?", (self.now() + AGAIN * 86_400, number))
