"""Tries the discussion pages with the real AI on this Mac. Made-up talks only, in a throwaway folder: uv run python checks/pages_check.py"""

import asyncio
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# A talk, what its page must hold, and what it must not: {kind: words that have to be in one of its lines}.
TALKS = [
    ([("user", "I need to choose where my newsletter tool runs. It must run while my laptop is asleep."),
      ("atom", "Three ways:\n- Option A: a small rented server\n- Option B: a scheduled job on the laptop\n- Option C: a hosted automation service"),
      ("user", "Option B won't work because the laptop sleeps at night. Should I take the server or the hosted one?")],
     {"limit": "asleep", "ruled out": "Option B", "open": "hosted one", "option": "rented server"}, ["decided"]),
    ([("user", "We want a name for the podcast. I'm torn between Night Desk and Slow Radio."), ("atom", "Night Desk is easier to remember. Slow Radio says more about the mood."),
      ("user", "Slow Radio is already taken by another show, so that one is out."), ("user", "Let's go with Night Desk.")],
     {"ruled out": "Slow Radio", "decided": "Night Desk"}, []),
    ([("user", "How should I lay out the vegetable garden? I have only ten square metres."), ("atom", "- Raised beds: tidy and easy on the back\n- Rows: cheap and quick to plant"),
      ("user", "Rows would be cheaper but raised beds look better. I'd reconsider if the wood costs more than the plants."), ("user", "I still don't know which one.")],
     {"limit": "ten square", "option": "Raised beds", "open": ""}, ["decided", "ruled out"]),
    ([("user", "How long should the launch film be? The launch film must stay under two minutes."), ("atom", "- Two minutes: tight and quick\n- Four minutes: room for the story"),
      ("user", "Let's make the launch film four minutes long.")], {"limit": "under two", "decided": "four minutes"}, ["open"]),
    ([("user", "What a day. The train was late and it rained the whole way."), ("atom", "Sounds like tea weather."), ("user", "Indeed. I had two cups already.")], None, []),
]
# A later message, the talk it follows, and what has to happen: open with where it stopped, follow the choice, or stay silent.
RETURNS = [("Back to the newsletter tool, what would the rented server need from me?", "opens"), ("Let's go with option B.", "follows"), ("I told Sam about the newsletter tool on my laptop yesterday.", "silent"),
           ("Can we pick up the question of where the newsletter tool should run?", "opens"), ("My laptop is slow today, why?", "silent"), ("What does a hosted automation service usually cost for a newsletter?", "opens"),
           ("Write a short newsletter about the server outage.", "silent"), ("Maybe option B after all, if I leave the laptop on?", "opens")]
PAIRS = [("The launch film must stay under two minutes", "Let's make the launch film four minutes long", True),
         ("Keep Thursday afternoons free for editing", "I moved the weekly call to Thursday afternoon", True), ("The launch film must stay under two minutes", "We decided the launch film will be four minutes long", True),
         ("The site has to work without an account", "We decided every visitor signs in before seeing the site", True), ("The launch film must stay under two minutes", "We decided the launch film opens with the harbour", False),
         ("Keep Thursday afternoons free for editing", "I edit the garden film on Thursday afternoon", False), ("Use the blue logo on the channel", "We decided the channel posts twice a week", False)]


async def main() -> None:
    from atom.coordinator import Coordinator
    from atom.settings import Settings
    from atom.store import Store

    class NoKeys:
        def get(self, name=""):
            return None

    def fresh():
        home = Path(tempfile.mkdtemp())
        settings = Settings(home / "data", {"files": {"folder": str(home / "Atom")}})
        return Coordinator(settings, Store(settings.data_dir / "atom.db"), NoKeys())

    def say(atom, rows):
        for n, (role, text) in enumerate(rows):
            number = atom.store.add_message(role, text, False, "local" if role == "atom" else None)
            atom.store.db.execute("UPDATE messages SET at=? WHERE id=?", (time.time() - 2 * 86_400 + n, number))

    began, right, total = time.time(), 0, 0

    def mark(ok, what, got):
        nonlocal right, total
        right, total = right + bool(ok), total + 1
        print("ok   " if ok else "WRONG", what, "" if ok else f"-> {got}", flush=True)

    first = None
    for rows, must, never in TALKS:
        atom = fresh()
        say(atom, rows)
        await atom.pages.catch_up()
        pages = atom.pages.all()
        body = pages[0]["body"] if pages else {}
        first = first or body
        if must is None:
            mark(not pages, f"no page: {rows[0][1][:50]}", body)
            continue
        for kind, words in must.items():
            mark(any(words.lower() in e["line"].lower() for e in body.get(kind, [])), f"{kind}: {words}", {k: [e["line"] for e in v] for k, v in body.items()})
        for kind in never:
            mark(kind not in body, f"nothing {kind}: {rows[0][1][:50]}", body.get(kind))
    for text, want in RETURNS:
        atom = fresh()
        say(atom, TALKS[0][0])
        number = atom.store.db.execute("INSERT INTO pages (first, last) VALUES (?,?)", (time.time() - 2 * 86_400, time.time() - 2 * 86_400)).lastrowid
        atom.pages._save(number, first)
        found = await atom.pages.pick_up({"id": atom.store.add_message("user", text), "text": text, "private": False})
        got = "silent" if not found else "opens" if found["opener"] else "follows"
        mark(got == want, f"{want}: {text}", f"{got}: {found and found['opener']}")
        if got == "opens":
            print("       ", found["opener"])
    atom = fresh()
    for old, new, clash in PAIRS:
        got = await atom.lookback._only_one(old, new, lambda: False) and await atom.lookback._only_one(new, old, lambda: False)
        mark(got == clash, f"{'clash' if clash else 'fine'}: {old} / {new}", got)
    print(f"\n{right} of {total} right, {time.time() - began:.0f} seconds")


asyncio.run(main())
