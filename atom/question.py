"""One small question about the owner each time Atom is opened, at the side of the window. It fills in the memory map, and never interrupts.

Code picks it. Most are about the owner: a gap on the map, where the least is known first. Once a day at most, something that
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
from .map import DAYPART, TURNS
from .memory import Memory
from .privacy import hide_secrets, looks_private
from .tools import ToolError
from .traits import NO, YES

KEEP = 3  # days an unanswered question stays if Atom isn't opened again, and how often one that was left alone is asked
SAME = 60  # seconds in which looking again counts as the same visit
# The question, how its answer is filed, words that show Atom already knows, and the part of the map it fills. Nothing here touches money, health, family or a job.
BANK = {
    "focus": ("When in the day do you think best?", "When I think best", r"think best|best work|most productive|focus(?:ed)? (?:best|in the)", "like"),
    "proud": ("What are you most proud of making so far?", "What I’m most proud of making", r"proud", "project"),
    "goal": ("What do you most want to have finished three months from now?", "What I most want finished in three months", r"my (?:main )?goal|this year i want", "project"),
    "people": ("Who do you turn to when you’re stuck?", "Who I turn to when I’m stuck", r"when i(?:['’]m| am) stuck|mentor", "person"),
    "unwind": ("What helps you switch off after a long day?", "What helps me switch off", r"switch off|unwind|relax", "like"),
    "place": ("Which place would you go back to tomorrow if you could?", "A place I’d go back to tomorrow", r"favou?rite (?:place|city|country)|go back to", "place"),
    "tool": ("Which app or tool could you not do without?", "The app or tool I couldn’t do without", r"(?:do|live|work) without", "app"),
    "learn": ("What would you like to get much better at?", "What I want to get better at", r"better at|want to learn|learning to", "topic"),
    "drain": ("Which regular job would you happily never do again?", "A job I’d happily never do again", r"hate doing|never do again", "work"),
    "music": ("What do you listen to while you work?", "What I listen to while I work", r"listen to|playlist|music", "like"),
    "friend": ("Which friend do you talk to most?", "The friend I talk to most", r"best friend|closest friend|talk to most", "person"),
    "grew": ("Where did you grow up?", "Where I grew up", r"gr[eo]w up|childhood", "place"),
    "curious": ("What could you read about for hours?", "What I could read about for hours", r"read about|fascinat|obsess", "topic"),
    "food": ("What’s your favourite thing to eat?", "My favourite thing to eat", r"favou?rite (?:food|dish|meal|thing to eat)", "like"),
    "admire": ("Whose work do you look up to?", "Whose work I look up to", r"look up to|admire|inspir", "person"),
    "desk": ("Where do you do your best work?", "Where I do my best work", r"my desk|work (?:from|at) (?:home|a caf)|best work", "place"),
    "dream": ("If you had one free month, what would you build?", "What I’d build in a free month", r"free month|dream project", "project"),
    "weekend": ("What does a really good weekend look like for you?", "A really good weekend for me", r"weekend", "like"),
    "style": ("When you choose between good and fast, which usually wins?", "Between good and fast, what usually wins for me", r"good enough|perfectionis|rather be fast", "work"),
    "newtool": ("Which app or tool have you been meaning to try?", "A tool I’ve been meaning to try", r"meaning to try", "app"),
    "stuck": ("What usually stops you from finishing something?", "What usually stops me from finishing", r"stops me|procrastinat", "work"),
    "talk": ("Which subject can you talk about without ever getting bored?", "A subject I never get bored of", r"never (?:get )?bored", "topic"),
    "live": ("Which town or city do you live in?", "The town or city I live in", r"\bi live in|i(?:['’]m| am) based in", "place"),
    "funny": ("Who makes you laugh the most?", "Who makes me laugh the most", r"makes? me laugh", "person"),
    "start": ("What’s the first thing you do when you sit down to work?", "The first thing I do when I sit down to work", r"first thing i do", "work"),
    "watch": ("What have you watched or read lately that stayed with you?", "Something I watched or read that stayed with me", r"stayed with me|favou?rite (?:film|movie|book|show)", "like"),
    "unfinished": ("Which idea keeps coming back to you, though you haven’t started it?", "An idea I keep coming back to", r"keep coming back", "project"),
    "small": ("What small thing always makes your day better?", "A small thing that makes my day better", r"makes my day", "like"),
    "annoy": ("Which app or website annoys you most, and why?", "The app or website that annoys me most", r"annoys me", "app"),
    "trip": ("Where would you like to go that you’ve never been?", "Where I’d like to go", r"never been|want to (?:visit|travel|see|go to)", "place"),
    "opinion": ("Whose opinion do you trust before you share something you’ve made?", "Whose opinion I trust on what I make", r"trust .*opinion|show it to", "person"),
    "skill": ("What did you teach yourself?", "What I taught myself", r"taught myself|self-taught", "topic"),
    "morning": ("How do you like your mornings to go?", "How I like my mornings to go", r"my morning|every morning", "like"),
    "idea": ("Where do your best ideas usually come to you?", "Where my best ideas come to me", r"ideas? (?:usually )?comes?", "work"),
    "first": ("What was the first thing you ever made that other people used or saw?", "The first thing I made that others saw", r"first thing i (?:ever )?made", "project"),
    "drink": ("Tea, coffee or something else?", "What I like to drink", r"\bcoffee|\btea\b", "like"),
    "teacher": ("Who taught you something you still use?", "Who taught me something I still use", r"taught me", "person"),
    "quiet": ("Where do you go when you want some quiet?", "Where I go for some quiet", r"(?:for|some) (?:peace|quiet)", "place"),
    "phone": ("Which app do you open first on your phone?", "The app I open first on my phone", r"open first|first app", "app"),
    "believe": ("What do you believe about good work that many people don’t?", "What I believe about good work", r"i believe", "topic"),
    "film": ("Which film could you watch again and again?", "A film I could watch again and again", r"again and again|favou?rite (?:film|movie)", "like"),
    "help": ("What do people usually ask you for help with?", "What people ask me for help with", r"ask me for help", "work"),
    "next": ("What would you love to make one day, however big?", "What I’d love to make one day", r"one day i|love to make", "project"),
    "game": ("Is there a game or a sport you love?", "A game or sport I love", r"football|cricket|tennis|chess|favou?rite (?:game|sport)|love playing", "like"),
    "meet": ("If you could talk with anyone for an hour, who would it be?", "Who I’d talk with for an hour", r"love to meet|talk with anyone", "person"),
    "home": ("What is your favourite spot at home?", "My favourite spot at home", r"spot at home|favou?rite (?:room|corner)", "place"),
    "rabbit": ("What was the last thing you looked up just because you were curious?", "Something I looked up out of curiosity", r"curio(?:us|sity)", "topic"),
    "season": ("Which season suits you best?", "The season that suits me best", r"summer|winter|monsoon|autumn|spring", "like"),
    "save": ("Which part of your week would you hand to Atom first?", "What I’d hand to Atom first", r"hand to atom", "work"),
    "automate": ("Which two apps do you keep copying things between?", "The apps I keep copying things between", r"copy(?:ing)? .*between", "app"),
    "book": ("Which book would you give to a friend?", "A book I’d give to a friend", r"favou?rite book|give to a friend", "like"),
    "plan": ("Do you plan your day, or see where it goes?", "How I go about my day", r"plan my day|see where it goes", "work"),
    "team": ("Who do you work best with, and what makes it work?", "Who I work best with", r"work (?:best|well) with", "person"),
    "cafe": ("Is there a café, a park or a shop you go back to often?", "A place I go back to often", r"i (?:often|always) go to", "place"),
    "channelidea": ("What would you make a video about if nobody had to like it?", "What I’d make a video about just for myself", r"just for myself", "topic"),
    "lastproud": ("What went really well lately?", "Something that went really well lately", r"went (?:really )?well", "project"),
    "colour": ("Which colours or looks do you keep choosing?", "Colours and looks I keep choosing", r"favou?rite colou?r", "like"),
    "noise": ("Silence, music or a bit of noise when you need to think?", "What I want around me when I think", r"silence|noise", "like"),
    "meeting": ("Do you like to talk things through, or write them down first?", "How I like to work things out", r"talk (?:it|things) (?:through|over)|write (?:it|things) down", "work"),
    "travel": ("What was your best trip so far?", "My best trip so far", r"best (?:trip|holiday)", "place"),
    "gadget": ("Which thing on your desk do you like most?", "The thing on my desk I like most", r"on my desk", "app"),
    "language": ("Which languages do you speak, or wish you did?", "Languages I speak or wish I did", r"i speak|languages?", "topic"),
    "late": ("Are you an early riser or a night owl?", "Early riser or night owl", r"night owl|early riser|(?:at|late) night|wake up", "like"),
    "feedback": ("How do you like to hear that something isn’t good yet?", "How I like to hear that something isn’t good yet", r"feedback|criticism", "work"),
    "old": ("Who would you like to be in touch with more?", "Who I’d like to be in touch with more", r"in touch", "person"),
    "dropped": ("Which project did you drop, and would you pick it up again?", "A project I dropped", r"gave up on|dropped", "project"),
    "lesson": ("What did you learn the hard way?", "What I learned the hard way", r"hard way|lesson", "topic"),
    "snack": ("What do you reach for when you want a snack?", "The snack I reach for", r"snack", "like"),
    "artist": ("Which singer or band do you keep going back to?", "The singer or band I keep going back to", r"favou?rite (?:band|singer|artist|song)", "like"),
    "show": ("Which series would you recommend to anyone?", "A series I’d recommend to anyone", r"favou?rite (?:series|show)|recommend to", "like"),
    "rule": ("Which rule do you try to stick to when you make something?", "A rule I stick to when I make something", r"my rule|stick to", "work"),
    "deadline": ("Do deadlines help you, or get in your way?", "What deadlines do for me", r"deadlines?", "work"),
    "creator": ("Which creator’s videos do you never miss?", "A creator I never miss", r"never miss|favou?rite (?:creator|youtuber)", "person"),
    "neighbour": ("What do you like most about where you live?", "What I like most about where I live", r"where i live", "place"),
    "search": ("Where do you look first when you need an answer?", "Where I look first for an answer", r"look first", "app"),
    "notes": ("Where do your ideas end up when you write them down?", "Where I keep my ideas", r"(?:keep|write) my (?:notes|ideas)", "app"),
    "history": ("Which time in history would you visit?", "A time in history I’d visit", r"histor(?:y|ical)", "topic"),
    "hobby": ("What do you do just for fun?", "What I do just for fun", r"for fun|hobb(?:y|ies)", "like"),
    "cook": ("What do you like to cook, if anything?", "What I like to cook", r"\bcook", "like"),
    "pet": ("Cats, dogs or neither?", "What I think of cats and dogs", r"\b(?:cats?|dogs?)\b", "like"),
    "gift": ("What was the best present you ever got?", "The best present I ever got", r"best (?:present|gift)", "like"),
    "brave": ("What’s the boldest thing you’ve done?", "The boldest thing I’ve done", r"boldest|bravest", "topic"),
    "decide": ("When you can’t decide, what usually settles it?", "What settles it when I can’t decide", r"can['’]?t decide|settles it", "work"),
    "say": ("Is there a saying you live by?", "A saying I live by", r"motto|live by", "topic"),
    "sunday": ("What would a perfect lazy day have in it?", "What a perfect lazy day has in it", r"lazy day", "like"),
    "child": ("What did you want to be as a child?", "What I wanted to be as a child", r"as a (?:child|kid)", "topic"),
    "change": ("What have you changed your mind about lately?", "What I changed my mind about", r"changed my mind", "topic"),
    "finish": ("Which project is closest to being finished?", "The project closest to being finished", r"almost (?:done|finished)|nearly (?:done|finished)", "project"),
    "outside": ("What gets you outside?", "What gets me outside", r"\bwalks?\b|hik(?:e|ing)|outside|outdoors", "like"),
    "atom": ("What should Atom get better at for you?", "What Atom should get better at for me", r"atom should", "work"),
}
# About something on the memory map that few notes speak of: the first while there is one note, the second while there are two.
ABOUT = {
    "person": [("How do you know {}, and what should I remember about them?", "About {}"), ("What do you and {} usually talk about or do together?", "What I do with {}"), ("What is {} really good at?", "What {} is really good at")],
    "project": [("What’s the next big step for {}?", "The next big step for {}"), ("What would make {} a success for you?", "What would make {} a success"), ("Where did the idea for {} come from?", "Where the idea for {} came from")],
    "channel": [("Who is {} made for?", "Who {} is made for"), ("What should people feel after watching {}?", "What people should feel after {}"), ("Which video on {} are you happiest with?", "The video I’m happiest with on {}")],
    "app": [("What do you mostly use {} for?", "What I mostly use {} for"), ("What do you wish {} did better?", "What I wish {} did better")],
    "place": [("What is {} to you?", "What {} is to me"), ("What do you like most about {}?", "What I like most about {}")],
    "like": [("What’s the story with you and {}?", "The story with me and {}")],
    "topic": [("What interests you about {}?", "What interests me about {}")],
}

WHOLE = re.compile(DAYPART.pattern + r"|\s(?:at|in|on|every)\s", re.IGNORECASE)  # "work at night" says it all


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
        return {k: now[k] for k in ("key", "kind", "text")} if now.get("key") else None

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
        return not self._known(now["key"])

    def _known(self, key: str) -> bool:
        return any(re.search(BANK[key][2], m["text"], re.IGNORECASE) for m in self.memory.all())

    @staticmethod
    def _steps(thing: dict) -> dict[str, tuple[str, str]]:
        """What can still be asked about something on the map. The more notes there are, the less there is to ask."""
        asks = ABOUT.get(thing["kind"], [])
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
        things = [(key, ask, t) for t in on_map if not private & set(t["notes"]) and not looks_private(t["name"]) and not (t["kind"] == "like" and (WHOLE.search(t["name"]) or TURNS.search(t["name"])))
                  for key, ask in self._steps(t).items() if key not in past]
        general = [k for k in BANK if k not in past and not self._known(k)]
        # Turn by turn, so the map grows both deeper and wider.
        turn = datetime.fromisoformat(day).toordinal() + len(past) + sum(left.values())
        if things and (not general or turn % 2):
            key, (ask, about), thing = min(things, key=lambda x: (left.get(x[0], 0), len(x[2]["notes"]), x[2]["kind"] not in ("person", "project", "channel"), -x[2]["id"]))
            name = re.sub(r"^(?:my|our|the|your)\s+", "", thing["name"], flags=re.IGNORECASE)
            # "Channel" on its own is the owner's channel. A real name, such as Night Desk, stands by itself.
            plain = name.lower() in {*ABOUT, "apps", "website", "site", "blog", "shop", "podcast", "newsletter", "studio", "business", "company"} or name != thing["name"] and name == name.lower()
            yours, mine = (f"your {name.lower()}", f"my {name.lower()}") if plain else (thing["name"], thing["name"])
            return {"key": key, "kind": "about", "text": ask.format(yours), "about": about.format(mine)}
        if general:
            # The part of the map with the least on it, counting what was asked about it before.
            full = Counter(t["kind"] for t in on_map) + Counter(BANK[k][3] for k in past if k in BANK)
            key = min(general, key=lambda k: (left.get(k, 0), full[BANK[k][3]]))
            return {"key": key, "kind": "general", "text": BANK[key][0], "about": BANK[key][1]}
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
