"""The owner's day for Atom's home screen: what needs them, what is on today, and what Atom is doing.

Put together by code from what Atom already knows, so opening the window costs no AI and invents nothing.
"""

import json
import threading
import time
from datetime import datetime, timedelta

from .tools import ToolError

FRESH = 300  # seconds before the calendar is read again
NUMBERS = ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine")


def clock(at: float) -> str:
    return datetime.fromtimestamp(at).strftime("%H:%M")


def when(at: float, now: datetime) -> str:
    day = datetime.fromtimestamp(at)
    if day.date() == now.date():
        return f"today at {clock(at)}"
    return f"{day:%a} {day.day} {day:%b} at {clock(at)}"


def brief(needs: int, rows: list[dict], now: float, emails: int = 0) -> str:
    """The day in a line or two."""
    parts = []
    if needs:
        count = NUMBERS[needs] if needs < len(NUMBERS) else str(needs)
        parts.append(f"{count} thing{'s' if needs > 1 else ''} need{'' if needs > 1 else 's'} you.")
    if emails:
        parts.append(f"{NUMBERS[emails] if emails < len(NUMBERS) else emails} email{'s seem' if emails > 1 else ' seems'} to need you.")
    if late := [r for r in rows if r["kind"] == "late"]:
        parts.append(f"“{late[0]['title']}” is late." if len(late) == 1 else f"{len(late)} things on your list are late.")
    ahead = [r for r in rows if r["kind"] in ("event", "todo") and not r["whole"] and r["at"] > now]
    if ahead:
        parts.append(f"Next is “{ahead[0]['title']}” at {clock(ahead[0]['at'])}.")
    return " ".join(parts) or "Nothing needs you right now."


class Day:
    def __init__(self, links, now=lambda: datetime.now().astimezone()):
        self.links, self.now = links, now
        self.store, self.memory = links.atom.store, links.atom.memory
        self._events: list[dict] = []
        self._read, self._day, self._trouble = 0.0, "", ""
        self._turn = threading.Lock()

    # The calendar is read in the background, so the window never waits for the internet.
    def _read_calendar(self, midnight: datetime) -> None:
        try:
            self._events = self.links.diary.between(midnight, midnight + timedelta(days=1))
            self._trouble = ""
        except ToolError as e:
            self._trouble = str(e)
        except Exception:  # noqa: BLE001 - an odd answer from Google must not empty the home screen
            self._trouble = "I couldn't read your calendar."
        finally:
            self._read = time.monotonic()
            self._turn.release()

    def _calendar(self, midnight: datetime, again: bool) -> bool:
        """True while a first reading of this day is still on its way."""
        if not self.links.diary.ready:
            self._events, self._trouble, self._day = [], "", ""
            return False
        day = midnight.date().isoformat()
        if day != self._day:
            self._events, self._day, self._read = [], day, 0.0
        old = not self._read or again or time.monotonic() - self._read > FRESH
        if old and not self.store.stopped and self._turn.acquire(blocking=False):
            threading.Thread(target=self._read_calendar, args=(midnight,), daemon=True).start()
        return self._turn.locked()

    def _question(self, opened: bool) -> dict | None:
        questions = self.links.atom.questions
        return (questions.opened if opened else questions.today)(self.links.watch.day)

    def look(self, needs: int = 0, running: bool = False, again: bool = False, opened: bool = False) -> dict:
        now = self.now()
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        reading = self._calendar(midnight, again)
        rows, undated = self._rows(now, midnight)
        mail = self.links.inbox.piles()
        mail |= {"rest": self.links.inbox.rest(mail), "trouble": self.store.note("trouble:mail") or ""}
        return {"brief": brief(needs, rows, now.timestamp(), len(mail["needs"])), "mail": mail, "now": now.timestamp(), "rows": rows, "undated": undated,
                "calendar": self.links.diary.ready, "reading": reading, "trouble": self._trouble, "question": self._question(opened), "doing": self._doing(now, running)}

    def _rows(self, now: datetime, midnight: datetime) -> tuple[list[dict], int]:
        begin, end = midnight.timestamp(), (midnight + timedelta(days=1)).timestamp()

        def row(at, title, kind, note="", whole=False, item=None):
            return {"at": at, "title": title, "kind": kind, "note": note, "whole": whole, "item": item}

        rows = [row(e["start"].timestamp(), e["title"], "event", " · ".join(filter(None, [e["place"], " and ".join(e.get("sides", []))])), e["whole"] or e["start"].timestamp() < begin)
                for e in self._events]
        items = self.memory.items()
        for i in items:
            if i["due"] and i["due"] < end:
                late = i["due"] < now.timestamp()
                note = f"late since {datetime.fromtimestamp(i['due']).day} {datetime.fromtimestamp(i['due']):%b}" if i["due"] < begin else "late" if late else "from your list"
                rows.append(row(i["due"], i["text"], "late" if late else "todo", note, item=i["id"]))
        rows += [row(i["done_at"], i["text"], "done", "done") for i in self.memory.finished_since(begin)]
        evening = self.links.settings["reports"]["evening"]
        if evening and self.store.note("evening") != self.links.watch.day:
            hour, minute = map(int, evening.split(":"))
            rows.append(row(midnight.replace(hour=hour, minute=minute).timestamp(), "Your evening summary", "atom"))
        rows.sort(key=lambda r: (not r["whole"], r["at"]))
        return rows, sum(not i["due"] for i in items)

    def _doing(self, now: datetime, running: bool) -> list[dict]:
        """Only work that is really switched on or really running."""
        links, note = self.links, self.store.note
        out = []

        def line(title, text, state="ok"):
            out.append({"title": title, "note": text, "state": state})

        if running and (task := self.store.working_task()):
            line(task["goal"][:200], "Working on it now.", "working")
        if night := links.atom.night.doing():
            line(*night, "working")
        if self.store.stopped:
            line("Everything is stopped", "Nothing runs until you turn Atom back on.", "trouble")
            return out
        if links.flows.ready:
            seen = json.loads(note("n8n-today") or "{}")
            if trouble := note("trouble:n8n"):
                line("Watching your n8n workflows", trouble, "trouble")
            elif seen.get("day") == now.date().isoformat():
                ran, failed = seen["ran"], seen["failed"]
                text = f"{ran}{' or more' if seen['full'] else ''} run{'' if ran == 1 else 's'} today, {failed or 'none'} failed. Checked at {clock(seen['at'])}."
                broken = seen.get("broken", [])
                if broken:
                    names = ", ".join(f"“{n}”" for n in broken[:3]) + (f" and {len(broken) - 3} more" if len(broken) > 3 else "")
                    text = f"The last run failed for {names}. {text}"
                line("Watching your n8n workflows", text, "trouble" if broken else "ok")
            else:
                line("Watching your n8n workflows", "I look every five minutes.")
        if links.mail.ready:
            seen = links.inbox.checked
            line("Reading your email, and nothing more than reading", note("trouble:mail") or (f"I look every ten minutes. Last at {clock(seen)}." if seen else "My first look is on its way."),
                 "trouble" if note("trouble:mail") else "ok")
            line("Watching for security emails from Google", note("trouble:security") or "I look every ten minutes.",
                 "trouble" if note("trouble:security") else "ok")
        ahead = [i for i in self.memory.items() if i["due"] and i["due"] > now.timestamp()]
        if ahead:
            line(f"Keeping {len(ahead)} reminder{'s' if len(ahead) > 1 else ''} for you", f"Next is “{ahead[0]['text']}”, {when(ahead[0]['due'], now)}.")
        if links.settings["backup"]["folder"]:
            line("Backing up every night", note("trouble:backup") or f"The last one was on {note('backup') or 'no night yet'}.",
                 "trouble" if note("trouble:backup") else "ok")
        return out
