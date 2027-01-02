"""Tries the map and the summary with the real AI on this Mac. Made-up notes only, in a throwaway folder: uv run python checks/map_check.py"""

import asyncio
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# A note, and what has to be on the map because of it: a word in its name, and its part.
NOTES = [("I live in Lisbon.", "Lisbon", "place"), ("I work at night.", "night", "like"), ("When I think best: Late at night, after eleven.", "night", "like"), ("I prefer window seats.", "window seat", "like"),
         ("My sister Meera designs the Blue Kite app.", "Meera", "person"), ("I go for a walk every evening.", "walk", "like"), ("I edit my videos in DaVinci Resolve.", "DaVinci", "app"), ("I work best in silence.", "silence", "like"),
         ("I never drink coffee.", "never drink coffee", "like"), ("I can't stand early meetings.", "can't stand early meetings", "like"), ("I don't like aisle seats.", "don't like aisle seats", "like"),
         ("I no longer eat meat.", "no longer eat meat", "like"), ("My channel is called Night Desk.", "Night Desk", "channel"), ("I want to visit Japan in spring.", "Japan", "place"), ("What I listen to while I work: Old jazz records.", "jazz", "like"), ("I love football.", "football", "like")]


async def main() -> None:
    from atom.coordinator import Coordinator
    from atom.map import BARE, DAYPART, TURNS, WHEN
    from atom.settings import Settings
    from atom.store import Store

    class NoKeys:
        def get(self, name=""):
            return None

    home = Path(tempfile.mkdtemp())
    settings = Settings(home / "data", {"files": {"folder": str(home / "Atom")}})
    atom, began, right = Coordinator(settings, Store(settings.data_dir / "atom.db"), NoKeys()), time.time(), 0
    for text, *_ in NOTES:
        atom.memory.add(text, "fact", "check")
    await atom.map.catch_up()
    things = atom.map.things()
    for text, word, kind in NOTES:
        ok = any(word.lower() in t["name"].lower() and t["kind"] == kind for t in things)
        right += ok
        print("ok   " if ok else "WRONG", text)
    print("On the map:", "; ".join(f"{t['name']} ({t['kind']})" for t in things))
    bare = [t["name"] for t in things if t["kind"] == "like" and WHEN.fullmatch(t["name"])]
    print(f"\nA preference that is only a time and doesn't say what is done then, which must be none: {bare or 'none'}")
    texts = {m["id"]: m["text"] for m in atom.memory.all()}
    lost = [t["name"] for t in things for n in t["notes"] if t["kind"] == "like" and TURNS.search(texts[n].replace("’", "'")) and not TURNS.search(t["name"])]
    print(f"A preference that lost its never, don't or hate, which must be none: {lost or 'none'}")
    print(f"A bare app, channel or sister, which must be none: {[t['name'] for t in things if t['name'].lower() in BARE] or 'none'}")
    times = [f"{t['name']} ({t['kind']})" for t in things if WHEN.fullmatch(t["name"]) and t["kind"] not in ("date", "like") or DAYPART.fullmatch(t["name"]) or t["kind"] == "place" and DAYPART.search(t["name"])]
    print(f"\n{right} of {len(NOTES)} in the right part. A time of day on its own, or any time outside Dates and Preferences, which must be none: {times or 'none'}")
    for some in (3, 6, len(NOTES)):  # few notes, a handful, and all
        home = Path(tempfile.mkdtemp())
        settings = Settings(home / "data", {"files": {"folder": str(home / "Atom")}})
        small = Coordinator(settings, Store(settings.data_dir / "atom.db"), NoKeys())
        for text, *_ in NOTES[:some] if some != 6 else NOTES[1:7]:
            small.memory.add(text, "fact", "check")
        await small.portrait.catch_up()
        saved, lines = small.portrait._saved(), small.portrait._told(small.portrait._facts())
        print(f"\n{some} notes, {len({n for p in saved['pieces'] for n in p['from']})} told, written by {small.portrait.by}. It must read as one text, and no opening may say something untrue:\n{small.portrait.look()['text']}")
        print("  Themes:", "; ".join(f"{lines[int(n)]} [{part}]" for n, part in saved.get("sorted", {}).items()))
        for why in small.portrait.why:
            print("  The AI's text wasn't used:", why)
    print(f"\n{time.time() - began:.0f} seconds")


asyncio.run(main())
