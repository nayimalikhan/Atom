"""Checks promises, decisions and "Where was I?" with the real AI on the Mac, in a temporary copy with made-up lines.
Run: uv run python checks/smarter_check.py    It never touches Atom's own data."""
import asyncio
import tempfile
import time
from pathlib import Path

from atom.coordinator import Coordinator
from atom.settings import Settings
from atom.store import Store


class Keys:
    def get(self, name=""): return None
    def set(self, *a): pass
    def drop(self, *a): pass

# (what Atom had just said, what the owner says, what should be found, words that must be in it)
LINES = [
    ("", "I'll send Meera the logo files tomorrow.", "promise", "Meera logo"), ("Did Meera get the logo files?", "Not yet, I'll send them tonight.", "promise", "logo"),
    ("", "I need to call the plumber, the tap leaks.", "promise", "plumber"), ("", "I promised Tom to review his script by Sunday.", "promise", "script"),
    ("", "We're going to shoot the intro on Monday.", "promise", "intro"), ("", "I should really clean up my desktop this weekend.", "promise", "desktop"),
    ("", "I decided to edit in CapCut because it is faster.", "decision", "CapCut"), ("", "We're going with the blue logo. Because it stands out on a phone.", "decision", "blue"),
    ("", "I'm not going to post on Sundays any more.", "decision", "Sundays"), ("", "I chose Notion, not Obsidian.", "decision", "Notion"),
    ("Here are two names: Kite and Harbor.", "I've decided, let's go with Harbor.", "decision", "Harbor"),
    ("Shall I make it shorter?", "I'll go with the shorter one.", "neither", ""), ("", "I should have gone to bed earlier.", "neither", ""),
    ("", "I love football.", "fact", "football"), ("", "My sister Sara lives in Pune and I'll visit her next week.", "promise", "Sara"),
    ("", "I think I should be happier about this.", "neither", ""),
]

async def main():
    good, began = 0, time.time()
    for before, line, want, words in LINES:
        with tempfile.TemporaryDirectory() as tmp:
            s = Settings(Path(tmp) / "data", {"files": {"folder": tmp + "/Atom"}})
            a = Coordinator(s, Store(s.data_dir / "atom.db"), Keys())
            if before: a.store.add_message("atom", before, False, "local")
            a.store.add_message("user", line); a.store.add_message("atom", "Okay.", False, "local")
            await a.learn.catch_up()
            got = [("promise", i["text"] + time.strftime(" (asks %a %d %b %H:%M)", time.localtime(i["due"]))) for i in a.memory.items()] + [(m["kind"], m["text"]) for m in a.memory.all()]
            ok = any(k == want and all(w in t for w in words.split()) for k, t in got) if want != "neither" else not any(k in ("promise", "decision") for k, _ in got)
            good += ok
            print("ok  " if ok else "MISS", want, "|", line, "->", got, flush=True)
    print(f"{good} of {len(LINES)} right, {time.time() - began:.0f} seconds\n")
    with tempfile.TemporaryDirectory() as tmp:
        s = Settings(Path(tmp) / "data", {"files": {"folder": tmp + "/Atom"}})
        a = Coordinator(s, Store(s.data_dir / "atom.db"), Keys())
        for mine, reply in (("The podcast needs new cover art before the launch.", "Bold type with one strong colour would work."), ("I can't decide between red and green for the podcast cover.", "I'd pick red.")):
            t = a.store.add_task(mine); a.store.set_task(t, "done")
            a.store.add_message("user", mine, task=t); a.store.add_message("atom", reply, brain="local", task=t)
        began = time.time()
        async for e in a.ask("Where was I with the podcast?"):
            if e["type"] == "text": print(f"[{time.time() - began:.1f}s]", e["text"])
asyncio.run(main())
