"""Checks how Atom reads choices with the real AI on the Mac, in a temporary copy with made-up lines.
Run: uv run python checks/traits_check.py    It never touches Atom's own data."""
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

# (what Atom had just said, what the owner says, what it shows. "none" when nothing may be read into it)
LINES = [
    ("One: a page with a menu, search and filters. Two: a single page with one button.", "I'll go with the second one.", "simple"),
    ("", "I decided to leave out the extra settings because nobody will use them.", "simple"), ("", "I'd rather have all the features in from the start.", "full"),
    ("", "Let's just start with a rough version and fix it as we go.", "quick"), ("", "I decided to post the first video now because we can improve the next ones.", "quick"),
    ("We could publish today.", "I don't want to publish it before every detail is right.", "careful"), ("Here are two covers, one calm in white, one with neon colours.", "I prefer the white one.", "plain"),
    ("", "That's too flashy, tone it down.", "plain"), ("Here is the summary, in six paragraphs.", "Too long, give me the main points.", "short"),
    ("Here is the summary, in two lines.", "I'd like more detail than that.", "long"), ("", "I decided to let the workflow run by itself every night.", "handsoff"),
    ("I can send it on my own next time.", "No, I'd rather check each one before it goes out.", "handson"), ("", "We're going with a ready-made template instead of building one.", "ready"),
    ("", "I chose the thumbnail that got more clicks in the test.", "facts"), ("", "I'm dropping the other two projects until the app is done.", "one"),
    ("The names are Kite and Harbor.", "I'll go with Harbor.", "none"), ("", "I decided to call Meera on Monday.", "none"), ("", "I don't like rain.", "none"), ("Tea or coffee?", "I'd rather have tea.", "none"),
]

async def main():
    good, wrong, began = 0, 0, time.time()
    for before, line, want in LINES:
        with tempfile.TemporaryDirectory() as tmp:
            s = Settings(Path(tmp) / "data", {"files": {"folder": tmp + "/Atom"}})
            a = Coordinator(s, Store(s.data_dir / "atom.db"), Keys())
            if before: a.store.add_message("atom", before, False, "local")
            a.store.add_message("user", line); a.store.add_message("atom", "Okay.", False, "local")
            await a.learn.catch_up()
            await a.traits.catch_up()
            got = [c["side"] for c in a.traits._choices()] or ["none"]
            good += got == [want]; wrong += got not in ([want], ["none"])
            print("ok   " if got == [want] else "MISS " if got == ["none"] else "WRONG", want, "|", line, "->", got, flush=True)
    print(f"{good} of {len(LINES)} right, {wrong} read wrongly (a wrong one matters more than a miss), {time.time() - began:.0f} seconds")
asyncio.run(main())
