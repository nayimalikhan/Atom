"""One small question about the owner each time Atom is opened, at the side of the window. It fills in the memory map, and never interrupts.

Code picks it. Most are about the owner: a gap on the map, where the least is known first. Each has to earn its place: the answer
changes how Atom helps, and the question says how. What the owner likes is never questioned. Once a day at most, something that
came up goes first instead: two things the owner said that can't both hold, how an earlier decision turned out, why the
owner decided something and what would change their mind, a pattern (once a week at most) or a liking in how work is done,
whether something Atom isn't sure of is so, or whether a guess about how they choose is right.
A question that was answered or skipped doesn't come back. One that was left alone makes room, and may return twice.
"""

import json
import re
import time
from collections import Counter
from datetime import datetime

from .decisions import NOTHING, Decisions
from .map import LIKES
from .memory import Memory
from .privacy import hide_secrets, looks_private
from .tools import ToolError
from .traits import NO, YES

KEEP = 3  # days an unanswered question stays if Atom isn't opened again, and how often one that was left alone is asked
SAME = 60  # seconds in which looking again counts as the same visit
# The question, how its answer is filed, words that show Atom already knows, the part of the map it fills, and what the answer is for.
# A question stands here only if the answer changes something Atom does, such as planning, writing, suggesting or explaining. Nothing asks for a reason,
# a feeling or the story behind a liking, and nothing touches money, health, family or a job.
BANK = {
    "goal": ("What do you most want to have finished three months from now?", "What I most want finished in three months", r"my (?:main )?goal|this year i want", "project", "So I can put it first when we plan."),
    "month": ("Which project matters most to you this month?", "The project that matters most to me in {month}", r"matters most", "project", "So I know what goes first when two things clash."),
    "finish": ("Which project is closest to being finished?", "The project closest to being finished", r"almost (?:done|finished)|nearly (?:done|finished)", "project", "So I can help you get it over the line."),
    "next": ("Which project would you like to start next?", "The project I want to start next", r"start next|next project", "project", "So I can collect ideas for it when they come up."),
    "focus": ("When in the day do you think best?", "When I think best", r"think best|best work|most productive|focus(?:ed)? (?:best|in the)", "like", "So I can suggest that time for hard work."),
    "plan": ("Should I plan your day by the hour, or just give you a short list?", "How I like my day planned", r"plan my day|by the hour|short list", "work", "So a plan from me is one you’d use."),
    "gap": ("How long a break do you want between two meetings?", "The break I want between two meetings", r"between (?:two )?meetings", "work", "So I leave it free when I plan your day."),
    "week": ("What do you do at the same time every week?", "What I do at the same time every week", r"every week|every (?:mon|tues|wednes|thurs|fri|satur|sun)day", "like", "So I can plan around it."),
    "owndays": ("Which days do you keep for your own projects?", "The days I keep for my own projects", r"own projects? (?:on|every)", "work", "So I plan them on those days."),
    "late": ("Are you an early riser or a night owl?", "Early riser or night owl", r"night owl|early riser|(?:at|late) night|wake up", "like", "So I don’t plan your mornings wrong."),
    "remind": ("How long before something starts should I remind you?", "How long before something I want a reminder", r"remind me .*before", "work", "So I can suggest the right time for a reminder."),
    "deadline": ("When a deadline gets close, should I push you or remind you once?", "What I want from Atom when a deadline is close", r"deadlines?", "work", "So I help without nagging."),
    "length": ("Do you want short answers from me, or the full reasoning too?", "The answers I want from Atom", r"(?:short|long|brief) answers", "work", "So my answers fit you."),
    "options": ("When you ask me to choose, do you want one pick or a few options?", "What I want when I ask Atom to choose", r"one pick|few options", "work", "So I don’t give you homework."),
    "thorough": ("When I do a job for you, should it be quick or thorough?", "How I want jobs done", r"good enough|thorough|rather be fast", "work", "So I know how far to go."),
    "feedback": ("How direct should I be when something isn’t good yet?", "How direct I want feedback to be", r"feedback|criticism", "work", "So my feedback is useful to you."),
    "expert": ("On which subject can I skip the basics with you?", "A subject where I know the basics", r"skip the basics|know a lot about", "topic", "So I don’t explain what you already know."),
    "newto": ("Which subject are you new to, where I should explain more?", "A subject I am new to", r"new to|beginner", "topic", "So I explain it from the start."),
    "learn": ("What would you like to get better at this year?", "What I want to get better at", r"better at|want to learn|learning to", "topic", "So I can point out useful things and practice."),
    "follow": ("Which subject do you follow closely?", "A subject I follow closely", r"follow closely", "topic", "So my examples come from something you know."),
    "email": ("How should an email I draft for you sound?", "How my emails should sound", r"emails? should sound|my tone", "work", "So you have less to change."),
    "signoff": ("How do you end your emails?", "How I end my emails", r"end my emails|sign off", "work", "So my drafts end the way yours do."),
    "spelling": ("British or American spelling when I write for you?", "The spelling I use", r"(?:british|american) (?:spelling|english)", "work", "So you never have to correct it."),
    "misheard": ("Which name or word do apps keep spelling wrong for you?", "A name or word that apps get wrong", r"spell(?:s|ed|ing)? .*wrong", "topic", "So I get it right when I write for you."),
    "colour": ("Which colours or looks do you keep choosing for your projects?", "Colours and looks I choose for my projects", r"favou?rite colou?r|looks i", "like", "So what I make for you looks like yours."),
    "styles": ("Whose style would you like your own work to be close to?", "Whose style I want my work to be close to", r"style (?:of|like)|look up to|admire", "person", "So I know what to aim for when we make something."),
    "daily": ("Which apps do you use every day?", "The apps I use every day", r"use (?:\w+ )?every day|(?:do|live|work) without", "app", "So I suggest things that work with them."),
    "automate": ("Which two apps do you keep copying things between?", "The apps I keep copying things between", r"copy(?:ing)? .*between", "app", "That may be a job we can automate."),
    "notes": ("Where do you write down your ideas?", "Where I write down my ideas", r"(?:keep|write) (?:down )?my (?:notes|ideas)", "app", "So I know where to send you when you look for one."),
    "files": ("Where do you keep the files for your projects?", "Where I keep the files for my projects", r"keep .*files", "app", "So I know where you’d look for them."),
    "save": ("Which part of your week would you hand to me first?", "What I’d hand to Atom first", r"hand to atom", "work", "So I learn that job first."),
    "atom": ("What should I get better at for you?", "What Atom should get better at for me", r"atom should", "work", "So we improve the right thing."),
    "people": ("Who do you work with on your own projects, and on what?", "Who I work with on my own projects", r"work(?:s|ing)? with", "person", "So I know who you mean when a name comes up."),
    "opinion": ("Who do you show your work to before it goes out?", "Who I show my work to first", r"trust .*opinion|show (?:it|my work) to", "person", "So I can suggest asking them."),
    "live": ("Which town or city do you live in?", "The town or city I live in", r"\bi live in|i(?:['’]m| am) based in", "place", "So times, distances and ideas fit where you are."),
    "trip": ("Where would you like to travel next?", "Where I’d like to travel next", r"want to (?:visit|travel|see|go to)|travel next", "place", "So I can help you plan it when you’re ready."),
    "travel": ("When you travel, do you like every day planned, or kept open?", "How I like a trip planned", r"trips? planned|kept open", "like", "So a trip I plan feels right."),
    "stay": ("Hotel, apartment or something else when you travel?", "Where I like to stay when I travel", r"\b(?:hotels?|apartments?|hostels?|airbnb)\b", "like", "So I only suggest places you’d book."),
    "flight": ("Do you prefer morning or evening flights?", "The flights I prefer", r"flights?", "like", "So I look at the right ones first."),
    "food": ("What kind of food do you like when you eat out?", "The food I like when I eat out", r"favou?rite (?:food|dish|meal|thing to eat)|eat out", "like", "So I can suggest a place to eat."),
    "cafe": ("Is there a café or a place where you like to work or meet people?", "Where I like to work or meet people", r"i (?:often|always) go to|like to meet", "place", "So I can suggest it when you plan to meet someone."),
    "game": ("Which sport or game do you play regularly, and when?", "The sport or game I play regularly", r"football|cricket|tennis|chess|favou?rite (?:game|sport)|love playing", "like", "So I keep that time free in a plan."),
}
# About something on the memory map that few notes speak of: the first while there is one note, the second while there are two. A liking, a strength or a
# subject is complete as it stands, so nothing is asked about those. The last part is what the answer is for.
ABOUT = {
    "person": [("Who is {} to you?", "Who {} is to me", "So I know who you mean when the name comes up.")],
    "project": [("What’s the next step for {}?", "The next step for {}", "So I can help you move it forward."), ("Is there a date when {} has to be ready?", "When {} has to be ready", "So I can plan backwards from it."),
                ("Who else works on {}?", "Who else works on {}", "So I know who is involved.")],
    "channel": [("Who is {} made for?", "Who {} is made for", "So ideas and scripts fit those people."), ("How often do you want to publish on {}?", "How often I want to publish on {}", "So I can plan around it.")],
    "app": [("What do you mostly use {} for?", "What I mostly use {} for", "So I know when to suggest it.")],
    "place": [("Do you live in {}, work there or visit it?", "What I do in {}", "So I know what to do with it in a plan.")],
}
# What makes a question about a thing pointless, because a note already says it, or because it is only something the owner likes.
TOLD = {
    "person": re.compile(LIKES.pattern + r"|\b(?:my|our|his|her|their) (?:\w+ ){0,2}[a-z]+|\b(?:is|was) (?:my|our|an?|the)\b|\b(?:listen|watch|read|music|song|band|singer|film|movie|series|book|author|actor|creator|style|fan|admire|look up)\w*", re.IGNORECASE),
    "app": re.compile(r"\b(?:for|to|in|with|on)\b", re.IGNORECASE),
    "place": re.compile(LIKES.pattern + r"|\b(?:live|lives|living|grew|born|from|home|based|office|work|visit\w*|go|going|went|been|trip|travel\w*|moved?|stay\w*)\b", re.IGNORECASE),
}


class Questions:
    def __init__(self, store, memory: Memory, diary: Decisions, settings, traits=None, ways=None, lookback=None):
        self.store, self.memory, self.diary, self.settings, self.traits, self.ways, self.lookback = store, memory, diary, settings, traits, ways, lookback

    def _past(self) -> list[str]:
        return json.loads(self.store.note("questions-past") or "[]")

    def _done(self, key: str) -> None:
        self.store.note("questions-past", json.dumps([*self._past(), key][-500:]))

    def _left(self) -> dict[str, dict]:
        """Questions the owner saw and left alone, with how often."""
        return json.loads(self.store.note("questions-left") or "{}")

    def _now(self) -> dict:
        return json.loads(self.store.note("question-open") or "{}")

    def _keep(self, now: dict) -> None:
        self.store.note("question-open", json.dumps(now))  # an earlier Atom wouldn't know these questions, so its own note is left alone

    def today(self, day: str) -> dict | None:
        """The question that is open now, or nothing once it has been dealt with, until Atom is opened again or a new day begins."""
        if not self.settings["reports"]["question"] or self.store.stopped:
            return None
        now = self._now()
        if now.get("dealt") == day:
            return None
        old = now.get("key") and (datetime.fromisoformat(day) - datetime.fromisoformat(now["since"])).days >= KEEP
        if old:
            self._set_aside(now)
        urgent = now.get("kind") != "clash" and self._clash(day)  # the other question waits its turn
        if old or urgent or not now.get("key") or not self._stands(now):
            now = self._deal(day)
        return {**{k: now[k] for k in ("key", "kind", "text")}, "use": now.get("use", "")} if now.get("key") else None

    def opened(self, day: str) -> dict | None:
        """The owner has just opened Atom, so there is a new question. One that was left alone makes room, and may come back."""
        now = self._now()
        if self.settings["reports"]["question"] and not self.store.stopped and not (now.get("key") and time.time() - now.get("at", 0) < SAME):
            if now.get("key"):
                left = self._left()
                times = left.get(now["key"], {}).get("times", 0) + 1
                left[now["key"]] = {**now, "times": times}
                self.store.note("questions-left", json.dumps(left))
                if times >= KEEP:
                    self._set_aside(now)
            self._deal(day)
        return self.today(day)

    def _deal(self, day: str) -> dict:
        picked = self._pick(day)
        if picked and picked["kind"] not in ("general", "about"):
            self.store.note("question-came-up", day)
        now = {**picked, "since": day, "at": time.time()} if picked else {"dealt": day}
        self._keep(now)
        return now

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
            return any(now["key"] in self._steps(t) for t in self.memory.map.things())
        return now["key"] in BANK and not self._known(now["key"])  # an earlier Atom asked some that are gone

    def _known(self, key: str) -> bool:
        return any(re.search(BANK[key][2], m["text"], re.IGNORECASE) for m in self.memory.all())

    def _steps(self, thing: dict) -> dict[str, tuple[str, str, str]]:
        """What can still be asked about something on the map. The more notes there are, the less there is to ask."""
        asks, known = ABOUT.get(thing["kind"], []), TOLD.get(thing["kind"])
        if known and any(known.search(m["text"]) for m in self.memory.all() if m["id"] in thing["notes"]):
            return {}
        return {f"thing-{thing['id']}" + (f"-{n}" if n else ""): ask for n, ask in enumerate(asks) if len(thing["notes"]) <= n + 1}

    def _clash(self, day: str) -> dict | None:
        """It comes before anything else, and once it was left alone it waits for another day."""
        clash = self.lookback and self.lookback.to_ask()
        return clash if clash and self._left().get(clash["key"], {}).get("since") != day else None

    def _pick(self, day: str) -> dict | None:
        """What came up goes first, once a day. Every other time the question is about the owner."""
        if clash := self._clash(day):
            return clash
        came_up = self.store.note("question-came-up") == day
        return (None if came_up else self._came_up(day)) or self._about_them(day) or (self._came_up(day) if came_up else None)

    def _came_up(self, day: str) -> dict | None:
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
        return None

    def _about_them(self, day: str) -> dict | None:
        """A gap on the map. Those never shown before come first."""
        past, left = set(self._past()), {k: v["times"] for k, v in self._left().items()}
        private, on_map = {m["id"] for m in self.memory.all() if m["private"]}, self.memory.map.things()
        things = [(key, ask, t) for t in on_map if not private & set(t["notes"]) and not looks_private(t["name"])
                  for key, ask in self._steps(t).items() if key not in past]
        general = [k for k in BANK if k not in past and not self._known(k)]
        # Turn by turn, so the map grows both deeper and wider.
        turn = datetime.fromisoformat(day).toordinal() + len(past) + sum(left.values())
        if things and (not general or turn % 2):
            key, (ask, about, use), thing = min(things, key=lambda x: (left.get(x[0], 0), len(x[2]["notes"]), x[2]["kind"] not in ("person", "project", "channel"), -x[2]["id"]))
            name = re.sub(r"^(?:my|our|the|your)\s+", "", thing["name"], flags=re.IGNORECASE)
            # "Channel" on its own is the owner's channel. A real name, such as Night Desk, stands by itself.
            plain = name.lower() in {*ABOUT, "apps", "website", "site", "blog", "shop", "podcast", "newsletter", "studio", "business", "company"} or name != thing["name"] and name == name.lower()
            yours, mine = (f"your {name.lower()}", f"my {name.lower()}") if plain else (thing["name"], thing["name"])
            return {"key": key, "kind": "about", "text": ask.format(yours), "about": about.format(mine), "use": use}
        if general:
            # The part of the map with the least on it, counting what was asked about it before.
            full = Counter(t["kind"] for t in on_map) + Counter(BANK[k][3] for k in past if k in BANK)
            key = min(general, key=lambda k: (left.get(k, 0), full[BANK[k][3]]))
            return {"key": key, "kind": "general", "text": BANK[key][0], "about": BANK[key][1].replace("{month}", f"{datetime.fromisoformat(day):%B %Y}"), "use": BANK[key][4]}
        return None

    def _set_aside(self, now: dict) -> None:
        if now["kind"] in ("why", "outcome"):
            self.diary.not_now(now["memory"])
        elif now["kind"] == "clash":
            self.lookback.settled(now["clash"], "")
        else:
            self._done(now["key"])
        self._forget(now["key"])

    def _forget(self, key: str) -> None:
        if key in (left := self._left()):
            del left[key]
            self.store.note("questions-left", json.dumps(left))

    def _over(self, key: str, day: str) -> None:
        """Dealt with. The next one comes when Atom is opened again."""
        self._forget(key)
        if self._now().get("key") == key:
            self._keep({"dealt": day})

    def _current(self, key: str) -> dict:
        now = self._now()
        if key and now.get("key") != key:
            now = self._left().get(key, {})  # another window has moved on since, such as the tablet's
            now = now if now and (now["kind"] in ("general", "about") or self._stands(now)) else {}
        if not key or now.get("key") != key:
            raise ToolError("That question is no longer open.")
        return now

    def skip(self, key: str, day: str) -> None:
        self._set_aside(self._current(key))
        self._over(key, day)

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
        self._over(key, day)
        return told
