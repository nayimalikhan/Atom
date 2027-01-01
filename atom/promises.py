"""Keeps the promises the owner makes in passing. "I'll send Meera the files tomorrow" goes on the open list, and Atom asks about it in time.

Code spots the line, reads the time and holds the words. Atom asks once, in one message for all that are due.
"""

import re
from datetime import datetime

from . import times
from .memory import Memory, stems, told
from .portrait import to_you

SOURCE = "You said you would"
_WHO = r"\b(?:i|we)"
START = re.compile(
    rf"(?:{_WHO}(?:['’]ll| will| shall)|{_WHO}(?:['’]m| am|['’]re| are) (?:going to|gonna)|{_WHO}(?:['’]ve| have)? (?:still |really |also )*(?:need|got|have|ought|promised) to|"
    rf"{_WHO} (?:still |really |also )*(?:must|should)|{_WHO} (?:promised|said|told) (?:\w+ )?(?:that )?(?:i|we)(?:['’]d| would)|{_WHO} promised [A-Z]\w+ to)"
    r"\s+(?:(?:definitely|probably|just|also|then|still|finally|really|try to|make sure to|get around to)\s+)*", re.IGNORECASE)
# Words that follow "I'll" without promising anything to do.
NO_JOB = re.compile(r"(?:not|never|have|be|been|see|think|wait|know|say|admit|ask you|tell you|let you|show you|give you|take (?:the|that|it|this)|go with|stick with|need|want|"
                    r"probably|love|like|miss|hate|feel|get (?:it|sick|tired)|remember|understand|agree|pass|use (?:that|it|this))\b", re.IGNORECASE)
IF = re.compile(r"^(?:if|unless|when|once|maybe|perhaps)\b", re.IGNORECASE)
REST = re.compile(r",? (?:but|because|since|so that|so i|otherwise|though|if|unless)\b.*$", re.IGNORECASE)
SOMEONE = re.compile(r"\b(?:him|her|hers|his|them|their|theirs|he|she|they)\b", re.IGNORECASE)
NAME = re.compile(r"\b[A-Z][a-z]+")
# A habit, health or family in the same line is worth remembering after the job is done.
LASTS = re.compile(r"\b(?:every|each|always|usually|daily|weekly|allerg\w*|medicines?|medication|tablets|pills|insulin|doctor|birthday|"
                   r"my (?:\w+ )?(?:sister|brother|mother|mom|mum|father|dad|wife|husband|partner|son|daughter|friend|boss))\b", re.IGNORECASE)
VAGUE = re.compile(r"\b(?:it|that|this|them|him|her|they|those|these|one)\b", re.IGNORECASE)

_YES = r"(?:(?:yes|yep|yeah|ok|okay|atom|thanks|thank you|all|just)[\s,.!]*)*"
DONE = re.compile(rf"{_YES}(?:(?:it|that|this)(?:['’]s| is| was)? |i (?:have |already )*|i['’]ve (?:already )?|already )?(?:done|did|finished|sent|handled|sorted)"
                  rf"(?: (?:it|that|this|them|already|today|yesterday|now))*[\s,.!]*{_YES}", re.IGNORECASE)
YES = re.compile(r"(?:yes|yep|yeah)[\s,.!]*", re.IGNORECASE)
LATER = re.compile(r"(?:(?:no|nope|not yet|not done|later|atom|please|i['’]ll|do|it|ask|remind|tell|me|again|about|that|i|will|then|but|and|to)\b[\s,.!]*)*", re.IGNORECASE)
NOT_YET = re.compile(r"\b(?:not|no|nope|later|again|ask|remind|i['’]ll)\b", re.IGNORECASE)
DROP = re.compile(r"(?:(?:no|oh|actually|atom|please)[\s,]+)*(?:never ?mind|forget (?:it|that|about it)|drop (?:it|that)|cancel (?:it|that)|skip (?:it|that)|"
                  r"(?:i['’]m )?not (?:doing (?:it|that)|needed|going to)|no longer needed|not (?:doing (?:it|that) )?any ?more)(?: any ?more)?[\s.!]*", re.IGNORECASE)


def spot(line: str) -> str:
    """What the owner said they'd do, or nothing. "I'll send it tomorrow" gives "send it tomorrow"."""
    found = START.search(line)
    if not found or line.rstrip().endswith("?") or IF.match(line) or len(line[:found.start()].split()) > 8:
        return ""
    job = REST.sub("", line[found.end():]).strip(" .,!;:-")
    return "" if not job or NO_JOB.match(job) or re.search(r"\b(?:you|your)\b", job, re.IGNORECASE) else job


def nameless(job: str) -> bool:
    """ "Visit her" says nothing in a week. "Call Sam and send him the file" does."""
    found = SOMEONE.search(job)
    return bool(found) and not NAME.search(job[1:found.start()])


def only_a_job(line: str) -> bool:
    """Nothing in this promise stays true once it is kept, so it needs no note of its own."""
    found = START.search(line)
    return bool(found) and len(line[:found.start()].split()) < 3 and not LASTS.search(line)


def waiting(item: dict) -> bool:
    return item["source"] == SOURCE


def about(item: dict) -> str:
    """ "Send Meera my files" said back: "send Meera your files"."""
    text = item["text"]
    if text.startswith("“"):
        return text
    text = to_you(text).rstrip(".")
    return text[:1].lower() + text[1:]


class Promises:
    def __init__(self, store, memory: Memory, now=datetime.now):
        self.store, self.memory, self.now = store, memory, now

    def keep(self, line: str, named: str, message: dict) -> str | None:
        """Puts it on the open list. `named` is the same job with its names filled in, if that could be trusted."""
        said = datetime.fromtimestamp(message["at"])
        moment, job = times.read(spot(line), said, end=True)
        _, named = times.read(named, said, end=True)
        text = named or job
        if nameless(text) or not named and not stems(VAGUE.sub("", job)):
            text = f"“{line.strip()[:190].rstrip(' .')}”"  # "I'll do it tomorrow", and nobody knows what "it" is
        text = text[:1].upper() + text[1:200].rstrip(" .")
        words = stems(named or job)  # without the time, which many promises share
        for item in self.memory.items():
            if words and words <= stems(item["text"]):
                return None
        moment = moment or times.evening_after(said)
        moment = moment if moment > self.now() else times.evening_after(self.now())
        self.memory.add_item(text, moment.timestamp(), SOURCE, bool(message["private"]))
        self.store.log("add_to_list", "done", {})
        return f"{text} ({told(moment.timestamp())})"

    # Asking about them
    def ask(self, items: list[dict]) -> str:
        if len(items) == 1:
            what = about(items[0])
            return f"You said {what}. Is it done?" if what.startswith("“") else f"You said you’d {what}. Is it done?"
        return "You said you’d do these by now. Which are done?\n" + "\n".join(f"- {i['text']}" for i in items)

    def asked(self, items: list[dict]) -> None:
        """Remembers what the last notice was about, so a plain "done" is enough."""
        self.store.note("asked-about", str(items[0]["id"]) if len(items) == 1 else "")
        self.store.note("asked-in", str(self.store.last_id()))

    def reply(self, text: str, before: int | None) -> str | None:
        """An answer to Atom's own question, understood without any AI. `before` is the id of the owner's message."""
        number, notice = self.store.note("asked-about"), self.store.note("asked-in")
        if not number or not before:
            return None
        last = self.store.messages_before(before, 1)
        item = next((i for i in self.memory.items() if str(i["id"]) == number), None)
        if not item or not last or str(last[-1]["id"]) != notice or self.now().timestamp() - last[-1]["at"] > 86_400:
            return None
        text = text.strip()
        if DONE.fullmatch(text) or waiting(item) and YES.fullmatch(text):
            self.memory.finish(item["id"])
            return f"Good. I’ve ticked off “{item['text'].strip('“”')}”."
        if DROP.fullmatch(text):
            self.memory.drop_item(item["id"])
            return f"Fine, I’ve taken “{item['text'].strip('“”')}” off your list."
        moment, rest = times.read(text, self.now())
        if LATER.fullmatch(rest) and (moment or NOT_YET.search(text)):
            moment = moment or times.morning_after(self.now())
            self.memory.later(item["id"], moment.timestamp())
            return f"No problem. I’ll ask again on {told(moment.timestamp())}."
        return None
