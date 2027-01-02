"""A short summary of the owner, for the Memory screen: one text that is written again as a whole when what Atom remembers changes.

Code holds the facts. It turns each note to the owner, "I love" into "You love". The AI on this Mac sorts the notes into themes
and writes them as one flowing text. Code then reads that text sentence by sentence. It counts only if every sentence says what the
notes say, about one theme, and the sentences don't all begin alike. Otherwise code writes the text itself, in the notes' own words.
"""

import hashlib
import json
import re
import time

from .asking import answer
from .brains import BrainError
from .learn_words import DENIES, FILLER, GLUE, _words
from .memory import Memory

PARTS = {"you": "who they are, where they live, health, what they can't have", "people": "family, friends, pets, other people and their news",
         "work": "projects, channels, apps and tools, and how, when and where they work best", "likes": "what they like, dislike or prefer", "routine": "what they do regularly, where they keep things",
         "plans": "their own coming plans and dates"}
SORT = "Sort these notes into parts. They speak to a person as \"you\".\n" + "\n".join(f"- {k}: {v}" for k, v in PARTS.items()) + \
       "\nReply with JSON only: for each note's number, its part."
# How a theme may open, so that not every sentence begins with "You". None of these claims anything.
OPENERS = {"work": "When it comes to work,", "likes": "As for the little things,", "routine": "Day to day,", "plans": "Looking ahead,"}
WHOLE = f"""Write a short summary of a person that speaks to them as "you", from the notes below. It must read as one flowing text, the way a good friend would describe them, \
and not as a list or a row of separate facts.
Each line holds the notes on one theme, named in brackets. Never put notes from two lines in one sentence. Begin with who they are.
Three sentences in a row must not all begin with "You". Turn a sentence around, as in "Every morning you swim", or open a theme with its own phrase: {"; ".join(f"[{k}] {v}" for k, v in OPENERS.items() if k != "work")} Never open with "When it comes to work".
Keep every fact, name, date and number, in the same words, and never say the same word twice in a sentence. Write names again instead of "he", "she" or "it" when a new sentence begins. \
Add nothing: no reason, praise, guess or closing line. Keep words such as "never" and "can't" with what they belong to.
Example:
[you] You live in Oslo.
[people] Your brother Tom paints.
[work] You write in the morning. You write best early in the morning, before seven. You edit in Scrivener.
[likes] You like rain. You never eat meat.
becomes "You live in Oslo, and your brother Tom paints. You edit in Scrivener and write in the morning, best early, before seven. As for the little things, you like rain and never eat meat."
Reply with JSON only: {{"text": "..."}}"""
MAIN = "\nThere are many notes, so pick what says most about them, in at most eight sentences, and leave out the rest."
TEXT = {"type": "object", "additionalProperties": False, "required": ["text"], "properties": {"text": {"type": "string"}}}
PLAIN = 6  # up to so many notes, short plain sentences do, without link phrases
MANY, SOME = 24, 4  # how many notes before only the main points are told, and how many of each part those are without the AI
JOINS = _words("you your yours yourself you're you've also both while and as well too then yet but where whose whom what how")
OVER = re.compile(r"\b(?:no longer|used to|stopped|quit)\b|(?<=, )not\b", re.IGNORECASE)
# Some notes come first whatever the AI thinks: who the owner is, where they live, and health.
FIRST = re.compile(r"^(?:your (?:full )?(?:name|birthday|home|blood group)\b|you(?:['’]re| are| were)? (?:live in|from|born|allergic|diabetic|asthmatic|\d+ years old)\b"
                   r"|you can(?:['’]t|not) (?:eat|have|drink)\b|you have (?:asthma|diabetes|an? [\w ]*allergy)\b)", re.IGNORECASE)
WORKING = re.compile(r"(?i)^you\b.*\b(?:work|think best|focus|edit|record|write|publish|upload)(?:s|ing|ed)?\b")
PLANNED = re.compile(r"(?i)^you (?:want to|plan|hope|will|are going to|would like to|'d like to|'ll|most want)\b|^what you(?:'d)? .*\b(?:finished|build|make)\b|^where you'd like")
WHO = re.compile(r"(?:You(?:'re| are| were| come| grew| speak| study| studied| have| own| belong))\b")
REGULAR = re.compile(r"(?i)\b(?:every|each|usually|always|often|mostly|daily|weekly|on (?:\w+days|weekends?))\b")
WHENEVER = re.compile(r"(?i)^you ((?!also\b)[^,;:]+?) ((?:every|on|in the|early in the|late in the|at|late at|while you|when you|before|after) (?:\w+ ?){1,3})\.$")
CLAUSES = re.compile(r",? (?:and|but) |[,;] ")
NAMES = re.compile(r"\b[A-Z][\w-]+")
NOT_NAMES = set(re.findall(r"\S+", "You You're You've You'd You'll Your Yours January February March April May June July August September October November December "  
                "Monday Tuesday Wednesday Thursday Friday Saturday Sunday"))
DENIED = re.compile(r"\bno longer\b|" + DENIES.pattern, re.IGNORECASE)
TURN = {"i": "you", "me": "you", "my": "your", "mine": "yours", "myself": "yourself", "we": "you", "us": "you", "our": "your", "ours": "yours", "i'm": "you're",
        "i've": "you've", "i'll": "you'll", "i'd": "you'd", "we're": "you're", "we've": "you've", "we'll": "you'll", "we'd": "you'd"}
VERBS = {"is": "are", "has": "have", "was": "were", "does": "do", "goes": "go", "isn't": "aren't", "hasn't": "haven't", "wasn't": "weren't", "doesn't": "don't"}


def to_you(note: str, name: str = "") -> str:
    """A note in the owner's words, said back to the owner."""
    text = re.sub(r"(?i)^(?:honestly|actually|basically|well|so)\b[\s,]*", "", note.replace("’", "'"))
    if name := re.escape(name.strip()):
        def about(m: re.Match) -> str:
            verb = m[1]
            return "you " + (VERBS.get(verb) or (re.sub(r"ies$", "y", verb) if verb.endswith("ies") else re.sub(r"(?<=sh|ch|ss)es$|(?<!s)s$", "", verb)))
        text = re.sub(rf"(?i)\b(?:{name}|the owner)'s\b", "your", text)
        text = re.sub(rf"(?i)\b(?:{name}|the owner) ([a-z']+)\b", about, text, count=1)
        text = re.sub(rf"(?i)\b(?:{name}|the owner)\b", "you", text)
    text = re.sub(r"(?i)\bi (am|was)\b", lambda m: "you " + {"am": "are", "was": "were"}[m[1].lower()], text)
    text = re.sub(r"(?i)\b(?:i|we)'(?:m|ve|ll|d|re)\b|\b(?:i|me|my|mine|myself|we|us|our|ours)\b", lambda m: TURN[m[0].lower()], text)
    text = text.strip().rstrip(".") + "."
    return re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m[1] + m[2].upper(), text)


def _list(text: str) -> list[str]:
    """The words that carry meaning, in order."""
    return [next(iter(w)) for raw in re.findall(r"[a-z0-9']+", text.lower().replace("’", "'")) if raw not in GLUE and (w := _words(raw) - JOINS)]


def _denied(text: str) -> set[str]:
    """What each "never", "can't" or "no longer" belongs to."""
    return {(_list(text[m.end():]) or [""])[0] for m in DENIED.finditer(text.replace("’", "'"))}


def settle(lines: list[str]) -> list[str]:
    """Oldest first. Where a newer note says that something is over, both are cut down to what is true now."""
    lines = list(lines)
    for n, newer in enumerate(lines):
        for m in OVER.finditer(newer):
            phrase = set(_list(CLAUSES.split(newer[m.end():])[0]))
            about = set(_list(newer)) - phrase
            for i, old in enumerate(lines[:n]):
                parts = CLAUSES.split(old.rstrip("."))
                over = [c for c in parts if phrase and phrase <= set(_list(c))]
                if not over or OVER.search(old) or not (about & set(_list(old)) or old[:3] == newer[:3] == "You"):
                    continue
                left = [c for c in parts if c not in over]
                who = re.split(rf"(?i)\b(?:is|are|was|were|has|have)\b|\b(?:{'|'.join(map(re.escape, phrase))})", over[0])[0].strip()
                known = re.fullmatch(r"Your (\w+) ([A-Z]\w+)", who)
                if left and re.match(r"(?i)(?:he|she|they|it)\b", left[0]):
                    left[0] = re.sub(r"^\w+", who, left[0])
                lines[i] = " and ".join(left)[:1].upper() + " and ".join(left)[1:] + "." if left else f"{known[2]} is your {known[1]}." if known else ""
                kept = CLAUSES.split(newer[:m.start()])
                if len(kept) > 1:  # "Sara moved to Delhi, she no longer lives in Pune"
                    lines[n] = newer[:m.start()][:-len(kept[-1])].rstrip(" ,;") if kept[-1] else newer[:m.start()].rstrip(" ,;")
                    lines[n] = re.sub(r" (?:and|but)$", "", lines[n]) + "."
    return lines


def _whose(notes: list[str]) -> list[int]:
    """Notes that name the same person or thing belong together."""
    names, whose = [set(NAMES.findall(n)) - NOT_NAMES for n in notes], list(range(len(notes)))
    for i in range(len(notes)):
        for j in range(i):
            if names[i] & names[j]:
                old, new = whose[i], whose[j]
                whose = [new if w == old else w for w in whose]
    return whose


def true_to(text: str, notes: list[str], short: bool = False) -> bool:
    """Does this say what the notes say, no more, no less, and about the right person? `short` may leave notes out."""
    words, each, denied, told = _list(text), [set(_list(n)) for n in notes], [_denied(n) for n in notes], _denied(text)
    if set(words) - set().union(*each) or told - set().union(*denied):
        return False  # adds something, or denies what the notes don't
    there = [i for i, own in enumerate(each) if own - FILLER <= set(words)]
    if len(there) < (4 if short else len(notes)) or any(denied[i] - told for i in there):
        return False  # leaves something out, or a "never"
    # Words that belong to one person or thing alone stay together, so nobody gets another one's news.
    whose = _whose(notes)
    owners = [{whose[i] for i, own in enumerate(each) if w in own} for w in words]
    line = [next(iter(o)) for o in owners if len(o) == 1]
    runs = [o for i, o in enumerate(line) if not i or line[i - 1] != o]
    return len(runs) == len(set(runs))


def told(line: str, common: frozenset[str] = frozenset()) -> str:
    """An answer to a question, such as "When you think best: At night.", as a sentence. `common`: words that aren't names."""
    m = re.fullmatch(r"((?:When|What|Who|Where|How|Your|The|An?|Something|Between)\b[^:.]{3,80}): (.+)", line)
    if not m or re.search(r"[.!?] ", m[2]):
        return line
    asked, said = m[1], m[2]
    first, rest = re.match(r"[\w'-]*", said)[0], said.rstrip(".").split()[1:]
    small = r"(?:At|In|On|The|My|Your|You|An?|Late|Early|When|To|By|From|With|After|Before|During|It|There|They|He|She|Both|Neither|Usually|Mostly|Whatever|Some|\w+ing)"
    # "Old jazz records" and "Long walks" are ordinary words. "Omar from school", "Blue Kite" and "Omar" may be names.
    ordinary = rest and rest[0][:1].islower() and not re.match(r"(?:and|or|from|in|at|on|by|who|is|was|for|with|because|when|to|of|near)\b", rest[0])
    if re.fullmatch(small, first) or ordinary or said.rstrip(".").lower() in common:
        said = said[:1].lower() + said[1:]
    if (when := re.match(r"When (you .+)", asked)) and re.match(r"(?:at|in|on|late|early|after|before|around|between|during)\b", said):
        return f"{when[1][:1].upper()}{when[1][1:]} {said}"
    if does := re.fullmatch(r"What you ((?:listen|like) to(?: drink| cook)?)( while you work)?", asked):
        return f"You {does[1]} {said.rstrip('.')}{does[2] or ''}."
    if home := re.fullmatch(r"(?:Where you (grew up)|The town or city you (live) in)", asked):
        return f"You {home[1] or home[2]} {'' if re.match(r'(?:in|on|near|at)' + chr(92) + 'b', said) else 'in '}{said}"
    return f"{asked} is {'that ' if re.match(r'(?:you|it|there|they|he|she)' + chr(92) + 'b', said) else ''}{said}"


def theme_of(line: str, guess: str) -> str:
    """The theme of a note. The AI's guess counts only if the note itself bears it out, since a link phrase such as
    "When it comes to work," would otherwise say something untrue. Whatever is unclear is one of the little things."""
    if FIRST.match(line):
        return "you"
    if WORKING.match(line):
        return "work"
    if PLANNED.search(line):
        return "plans"
    if line.startswith(("You ", "You'")):
        if REGULAR.search(line) and not re.match(r"You (?:like|love|prefer|enjoy|hate)\b", line):
            return "routine"
        return guess if guess in ("you", "people") and (WHO.match(line) or guess == "people" and NAMES.search(line[4:])) else "likes"
    return "people" if guess in ("people", "work", "plans", "routine") or NAMES.search(line[1:]) else "likes"  # "Meera designs the Blue Kite app."


def weave(lines: list[str]) -> list[tuple[list[int], str]]:
    """Sentences in the notes' own words: "You love football." and "You like tea." become "You love football and like tea." """
    def plain(x: str) -> bool:
        return bool(re.match(r"You [a-z]+\b(?! are\b)", x)) and len(x.split()) <= 12 and not re.search(r"[,;:()]| and | but | or |[.!?] |\b(?:because|when|if|that|who)\b|n't\b.* while ", x)

    def last(x: str) -> bool:  # a comma is fine at the end: "and think best late, after eleven"
        return plain(re.sub(r", (?:after|before|around|usually|mostly) [\w ]+\.$", ".", x))

    out: list[tuple[list[int], str]] = []
    n = 0
    while n < len(lines):
        group, n = [n], n + 1
        while plain(lines[group[-1]]) and len(group) < 3 and n < len(lines) and last(lines[n]):
            group.append(n)
            n += 1
        group.sort(key=lambda i: (bool(DENIED.search(lines[i])), not plain(lines[i])))  # "never" comes last, so it can't take in what follows, and each denied note brings its own
        parts = [lines[i].rstrip(".") if not k else lines[i].rstrip(".")[4:] for k, i in enumerate(group)]
        for k in range(1, len(parts)):  # "You work at night and think best late, after eleven"
            if re.search(r"\bat night\b", " ".join(parts[:k])):
                parts[k] = re.sub(r"\b(late) at night\b", r"\1", parts[k])
        verbs = [re.match(r"(?:You )?(like|love|enjoy|prefer|use) (?!to\b)", x) for x in parts]
        for k in range(len(parts) - 1, 0, -1):  # "You like tea, rain and chess"
            if verbs[k] and verbs[k - 1] and verbs[k][1] == verbs[k - 1][1]:
                parts[k] = parts[k][len(verbs[k][0]):]
        said = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
        out.append((sorted(group), said + (lines[group[0]][-1] if len(group) == 1 and lines[group[0]][-1] in "!?" else ".")))
    return out


def compose(lines: list[str], parts: list[str]) -> list[tuple[list[int], str]]:
    """The whole text without the AI: theme by theme, and no two sentences in a row beginning alike where that can be helped."""
    out: list[tuple[list[int], str]] = []
    short = len(lines) <= PLAIN
    for theme in PARTS:
        here = [i for i, part in enumerate(parts) if part == theme]
        opener = None if short else OPENERS.get(theme)
        for of, text in weave([lines[i] for i in here]):
            whole = [here[i] for i in of]
            if out and theme == "people" and parts[out[-1][0][0]] == "you" and len(out[-1][0]) == len(of) == 1 and text.startswith("Your ") and not re.search(r"[,;:!?]| and ", out[-1][1] + text) \
                    and len((out[-1][1] + text).split()) <= 20:
                out[-1] = (out[-1][0] + whole, f"{out[-1][1].rstrip('.')}, and y{text[1:]}")  # "You live in Lisbon, and your sister Meera paints."
                continue
            if out and text.startswith("You "):
                turned = WHENEVER.match(text) if len(of) == 1 and not DENIED.search(text) else None
                if theme == "work" and re.search(r"\bwork", text):
                    opener = None  # "When it comes to work, you work at night" says it twice
                if turned and (len(turned[1].split()) > 2 or "you" in turned[2]):  # "At night you work" is stiff
                    text = f"{turned[2][:1].upper()}{turned[2][1:]}{',' if 'you' in turned[2] else ''} you {turned[1]}."
                elif opener:
                    text, opener = f"{opener} y{text[1:]}", None
                elif not short and out[-1][1].startswith("You ") and parts[out[-1][0][-1]] == theme:
                    text = f"You also {text[4:]}"
            out.append((whole, text))
    return out


class Portrait:
    def __init__(self, store, memory: Memory, local, settings):
        self.store, self.memory, self.local, self.settings, self.writing, self.by, self.why = store, memory, local, settings, False, "", []
        memory.portrait = self

    def _facts(self) -> list[dict]:
        return [m for m in self.memory.all() if m["kind"] == "fact"]

    @staticmethod
    def _key(facts: list[dict]) -> str:
        return hashlib.sha256(json.dumps(["one text", *((m["id"], m["text"]) for m in facts)]).encode()).hexdigest()[:16]

    def _saved(self) -> dict:
        """The text, in pieces that each know the notes they came from, so what is forgotten can be taken out at once."""
        if new := self.store.note("summary"):
            return json.loads(new)
        old = json.loads(self.store.note("portrait") or "{}")  # an earlier Atom kept it in parts, and still reads them if the owner goes back to it
        return {"key": "", "at": old.get("at", 0), "pieces": old.get("parts", []), "sorted": old.get("sorted", {})}

    def _save(self, **given) -> None:
        self.store.note("summary", json.dumps(given))

    def _told(self, facts: list[dict]) -> dict[int, str]:
        """Those lines as sentences."""
        common = frozenset(t["name"].lower() for t in self.memory.map.things() if t["kind"] in ("like", "topic")) if self.memory.map else frozenset()
        return {n: told(line, common) for n, line in self._lines(facts).items()}

    def _lines(self, facts: list[dict]) -> dict[int, str]:
        """What is true now, by note, oldest first. Nothing for a note that is over."""
        notes = sorted(facts, key=lambda m: m["id"])
        said = settle([to_you(m["text"], self.settings["name"]) for m in notes])
        return {m["id"]: line for m, line in zip(notes, said, strict=True) if line}

    def ended(self, pairs: list[tuple[int, dict]]) -> list[tuple[int, dict]]:
        """Which of these notes said something about that thing that a newer note has ended? "Sara no longer lives in Pune." """
        facts = self._facts()
        texts, lines = {m["id"]: m["text"].lower() for m in facts}, {n: line.lower() for n, line in self._lines(facts).items()}
        return [(n, t) for n, t in pairs if t["name"].lower() in texts.get(n, "") and t["name"].lower() not in lines.get(n, "")]

    def prune(self) -> None:
        """The moment a note goes, so does what it said here."""
        now = {m["id"] for m in self._facts()}
        if (old := json.loads(self.store.note("portrait") or "{}")) and (gone := [p for p in old.get("parts", []) if not set(p["from"]) <= now]):
            pieces = self._saved()  # read before it goes from the older text
            if not self.store.note("summary"):
                self._save(**pieces)
            self.store.note("portrait", json.dumps({**old, "key": "", "parts": [p for p in old["parts"] if p not in gone]}))
        saved, pieces = self._saved(), []
        if all(set(piece["from"]) <= now for piece in saved["pieces"]):
            return
        lines = self._told(self._facts())
        for piece in saved["pieces"]:
            stays = [n for n in piece["from"] if n in lines]
            if len(stays) == len(piece["from"]):
                pieces.append(piece)
            else:
                pieces += [{"from": [stays[i] for i in of], "text": text} for of, text in weave([lines[n] for n in stays])]
        self._save(key="", at=saved["at"], pieces=pieces, sorted=saved.get("sorted", {}))

    def look(self) -> dict:
        self.prune()
        saved, facts = self._saved(), self._facts()
        return {"text": " ".join(p["text"] for p in saved["pieces"]), "at": saved["at"], "facts": len(facts), "stale": bool(facts) and saved["key"] != self._key(facts)}

    async def catch_up(self, busy=lambda: False) -> None:
        """Writes it again if anything changed, and steps aside the moment the owner asks for something."""
        facts = self._facts()
        if self.writing or not facts or busy() or not self.look()["stale"]:
            return
        self.writing = True
        try:
            saved, lines = self._saved(), self._told(facts[:120])  # the newest count if there are very many
            part_of = {n: part for n, line in lines.items() if (part := "you" if FIRST.match(line) else saved.get("sorted", {}).get(str(n))) in PARTS}
            if new := [n for n in lines if n not in part_of]:
                shape = {"type": "object", "additionalProperties": False, "required": [str(n) for n in new],
                         "properties": {str(n): {"type": "string", "enum": list(PARTS)} for n in new}}
                said = await answer(self.local, SORT, "\n".join(f"{n}. {lines[n]}" for n in new), shape, 60 + 12 * len(new), busy)
                part_of |= {n: part for n in new if (part := said.get(str(n))) in list(PARTS)}
            part_of = {n: theme_of(line, part_of.get(n, "")) for n, line in lines.items()}
            whose = dict(zip(lines, _whose(list(lines.values())), strict=True))  # people and things that belong together are told together
            together = {w: min((part_of[n] for n in lines if whose[n] == w), key=list(PARTS).index) for w in whose.values()}
            order = sorted(lines, key=lambda n: (list(PARTS).index(together[whose[n]]), not FIRST.match(lines[n]), whose[n], n))
            pieces = await self._write([lines[n] for n in order], [together[whose[n]] for n in order], busy)
            if self._key(self._facts()) == self._key(facts):  # nothing changed meanwhile
                pieces = [{"from": [order[i] for i in of], "text": text} for of, text in pieces]
                self._save(key=self._key(facts), at=time.time(), pieces=pieces, sorted=part_of)
        except (BrainError, InterruptedError):
            return  # the next look tries again
        finally:
            self.writing = False

    async def _write(self, lines: list[str], parts: list[str], busy) -> list[tuple[list[int], str]]:
        """The whole text, as sentences with the lines each of them tells."""
        many = len(lines) > MANY
        must = {i for i, line in enumerate(lines) if FIRST.match(line)} if many else set(range(len(lines)))
        rows = "\n".join(f"[{theme}] " + " ".join(line for line, part in zip(lines, parts, strict=True) if part == theme) for theme in PARTS if theme in parts)
        wrong, self.why = "", []
        for nudge in ("", "\n\nYour last try wasn't right: ") if len(lines) > 1 else ():
            said = (await answer(self.local, WHOLE + MAIN * many, rows + nudge + wrong, TEXT, 1200, busy)).get("text")
            good, wrong = self._sound(said if isinstance(said, str) else "", lines, parts, must)
            if not wrong:
                self.by = "the AI"
                return good
            self.why.append(wrong)
        self.by = "code"
        if many:  # the newest of each theme, and what always counts
            some = sorted(must | {i for theme in set(parts) for i in [i for i, part in enumerate(parts) if part == theme][-SOME:]})
            return [([some[i] for i in of], text) for of, text in compose([lines[i] for i in some], [parts[i] for i in some])]
        return compose(lines, parts)

    @staticmethod
    def _sound(text: str, lines: list[str], parts: list[str], must: set[int]) -> tuple[list[tuple[list[int], str]], str]:
        """The sentences with the lines each of them tells, and what is wrong with them, if anything."""
        good, each = [], [(set(_list(x)) - FILLER, _denied(x), x) for x in lines]
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", " ".join(text.split())):
            if sentence.startswith(OPENERS["work"]) and re.search(r"\bwork", sentence[len(OPENERS["work"]):]):
                sentence = sentence[len(OPENERS["work"]):].strip()  # it says "work" itself
                sentence = sentence[:1].upper() + sentence[1:]
            bare = re.sub("|".join(map(re.escape, OPENERS.values())), "", sentence).strip()
            words, denied = _list(bare), _denied(bare)
            of = [i for i, (own, no, _) in enumerate(each) if own and own <= set(words) and no <= denied]
            if not of or not true_to(bare, [lines[i] for i in of]):
                return [], f"this sentence adds, changes or mixes up something: {sentence}"
            themes = {parts[i] for i in of}
            if len(themes) > 1 and themes != {"you", "people"}:
                return [], f"this sentence puts notes from two lines together: {sentence}"
            if (theme := next((k for k, v in OPENERS.items() if sentence.startswith(v)), "")) and (themes != {theme} or theme == "work" and "work" in words):
                return [], f"this opening doesn't fit its sentence: {sentence}"
            twice = {w for w in words if words.count(w) > max(1, *(_list(lines[i]).count(w) for i in of)) and w not in FILLER}
            if twice and len(of) > 1:
                return [], f"this sentence says a word twice: {sentence}"
            if len(good) > 1 and all(t.startswith("You ") for t in (good[-2][1], good[-1][1], sentence)):
                return [], f"three sentences in a row begin with You: {sentence}"
            good.append((of, sentence))
        there = {i for of, _ in good for i in of}
        if left := must - there:
            return [], "it left out: " + " ".join(lines[i] for i in sorted(left))
        return good, "" if len(there) >= min(len(lines), 4) else "it is too short."
