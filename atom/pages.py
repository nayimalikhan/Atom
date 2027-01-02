"""A page for each real discussion, so Atom can pick up the thread without being told everything again.

About half an hour after a talk goes quiet, the AI on this Mac says what each line was: the problem, an option, something
ruled out, a limit, an open question. Every entry is a line that was really said, with the message it came from, so a page
holds no sentence an AI wrote. What can't be shown that way stays empty. Older versions are kept, and a new one is always
made from the messages themselves, never from the version before.
"""

import asyncio
import json
import re
import time
from datetime import datetime
from itertools import pairwise

from . import decisions, promises
from .asking import answer
from .brains import BrainError
from .learn import PASTED
from .memory import stems
from .privacy import REMOVED, looks_private
from .recall import DOUBT, GAP, NOT_A_TOPIC

QUIET = 1_800  # a talk is over after half an hour
BACK = 14 * 86_400  # the first time, this much of the earlier chat gets its pages too
RECENT, OLD = 7 * 86_400, 90 * 86_400
PATIENCE = 8  # seconds an answer may wait to hear how the new message fits the page
SCHEMA = """
CREATE TABLE IF NOT EXISTS pages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, first REAL NOT NULL, last REAL NOT NULL, private INTEGER NOT NULL DEFAULT 0, body TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS page_messages (message INTEGER PRIMARY KEY, page INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS old_pages (page INTEGER NOT NULL, at REAL NOT NULL, body TEXT NOT NULL);
"""
SORT = """Lines from a talk between a person, called the owner, and their assistant. Say what each line is in that discussion. Reply with JSON only.
- problem: the owner says what they are trying to solve or choose
- option: a way to do it is put forward
- ruled out: the owner turns an option down, with or without the reason
- back: the owner brings back an option that was turned down before
- limit: something the owner says any choice has to respect, such as time, money or a need
- open: a question or doubt that still has to be settled
- next: what the owner will do next about it
- reopen: what would make the owner think again
- decided: the owner has made the choice
- none: anything else. Most lines are this
If you are not sure, say none."""
KINDS = ["problem", "option", "ruled out", "back", "limit", "open", "next", "reopen", "decided", "none"]
NAME = """Each numbered line speaks of one or more ways to do something. Reply with JSON only. For each line give:
- name: what that way is called, in one to five words copied from the line itself. Add nothing
- same: the number of the earlier line that speaks of the same way, or null"""
SAME = """A talk, and a new message from the same person. Is the new message about that same matter? Reply with JSON only.
- same: it goes on with that matter, or asks about it
- new: it is about something else, even if some words are the same"""
BACK_AGAIN = """A person talked something over with their assistant some time ago. Now they say something new. Reply with JSON only.
- continues: the new message asks to go on with that same matter, or asks a question about it
- mentions: it only names the matter in passing, tells something about it, or is mainly about something else
- other: it is about another matter
If you are not sure, say mentions."""
RULED = re.compile(r"\b(?:not|no|never|nope|cannot|rul\w+ out|drop\w*|reject\w*|too|skip|against|without|forget|hate|rather not|out of the question|off the table|(?:is|are) (?:already )?(?:out|taken|gone))\b|n['’]t\b", re.IGNORECASE)
LIMIT = re.compile(r"\b(?:must|ha(?:s|ve) to|need\w*|only|can['’]?t|cannot|budget|under|at most|at least|no more than|within|before|by|without|max\w*|never|free|as long as)\b|\d", re.IGNORECASE)
OPEN = re.compile(r"\?|\b(?:depends|open question|deciding question|question is|unclear|find out|whether|not decided)\b", re.IGNORECASE)
NEXT = re.compile(r"\b(?:next|first step|first thing|start with|let['’]?s|tomorrow)\b", re.IGNORECASE)
AGAIN = re.compile(r"\b(?:back|again|after all|still|reconsider|second thoughts?|didn['’]t (?:rule|drop|reject)|actually)\b", re.IGNORECASE)
TAKES = re.compile(r"(?i:\b(?:go(?:ing)? (?:with|for)|(?:settle|decide)d? (?:on|for)))\b|(?i:\b(?:take|pick|choose|use|do) (?:option |plan |version )?)[A-Z]\b")
# "Let's make it four minutes long" settles something. "Let's think about it" doesn't.
SETS = re.compile(r"^(?:(?:ok|okay|right|alright|yes|so|fine|actually|then|well)[\s,]+)*(?:let['’]?s|we['’]ll|i['’]ll|we will|i will) (?:just |simply )?(?:make|keep|set|have|use|cut|limit|paint|build|name)\b(?!.*\blist\b)", re.IGNORECASE)
GOES = re.compile(r"^(?:(?:ok|okay|right|alright|yes|so|fine|well)[\s,]+)*(?:let['’]?s|we['’]ll|i['’]ll) go with\b", re.IGNORECASE)
NUMBER = re.compile(r"\b(?:\d[\d.,:]*|one|two|three|four|five|six|seven|eight|nine|ten|twelve|fifteen|twenty|thirty|half)\b", re.IGNORECASE)
HOW_MUCH = re.compile(r"\bhow (?:long|many|much|big|often|far|late|early)\b", re.IGNORECASE)
CHANGED = re.compile(r"\b(?:actually|instead|rather|after all|on second thoughts?|changed my mind|scrap that|no longer)\b", re.IGNORECASE)
UNSETTLED = re.compile(r"\b(?:if|would|could|should|might|maybe|perhaps|what|how|why|when|which)\b", re.IGNORECASE)
BETWEEN = re.compile(r"\bbetween (?P<one>[^,.;?!]{2,40}?) (?:and|or) (?P<two>[^,.;?!]{2,40}?)[\s.!?]*$", re.IGNORECASE)
WORTH = re.compile(r"\b(?:option|plan [A-Z]\b|idea|approach|versus|vs|or|rule|either|instead|because|too|must|should|has to|have to)\b", re.IGNORECASE)
LISTED = re.compile(r"^\s*(?:[-*•]|\d+[.)]|#+|\*\*|(?:option|plan)\b)", re.IGNORECASE)
LETTER = re.compile(r"\b(?i:option|plan|version|idea|number)\s+([A-Za-z]|\d)\b(?!['’])|\b([A-Z]|\d)(?=\s*(?:[:.,;!)]|$))")  # not the "A" in "A small server"
SHORT = 6  # words. So short a message belongs to what came right before it
FORGET = re.compile(r"(?:(?:please|atom|can you|could you)[\s,]+)*(?:forget|drop|delete) (?:the |our |my |that )?(?:page|talk|discussion|conversation)s? (?:about|on) (?P<topic>[^?\n]{2,80}?)[\s.!]*", re.IGNORECASE)


def _tokens(text: str) -> list[str]:
    return re.findall(r"[\w'’]+", text.lower())


def _clip(text: str, longest: int) -> str:
    text = " ".join(text.split()).strip()
    return text if len(text) <= longest else re.sub(r"\s+\S*$", "", text[:longest]) + "…"


def _lines(text: str) -> list[str]:
    return [re.sub(r"[*_`#|]+", "", p).strip(" -•\t") for p in re.split(r"(?<=[.!?])\s+|\n+", text) if re.search(r"\w", p)]


def backed(kind: str, line: str, own: bool) -> bool:
    """The wording has to agree with the AI, so neither can fill in a page alone. Only options may come from Atom's own answers."""
    if kind == "option":
        return True
    if not own:
        return False
    return {"problem": lambda: len(line.split()) > 3, "ruled out": lambda: bool(RULED.search(line)) and not line.endswith("?"), "back": lambda: bool(AGAIN.search(line)),
            "limit": lambda: bool(LIMIT.search(line)) and not line.endswith("?"), "open": lambda: bool(OPEN.search(line) or DOUBT.search(line)),
            "next": lambda: bool(promises.spot(line) or NEXT.search(line)), "reopen": lambda: bool(decisions.flip(line)),
            "decided": lambda: decisions.spot(line) or bool(TAKES.search(line) or SETS.search(line)) and not line.endswith("?") and not decisions.NOT_MADE.search(line)}.get(kind, lambda: False)()


def _same_choice(body: dict, old: dict, new: dict, last: bool) -> bool:
    """A later decision takes the place of an earlier one only if it answers the same thing. Where to film says nothing about how long."""
    def offered(entry):  # options put forward together belong to one choice
        return {e["message"] for e in body.get("option", []) if entry.get("name") and e.get("name", "").lower() == entry["name"].lower()}
    if offered(old) & offered(new):
        return True
    if bool(NUMBER.search(old["line"])) != bool(NUMBER.search(new["line"])):
        return False
    return last and bool(CHANGED.search(new["line"])) or len((stems(old["line"]) & stems(new["line"])) - decisions.SMALL) > 1 or bool(set(old.get("answers", [])) & set(new.get("answers", [])))


class Pages:
    def __init__(self, store, local, now=time.time):
        self.store, self.db, self.local, self.now, self.reading = store, store.db, local, now, False
        self.db.executescript(SCHEMA)

    # What is kept
    def _page(self, row: dict) -> dict:
        return {**row, "body": json.loads(row["body"])}

    def all(self) -> list[dict]:
        """Newest first."""
        return [self._page(r) for r in self.store._rows("SELECT * FROM pages ORDER BY last DESC")]

    def one(self, number: int) -> dict | None:
        return next((self._page(r) for r in self.store._rows("SELECT * FROM pages WHERE id=?", number)), None)

    def _save(self, number: int, body: dict, **rest) -> None:
        old = self.one(number)
        if old["body"] and old["body"] != body:
            self.db.execute("INSERT INTO old_pages VALUES (?,?,?)", (number, self.now(), json.dumps(old["body"])))
        new = {"first": old["first"], "last": old["last"], "private": old["private"], **rest}
        self.db.execute("UPDATE pages SET body=?, first=?, last=?, private=? WHERE id=?", (json.dumps(body), new["first"], new["last"], int(new["private"]), number))

    def _belongs(self, message: int, page: int) -> None:
        self.db.execute("INSERT OR REPLACE INTO page_messages VALUES (?,?)", (message, page))

    def _home(self, message: int) -> int | None:
        rows = self.store._rows("SELECT page FROM page_messages WHERE message=?", message)
        return rows[0]["page"] if rows else None

    def forget(self, text: str) -> str | None:
        """ "Forget the talk about the launch" drops its page and every older version. The messages stay in the chat, and make no new page."""
        found = FORGET.fullmatch(text.strip())
        if not found:
            return None
        words = stems(found["topic"])
        gone = [p for p in self.all() if words and words <= self._words(p)]
        for page in gone:
            self.db.execute("DELETE FROM pages WHERE id=?", (page["id"],))
            self.db.execute("DELETE FROM old_pages WHERE page=?", (page["id"],))
            self.db.execute("UPDATE page_messages SET page=0 WHERE page=?", (page["id"],))
        if gone:
            return f"Done. I’ve dropped my notes on {len(gone)} talk{'s' if len(gone) > 1 else ''} about {found['topic']}. The chat itself is still there."
        return None

    @staticmethod
    def entries(page: dict) -> list[dict]:
        return [e for kind in KINDS for e in page["body"].get(kind, [])]

    def _words(self, page: dict) -> set[str]:
        return set().union(*(stems(e["line"]) for e in self.entries(page)), set())

    # Making pages
    async def catch_up(self, busy=lambda: False) -> None:
        """Reads what has gone quiet, one sitting at a time, so that weeks of chat never keep the Mac busy at once. An interrupted one waits."""
        if self.reading:
            return
        since = int(self.store.note("paged") or 0)
        rows = [m for m in self.store.messages_after(since) if m["role"] in ("user", "atom")]
        if not rows or rows[-1]["at"] > self.now() - QUIET:
            return
        self.reading = True
        try:
            used = self.local.used
            while rows and self.local.used == used:  # small talk costs nothing, so go on to the next
                end = next((n for n, (a, b) in enumerate(pairwise(rows), 1) if b["at"] - a["at"] > QUIET), len(rows))
                for talk in await self._talks([m for m in rows[:end] if m["at"] > self.now() - BACK], busy):
                    await self._make(talk, busy)
                self.store.note("paged", str(rows[end - 1]["id"]))
                rows = rows[end:]
        except (BrainError, InterruptedError):
            return
        finally:
            self.reading = False

    def waiting(self) -> bool:
        """Is there anything left to read?"""
        return any(m["role"] == "user" for m in self.store.messages_after(int(self.store.note("paged") or 0)))

    async def _talks(self, rows: list[dict], busy) -> list[dict]:
        """Groups messages by time and subject. Code settles the clear cases, the AI only says "same" or "new"."""
        talks, talk = [], None
        for m in rows:
            if m["role"] == "atom":
                if talk and m["at"] - talk["last"] < QUIET:
                    talk["rows"].append(m)
                    talk["words"] |= set().union(*(stems(line) for line in m["text"].split("\n") if LISTED.match(line)), set())  # "option B" points at these
                continue
            text, home = m["text"], self._home(m["id"])
            if home == 0 or len(text) > 2_000 or PASTED.search(text) or REMOVED in text:
                talk = None
                continue
            if talk and m["at"] - talk["last"] > GAP:
                talk = None
            if home and not (talk and talk["page"] == home):
                talk = next((t for t in talks if t["page"] == home), None) or {"page": home, "rows": []}
            elif talk and not home and not (len(text.split()) <= SHORT or len(stems(text) & talk["words"]) > 1 or await self._same([r["text"] for r in talk["rows"] if r["role"] == "user"], text, busy)):
                talk = None
            if not talk:
                talk = await self._earlier(talks, text, busy) or {"page": None, "rows": []}
            if talk not in talks:
                talks.append(talk)
            talk["rows"].append(m)
            talk["last"], talk["words"] = m["at"], talk.get("words", set()) | stems(text)
        return talks

    async def _earlier(self, talks: list[dict], text: str, busy) -> dict | None:
        """The same matter may have come up earlier today, or weeks ago."""
        words = stems(text)
        for talk in reversed(talks):
            if len(words & talk["words"]) > 1 and await self._same([r["text"] for r in talk["rows"] if r["role"] == "user"], text, busy):
                return talk
        near = sorted((p for p in self.all() if self.now() - p["last"] < OLD and p["id"] not in {t["page"] for t in talks}), key=lambda p: -len(words & self._words(p)))[:1]
        if near and len(words & self._words(near[0])) > 1 and await self._same([e["line"] for e in self.entries(near[0])], text, busy):
            return {"page": near[0]["id"], "rows": [], "words": self._words(near[0])}
        return None

    async def _ask(self, system: str, text: str, key: str, choices: list[str], busy=lambda: False) -> str:
        shape = {"type": "object", "additionalProperties": False, "required": [key], "properties": {key: {"type": "string", "enum": choices}}}
        return str((await answer(self.local, system, text, shape, 30, busy)).get(key) or "")

    async def _same(self, earlier: list[str], text: str, busy) -> bool:
        talk = "\n".join(_clip(line, 250) for line in earlier[-8:])
        return await self._ask(SAME, f"The talk:\n{talk}\n\nThe new message: {_clip(text, 400)}", "it", ["same", "new"], busy) == "same"

    async def _make(self, talk: dict, busy) -> None:
        """Made from all its messages each time. A talk without a real choice in it gets no page."""
        if talk["page"]:
            held = self.store._rows("SELECT m.* FROM messages m JOIN page_messages p ON p.message=m.id WHERE p.page=? ORDER BY m.id", talk["page"])
            new = {m["id"] for m in talk["rows"]}
            talk["rows"] = [m for m in held if m["id"] not in new] + talk["rows"]
        own = [m for m in talk["rows"] if m["role"] == "user"]
        said = " ".join(m["text"] for m in own)
        if not talk["page"] and not (WORTH.search(said) or DOUBT.search(said) or decisions.CHOOSING.search(said) or decisions.MADE.search(said)):
            return
        body = await self.read(talk["rows"], busy)
        if not talk["page"]:
            if not self.substance(body):
                return
            talk["page"] = self.db.execute("INSERT INTO pages (first, last) VALUES (?,?)", (own[0]["at"], own[-1]["at"])).lastrowid
        for m in talk["rows"]:
            self._belongs(m["id"], talk["page"])
        private = any(m["private"] for m in talk["rows"]) or any(looks_private(e["line"]) for kind in body.values() for e in kind)
        self._save(talk["page"], body, first=own[0]["at"], last=max(m["at"] for m in own), private=private)

    @staticmethod
    def substance(body: dict) -> bool:
        """Length says nothing. A choice made, something ruled out, or real options to choose between do."""
        return bool(body.get("decided") or body.get("ruled out") or len(body.get("option", [])) > 1 or body.get("open") and (body.get("option") or body.get("limit")))

    async def read(self, rows: list[dict], busy=lambda: False) -> dict:
        lines = []  # (message, line, whether the owner said it)
        for m in rows:
            own = m["role"] == "user"
            found = _lines(m["text"]) if own else [line for raw in m["text"].split("\n") if LISTED.match(raw) for line in _lines(raw)[:1]][:8]
            lines += [(m, _clip(line, 300), own) for line in found if own or len(line.split()) > 1]
        body: dict[str, list[dict]] = {}
        kinds = {}
        lines = lines[-60:]
        for start in range(0, len(lines), 20):
            part = {n: lines[n - 1] for n in range(start + 1, min(start + 20, len(lines)) + 1)}
            shape = {"type": "object", "additionalProperties": False, "required": [str(n) for n in part], "properties": {str(n): {"type": "string", "enum": KINDS} for n in part}}
            before = "\n".join(f"{'Owner' if own else 'Assistant'}: {line}" for _, line, own in lines[max(0, start - 4):start])
            said = await answer(self.local, SORT, (f"Just before:\n{before}\n\n" if before else "") + "\n".join(f"{n}. {'Owner' if own else 'Assistant'}: {line}" for n, (_, line, own) in part.items()),
                                shape, 40 + 12 * len(part), busy)
            kinds |= {n: said.get(str(n)) for n in part}
        kinds = {n: "open" if k not in KINDS[:-1] and lines[n - 1][2] and DOUBT.search(lines[n - 1][1]) else k for n, k in kinds.items()}  # a doubt said outright needs no AI
        for n, (_, line, own) in enumerate(lines, 1):  # it answers a question that was still open, so it is the choice, whatever the AI calls it
            asked = [lines[q - 1][1] for q, k in kinds.items() if q < n and (k == "open" or lines[q - 1][1].endswith("?")) and lines[q - 1][2]]
            if own and SETS.search(line) and backed("decided", line, own) and not UNSETTLED.search(line) and any(len(stems(line) & stems(q)) > 1 and (NUMBER.search(line) or not HOW_MUCH.search(q)) for q in asked):
                kinds[n] = "decided"
            elif own and GOES.search(line) and kinds.get(n) not in ("back", "ruled out") and backed("decided", line, own) and not UNSETTLED.search(line):
                kinds[n] = "decided"  # "Let's go with the harbour" leaves nothing to read into it
        kinds = {n: k for n, k in kinds.items() if k in KINDS[:-1] and backed(k, lines[n - 1][1], lines[n - 1][2])}
        named = await self._names({n: lines[n - 1][1] for n, k in kinds.items() if k in ("option", "ruled out", "back", "decided")}, busy)
        for n, kind in kinds.items():
            m, line, _ = lines[n - 1]
            entry = {"message": m["id"], "line": line, "at": m["at"]}
            if n in named:
                entry["name"] = named[n]
            if kind in ("problem", "option", "open") and (both := BETWEEN.search(line)):  # two options in one line
                for name in (both["one"], both["two"]):
                    self._add(body, "option", {**entry, "name": re.sub(r"^(?:the|a|an) ", "", name.strip(), flags=re.IGNORECASE)})
                if kind == "option":
                    continue
            if kind == "problem" and body.get(kind):
                continue
            self._add(body, kind, entry)
        return body

    @staticmethod
    def _add(body: dict, kind: str, entry: dict) -> None:
        """What was said last about an option is how it stands."""
        name = entry.get("name", "").lower()
        if kind in ("back", "decided") and name:
            body["ruled out"] = [e for e in body.get("ruled out", []) if e.get("name", "").lower() != name]
        if kind == "back":
            kind = "option"
        if kind == "option" and name and any(e.get("name", "").lower() == name for e in body.get("option", [])):
            return
        if kind == "decided":
            fits = [q for q in body.get("open", []) if NUMBER.search(entry["line"]) or not HOW_MUCH.search(q["line"])]
            about = stems(f"{entry['line']} {entry.get('name', '')}")
            most = max((len(stems(q["line"]) & about) for q in fits), default=0)
            settled = [q for q in fits if len(stems(q["line"]) & about) == most] if most else fits[-1:]
            entry = {**entry, "answers": [q["line"] for q in settled]}
            body["open"] = [q for q in body.get("open", []) if q not in settled]
            body["decided"] = [d for d in body.get("decided", []) if not _same_choice(body, d, entry, d is body["decided"][-1])]
        body.setdefault(kind, []).append(entry)
        for empty in [k for k, v in body.items() if not v]:
            del body[empty]

    async def _names(self, lines: dict[int, str], busy) -> dict[int, str]:
        """A short name for each option, in words from its own line, so that "B" and "the second one" stay one option."""
        if not lines:
            return {}
        one = {"type": "object", "additionalProperties": False, "required": ["name", "same"], "properties": {"name": {"type": "string"}, "same": {"type": ["integer", "null"]}}}
        shape = {"type": "object", "additionalProperties": False, "required": [str(n) for n in lines], "properties": {str(n): one for n in lines}}
        said, names = await answer(self.local, NAME, "\n".join(f"{n}. {line}" for n, line in lines.items()), shape, 40 + 30 * len(lines), busy), {}
        for n, line in lines.items():
            given = said.get(str(n)) if isinstance(said.get(str(n)), dict) else {}
            earlier, name = given.get("same"), " ".join(str(given.get("name") or "").split()).strip(" .:\"“”")
            name = name if len(name.split()) <= 6 and set(_tokens(name)) <= set(_tokens(line)) else ""
            marked = next((old for old in names if self._letters(line) and self._letters(line) == self._letters(lines[old])), None)  # "option B" is option B
            if marked:
                names[n] = names[marked]
            elif isinstance(earlier, int) and earlier in names and earlier < n and (not name or stems(name) & stems(names[earlier]) or not stems(name)):
                names[n] = names[earlier]
            elif name:
                names[n] = next((old for old in names.values() if old.lower() == name.lower()), name)
        return names

    # Picking up the thread
    def _candidate(self, text: str) -> tuple[dict, dict | None, bool] | None:
        """The page this could be about, the option it names, and whether it picks that one."""
        now, words = self.now(), stems(text)
        pages = [p for p in self.all() if GAP < now - p["last"] < OLD]
        # "Option B" is only about an old talk if nothing newer has options of its own.
        newer = any(m["role"] == "atom" and now - m["at"] < GAP and any(map(LISTED.match, m["text"].split("\n"))) for m in self.store.messages_before(self.store.last_id() + 1, 20))
        option = self._option(pages[0], text) if pages and not newer and now - pages[0]["last"] < RECENT else None
        takes = backed("decided", text, True) and not (text.rstrip().endswith("?") or UNSETTLED.search(text) or RULED.search(text) or DOUBT.search(text))
        if option:
            return pages[0], option, takes
        best = max(pages, key=lambda p: (len(words & self._words(p)), p["last"]), default=None)
        if not best:
            return None
        shared = words & self._words(best)
        core = set().union(*(stems(e.get("name", "") or e["line"]) for kind in ("problem", "option", "open") for e in best["body"].get(kind, [])), set())
        if len(shared) < 2 and not (shared & core and len(text.split()) <= 12):
            return None
        option = None if newer else self._option(best, text)
        return best, option, bool(takes and option)

    @staticmethod
    def _letters(text: str) -> set[str]:
        return {(one or two).lower() for one, two in LETTER.findall(text)} - {"i"}

    def _option(self, page: dict, text: str) -> dict | None:
        said, found = set(_tokens(text)), {}
        letters = self._letters(text)
        for e in [*page["body"].get("option", []), *page["body"].get("ruled out", [])]:
            name = e.get("name", "")
            if (self._letters(name) | self._letters(e["line"])) & letters or name and len(name) > 2 and set(_tokens(name)) <= said:
                found.setdefault(name.lower(), e)
        return next(iter(found.values())) if len(found) == 1 else None

    async def pick_up(self, message: dict) -> dict | None:
        """The new message is read against the page before anything is said about the past. Gives `opener`, the line for the owner,
        which may be empty, and `page`."""
        text = message["text"]
        if len(text) > 1_000 or NOT_A_TOPIC.fullmatch(text.strip(" .?!")) or not (found := self._candidate(text)):
            return None
        page, option, takes = found
        if takes:  # "let's go with B" settles it, so nobody repeats why B was ruled out
            old = next((e for e in page["body"].get("ruled out", []) if e.get("name") == option.get("name")), None)
            body = json.loads(json.dumps(page["body"]))
            self._add(body, "decided", {"message": message["id"], "line": _clip(text, 300), "at": self.now(), "name": option.get("name", "")})
            self._save(page["id"], body, last=self.now(), private=page["private"] or message["private"])
            self._belongs(message["id"], page["id"])
            return {"page": self.one(page["id"]), "opener": "", "old": old}
        out = next((e for e in page["body"].get("ruled out", []) if option and e.get("name") == option.get("name")), None)
        lines = "\n".join(f"{kind}: {e['line']}" for kind in KINDS for e in page["body"].get(kind, [])[:4])
        does = "continues" if out and self._letters(text) else ""  # naming a ruled-out option again is clear without an AI
        if not does:
            try:
                does = await asyncio.wait_for(self._ask(BACK_AGAIN, f"The earlier talk:\n{lines}\n\nThe new message: {text}", "it", ["continues", "mentions", "other"]), PATIENCE)
            except (BrainError, TimeoutError):
                return None
        if does != "continues":
            return None
        self._belongs(message["id"], page["id"])
        self.db.execute("UPDATE pages SET last=? WHERE id=?", (self.now(), page["id"]))
        return {"page": page, "opener": f"You’d ruled that one out: “{_clip(out['line'], 160)}”" if out else self.opener(page, text), "old": None}

    @staticmethod
    def left(body: dict) -> list[str]:
        """The names of the options that still stand."""
        out = {e.get("name", "").lower() for e in body.get("ruled out", [])}
        return [e["name"] for e in body.get("option", []) if e.get("name") and e["name"].lower() not in out]

    def opener(self, page: dict, text: str) -> str:
        """Where it stopped and the one open choice, in two sentences at most. Nothing that the new message already says."""
        body, left = page["body"], self.left(page["body"])
        ruled, open_ = [e["name"] for e in body.get("ruled out", []) if e.get("name")], body.get("open", [])
        if body.get("decided"):
            first = f"On {datetime.fromtimestamp(body['decided'][-1]['at']):%A %-d %B} you settled it: “{_clip(body['decided'][-1]['line'], 140)}”"
        elif ruled and 1 < len(left) < 5:
            first = f"We’d narrowed it down to {', '.join(left[:-1])} and {left[-1]}."
        elif ruled and len(left) == 1:
            first = f"We’d ruled out {' and '.join(ruled[-2:])}, which left {left[0]}."
        elif ruled:
            first = f"We’d ruled out {' and '.join(ruled[-2:])}."
        elif 1 < len(left) < 5:
            first = f"We were choosing between {', '.join(left[:-1])} and {left[-1]}."
        else:
            first = ""
        last = open_[-1]["line"] if open_ else ""
        second = f"Still open was your question: “{_clip(last, 160)}”" if last and not stems(last) <= stems(text) else ""
        return " ".join(s for s in (first, second) if s)

    def beside(self, found: dict, cloud: bool) -> str:
        """The page for whichever AI answers. A private one never leaves this Mac."""
        page = found["page"]
        if cloud and page["private"]:
            return ""
        rows = [f"{kind}: \"{e['line']}\"" for kind in KINDS for e in page["body"].get(kind, [])[-5:]]
        note = "\n\n(From an earlier talk about this, every line as it was said:\n" + "\n".join(rows) + "\n"
        if found["opener"]:
            note += f"The owner has just been told: \"{found['opener']}\" So don't repeat it or sum up the earlier talk. Carry on from there with what they ask now."
        elif found["old"]:
            note += f"The owner has now settled it. Go along with that. They once turned this option down: \"{found['old']['line']}\" Name that in one short sentence only if it would still get in the way. Otherwise leave it out."
        else:
            note += "Don't sum this up. Carry on from there."
        return note + " Don't mention this note.)"

    def about(self, topic: str) -> dict | None:
        """For "where was I with the launch?"."""
        words = stems(topic)
        return next((p for p in self.all() if words and words <= self._words(p)), None)
