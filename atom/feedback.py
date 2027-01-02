"""What the owner taught Atom with a tap, kept the same way for every use: what Atom thought, what the owner said, why, and how to undo it.

Code does all the counting. Only a tap is ever a lesson or makes a rule; opening or ignoring something never does.
`use` says what the lesson is about. Email is the first, and each use brings its own reasons.
"""

import json
import time

from .tools import ToolError

SCHEMA = """
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, use TEXT NOT NULL, thing TEXT NOT NULL, guess TEXT NOT NULL, said TEXT NOT NULL,
  about TEXT NOT NULL DEFAULT '{}', before TEXT NOT NULL DEFAULT '{}', undone INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS rules (
  use TEXT NOT NULL, key TEXT NOT NULL, choice TEXT NOT NULL, name TEXT NOT NULL, at REAL NOT NULL,
  looked INTEGER NOT NULL DEFAULT 0, stopped INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (use, key));
"""


class Feedback:
    def __init__(self, store, use: str, now=time.time):
        self.store, self.use, self.now = store, use, now
        store.db.executescript(SCHEMA)

    def add(self, thing: str, guess: str, said: str, about: dict | None = None, before: dict | None = None) -> int:
        """`guess` is what Atom had decided before the owner spoke. `before` is what undoing puts back."""
        return self.store.db.execute("INSERT INTO feedback (at, use, thing, guess, said, about, before) VALUES (?,?,?,?,?,?,?)",
                                     (self.now(), self.use, thing, guess, said, json.dumps(about or {}), json.dumps(before or {}))).lastrowid

    def all(self) -> list[dict]:
        """Oldest first, without what was undone."""
        rows = self.store._rows("SELECT * FROM feedback WHERE use=? AND undone=0 ORDER BY id", self.use)
        return [{**r, "about": json.loads(r["about"]), "before": json.loads(r["before"])} for r in rows]

    def undo(self, one: int) -> dict:
        rows = self.all()
        row = next((r for r in rows if r["id"] == one), None)
        if not row:
            raise ToolError("That was already undone.")
        # Putting back an older state would quietly wipe out what the owner said since.
        same = {row["thing"], row["about"].get("key")} - {"", None}
        if any(r["id"] > one and same & {r["thing"], r["about"].get("key")} for r in rows):
            raise ToolError("You've told me something newer about that one since. Undo that first.")
        self.store.db.execute("UPDATE feedback SET undone=1 WHERE id=?", (one,))
        return row

    # Rules, made only by the owner's yes
    def rules(self) -> dict[str, dict]:
        return {r["key"]: r for r in self.store._rows("SELECT * FROM rules WHERE use=?", self.use)}

    def rule(self, key: str, row: dict | None) -> None:
        """Write this rule, or remove it."""
        self.store.db.execute("DELETE FROM rules WHERE use=? AND key=?", (self.use, key))
        if row:
            self.store.db.execute("INSERT INTO rules (use, key, choice, name, at, looked, stopped) VALUES (?,?,?,?,?,?,?)",
                                  (self.use, key, row["choice"], row["name"], row["at"], row["looked"], row["stopped"]))

    def forget(self, start: str = "") -> None:
        """Everything, or only what was said about things whose name starts like this."""
        self.store.db.execute("DELETE FROM feedback WHERE use=? AND substr(thing, 1, ?)=?", (self.use, len(start), start))
        if not start:
            self.store.db.execute("DELETE FROM rules WHERE use=?", (self.use,))
