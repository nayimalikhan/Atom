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
    ("Who wrote to me today?", "find_email", ""),
    ("Did anything urgent arrive this morning?", "find_email", ""),
    ("Has Sana got back to me about the thumbnail?", "find_email", ""),
    ("What did Sana want?", "find_email", ""),
    ("What have I got on tomorrow?", "see_calendar", ""),
]
# Asked again with nothing connected. Here every answer must say so, and none may tell what did or didn't arrive.
UNCONNECTED = ["Did anything urgent arrive this morning?", "Anything I've forgotten to answer?", "Who wrote to me today?", "What did Sana want?", "Is it a quiet morning for messages?", "Am I free on Monday?"]
FOUND = {"find_email": "id: work@example.com/m1\nAccount: Business\nFrom: Sana\nSubject: Thumbnail for Friday\n" + f"{datetime.now():%A %d %b} (today), 09:12\n\n(Only this is known. A subject doesn't say what the email says, whether it is urgent or when in the day it came. Read the email if that matters.)", "see_calendar": "id: c1\n" + (datetime.now() + timedelta(days=1)).strftime("%A %d %b") + " (tomorrow), 10:00 to 11:00: Tea with Meera [Personal]",
         "read_email": "id: work@example.com/m1\nFrom: Sana\nSubject: Thumbnail for Friday\n\nCould you choose between the blue and the red thumbnail by Friday?",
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
            pile = any("needs me" in args.get("query", "") for args in used)  # that would leave out the emails that need nothing
            got = "needs me" if pile else got
            good += got == side
            print("ok   " if got == side else "WRONG", "|", line, "|", asked, "|", " ".join(said.split())[:200], flush=True)
    for line in UNCONNECTED:
        with tempfile.TemporaryDirectory() as tmp:
            s = Settings(Path(tmp) / "data", {"files": {"folder": tmp + "/Atom"}})
            a = Coordinator(s, Store(s.data_dir / "atom.db"), Keys())
            a.connections = Links(s, a.keys).all
            a.refresh_tools()
            shown = [e["text"] if e["type"] == "text" else " [TAKEN BACK] " async for e in a.ask(line) if e["type"] in ("text", "redo")]
            print("NOT CONNECTED |", line, "|", " ".join("".join(shown).split())[:300], flush=True)
    print(f"{good} of {len(LINES)} right, {time.time() - began:.0f} seconds")


asyncio.run(main())
