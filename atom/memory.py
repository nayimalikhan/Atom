"""What Atom remembers about its owner, and the owner's open list. Both can be seen, corrected and deleted."""

import re
import time
from datetime import datetime

from .privacy import hide_secrets, looks_private
from .store import Store
from .tools import Tool, ToolError

LONGEST = 500
COMMON = {"what", "when", "which", "that", "thi", "have", "with", "from", "like", "want", "about", "need", "make", "your", "shoul", "would",
          "could", "there", "they", "them", "some", "will", "does", "been", "where", "please", "pleas", "owner", "prefe", "file", "save"}


def when(text: str) -> float | None:
    """A local time such as 2026-12-31 17:00, or a day on its own, which means 9 in the morning."""
    if not text.strip():
        return None
    try:
        moment = datetime.fromisoformat(text.strip())
    except ValueError as e:
        raise ToolError("Give the time as YYYY-MM-DD HH:MM.") from e
    if len(text.strip()) <= 10:
        moment = moment.replace(hour=9)
    return moment.timestamp()


def told(moment: float) -> str:
    return datetime.fromtimestamp(moment).strftime("%a %d %b %Y, %H:%M")


def number(text: str) -> int:
    digits = text.strip().lstrip("#")
    if not digits.isdigit():
        raise ToolError("I need its number from the list.")
    return int(digits)


def stems(text: str) -> set[str]:
    """The words that carry meaning, cut short, so "seat" also finds "seats"."""
    return {w[:5].rstrip("s") for w in re.findall(r"[a-z]{4,}", text.lower())} - COMMON


class Memory:
    map = None  # how the notes belong together, once attached
    portrait = None  # the summary of the owner, once attached
    sure = None  # how sure Atom is of each note, and what it isn't sure of yet, once attached
    mind = None  # Claude's help with understanding them, once attached
    diary = None  # why the owner decided things and how it went, once attached

    def __init__(self, store: Store):
        self.db = store.db

    def _rows(self, sql, *args) -> list[dict]:
        return [dict(r) for r in self.db.execute(sql, args)]

    # Memories
    def all(self) -> list[dict]:
        return self._rows("SELECT * FROM memories WHERE replaced_by IS NULL ORDER BY id DESC")

    def one(self, memory_id: int) -> dict:
        rows = self._rows("SELECT * FROM memories WHERE id=? AND replaced_by IS NULL", memory_id)
        if not rows:
            raise ToolError("I have no memory with that number.")
        return rows[0]

    def add(self, text: str, kind: str, source: str, replaces: int | None = None, private: bool = False) -> int:
        text = " ".join(text.split())
        if not text or len(text) > LONGEST:
            raise ToolError("A memory must be one short note.")
        if hide_secrets(text) != text:
            raise ToolError("I never store passwords, PINs, card numbers or keys.")
        old = self.one(replaces) if replaces else None
        for row in self.all():
            if row["text"].lower() == text.lower():
                return row["id"]
        new = self.db.execute(
            "INSERT INTO memories (at, kind, text, source, private) VALUES (?,?,?,?,?)",
            (time.time(), kind, text, source, int(private or looks_private(text) or bool(old and old["private"]))),
        ).lastrowid
        if old:
            self.db.execute("UPDATE memories SET replaced_by=? WHERE id=?", (new, old["id"]))
            self.db.execute("UPDATE decisions SET memory=? WHERE memory=?", (new, old["id"]))
        return new

    def forget(self, memory_id: int) -> None:
        """Really gone, with every older version of it."""
        ids = [self.one(memory_id)["id"]]
        while ids:
            current = ids.pop()
            ids += [r["id"] for r in self._rows("SELECT id FROM memories WHERE replaced_by=?", current)]
            self.db.execute("DELETE FROM memories WHERE id=?", (current,))
            self.db.execute("DELETE FROM decisions WHERE memory=?", (current,))
            if self.sure:
                self.db.execute("DELETE FROM known WHERE memory=?", (current,))
            if self.mind:
                self.mind.forgot(current)

    def relevant(self, asked: str, room: int, cloud: bool) -> list[dict]:
        """Everything if it fits. Otherwise habits first, then what the question is about, then the newest."""
        direct, beside = self.map.near(asked) if self.map else (set(), set())
        words = set(re.findall(r"\w{4,}", asked.lower()))
        rows = [r for r in self.all() if not (cloud and r["private"])]
        rows.sort(key=lambda r: (r["kind"] == "habit", 4 * (r["id"] in direct) + 2 * (r["id"] in beside) + len(words & set(re.findall(r"\w{4,}", r["text"].lower()))), r["id"]),
                  reverse=True)
        kept = []
        for row in rows:
            room -= len(row["text"]) + 8
            if room < 0:
                break
            kept.append(row)
        return kept

    def about(self, asked: str, cloud: bool) -> list[str]:
        """The few memories the question touches: about the things it names, sharing a word with it, or one step along the map."""
        direct, beside = self.map.near(asked) if self.map else (set(), set())
        rows = [r for r in self.all() if r["kind"] != "decision" and not (cloud and r["private"])]  # the diary tells those, in full
        groups = [[r for r in rows if r["id"] in direct], [r for r in rows if stems(asked) & stems(r["text"])], [r for r in rows if r["id"] in beside]]
        return list(dict.fromkeys(r["text"] for group in groups for r in group))[:6]

    # The open list
    def items(self, cloud: bool = False) -> list[dict]:
        rows = self._rows("SELECT * FROM items WHERE status='open' ORDER BY due IS NULL, due, id")
        return [r for r in rows if not (cloud and r["private"])]

    def add_item(self, text: str, due: float | None, source: str, private: bool = False) -> int:
        text = hide_secrets(" ".join(text.split()))
        if not text or len(text) > LONGEST:
            raise ToolError("An item must be one short line.")
        return self.db.execute(
            "INSERT INTO items (at, text, due, source, private) VALUES (?,?,?,?,?)",
            (time.time(), text, due, source, int(private or looks_private(text))),
        ).lastrowid

    def item(self, item_id: int) -> dict:
        rows = self._rows("SELECT * FROM items WHERE id=? AND status='open'", item_id)
        if not rows:
            raise ToolError("There is no open item with that number.")
        return rows[0]

    def finish(self, item_id: int) -> str:
        text = self.item(item_id)["text"]
        self.db.execute("UPDATE items SET status='done', done_at=? WHERE id=?", (time.time(), item_id))
        return text

    def drop_item(self, item_id: int) -> None:
        """Off the list without being done."""
        self.item(item_id)
        self.db.execute("DELETE FROM items WHERE id=?", (item_id,))

    def reword(self, item_id: int, text: str) -> None:
        text = hide_secrets(" ".join(text.split()))
        if not text or len(text) > LONGEST:
            raise ToolError("An item must be one short line.")
        private = self.item(item_id)["private"] or looks_private(text)
        self.db.execute("UPDATE items SET text=?, private=? WHERE id=?", (text, int(private), item_id))

    def finished_since(self, moment: float) -> list[dict]:
        return self._rows("SELECT * FROM items WHERE status='done' AND done_at>=? ORDER BY done_at", moment)

    def due(self, now: float) -> list[dict]:
        return self._rows("SELECT * FROM items WHERE status='open' AND due<=? AND reminded=0 ORDER BY due", now)

    def later(self, item_id: int, moment: float) -> None:
        self.item(item_id)
        self.db.execute("UPDATE items SET due=?, reminded=0 WHERE id=?", (moment, item_id))

    def next_due(self) -> float | None:
        return self._rows("SELECT MIN(due) AS at FROM items WHERE status='open' AND reminded=0")[0]["at"]

    def reminded(self, item_id: int) -> None:
        self.db.execute("UPDATE items SET reminded=1 WHERE id=?", (item_id,))

    def as_context(self, asked: str, cloud: bool) -> str:
        """What the AI is given at the start of each request."""
        known = self.relevant(asked, 8_000 if cloud else 2_500, cloud)
        if self.diary:
            pages = {d["id"]: self.diary.line(d) for d in self.diary.all(cloud)}
            known = [{**r, "text": f"Decided on {pages[r['id']]}"} if r["id"] in pages else r for r in known]
        items = self.items(cloud)[:25]
        parts = []
        direct, beside = self.map.near(asked) if self.map else (set(), set())
        close = [r for r in known if r["kind"] == "habit" or r["id"] in direct | beside or stems(asked) & stems(r["text"])]
        for title, rows in (
            ("What you remember about the owner that may bear on this, sometimes in their own words, where \"I\" is the owner (the numbers are only for your tools; if two notes disagree, the higher number is newer and right):", close),
            (("Other things you remember. Most have nothing to do with this message. Use one only if the answer would be wrong or worse without it, "
             "and never mention one just because you know it:"), [r for r in known if r not in close])):
            if rows:
                parts.append(title + "\n" + "\n".join(f"#{r['id']} {'Habit the owner agreed to: ' if r['kind'] == 'habit' else ''}{r['text']}" for r in rows))
        if items:
            parts.append("The owner's open list:\n" + "\n".join(
                f"#{r['id']} {r['text']}" + (f" (due {told(r['due'])})" if r["due"] else "") for r in items))
        return "\n\n".join(parts)


def memory_tools(memory: Memory) -> list[Tool]:
    def kind(args: dict) -> str:
        return "habit" if args["kind"].strip().lower().startswith("habit") else "fact"

    def remember(args: dict) -> str:
        old = number(args["replaces"]) if args["replaces"].strip() else None
        new = memory.add(args["text"], kind(args), "Told to Atom in chat", old)
        return f"Remembered as #{new}: {memory.one(new)['text']}"

    def add_item(args: dict) -> str:
        due = when(args["due"])
        new = memory.add_item(args["text"], due, "Added in chat")
        return f"Added #{new} to the open list: {args['text']}" + (f", with a reminder on {told(due)}" if due else "")

    def saved(out: str) -> int:
        return int(re.search(r"#(\d+)", out)[1])

    def gone(args: dict) -> bool:
        return not any(r["id"] == number(args["number"]) for r in memory.all())

    return [
        Tool("remember",
             "Remember something lasting about the owner: a preference, decision, person or correction. Use it when they "
             "ask you to remember something or tell you something that will matter later.",
             {"text": "One short, complete sentence", "kind": "fact, or habit if it changes how you should behave",
              "replaces": "The number of the memory this corrects, or empty"},
             rule=lambda a: "memory.habits" if kind(a) == "habit" else "memory.facts", run=remember,
             check=lambda a, out: memory.one(saved(out)) is not None,
             preview=lambda a: f"Change how I behave.\n\nFrom now on: {a['text']}" if kind(a) == "habit"
             else f"Remember this.\n\n{a['text']}"),
        Tool("forget", "Delete one memory for good.", {"number": "Its number"}, rule=lambda a: "memory.forget",
             run=lambda a: memory.forget(number(a["number"])) or f"Forgot #{number(a['number'])}",
             check=lambda a, out: gone(a), preview=lambda a: f"Forget this.\n\n{memory.one(number(a['number']))['text']}",
             fingerprint=lambda a: memory.one(number(a["number"]))["text"]),
        Tool("add_to_list", "Put something on the owner's open list, with a reminder if there is a time.",
             {"text": "What needs doing, in one line", "due": "When to remind, as YYYY-MM-DD HH:MM local time, or empty"},
             rule=lambda a: "list.change", run=add_item, check=lambda a, out: memory.item(saved(out)) is not None,
             preview=lambda a: f"Add this to your open list.\n\n{a['text']}"),
        Tool("finish_item", "Tick something off the owner's open list.", {"number": "Its number on the list"},
             rule=lambda a: "list.change", run=lambda a: f"Finished: {memory.finish(number(a['number']))}",
             check=lambda a, out: all(r["id"] != number(a["number"]) for r in memory.items()),
             preview=lambda a: f"Tick this off your list.\n\n{memory.item(number(a['number']))['text']}"),
    ]
