"""A short summary of the owner, for the Memory screen: one flowing text about everything Atom knows of them.

Claude writes it (mind.py), and code checks it. Where Claude can't help, or for notes it may not read, code writes from the notes each
time they are looked at. It turns each note to the owner, "I love" into "You love", gives it a theme that the note itself bears out, and joins what
belongs together. That is true but reads like a list, so it is only the spare.
"""

import re

from .learn_words import DENIES, GLUE, _words
from .memory import Memory

PARTS = ("you", "people", "work", "likes", "routine", "plans")
# How a theme may open, so that not every sentence begins with "You". None of these claims anything.
OPENERS = {"work": "When it comes to work,", "likes": "As for the little things,", "routine": "Day to day,", "plans": "Looking ahead,"}
PLAIN = 6  # up to so many notes, short plain sentences do, without link phrases
MANY, SOME = 24, 4  # how many notes before only the main points are told, and how many of each theme those are
JOINS = _words("you your yours yourself you're you've also both while and as well too then yet but where whose whom what how")
OVER = re.compile(r"\b(?:no longer|used to|stopped|quit)\b|(?<=, )not\b", re.IGNORECASE)
# Some notes come first: who the owner is, where they live, and health.
FIRST = re.compile(r"^(?:your (?:full )?(?:name|birthday|home|blood group)\b|you(?:['’]re| are| were)? (?:live in|from|born|allergic|diabetic|asthmatic|\d+ years old)\b"
                   r"|you can(?:['’]t|not) (?:eat|have|drink)\b|you have (?:asthma|diabetes|an? [\w ]*allergy)\b)", re.IGNORECASE)
WORKING = re.compile(r"(?i)^you\b.*\b(?:work|think best|focus|edit|record|write|publish|upload)(?:s|ing|ed)?\b")
PLANNED = re.compile(r"(?i)^you (?:want to|plan|hope|will|are going to|would like to|'d like to|'ll|most want)\b|^what you(?:'d)? .*\b(?:finished|build|make)\b|^where you'd like")
WHO = re.compile(r"(?:You(?:'re| are| were| come| grew| speak| study| studied| have| own| belong))\b")
OURS = re.compile(r"Your (?:\w+ )?(?:channels?|projects?|apps?|websites?|podcasts?|newsletters?|videos?|studio)\b")
RELATED = re.compile(r"Your (?:\w+ )?(?:sister|brother|mother|father|mum|mom|dad|parents?|cousin|uncle|aunt|wife|husband|partner|son|daughter|friends?|colleague|teacher|neighbou?r|cat|dog|family)\b")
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


def theme_of(line: str) -> str:
    """The theme of a note, as far as the note itself bears it out, since a link phrase such as "When it comes to work,"
    would otherwise say something untrue. Whatever is unclear is one of the little things."""
    if FIRST.match(line):
        return "you"
    if WORKING.match(line) or OURS.match(line):
        return "work"
    if PLANNED.search(line):
        return "plans"
    if not line.startswith(("You ", "You'")):
        return "people" if NAMES.search(line[1:]) or RELATED.match(line) else "likes"  # "Meera designs the Blue Kite app."
    if REGULAR.search(line) and not re.match(r"You (?:like|love|prefer|enjoy|hate)\b", line):
        return "routine"
    return "people" if re.match(r"You have\b", line) and NAMES.search(line[4:]) else "you" if WHO.match(line) else "likes"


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
        if n + 1 < len(lines) and plain(lines[group[0]]) and not plain(lines[n]) and last(lines[n]) and plain(lines[n + 1]):
            group.append(n + 1)  # "You work at night, edit in Resolve and think best late, after eleven"
            group.append(n)
            n += 2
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
    """The whole text, theme by theme, and no two sentences in a row beginning alike where that can be helped."""
    out: list[tuple[list[int], str]] = []
    short = len(lines) <= PLAIN
    order = list(PARTS)
    if "you" not in parts and (first := next((t for t in ("work", "likes", "routine", "plans") if t in parts), "")):
        order.insert(0, order.pop(order.index(first)))  # it begins with the owner, not with their sister
    for theme in order:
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
    mind = None  # what Claude wrote, once attached

    def __init__(self, store, memory: Memory, settings):
        self.memory, self.settings = memory, settings
        memory.portrait = self
        for key in ("summary", "portrait"):  # an earlier Atom kept the text, which could outlive a forgotten note
            if store.note(key):
                store.note(key, "")

    def _facts(self) -> list[dict]:
        return [m for m in self.memory.all() if m["kind"] == "fact"]

    def _told(self, facts: list[dict]) -> dict[int, str]:
        """Those lines as sentences."""
        common = frozenset(t["name"].lower() for t in self.memory.map.things() if t["kind"] in ("like", "topic")) if self.memory.map else frozenset()
        return {n: told(line, common) for n, line in self._lines(facts).items()}

    def _lines(self, facts: list[dict]) -> dict[int, str]:
        """What is true now, by note, oldest first. Nothing for a note that is over."""
        notes = sorted(facts, key=lambda m: (m["at"], m["id"]))
        said = settle([to_you(m["text"], self.settings["name"]) for m in notes])
        return {m["id"]: line for m, line in zip(notes, said, strict=True) if line}

    def ended(self, pairs: list[tuple[int, dict]]) -> list[tuple[int, dict]]:
        """Which of these notes said something about that thing that a newer note has ended? "Sara no longer lives in Pune." """
        facts = self._facts()
        texts, lines = {m["id"]: m["text"].lower() for m in facts}, {n: line.lower() for n, line in self._lines(facts).items()}
        return [(n, t) for n, t in pairs if t["name"].lower() in texts.get(n, "") and t["name"].lower() not in lines.get(n, "")]

    def look(self) -> dict:
        facts = self._facts()
        told, at, text = self._told(facts[:120]), max((m["at"] for m in facts), default=0), ""  # the newest count if there are very many
        if self.mind and (written := self.mind.text()):
            sentences, covered, at = written
            text, told = " ".join(sentences), {n: line for n, line in told.items() if n not in covered}
        return {"text": f"{text} {self._write(list(told.values()))}".strip(), "at": at, "facts": len(facts), "by": "claude" if text else ""}

    @staticmethod
    def _write(lines: list[str]) -> str:
        themes, whose = [theme_of(x) for x in lines], _whose(lines)
        # People and things that belong together are told together.
        together = [min((t for t, w in zip(themes, whose, strict=True) if w == mine), key=PARTS.index) for mine in whose]
        order = sorted(range(len(lines)), key=lambda i: (PARTS.index(together[i]), not FIRST.match(lines[i]), whose[i], i))
        if len(lines) > MANY:  # who they are, and the newest of each theme
            order = [i for i in order if FIRST.match(lines[i]) or i in sorted(j for j in order if together[j] == together[i])[-SOME:]]
        return " ".join(text for _, text in compose([lines[i] for i in order], [together[i] for i in order]))
