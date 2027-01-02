"""Everything Atom keeps, in one SQLite file: messages, tasks, approvals, activity and spending."""

import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .settings import OLD_RUPEES_PER_USD

SCHEMA = """
CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY, at REAL NOT NULL, role TEXT NOT NULL, text TEXT NOT NULL,
  private INTEGER NOT NULL DEFAULT 0, brain TEXT, task TEXT, ack_ms INTEGER, first_ms INTEGER, record TEXT);
CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY, at REAL NOT NULL, goal TEXT NOT NULL, private INTEGER NOT NULL DEFAULT 0,
  plan TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY, at REAL NOT NULL, tool TEXT NOT NULL, args TEXT NOT NULL, rule TEXT NOT NULL,
  level TEXT NOT NULL, preview TEXT NOT NULL, fingerprint TEXT NOT NULL, task TEXT, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS activity (
  id INTEGER PRIMARY KEY, at REAL NOT NULL, action TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS spending (
  id INTEGER PRIMARY KEY, at REAL NOT NULL, month TEXT NOT NULL, model TEXT NOT NULL,
  usd REAL NOT NULL, settled INTEGER NOT NULL DEFAULT 0, tokens_in INTEGER, tokens_out INTEGER, night INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS memories (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
  source TEXT NOT NULL, private INTEGER NOT NULL DEFAULT 0, replaced_by INTEGER);
CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, text TEXT NOT NULL, due REAL, source TEXT NOT NULL,
  private INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'open', reminded INTEGER NOT NULL DEFAULT 0,
  done_at REAL);
CREATE TABLE IF NOT EXISTS night (
  id TEXT PRIMARY KEY, at REAL NOT NULL, goal TEXT NOT NULL, private INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL,
  plan TEXT NOT NULL DEFAULT '{}', now INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '', started REAL, finished REAL, told TEXT);
CREATE TABLE IF NOT EXISTS mail (
  id TEXT PRIMARY KEY, thread TEXT NOT NULL, at REAL NOT NULL, pile TEXT NOT NULL, why TEXT NOT NULL, by TEXT NOT NULL,
  guess TEXT NOT NULL DEFAULT '', guessed_at REAL, did TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS decisions (
  memory INTEGER PRIMARY KEY, why TEXT NOT NULL DEFAULT '', check_at REAL, asked INTEGER NOT NULL DEFAULT 0,
  outcome TEXT NOT NULL DEFAULT '', outcome_at REAL, flip TEXT NOT NULL DEFAULT '', raised REAL);
"""


class OneAtATime(sqlite3.Connection):
    """Lookups run in the background, so writes from different threads must take turns."""

    turn = threading.RLock()

    def execute(self, *args):
        with self.turn:
            return super().execute(*args)


class Store:
    def __init__(self, path: Path):
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        os.chmod(path, 0o600)
        # Nothing is kept ready between lookups: two threads asking the same thing at once would share it, and get each other's rows.
        self.db = sqlite3.connect(path, isolation_level=None, timeout=10, check_same_thread=False, factory=OneAtATime, cached_statements=0)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self._bring_up_to_date()

    def _bring_up_to_date(self) -> None:
        def has(table, column):
            return any(r["name"] == column for r in self._rows(f"PRAGMA table_info({table})"))

        if not has("messages", "record"):
            self.db.execute("ALTER TABLE messages ADD COLUMN record TEXT")
        if not has("spending", "tokens_in"):
            self.db.execute("ALTER TABLE spending ADD COLUMN tokens_in INTEGER")
            self.db.execute("ALTER TABLE spending ADD COLUMN tokens_out INTEGER")
        if not has("spending", "night"):
            self.db.execute("ALTER TABLE spending ADD COLUMN night INTEGER NOT NULL DEFAULT 0")
        if not has("decisions", "flip"):
            self.db.execute("ALTER TABLE decisions ADD COLUMN flip TEXT NOT NULL DEFAULT ''")
        for column in ("key", "kind", "reason", "who", "shape", "ok", "flag", "hint", "note"):  # who an email is from and why it might matter, never its words
            if not has("mail", column):
                self.db.execute(f"ALTER TABLE mail ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
        if not has("mail", "until"):
            self.db.execute("ALTER TABLE mail ADD COLUMN until REAL NOT NULL DEFAULT 0")
        if not has("decisions", "raised"):
            self.db.execute("ALTER TABLE decisions ADD COLUMN raised REAL")
        if has("spending", "cost"):
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("ALTER TABLE spending RENAME COLUMN cost TO usd")
            self.db.execute("UPDATE spending SET usd = usd / ?", (OLD_RUPEES_PER_USD,))
            self.db.execute("COMMIT")

    def _rows(self, sql, *args) -> list[dict]:
        return [dict(r) for r in self.db.execute(sql, args)]

    @contextmanager
    def together(self):
        """All of it or none of it."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    # Stop switch
    @property
    def stopped(self) -> bool:
        return bool(self._rows("SELECT 1 FROM state WHERE key='stopped' AND value='1'"))

    def note(self, key: str, value: str | None = None) -> str | None:
        """Small facts Atom keeps for itself, such as when it last looked at something."""
        if value is not None:
            self.db.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (f"note:{key}", value))
            return value
        rows = self._rows("SELECT value FROM state WHERE key=?", f"note:{key}")
        return rows[0]["value"] if rows else None

    def set_stopped(self, stopped: bool) -> None:
        self.db.execute("INSERT OR REPLACE INTO state VALUES ('stopped', ?)", ("1" if stopped else "0",))
        self.log("stop switch", "on" if stopped else "off", {})

    # Conversation
    def add_message(self, role, text, private=False, brain=None, task=None, ack_ms=None, first_ms=None,
                    record=None) -> int:
        """`role` is user, atom, notice for a reminder or report. AI never sees note, a problem, or kept, what Atom
        now remembers."""
        return self.db.execute(
            "INSERT INTO messages (at, role, text, private, brain, task, ack_ms, first_ms, record) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (time.time(), role, text, int(private), brain, task, ack_ms, first_ms, record),
        ).lastrowid

    def messages(self, limit=60) -> list[dict]:
        """The current chat. Earlier chats stay in the file."""
        return self._rows(
            "SELECT * FROM (SELECT * FROM messages WHERE id > "
            "COALESCE((SELECT CAST(value AS INTEGER) FROM state WHERE key='chat_after'), 0) "
            "ORDER BY id DESC LIMIT ?) ORDER BY id", limit)

    def messages_before(self, message_id: int, limit=40) -> list[dict]:
        """Older ones, from earlier chats too."""
        return self._rows("SELECT * FROM (SELECT * FROM messages WHERE id < ? ORDER BY id DESC LIMIT ?) ORDER BY id", message_id, limit)

    def new_chat(self) -> None:
        self.db.execute("INSERT OR REPLACE INTO state SELECT 'chat_after', COALESCE(MAX(id), 0) FROM messages")

    def last_id(self) -> int:
        return self._rows("SELECT COALESCE(MAX(id), 0) AS id FROM messages")[0]["id"]

    def messages_after(self, message_id: int) -> list[dict]:
        return self._rows("SELECT * FROM messages WHERE id>? ORDER BY id", message_id)

    def message(self, message_id) -> dict | None:
        return next(iter(self._rows("SELECT * FROM messages WHERE id=?", message_id)), None)

    # Tasks
    def add_task(self, goal, private=False) -> str:
        task_id = uuid.uuid4().hex[:12]
        self.db.execute(
            "INSERT INTO tasks (id, at, goal, private, status) VALUES (?,?,?,?,'working')",
            (task_id, time.time(), goal, int(private)),
        )
        return task_id

    def task(self, task_id) -> dict | None:
        rows = self._rows("SELECT * FROM tasks WHERE id=?", task_id)
        return {**rows[0], "plan": json.loads(rows[0]["plan"])} if rows else None

    def set_task(self, task_id, status=None, plan=None) -> None:
        if status:
            self.db.execute("UPDATE tasks SET status=? WHERE id=?", (status, task_id))
        if plan is not None:
            self.db.execute("UPDATE tasks SET plan=? WHERE id=?", (json.dumps(plan), task_id))

    def working_task(self) -> dict | None:
        return next(iter(self._rows("SELECT * FROM tasks WHERE status='working' ORDER BY at DESC LIMIT 1")), None)

    def unfinished_tasks(self) -> list[dict]:
        return self._rows("SELECT * FROM tasks WHERE status IN ('interrupted','waiting') ORDER BY at")

    def interrupt_working_tasks(self) -> None:
        self.db.execute("UPDATE tasks SET status='interrupted' WHERE status='working'")

    # Approvals
    def add_approval(self, tool, args, rule, level, preview, fingerprint, task) -> str:
        encoded = json.dumps(args, sort_keys=True)
        same = self._rows(
            "SELECT id FROM approvals WHERE status='pending' AND tool=? AND args=? AND fingerprint=?",
            tool, encoded, fingerprint,
        )
        if same:
            return same[0]["id"]
        approval_id = uuid.uuid4().hex
        self.db.execute(
            "INSERT INTO approvals VALUES (?,?,?,?,?,?,?,?,?,'pending')",
            (approval_id, time.time(), tool, encoded, rule, level, preview, fingerprint, task),
        )
        return approval_id

    def approval(self, approval_id) -> dict | None:
        rows = self._rows("SELECT * FROM approvals WHERE id=?", approval_id)
        return {**rows[0], "args": json.loads(rows[0]["args"])} if rows else None

    def close_approval(self, approval_id, status) -> bool:
        """Move a pending approval on. Only the first caller gets True."""
        changed = self.db.execute(
            "UPDATE approvals SET status=? WHERE id=? AND status='pending'", (status, approval_id)
        )
        return changed.rowcount == 1

    def pending_approvals(self) -> list[dict]:
        return self._rows("SELECT id, tool, level, preview, task FROM approvals WHERE status='pending' ORDER BY at")

    def track_record(self) -> dict[str, int]:
        """Approvals in a row for each kind of task. A rejection starts the count again."""
        counts: dict[str, int] = {}
        for row in self._rows("SELECT rule, status FROM approvals WHERE status IN ('approved','rejected') ORDER BY at"):
            counts[row["rule"]] = counts.get(row["rule"], 0) + 1 if row["status"] == "approved" else 0
        return counts

    # Activity log
    def log(self, action, status, detail) -> int:
        return self.db.execute(
            "INSERT INTO activity (at, action, status, detail) VALUES (?,?,?,?)",
            (time.time(), action, status, json.dumps(detail)),
        ).lastrowid

    def finish_log(self, log_id, status, detail) -> None:
        self.db.execute("UPDATE activity SET status=?, detail=? WHERE id=?", (status, json.dumps(detail), log_id))

    def activity(self, limit=100) -> list[dict]:
        return self._rows("SELECT * FROM activity ORDER BY id DESC LIMIT ?", limit)

    def close_interrupted_actions(self) -> int:
        """After a crash, an action that started may or may not have happened. Say so; never repeat it."""
        return self.db.execute("UPDATE activity SET status='unknown' WHERE status='started'").rowcount
