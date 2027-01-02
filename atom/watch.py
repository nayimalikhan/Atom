"""What Atom does without being asked: reminders, the morning and evening reports, alerts and backups.

All of it is put together by code, not by an AI, so it costs nothing, invents nothing and can take no orders
from an email. It speaks up at most a few times a day, and stays silent at night unless it is an emergency.
"""

import asyncio
import json
import subprocess
import sys
import time
from contextlib import suppress
from datetime import datetime, timedelta
from itertools import pairwise
from pathlib import Path
from statistics import median

from . import backup
from .memory import told
from .night import memory_pressure
from .phone import ON_THE_MAC
from .privacy import looks_private
from .promises import waiting
from .tools import ToolError

OWN = "\u2063"  # ends a line that stays on this Mac. It can't be seen
SETTLE = 900  # seconds after Atom opens before any work nobody asked for
WHILE = 3600  # seconds quiet work may go on after it started with memory to spare
DAY_BEGINS = 4  # a late night still belongs to the day before


def notify(text: str, item: int | None = None) -> None:
    """A Mac notification when Atom runs without its app, which shows better ones itself. The words are passed as data, never as script."""
    if sys.platform == "darwin":
        script = 'on run argv\ndisplay notification (item 1 of argv) with title "Atom"\nend run'
        with suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(["osascript", "-e", script, text[:200]], capture_output=True, timeout=10, check=False)


def _own(row: dict, line: str) -> str:
    return line + OWN if row["private"] else line


class Watch:
    def __init__(self, atom, phone, mail, diary, channels, flows, now=datetime.now, notify=notify):
        self.atom, self.phone, self.now, self.notify = atom, phone, now, notify
        self.mail, self.diary, self.channels, self.flows = mail, diary, channels, flows
        self.settings, self.store, self.memory = atom.settings, atom.store, atom.memory
        self.inbox = mail.inbox
        self._last: dict[str, float] = {}
        self._opened, self.pressure, self._began = time.time(), memory_pressure, 0.0
        self._reporting = asyncio.Lock()

    @property
    def day(self) -> str:
        return (self.now() - timedelta(hours=DAY_BEGINS)).strftime("%Y-%m-%d")

    @property
    def quiet(self) -> bool:
        begin, end = self.settings["reports"]["quiet"]
        return begin <= self.now().hour < end

    async def run(self) -> None:
        while True:
            await self.tick()
            due = self.memory.next_due()
            wait = due - self.now().timestamp() if due else 20
            await asyncio.sleep(wait if 0 < wait < 20 else 20)  # a reminder comes on time

    async def tick(self) -> None:
        if self.store.stopped:
            return
        for name, minutes, job in (("reminders", 0, self.reminders), ("n8n", 5, self.look_at_flows),
                                   ("security", 10, self.look_at_security), ("mail", 10, self.look_at_mail), ("evening", 0, self.evening),
                                   ("backup", 30, self.back_up), ("learn", 0, self.keep_what_was_said), ("map", 1, self.file_memories), ("sort", 1, self.sort_mail),
                                   ("look back", 5, self.look_back)):
            now = self.now().timestamp()
            if now - self._last.get(name, 0) < minutes * 60:
                continue
            self._last[name] = now
            try:
                await job()
            except ToolError as e:
                self.store.note(f"trouble:{name}", str(e))
            except Exception as e:  # noqa: BLE001 - one broken watcher must never silence the others
                self.store.log(name, "failed", {"why": type(e).__name__})
            else:
                self.store.note(f"trouble:{name}", "")

    def look_again(self, *names: str) -> None:
        """Something was just connected or changed, so don't wait for the next round."""
        for name in names:
            self._last.pop(name, None)

    # Speaking up
    async def tell(self, text: str, private: bool = False, item: int | None = None) -> None:
        lines = text.split("\n")
        open_ = [line for line in lines if not line.endswith(OWN)]
        hidden, text, outside = len(lines) - len(open_), text.replace(OWN, ""), "\n".join(open_)
        if hidden:  # a report goes out without its private lines. The window has them all
            outside += f"\n\n{hidden} private thing{'s are' if hidden > 1 else ' is'} in Atom on your Mac."
        private = private or looks_private(outside)
        self.store.add_message("notice", text, private or bool(hidden))
        await asyncio.to_thread(self.notify, "Something private is waiting in Atom." if private else outside, None if private else item)
        with suppress(ToolError):  # it is in the window either way
            await self.phone.send(ON_THE_MAC if private else outside)

    async def alert(self, text: str, emergency: bool = False) -> None:
        """Interrupt the owner, or keep it for the next report at night and after too many in one day."""
        count = int(self.store.note(f"alerts:{self.day}") or 0)
        if not emergency and (self.quiet or count >= self.settings["reports"]["interruptions"]):
            self.hold(text)
            return
        self.store.note(f"alerts:{self.day}", str(count + 1))
        await self.tell(text)

    def hold(self, text: str) -> None:
        """Keep it for the next report."""
        self.store.note("held", json.dumps([*self._held(), text][-30:]))

    def _held(self) -> list[str]:
        return json.loads(self.store.note("held") or "[]")

    # Watching
    async def reminders(self) -> None:
        if self.quiet:
            return
        due = self.memory.due(self.now().timestamp())
        reminders = [i for i in due if not waiting(i)]
        for item in reminders:
            self.memory.reminded(item["id"])  # first, so a crash can't repeat it
            await self.tell(f"Reminder: {item['text']}", bool(item["private"]), item["id"])
            self.atom.promises.asked([item] if len(reminders) == 1 else [])
        # The owner didn't ask for these, so they count as an interruption and wait for tomorrow after too many.
        count = int(self.store.note(f"alerts:{self.day}") or 0)
        promised = [i for i in due if waiting(i)]
        if promised and count < self.settings["reports"]["interruptions"]:
            self.store.note(f"alerts:{self.day}", str(count + 1))
            for item in promised:
                self.memory.reminded(item["id"])
            await self.tell(self.atom.promises.ask(promised), any(i["private"] for i in promised), promised[0]["id"] if len(promised) == 1 else None)
            self.atom.promises.asked(promised)

    async def keep_what_was_said(self) -> None:
        """Right after a chat, or after a restart if Atom was quit too soon."""
        if not self.atom.jobs:
            await self.atom.learn.catch_up(lambda: bool(self.atom.jobs))

    async def file_memories(self) -> None:
        """New notes go on the map soon after a chat, while the AI on this Mac is still loaded. It is never woken just for this.
        Claude's part needs no AI on this Mac."""
        if time.time() - self.atom.local.used < 300 and not self.atom.jobs:
            await self.atom.sort_memories()
        elif self.atom.mind.due() and not self.atom.jobs and not self.atom.store.stopped:
            await self.atom.mind.catch_up(lambda: bool(self.atom.jobs) or self.atom.store.stopped, wake=False)

    async def look_back(self) -> None:
        """Once a talk is over. Nobody asked for this and it may wake the AI on this Mac, so only on the charger, with memory to spare and never soon after Atom opens."""
        night = self.atom.night
        if time.time() - self._opened < SETTLE or self.atom.jobs or night.doing():
            return
        if not await asyncio.to_thread(night.power):
            return
        level = await asyncio.to_thread(self.pressure)
        if level < 2:
            self._began = time.time()
        if level < 2 or level < 4 and time.time() - self._began < WHILE:  # the AI itself takes memory, and that alone must not stop what it was woken for
            await self.atom.look_back()

    async def look_at_mail(self) -> None:
        """Code only. New email never interrupts the owner."""
        if self.mail.ready:
            await asyncio.to_thread(self.inbox.look)

    async def sort_mail(self) -> None:
        """A closer look at email from people, under the same rule as the map: only while the AI on this Mac is awake anyway."""
        if self.mail.ready and time.time() - self.atom.local.used < 300 and not self.atom.jobs:
            await self.inbox.think(lambda: bool(self.atom.jobs) or self.store.stopped)

    async def look_at_flows(self) -> None:
        if not self.flows.ready:
            return
        names, runs = await asyncio.to_thread(lambda: (self.flows.workflows(), self.flows.runs(limit=250)))
        today = [r for r in runs if r["at"] and r["workflow"] in names and r["at"].date() == self.now().date()]
        self.store.note("n8n-today", json.dumps({
            "day": self.now().date().isoformat(), "ran": len(today), "full": len(today) == 250, "at": self.now().timestamp(),
            "failed": sum(r["status"] in ("error", "crashed") for r in today), "broken": self._broken(names, runs), "active": len(names)}))
        await self._new_failures(names, runs)
        await self._gone_silent(names, runs)

    @staticmethod
    def _broken(names: dict, runs: list[dict]) -> list[str]:
        """Workflows whose last finished run failed, so a failure that a later run put right isn't shown as trouble."""
        last: dict[str, dict] = {}
        for run in sorted((r for r in runs if r["at"] and r["status"] in ("success", "error", "crashed")), key=lambda r: r["at"], reverse=True):
            last.setdefault(run["workflow"], run)
        return [names[one] for one, run in last.items() if one in names and run["status"] != "success"]

    async def _new_failures(self, names: dict, runs: list[dict]) -> None:
        failed = [r for r in runs if r["status"] in ("error", "crashed") and r["workflow"] in names]
        seen = self.store.note("n8n-failures")
        self.store.note("n8n-failures", json.dumps([r["id"] for r in failed]))
        if seen is None:
            return  # just connected, so old failures aren't news
        fresh = {}
        for run in failed:
            if run["id"] not in json.loads(seen):
                fresh.setdefault(run["workflow"], []).append(run)
        for one, group in fresh.items():
            why = await asyncio.to_thread(self.flows.failure, group[0]["id"])
            times = f" {len(group)} times" if len(group) > 1 else ""
            await self.alert(f"“{names[one]}” failed{times} in n8n, at the step “{why['step']}”. n8n says: {why['why'][:300]}\n"
                             "Ask me about it and I'll help you find the fix.")

    async def _gone_silent(self, names: dict, runs: list[dict]) -> None:
        """A workflow with a steady rhythm that has missed its last two turns."""
        history: dict[str, list[datetime]] = {}
        for run in runs:
            if run["at"]:
                history.setdefault(run["workflow"], []).append(run["at"])
        for one, times in history.items():
            if one not in names or len(times) < 4:
                continue
            times.sort()
            gaps = [(b - a).total_seconds() for a, b in pairwise(times)]
            usual = median(gaps)
            steady = usual > 600 and max(gaps) < usual * 2
            late = self.now().timestamp() - times[-1].timestamp() > usual * 2 + 1800
            if steady and late and self.store.note(f"silent:{one}") != times[-1].isoformat():
                self.store.note(f"silent:{one}", times[-1].isoformat())
                await self.alert(f"“{names[one]}” has gone quiet. It last ran on {told(times[-1].timestamp())}, "
                                 "and it usually runs more often than that.")

    async def look_at_security(self) -> None:
        if not self.mail.ready:
            return
        rows = await asyncio.to_thread(self.mail.search, "from:no-reply@accounts.google.com newer_than:1d subject:security", 5)
        seen = json.loads(self.store.note("security-seen") or "[]")
        for row in rows:
            if row["id"] not in seen and row["from"].rstrip(">").endswith("no-reply@accounts.google.com"):
                seen.append(row["id"])
                self.store.note("security-seen", json.dumps(seen[-50:]))
                await self.alert(f"Google sent a security email: “{row['subject']}”. Open Gmail yourself to read it, "
                                 "and don't use links from messages.", emergency=True)

    # Reports
    async def first_contact(self) -> None:
        """The first time the owner uses Atom each day."""
        async with self._reporting:
            if not self.settings["reports"]["morning"] or self.store.stopped or self.store.note("morning") == self.day:
                return
            self.store.note("morning", self.day)
            if self.now().hour >= 18 or self.now().hour < DAY_BEGINS:
                return
            if parts := await self._parts(morning=True):
                await self.tell("Here is your day.\n\n" + "\n\n".join(parts))

    async def evening(self) -> None:
        at = self.settings["reports"]["evening"]
        now = self.now()
        if not at or self.store.note("evening") == self.day or now.strftime("%H:%M") < at:
            return
        self.store.note("evening", self.day)
        if parts := await self._parts(morning=False):
            await self.tell("Here is how today went.\n\n" + "\n\n".join(parts))

    async def _parts(self, morning: bool) -> list[str]:
        jobs = [self._calendar, self._mail, self._videos, self._n8n] if morning else [self._done, self._videos, self._n8n, self._calendar]

        async def one(job):
            try:
                return await asyncio.to_thread(job, morning)
            except ToolError as e:
                return f"**{job.__name__.strip('_').capitalize()}**\n- I couldn't check. {e}"

        parts = await asyncio.gather(*map(one, jobs))
        parts = [*parts, self._list(morning), self._waiting()]
        if held := self._held():
            self.store.note("held", "[]")
            parts.append(self._block("What I kept for now", held))
        return [p for p in parts if p]

    @staticmethod
    def _block(title: str, rows: list[str]) -> str:
        return f"**{title}**\n" + "\n".join("- " + r.replace("\n", " ") for r in rows) if rows else ""

    def _calendar(self, morning: bool) -> str:
        if not self.diary.ready:
            return ""
        begin = self.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=0 if morning else 1)
        events = self.diary.between(begin, begin + timedelta(days=1))
        rows = [self.diary.line(e) for e in events] or ["Nothing is planned."]
        rows += [f"“{a['title']}” and “{b['title']}” overlap." for a, b in self.diary.clashes(events)]
        return self._block("Today's calendar" if morning else "Tomorrow", rows)

    def _mail(self, morning: bool) -> str:
        if not self.mail.ready:
            return ""
        piles = self.inbox.fresh()

        def lines(name):
            rows = piles[name]
            return [f"{r['from']}: {r['subject']}{f" [{r['side']}]" if r['side'] else ''}{OWN}" for r in rows[:6]] + ([f"And {len(rows) - 6} more."] if len(rows) > 6 else [])

        parts = [self._block("Email that seems to need you", lines("needs") or ["I found none I’m sure of."]), self._block("Email I’m not sure about", lines("unsure")),
                 self.inbox.rest(piles)]
        return "\n\n".join(p for p in parts if p)

    def _videos(self, morning: bool) -> str:
        if not self.channels.ready:
            return ""
        rows = []
        for row in self.channels.report():
            rows += [self.channels.today_line(row), *([self.channels.week_line(row)] if morning and row["week"] else [])]
        return self._block("YouTube", rows)

    def _n8n(self, morning: bool) -> str:
        if not self.flows.ready:
            return ""
        names, since = self.flows.workflows(), self.now().astimezone() - timedelta(days=1)
        counts: dict[str, int] = {}
        for run in self.flows.runs(limit=250):
            if run["status"] in ("error", "crashed") and run["workflow"] in names and run["at"] and run["at"] > since:
                counts[names[run["workflow"]]] = counts.get(names[run["workflow"]], 0) + 1
        return self._block("n8n, last 24 hours", [f"“{n}” failed {c} time{'s' if c > 1 else ''}." for n, c in counts.items()] or ["No failures."])

    def _done(self, morning: bool) -> str:
        midnight = self.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        rows = [_own(i, f"Finished: {i['text']}") for i in self.memory.finished_since(midnight)]
        rows += [_own(m, f"New in my memory: {m['text']}") for m in self.memory.all() if m["at"] >= midnight]
        return self._block("Done", rows)

    def _list(self, morning: bool) -> str:
        soon = (self.now().replace(hour=23, minute=59) + timedelta(days=0 if morning else 1)).timestamp()
        items = self.memory.items()
        due = [_own(i, f"{i['text']} ({told(i['due'])})") for i in items if i["due"] and i["due"] <= soon]
        later = sum(bool(i["due"]) for i in items) - len(due)
        undated = [_own(i, i["text"]) for i in items if not i["due"]]
        due += undated[:5] + ([f"And {len(undated) - 5} more without a date."] if len(undated) > 5 else [])
        return self._block("Your open list", due + ([f"{later} more for later."] if later else []))

    def _waiting(self) -> str:
        count = len(self.store.pending_approvals())
        return self._block("Waiting for your yes", [f"{count} request{'s' if count > 1 else ''}, in Atom's window."] if count else [])

    # Backups
    async def back_up(self) -> None:
        folder = self.settings["backup"]["folder"]
        key = self.atom.keys.get("backup-key") if folder else None
        if not key or self.store.note("backup") == self.day:
            return
        try:
            await asyncio.to_thread(backup.make, self.settings, self.store, key, Path(folder))
        except backup.BackupError as e:
            since = self.store.note("backup-started") or self.day
            last = self.store.note("backup") or since
            late = (datetime.fromisoformat(self.day) - datetime.fromisoformat(last)).days
            if late >= 3 and self.store.note("backup-told") != self.day:
                self.store.note("backup-told", self.day)
                await self.alert(f"I haven't made a backup for {late} days. {e}")
            return
        self.store.note("backup", self.day)
        self.store.log("backup", "done", {})
