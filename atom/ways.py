"""How the owner likes work done, learned from what they send back, and now and then a pattern they may not have noticed.

Everything here is counted by code from Atom's own record. A liking becomes a rule only after the same change was asked for in two pieces of
work on different days, and the owner says yes. Silence never counts as praise. A pattern comes at most once a week, with what it rests on.
"""

import json
import re
import time
from datetime import datetime

from .decisions import SMALL
from .memory import Memory, stems
from .recall import DOUBT
from .tools import ToolError
from .traits import off_limits

SITTING, LOOK_BACK = 15 * 60, 1_000  # a change belongs to an answer given within 15 minutes. How many messages it looks back over
DAY = 86_400
# What was asked for, and the rule it points to.
CHANGES = {
    "short": (r"\b(?:shorter|too long|too wordy|more concise|trim (?:it|this)|cut (?:it|this) down|half the length|less text)\b", "Keep what you write short"),
    "long": (r"\b(?:longer|too short|more detail|go deeper|expand (?:it|this|on))\b", "Give more detail in what you write"),
    "plain": (r"\b(?:simpler (?:words|english|language)|plain(?:er)? (?:words|english|language)|too (?:complicated|complex|technical)|less technical|no jargon|too much jargon)\b", "Use plain, everyday words"),
    "casual": (r"\b(?:less formal|too formal|more casual|friendlier|warmer|too stiff|more natural|sounds? like (?:a robot|an ai))\b", "Write in a relaxed, natural tone"),
    "formal": (r"\b(?:more formal|too casual|more professional)\b", "Write in a professional tone"),
    "calm": (r"\b(?:less salesy|too salesy|too much hype|less hype|too cheesy|less cheesy|too dramatic|tone (?:it|this) down)\b", "Leave out hype and sales talk"),
    "table": (r"\b(?:(?:as|in|into|make it) a table)\b", "Put comparisons in a table"),
    "prose": (r"\b(?:no bullets?|without bullets?|no bullet points|fewer bullets?|not a list)\b", "Write in full sentences, without bullet points"),
    "emoji": (r"\b(?:no|without|drop the|remove the|fewer) emojis?\b", "Don’t use emojis"),
}
ONCE = re.compile(r"\b(?:this time|just (?:this )?once|for this one|only (?:here|this)|for (?:instagram|youtube|linkedin|twitter|x|a tweet|the thumbnail))\b", re.IGNORECASE)
NOT_ASKED = re.compile(r"\b(?:don['’]t|not|never|no need to|instead of)\b[^.!?]{0,20}$", re.IGNORECASE)
LIKED = re.compile(r"\W*(?:(?:yes|yeah|ok|okay|ah|oh|wow|now|that['’]?s|this is|it['’]?s|i)[\s,!]+)*(?:perfect|great|love (?:it|this)|excellent|exactly|much better|spot on|brilliant|that works|works for me|looks good|i(?:['’]ll| will) use (?:it|this|that))\b(?!.*\b(?:but|except|though|however)\b)", re.IGNORECASE)
MATTERS = re.compile(r"\b(?:most want|top priority|main goal|my goal|matters? most|most important|biggest goal|number one priority)\b", re.IGNORECASE)
WEEK, WAITS, DAYS = 7, 21, 3  # days between patterns, days an item waits before it is one, and days on which a doubt came up


def _quote(text: str, longest: int = 140) -> str:
    text = " ".join(text.split()).rstrip(".")
    return text if len(text) <= longest else re.sub(r"\s+\S*$", "", text[:longest]) + "…"


def _day(at: float) -> str:
    d = datetime.fromtimestamp(at)
    return f"{d.day} {d:%B}"


class Ways:
    def __init__(self, store, memory: Memory, gate, now=time.time):
        self.store, self.memory, self.gate, self.now = store, memory, gate, now

    def _messages(self) -> list[dict]:
        return [m for m in self.store.messages_after(max(0, self.store.last_id() - LOOK_BACK)) if m["role"] in ("user", "atom") and not m["private"]]

    # How the owner likes work done
    def changes(self) -> list[dict]:
        """Every time the owner sent something back: what they first asked for, the version turned down, the change, and the version after it."""
        rows, found = self._messages(), []
        for i, m in enumerate(rows):
            before = rows[i - 1] if i else None
            if m["role"] != "user" or not before or before["role"] != "atom" or m["at"] - before["at"] > SITTING or len(m["text"]) > 300 or m["text"].rstrip().endswith("?") and len(m["text"]) > 120:
                continue
            kinds = [k for k, (words, _) in CHANGES.items() if (hit := re.search(words, m["text"], re.IGNORECASE)) and not NOT_ASKED.search(m["text"][:hit.start()])]
            if not kinds or ONCE.search(m["text"]):
                continue
            asked = next((r for r in reversed(rows[:i - 1]) if r["role"] == "user"), None)
            if not asked:
                continue
            last = found[-1] if found and found[-1]["now"] == before["id"] else None  # the same piece of work, sent back again
            after = rows[i + 1] if i + 1 < len(rows) and rows[i + 1]["role"] == "atom" else None
            then = rows[i + 2] if after and i + 2 < len(rows) else None
            found.append({"kinds": kinds, "at": m["at"], "asked": last["asked"] if last else asked["text"], "work": last["work"] if last else asked["id"], "turned_down": before["text"],
                          "after": after and after["text"], "now": after and after["id"], "liked": bool(then and then["role"] == "user" and LIKED.match(then["text"]))})
        return found

    def _judged(self) -> dict:
        return json.loads(self.store.note("ways") or "{}")

    def proposals(self) -> list[dict]:
        """The same change in two pieces of work on different days, and never the opposite one."""
        seen: dict[str, dict] = {}
        for c in self.changes():
            for kind in c["kinds"]:
                seen.setdefault(kind, {})[c["work"]] = c["at"]
        against, judged = {"short": "long", "long": "short", "casual": "formal", "formal": "casual", "table": "prose", "prose": "table"}, self._judged()
        return [{"kind": k, "rule": CHANGES[k][1], "times": sorted(works.values())} for k, works in seen.items()
                if k not in judged and against.get(k) not in seen and len({datetime.fromtimestamp(at).date() for at in works.values()}) >= 2]

    def to_ask(self, past: set[str]) -> dict | None:
        p = next((p for p in self.proposals() if f"way-{p['kind']}" not in past), None)
        if not p or self.gate.level("memory.habits") == "never":
            return None
        rule = p["rule"][0].lower() + p["rule"][1:]
        return {"key": f"way-{p['kind']}", "kind": "way", "way": p["kind"],
                "text": f"You asked me for the same change on {_day(p['times'][0])} and {_day(p['times'][-1])}. Shall I do this from now on: {rule}?"}

    def answered(self, kind: str, yes: bool, added: str = "") -> None:
        if kind not in CHANGES:
            raise ToolError("That is no longer there.")
        if yes:  # the owner's own yes, so it is a habit they agreed to
            self.memory.add(CHANGES[kind][1] + (f" ({added})" if added else "") + ".", "habit", "You agreed, after asking for it twice")
        self.store.note("ways", json.dumps({**self._judged(), kind: "yes" if yes else "no"}))

    def example(self, asked: str) -> str:
        """For the AI on this Mac: one version the owner turned down and the one they liked, from work like this."""
        words = stems(asked) - SMALL
        near = [(len(words & stems(c["asked"])), c["at"], c) for c in self.changes() if c["liked"] and c["after"]]
        shared, _, c = max(near, key=lambda n: n[:2], default=(0, 0, None))
        if shared < 2:
            return ""
        return (f"\n\n(An example of what the owner likes, from earlier work. They asked: “{_quote(c['asked'])}”. They turned down this: “{_quote(c['turned_down'], 350)}”. "
                f"They liked this: “{_quote(c['after'], 600)}”. Follow its style, not its content, and don't mention this note.)")

    # A pattern, at most once a week
    def pattern(self, day: str) -> dict | None:
        last = self.store.note("pattern")
        if last and (datetime.fromisoformat(day) - datetime.fromisoformat(last)).days < WEEK:
            return None
        seen = set(json.loads(self.store.note("patterns-seen") or "[]"))
        return next((p for p in (self._undecided(), self._waiting()) if p and p["key"] not in seen), None)

    def shown(self, key: str, day: str) -> None:
        self.store.note("pattern", day)
        self.store.note("patterns-seen", json.dumps([*json.loads(self.store.note("patterns-seen") or "[]"), key][-100:]))

    def _undecided(self) -> dict | None:
        """The same doubt on three different days, and no decision since."""
        doubts = [(m["at"], line.strip()) for m in self._messages() if m["role"] == "user" and self.now() - m["at"] < 60 * DAY
                  for line in re.split(r"(?<=[.!?])\s+|\n+", m["text"]) if len(line) < 300 and DOUBT.search(line) and not off_limits(line)]
        for at, line in reversed(doubts):
            words = stems(DOUBT.sub(" ", line)) - SMALL
            same = [(a, other) for a, other in doubts if a <= at and len(words & (stems(other) - SMALL)) >= 2]
            days = {datetime.fromtimestamp(a).date() for a, _ in same}
            settled = any(d["at"] >= same[0][0] and len(words & stems(d["text"])) >= 2 for d in self.memory.all() if d["kind"] == "decision") if same else True
            if len(days) >= DAYS and not settled:
                first = same[0]
                return {"key": "undecided-" + "-".join(sorted(words))[:60], "kind": "pattern", "about": "What I think after going back and forth",
                        "text": f"You’ve come back to this on {len(days)} days since {_day(first[0])} without deciding. The first time: “{_quote(first[1])}”. The latest, on {_day(at)}: “{_quote(line)}”. What is really holding it up?"}
        return None

    def _waiting(self) -> dict | None:
        """What they called most important, while it has waited for weeks."""
        goals = [m for m in self.memory.all() if m["kind"] != "decision" and not m["private"] and MATTERS.search(m["text"]) and not off_limits(m["text"])]
        for item in sorted(self.memory.items(True), key=lambda i: i["at"]):
            days = int((self.now() - item["at"]) / DAY)
            goal = next((g for g in goals if len((stems(MATTERS.sub(" ", g["text"])) - SMALL) & stems(item["text"])) >= 2), None)
            if goal and days >= WAITS and not off_limits(item["text"]):
                return {"key": f"waiting-{item['id']}", "kind": "pattern", "about": f"What holds up “{_quote(item['text'], 80)}”",
                        "text": f"“{_quote(item['text'])}” has been on your list for {days} days, and you told me: “{_quote(goal['text'])}”. What keeps it waiting?"}
        return None
