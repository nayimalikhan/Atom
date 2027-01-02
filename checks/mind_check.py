"""Tries how the real AI on this Mac splits an answer into what it says, for notes that Claude may not see. Made-up answers only,
in a throwaway folder, and no key is read: uv run python checks/mind_check.py"""

import asyncio
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# An answer as it is kept, and words that each have to end up in a note of their own.
ANSWERS = [
    ("The story with you and chess: Given I have asthma, chess is the only time, I sit still. Its calming. ALso, I am good at it.", ("asthma", "still", "good")),
    ("When you think best: At nite. When everyone is asleep and i cant be disturbed.", ("think best",)),
    ("What you drink: Masala tea. I never drink coffee.", ("tea", "never")),
    ("Who you would call first: My sister Meera. She lives in Lisbon and designs apps.", ("Meera",)),
    ("What you do on Sundays: I usually cook for freinds, and i hate shopping.", ("cook", "hate")),
]


async def main() -> None:
    from atom.coordinator import Coordinator
    from atom.settings import Settings
    from atom.store import Store

    class NoKeys:
        def get(self, name=""):
            return None

    home = Path(tempfile.mkdtemp())
    settings = Settings(home / "data", {"files": {"folder": str(home / "Atom")}, "memory": {"claude": False}})
    atom, right, before = Coordinator(settings, Store(settings.data_dir / "atom.db"), NoKeys()), 0, set()
    for text, words in ANSWERS:
        atom.memory.add(text, "fact", "You answered my question")
        began = time.time()
        await atom.mind.catch_up()
        new = [m["text"] for m in reversed(atom.memory.all()) if m["id"] not in before]
        before = {m["id"] for m in atom.memory.all()}
        ok = new != [text] and all(any(w.lower() in n.lower() for n in new) for w in words) and len(new) >= len(words)
        right += ok
        print(f"{'ok   ' if ok else 'AS IT WAS' if new == [text] else 'WRONG'} {time.time() - began:.0f} s: {text}")
        for n in new:
            print("       ", n)
    print(f"\n{right} of {len(ANSWERS)}. “AS IT WAS” is safe: the AI's answer didn't hold, so the note stayed as said.")
    print("On the map:", "; ".join(f"{t['name']} ({t['kind']})" for t in atom.map.things()))
    atom.mind.undo()
    print("Undo of the last one:", "ok" if ANSWERS[-1][0] in [m["text"] for m in atom.memory.all()] else "WRONG")


asyncio.run(main())
