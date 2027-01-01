"""What Atom asks before a discussion, on made-up requests, with the AI that really runs on this Mac. Free: no paid AI is used.

Run: uv run python checks/discuss_check.py
"""

import asyncio
import tempfile
from pathlib import Path
from types import SimpleNamespace

from atom.brains import LocalBrain
from atom.discuss import Discussion
from atom.settings import Settings
from atom.store import Store

CASES = [  # the request, what Atom knows, the owner's answer
    ("how I should grow my YouTube channels", [], "10k subscribers on the main one by June. n8n makes the videos, 5 hours a week"),
    ("how I can grow my newsletter to 2,000 readers by March with 3 hours a week", [], ""),
    ("whether I should film in the morning or the evening", ["I work until 6pm on weekdays."], "I get about an hour a day"),
    ("what I should name my pottery channel", [], "Beginners in their thirties"),
    ("how I should learn Spanish", ["For “Learn Spanish”: to chat on a trip in May, 20 minutes a day."], ""),
    ("which camera I should buy for under $600", [], "Mostly travel videos"),
]


async def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        settings = Settings(Path(folder))
        atom = SimpleNamespace(settings=settings, store=Store(Path(folder) / "atom.db"), local=LocalBrain(settings))
        for about, facts, answer in CASES:
            text = f"Discuss with GPT and Claude {about}"
            print(f"\n{text}")
            for number, question in enumerate(await Discussion(atom, text, facts).questions(), 1):
                print(f"  asks {number}: {question}")
            talk = Discussion(atom, text, facts, answer=answer)
            await talk.questions()
            await talk.set_goal()
            print(f"  goal: {talk.goal}\n  good: {talk.good}\n  target: {talk.target or '-'} | by: {talk.by or '-'} | limits: {talk.limits or '-'}")


if __name__ == "__main__":
    asyncio.run(main())
