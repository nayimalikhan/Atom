"""One good question a day, on the home screen. It fills in what Atom doesn't know yet, and never interrupts.

Code picks it, in this order: two things the owner said that can't both hold, how an earlier decision turned out, why the
owner decided something and what would change their mind, a pattern (once a week at most) or a liking in how work is done,
whether something Atom isn't sure of is so, whether a guess about how they choose is right, then a gap in what Atom knows.
A question that was answered or skipped doesn't come back.
"""

import json
import re
from datetime import datetime

from .decisions import NOTHING, Decisions
from .memory import Memory
from .privacy import hide_secrets, looks_private
from .tools import ToolError
from .traits import NO, YES

KEEP = 3  # days an unanswered question stays before another takes its place
# The question, how its answer is filed, and words that show Atom already knows. Nothing here touches money, health or a job.
BANK = {
    "focus": ("When in the day do you think best?", "When I think best", r"think best|best work|most productive|focus(?:ed)? (?:best|in the)"),
    "proud": ("What are you most proud of making so far?", "What I’m most proud of making", r"proud"),
    "goal": ("What do you most want to have finished three months from now?", "What I most want finished in three months", r"my (?:main )?goal|this year i want"),
    "drain": ("Which regular job would you happily never do again?", "A job I’d happily never do again", r"hate doing|never do again"),
    "people": ("Who do you turn to when you’re stuck?", "Who I turn to when I’m stuck", r"when i(?:['’]m| am) stuck|mentor"),
    "unwind": ("What helps you switch off after a long day?", "What helps me switch off", r"switch off|unwind|relax"),
    "learn": ("What would you like to get much better at?", "What I want to get better at", r"better at|want to learn|learning to"),
    "music": ("What do you listen to while you work?", "What I listen to while I work", r"listen to|playlist|music"),
    "food": ("What’s your favourite thing to eat?", "My favourite thing to eat", r"favou?rite (?:food|dish|meal|thing to eat)"),
    "place": ("Which place would you go back to tomorrow if you could?", "A place I’d go back to tomorrow", r"favou?rite (?:place|city|country)|go back to"),
    "admire": ("Whose work do you look up to?", "Whose work I look up to", r"look up to|admire|inspir"),
    "weekend": ("What does a really good weekend look like for you?", "A really good weekend for me", r"weekend"),
    "style": ("When you choose between good and fast, which usually wins?", "Between good and fast, what usually wins for me", r"good enough|perfectionis|rather be fast"),
    "stuck": ("What usually stops you from finishing something?", "What usually stops me from finishing", r"stops me|procrastinat"),
    "start": ("What’s the first thing you do when you sit down to work?", "The first thing I do when I sit down to work", r"first thing i do"),
    "watch": ("What have you watched or read lately that stayed with you?", "Something I watched or read that stayed with me", r"stayed with me|favou?rite (?:film|movie|book|show)"),
    "small": ("What small thing always makes your day better?", "A small thing that makes my day better", r"makes my day"),
    "dream": ("If you had one free month, what would you build?", "What I’d build in a free month", r"free month|dream project"),
}
# About something on the memory map that only one note speaks of.
ABOUT = {
    "person": ("How do you know {}, and what should I remember about them?", "About {}"),
    "project": ("What’s the next big step for {}?", "The next big step for {}"),
    "channel": ("Who is {} made for?", "Who {} is made for"),
    "app": ("What do you mostly use {} for?", "What I mostly use {} for"),
    "place": ("What is {} to you?", "What {} is to me"),
    "like": ("What got you into {}?", "What got me into {}"),
}


class Questions:
    def __init__(self, store, memory: Memory, diary: Decisions, settings, traits=None, ways=None, lookback=None):
        self.store, self.memory, self.diary, self.settings, self.traits, self.ways, self.lookback = store, memory, diary, settings, traits, ways, lookback

    def _past(self) -> list[str]:
        return json.loads(self.store.note("questions-past") or "[]")

    def _done(self, key: str) -> None:
        self.store.note("questions-past", json.dumps([*self._past(), key][-500:]))

    def _now(self) -> dict:
        return json.loads(self.store.note("question") or "{}")

    def today(self, day: str) -> dict | None:
        """The one question for this day, or nothing once it has been dealt with."""
        if not self.settings["reports"]["question"] or self.store.stopped:
            return None
        now = self._now()
        if now.get("dealt") == day:
            return None
        old = now.get("key") and (datetime.fromisoformat(day) - datetime.fromisoformat(now["since"])).days >= KEEP
        if old:
            self._set_aside(now)
        urgent = self.lookback and now.get("kind") != "clash" and self.lookback.to_ask()  # the other question waits its turn
        if old or urgent or not now.get("key") or not self._stands(now):
            picked = self._pick(day)
            now = {**picked, "since": day} if picked else {"dealt": day}
            self.store.note("question", json.dumps(now))
        return {k: now[k] for k in ("key", "kind", "text")} if now.get("key") else None

    def _stands(self, now: dict) -> bool:
        """The note it is about may have been forgotten, or the answer given in a chat meanwhile."""
        if now["kind"] in ("why", "outcome", "flip"):
            entry = next((d for d in self.diary.all() if d["id"] == now["memory"]), None)
            return bool(entry and not entry[now["kind"]])
        if now["kind"] == "clash":
            return self.lookback.stands(now["clash"])
        if now["kind"] == "way":
            return any(p["kind"] == now["way"] for p in self.ways.proposals())
        if now["kind"] == "pattern":
            return True  # it was true when it was shown, and it goes after three days
        if now["kind"] == "maybe":
            return any(m["id"] == now["maybe"] for m in self.memory.sure.maybes())
        if now["kind"] == "trait":
            return any(g["key"] == now["trait"] for g in self.traits.guesses())
        if now["kind"] == "about":
            return any(f"thing-{t['id']}" == now["key"] and len(t["notes"]) == 1 for t in self.memory.map.things())
        return not self._known(now["key"])

    def _known(self, key: str) -> bool:
        return any(re.search(BANK[key][2], m["text"], re.IGNORECASE) for m in self.memory.all())

    def _pick(self, day: str) -> dict | None:
        if self.lookback and (clash := self.lookback.to_ask()):
            return clash
        if entry := self.diary.due():
            at = datetime.fromtimestamp(entry["at"])
            return {"key": f"outcome-{entry['id']}", "kind": "outcome", "memory": entry["id"],
                    "text": f"On {at.day} {at:%B} you told me: “{entry['text'].rstrip('.')}”. How did it turn out?"}
        if entry := self.diary.without_why():
            return {"key": f"why-{entry['id']}", "kind": "why", "memory": entry["id"],
                    "text": f"You told me: “{entry['text'].rstrip('.')}”. What was the main reason?"}
        if self.ways and (pattern := self.ways.pattern(day)):
            self.ways.shown(pattern["key"], day)
            return pattern
        past = set(self._past())
        if self.ways and (way := self.ways.to_ask(past)):
            return way
        if entry := self.diary.without_flip(past):
            return {"key": f"flip-{entry['id']}", "kind": "flip", "memory": entry["id"],
                    "text": f"You told me: “{entry['text'].rstrip('.')}”. What would change your mind?"}
        if self.memory.sure and (maybe := self.memory.sure.to_ask(past)):
            return maybe
        if self.traits and (guess := self.traits.to_ask(past)):
            return guess
        private = {m["id"] for m in self.memory.all() if m["private"]}
        things = [t for t in self.memory.map.things() if t["kind"] in ABOUT and len(t["notes"]) == 1 and f"thing-{t['id']}" not in past
                  and not private & set(t["notes"]) and not looks_private(t["name"])]
        general = [k for k in BANK if k not in past and not self._known(k)]
        # Turn by turn, so the map grows both deeper and wider.
        if things and (not general or datetime.fromisoformat(day).toordinal() % 2):
            thing = max(things, key=lambda t: (t["kind"] in ("person", "project", "channel"), t["id"]))
            ask, about = ABOUT[thing["kind"]]
            name = re.sub(r"^(?:my|our|the|your)\s+", "", thing["name"], flags=re.IGNORECASE)
            # "Channel" on its own is the owner's channel. A real name, such as Night Desk, stands by itself.
            plain = name.lower() in {*ABOUT, "app", "apps", "website", "site", "blog", "shop", "podcast", "newsletter", "studio", "business", "company"} or name != thing["name"] and name == name.lower()
            yours, mine = (f"your {name.lower()}", f"my {name.lower()}") if plain else (thing["name"], thing["name"])
            return {"key": f"thing-{thing['id']}", "kind": "about", "text": ask.format(yours), "about": about.format(mine)}
        if general:
            return {"key": general[0], "kind": "general", "text": BANK[general[0]][0], "about": BANK[general[0]][1]}
        return None

    def _set_aside(self, now: dict) -> None:
        if now["kind"] in ("why", "outcome"):
            self.diary.not_now(now["memory"])
        elif now["kind"] == "clash":
            self.lookback.settled(now["clash"], "")
        else:
            self._done(now["key"])

    def _current(self, key: str) -> dict:
        now = self._now()
        if not key or now.get("key") != key:
            raise ToolError("That question is no longer open.")
        return now

    def skip(self, key: str, day: str) -> None:
        self._set_aside(self._current(key))
        self.store.note("question", json.dumps({"dealt": day}))

    def answer(self, key: str, text: str, day: str) -> str:
        """Saves the answer as it was given, and says so."""
        now, text = self._current(key), hide_secrets(" ".join(text.split()))
        if not text:
            raise ToolError("There was no answer.")
        if now["kind"] in ("why", "outcome"):
            self.diary.write(now["memory"], now["kind"], text)
            self.store.log("remember", "done", {})
            told = "It’s in your decision diary. I’ll bring it up when you face something like it."
        elif now["kind"] in ("maybe", "way"):
            yes = YES.match(text)
            if not yes and not NO.match(text):
                raise ToolError("Start with yes or no, and add anything you like after it.")
            added = text[yes.end():].strip(" .") if yes else ""
            if now["kind"] == "way":
                self.ways.answered(now["way"], bool(yes), added)
                told = "I’ll do that from now on. You can change it in Memory." if yes else "Thank you. I’ll leave it as it is."
            else:
                self.memory.sure.yes(now["maybe"], added) if yes else self.memory.sure.no(now["maybe"])
                told = "Thank you. I’ll remember that." if yes else "Thank you. I’ve let that go."
            self._done(now["key"])
        elif now["kind"] == "flip":
            self.diary.write(now["memory"], "flip", text)
            self.store.log("remember", "done", {})
            self._done(now["key"])
            told = "Good to know. If you tell me that has happened, I’ll bring this decision up again." if not NOTHING.fullmatch(text) else "Then it’s settled, and I won’t ask again."
        elif now["kind"] == "clash":
            self.lookback.settled(now["clash"], text)
            self.store.log("remember", "done", {})
            told = "Thank you. I’ll go by that."
        elif now["kind"] == "trait":
            told = self.traits.answered(now["trait"], text)
            self._done(now["key"])
        else:
            self.memory.add(f"{now['about']}: {text.rstrip('.')}.", "fact", "You answered my question")
            self.store.log("remember", "done", {})
            self._done(now["key"])
            told = "Thank you. I’ll remember that."
        self.store.note("question", json.dumps({"dealt": day}))
        return told
