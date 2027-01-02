"""A short summary of the owner, for the Memory screen: one text that is written again as a whole when what Atom remembers changes.

Code holds the facts. It turns each note to the owner, "I love" into "You love". The AI on this Mac sorts the notes, so the
text has an order, and writes them as one flowing text. Code then reads that text sentence by sentence. A sentence that adds,
mixes up or turns around anything is left out, and what is missing is worked in by code, in the notes' own words.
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
         "work": "projects, channels, apps and tools for work", "likes": "what they like, dislike or prefer", "routine": "what they do regularly, where they keep things",
         "plans": "their own coming plans and dates"}
SORT = "Sort these notes into parts. They speak to a person as \"you\".\n" + "\n".join(f"- {k}: {v}" for k, v in PARTS.items()) + \
       "\nReply with JSON only: for each note's number, its part."
WHOLE = """Write a short summary of a person that speaks to them as "you", from the sentences below. It must read as one flowing text, the way a good friend would describe them, \
and not as a list or a row of separate facts. Begin with who they are. Join what belongs together and vary how the sentences begin.
Keep every fact, name, date and number, in the same words, and say each thing once. Write names again instead of "he", "she" or "it" when a new sentence begins. \
Add nothing: no reason, praise, guess or closing line. Keep words such as "never" and "can't" with what they belong to.
Example: "You live in Lisbon. You play chess. You never eat meat. Your sister is Meera. Meera paints." becomes "You live in Lisbon, play chess and never eat meat. Your sister Meera paints."
Reply with JSON only: {"text": "..."}"""
MAIN = "\nThere are many sentences, so pick what says most about them, in at most eight sentences, and leave out the rest."
TEXT = {"type": "object", "additionalProperties": False, "required": ["text"], "properties": {"text": {"type": "string"}}}
MANY, SOME = 24, 4  # how many notes before only the main points are told, and how many of each part those are without the AI
JOINS = _words("you your yours yourself you're you've also both while and as well too then yet but where whose whom what how")
OVER = re.compile(r"\b(?:no longer|used to|stopped|quit)\b|(?<=, )not\b", re.IGNORECASE)
# Some notes come first whatever the AI thinks: who the owner is, where they live, and health.
FIRST = re.compile(r"^(?:your (?:full )?(?:name|birthday|home|blood group)\b|you(?:['’]re| are| were)? (?:live in|from|born|allergic|diabetic|asthmatic|\d+ years old)\b"
                   r"|you can(?:['’]t|not) (?:eat|have|drink)\b|you have (?:asthma|diabetes|an? [\w ]*allergy)\b)", re.IGNORECASE)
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


def told(line: str) -> str:
    """An answer to a question, such as "When you think best: At night.", as a sentence."""
    m = re.fullmatch(r"((?:When|What|Who|Where|How|Your|The|An?|Something|Between)\b[^:.]{3,80}): (.+)", line)
    if not m or re.search(r"[.!?] ", m[2]):
        return line
    asked, said = m[1], re.sub(r"^(?:At|In|On|The|My|Your|You|An?|Late|Early|When|To|By|From|With|After|Before|During|It|There|They|He|She|Both|Neither|Usually|Mostly|Whatever|Some|\w+ing)\b", lambda x: x[0].lower(), m[2])
    if (when := re.match(r"When (you .+)", asked)) and re.match(r"(?:at|in|on|late|early|after|before|around|between|during)\b", said):
        return f"{when[1][:1].upper()}{when[1][1:]} {said}"
    return f"{asked} is {'that ' if re.match(r'(?:you|it|there|they|he|she)' + chr(92) + 'b', said) else ''}{said}"


def weave(lines: list[str]) -> list[tuple[list[int], str]]:
    """Sentences in the notes' own words: "You love football." and "You like tea." become "You love football and like tea." """
    out: list[tuple[list[int], str]] = []
    plain = [bool(re.match(r"You [a-z]+\b(?! are\b)", x)) and len(x.split()) <= 12 and not re.search(r"[,;:()]| and | but | or |[.!?] |\b(?:because|when|while|if|that|who)\b", x) for x in lines]
    n = 0
    while n < len(lines):
        group, n = [n], n + 1
        while plain[group[0]] and len(group) < 3 and n < len(lines) and plain[n] and sum(bool(DENIED.search(lines[i])) for i in [*group, n]) < 2:
            group.append(n)
            n += 1
        group.sort(key=lambda i: bool(DENIED.search(lines[i])))  # "never" comes last, so it can't take in what follows
        parts = [lines[i].rstrip(".") if not k else lines[i].rstrip(".")[4:] for k, i in enumerate(group)]
        said = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
        out.append((sorted(group), said + (lines[group[0]][-1] if len(group) == 1 and lines[group[0]][-1] in "!?" else ".")))
    return out


class Portrait:
    def __init__(self, store, memory: Memory, local, settings):
        self.store, self.memory, self.local, self.settings, self.writing = store, memory, local, settings, False
        memory.portrait = self

    def _facts(self) -> list[dict]:
        return [m for m in self.memory.all() if m["kind"] == "fact"]

    @staticmethod
    def _key(facts: list[dict]) -> str:
        return hashlib.sha256(json.dumps(["one text", *((m["id"], m["text"]) for m in facts)]).encode()).hexdigest()[:16]

    def _saved(self) -> dict:
        """The text, in pieces that each know the notes they came from, so what is forgotten can be taken out at once."""
        saved = json.loads(self.store.note("portrait") or '{"key": "", "at": 0}')
        return {**saved, "pieces": saved["pieces"] if "pieces" in saved else saved.pop("parts", [])}  # it was once kept in parts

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
        saved, now, pieces = self._saved(), {m["id"] for m in self._facts()}, []
        if all(set(piece["from"]) <= now for piece in saved["pieces"]):
            return
        lines = self._lines(self._facts())
        for piece in saved["pieces"]:
            stays = [n for n in piece["from"] if n in lines]
            if len(stays) == len(piece["from"]):
                pieces.append(piece)
            else:
                pieces += [{"from": [stays[i] for i in of], "text": text} for of, text in weave([told(lines[n]) for n in stays])]
        self.store.note("portrait", json.dumps({"key": "", "at": saved["at"], "pieces": pieces, "sorted": saved.get("sorted", {})}))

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
            saved, lines = self._saved(), self._lines(facts[:120])  # the newest count if there are very many
            part_of = {n: part for n, line in lines.items() if (part := "you" if FIRST.match(line) else saved.get("sorted", {}).get(str(n))) in PARTS}
            if new := [n for n in lines if n not in part_of]:
                shape = {"type": "object", "additionalProperties": False, "required": [str(n) for n in new],
                         "properties": {str(n): {"type": "string", "enum": list(PARTS)} for n in new}}
                said = await answer(self.local, SORT, "\n".join(f"{n}. {lines[n]}" for n in new), shape, 60 + 12 * len(new), busy)
                part_of |= {n: part for n in new if (part := said.get(str(n))) in list(PARTS)}
            order = sorted(lines, key=lambda n: (list(PARTS).index(part_of.get(n, "you")), not FIRST.match(lines[n]), n))
            whose = _whose([lines[n] for n in order])  # people and things that belong together are told together
            order = [order[i] for i in sorted(range(len(order)), key=lambda i: (whose.index(whose[i]), i))]
            pieces = await self._write([told(lines[n]) for n in order], [part_of.get(n, "you") for n in order], busy)
            if self._key(self._facts()) == self._key(facts):  # nothing changed meanwhile
                pieces = [{"from": [order[i] for i in of], "text": text} for of, text in pieces]
                self.store.note("portrait", json.dumps({"key": self._key(facts), "at": time.time(), "pieces": pieces, "sorted": part_of}))
        except (BrainError, InterruptedError):
            return  # the next look tries again
        finally:
            self.writing = False

    async def _write(self, lines: list[str], parts: list[str], busy) -> list[tuple[list[int], str]]:
        """The whole text, as sentences with the lines each of them tells."""
        every, many, best = set(range(len(lines))), len(lines) > MANY, []
        must = {i for i in every if FIRST.match(lines[i])} if many else every
        for again in range(2 if len(lines) > 1 else 0):
            missed = [lines[i] for i in sorted(must - {i for of, _ in best for i in of})] if best else []
            nudge = "\n\nYour last try left out, changed or mixed up something. Stay closer to these sentences" + (", above all: " + " ".join(missed) if missed else ".") if again else ""
            said = (await answer(self.local, WHOLE + MAIN * many, "\n".join(lines) + nudge, TEXT, 1200, busy)).get("text")
            good, clean = self._sound(said if isinstance(said, str) else "", lines)
            there = {i for of, _ in good for i in of}
            if len(there) > len({i for of, _ in best for i in of}):
                best = good
            if clean and must <= there and len(there) >= min(len(lines), 4):
                break
        there = {i for of, _ in best for i in of}
        missing = must - there
        if many and len(there) < 4:  # the main points, without the AI: the newest of each part
            missing |= {i for part in set(parts) for i in [i for i in every - there if parts[i] == part][-SOME:]}
        # What is missing goes where it belongs, before the first sentence about something that comes later.
        out, waiting = [], sorted(missing)
        for of, text in [*best, ([len(lines)], "")]:
            now = [i for i in waiting if i < min(of)]
            waiting = [i for i in waiting if i not in now]
            out += [([now[i] for i in those], woven) for those, woven in weave([lines[i] for i in now])]
            out += [(of, text)] if text else []
        return out

    @staticmethod
    def _sound(text: str, lines: list[str]) -> tuple[list[tuple[list[int], str]], bool]:
        """The sentences that say only what the notes say, about the right person, and whether that was all of them."""
        good, each, lost = [], [(set(_list(x)) - FILLER, _denied(x)) for x in lines], ""
        seen: set[int] = set()
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", " ".join(text.split())):
            for tried in filter(None, (sentence, f"{lost} {sentence}" if lost else "")):  # "He" may need the sentence before
                words, denied = set(_list(tried)), _denied(tried)
                of = [i for i, (own, no) in enumerate(each) if own and own <= words and no <= denied]
                if of and not set(of) <= seen and true_to(tried, [lines[i] for i in of]):
                    good.append((of, tried))
                    seen |= set(of)
                    lost = ""
                    break
            else:
                lost = sentence
        return good, bool(good) and " ".join(t for _, t in good) == " ".join(text.split())
