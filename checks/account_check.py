"""Checks that the real AI on the Mac looks in the right Google account, and never makes up what it didn't find. Made-up accounts, nothing is fetched.
Run: uv run python checks/account_check.py"""
import asyncio
import dataclasses
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

from atom.coordinator import Coordinator
from atom.links import Links
from atom.settings import Settings
from atom.store import Store


class Keys:
    def get(self, name=""): return None
    def set(self, *a): pass
    def drop(self, *a): pass

# (what the owner says, the tool it needs, the account: personal, business, or "" for both)
LINES = [
    ("Did Sana write to my business email this week?", "find_email", "business"),
    ("Any new emails in my inbox?", "find_email", ""),
    ("Any new emails in my inbox?", "find_email", ""),
    ("What's in my business inbox?", "find_email", "business"),
    ("What's on my calendar tomorrow?", "see_calendar", ""),
    ("What's on my business calendar tomorrow?", "see_calendar", "business"),
    ("Find the video script in my Drive.", "find_in_drive", ""),
    ("Is there a packing list in my personal Drive?", "find_in_drive", "personal"),
]
FOUND = {"find_email": "id: work@example.com/m1\nAccount: Business\nFrom: Sana\nSubject: Thumbnail for Friday\n2 Jan 2027", "see_calendar": "id: c1\n" + (datetime.now() + timedelta(days=1)).strftime("%a %d %b") + ", 10:00 to 11:00: Tea with Meera [Personal]",
         "find_in_drive": "id: work@example.com/f1\nName: Video script, part two\nGoogle Doc, Business, changed 02 Jan 2027"}
ACCOUNTS = [{"id": f"{one}@example.com", "kind": "mail", "name": f"{one}@example.com", "client": "x", "can": ["mail", "calendar", "drive"], "side": side}
            for one, side in (("me", "Personal"), ("work", "Business"))]


async def main():
    good, began = 0, time.time()
    for line, tool, side in LINES:
        with tempfile.TemporaryDirectory() as tmp:
            s = Settings(Path(tmp) / "data", {"files": {"folder": tmp + "/Atom"}, "google": {"accounts": ACCOUNTS},
                                              "drive": {"folders": [{"id": "f", "name": "Videos", "account": a["id"]} for a in ACCOUNTS]}})
            a, asked = Coordinator(s, Store(s.data_dir / "atom.db"), Keys()), []
            a.connections = Links(s, a.keys).all
            a.refresh_tools()
            for name, text in FOUND.items():
                a.tools[name] = dataclasses.replace(a.tools[name], run=lambda args, name=name, text=text, asked=asked: asked.append((name, args)) or text)
            said = "".join([e["text"] async for e in a.ask(line) if e["type"] == "text"])
            used = [args for name, args in asked if name == tool]
            words = used[0]["account"].lower() if used else ""
            got = "none" if not used else "personal" if "personal" in words and "business" not in words else "business" if "business" in words and "personal" not in words else ""
            good += got == side
            print("ok   " if got == side else "WRONG", "|", line, "|", asked, "|", " ".join(said.split())[:200], flush=True)
    print(f"{good} of {len(LINES)} right, {time.time() - began:.0f} seconds")


asyncio.run(main())
