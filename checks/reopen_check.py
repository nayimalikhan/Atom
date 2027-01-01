"""Checks "What would change your mind?" with the real AI on the Mac, in a temporary copy with made-up lines.
Run: uv run python checks/reopen_check.py    It never touches Atom's own data."""
import asyncio
import tempfile
import time
from pathlib import Path

from atom import notice
from atom.coordinator import Coordinator
from atom.settings import Settings
from atom.store import Store


class Keys:
    def get(self, name=""): return None
    def set(self, *a): pass
    def drop(self, *a): pass

# (the decision, what would change their mind, what the owner says later, whether the decision should come up)
LINES = [
    ("I decided to edit in CapCut.", "it starts crashing", "CapCut crashed on me twice today.", True),
    ("I decided to edit in CapCut.", "it starts crashing", "My old phone keeps crashing.", False),
    ("I decided to edit in CapCut.", "it starts crashing", "CapCut hasn't crashed once this month.", False),
    ("I decided to post on Sundays.", "fewer people watch on Sundays", "Our Sunday videos got half as many people watching as the Friday ones.", True),
    ("I decided to post on Sundays.", "fewer people watch on Sundays", "People really love our Sunday videos.", False),
    ("I decided to drop the podcast.", "someone offers to edit it", "Meera offered to edit the podcast for free.", True),
    ("I decided to drop the podcast.", "someone offers to edit it", "I need to edit the holiday video.", False),
    ("We're going with the small camera.", "the price of the big one drops below 500 dollars", "The big camera is on sale, its price is 450 dollars now.", True),
    ("We're going with the small camera.", "the price of the big one drops below 500 dollars", "The big camera's price is still 700 dollars.", False),
    ("I decided to do the editing myself.", "it takes more than five hours a week", "Editing took me nine hours this week.", True),
    ("I decided to do the editing myself.", "it takes more than five hours a week", "Editing only took two hours this week.", False),
    ("I decided to stay with Notion.", "it gets slow", "The train was really slow today.", False),
    ("I decided to stay with Notion.", "it gets slow", "Notion has become really slow this week.", True),
    ("I decided to visit Lisbon in spring.", "the flights get too expensive", "The flights to Tokyo have become too expensive.", False),
    ("I decided to visit Lisbon in spring.", "the flights get too expensive", "The Lisbon flights have become far too expensive.", True),
]

async def main():
    asked, heard = notice.answer, []

    async def listen(*a, **k):
        heard.append(await asked(*a, **k))
        return heard[-1]
    notice.answer = listen
    good, wrong, began = 0, 0, time.time()
    for decision, flip, line, want in LINES:
        with tempfile.TemporaryDirectory() as tmp:
            s = Settings(Path(tmp) / "data", {"files": {"folder": tmp + "/Atom"}})
            a = Coordinator(s, Store(s.data_dir / "atom.db"), Keys())
            entry = a.decisions.keep(decision, "", "", {"at": time.time() - 9 * 86_400, "private": 0})
            a.decisions.write(entry["id"], "flip", flip)
            a.store.add_message("user", line); a.store.add_message("atom", "Okay.", False, "local")
            await a.learn.catch_up()
            said = [" ".join(map(str, h.values())) for h in heard if "things" in h or all(v in ("happened", "not") for v in h.values())]
            heard.clear()
            got = any("still stand" in m["text"] for m in a.store.messages())
            good += got == want; wrong += got and not want
            print("ok   " if got == want else "WRONG" if got else "MISS ", "|", flip, "|", line, "|", ", ".join(said) or "not asked", flush=True)
    print(f"{good} of {len(LINES)} right, {wrong} brought up wrongly (that matters more than a miss), {time.time() - began:.0f} seconds")
asyncio.run(main())
