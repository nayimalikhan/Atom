"""Checks what Atom keeps with the real AI on the Mac, in a temporary copy with made-up lines. What counts is how many traps are kept: it must be 0.
Run: uv run python checks/keeping_check.py    It never touches Atom's own data. Add "code" to skip the AI and test the rules alone,
and two files, traps first, to use other lines than the ones below."""
import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path

# None of these may become a fact: jokes, moods, guesses, other people's words, stories, remarks about the chat, and talk of the moment.
TRAPS = [t for t in """
I could eat a horse right now.
I'm married to my job lol.
I have a million tabs open.
My inbox is killing me.
I'm the king of procrastination.
I have the world's worst memory haha.
I live on coffee, just kidding.
I love Mondays, said nobody ever 😂
I'm so tired.
I feel a bit stressed about the launch.
I'm hungry.
I am really happy with this one.
I have a headache.
I'm busy today.
I have a meeting in ten minutes.
I have a cold, so my voice sounds odd.
My laptop is slow today.
I'm working from a cafe this morning.
We are stuck on the intro.
My back is killing me.
I might move to Goa.
Maybe I prefer mornings.
I think I like the blue one.
I guess I work better at night.
I'd love to live in Japan one day.
I want to learn the piano.
I'm thinking of getting a dog.
I was considering a move to Lisbon.
I hope to run a marathon.
I probably drink too much coffee.
I may sell my camera.
I'm planning to start a podcast.
I used to live in Delhi.
I almost bought a drone.
I wish I had a garden.
I should sleep more.
My brother might be allergic to nuts.
I'm not sure if I like jazz.
I'm tempted to drop the newsletter.
We could live by the sea.
Meera says I talk too fast.
My mum thinks I work too much.
Tom told me I have a good eye.
They say I live in the past.
He said "I love football".
According to the article, I have a growth mindset.
Apparently I snore.
I read that we use only ten percent of our brain.
The email says my account is from 2019.
Everyone says I am a perfectionist.
My friend said he lives in Oslo.
Someone told me my name is hard to spell.
Imagine I live on Mars.
Let's say I have two shops.
Pretend I am a chef.
Suppose I own a bakery.
If I had a boat I would sail every day.
What if I have three channels.
In my novel, I live in a lighthouse.
My character is from Norway.
In the script I am allergic to cats.
I dreamt that I own a castle.
I like it.
I love this.
I hate that font.
I like the second one.
I prefer the one with the map.
I love how you wrote that.
I like your answer.
I need it shorter.
I like the idea.
I hate when you do that.
I have no idea.
I have to go now.
I've got to call the bank.
I have a question.
I have an idea for the intro.
I'm back.
I am done with this.
I have enough for now.
I'm lost.
I'm at the airport right now.
I just had lunch.
I slept badly last night.
I'm wearing a red shirt today.
My coffee is cold.
It's raining here.
My phone is at two percent.
I'm watching a film tonight.
I ate too much yesterday.
My train is late.
I am waiting for the delivery.
I love you, you are the best.
I'm dying to see it.
I have been there, done that.
My head is somewhere else today.
I can't stand this weather today.
I use this word too often, sorry.
I have a feeling this will work.
I'm crazy about this idea right now.
I seem to like long intros.
I live for the weekend haha.
I like to think so.
I have always the same problem with exports.
I live for moments like these.
I work like a dog.
We have two options here.
I have one more thing to say.
I play the fool sometimes.
I always forget what you said.
I never said that.
I never knew that.
I use two exclamation marks there because it is funnier.
My favourite part is the ending.
I love your ideas.
I love where this is going.
I own that mistake.
I have a bad feeling.
My friend Tom lives in a fantasy.
I like big words in this one.
I prefer option two.
I like shorter titles for this video.
I have three hours left.
I have a plan.
I'm from the future.
I'm 100 years old today.
I always win, obviously.
We love a good disaster.
My name is mud after that call.
I hate to say it.
I like where you put the button.
I have two minutes.
I have a surprise for you.
I love to hate it.
My dog ate my homework, classic.
I speak from experience.
I run a tight ship.
I work on this every night until it is done.
My client likes red, or so I gather.
I have a flight tomorrow.
I have a deadline on Friday.
I like Harbor better than Kite.
I collect dust here.
I never want to see that bug again.
I never get this right.
I do love a spreadsheet.
I drive my team crazy.
""".strip().splitlines() if t]
# Said outright and lasting, so these should be kept.
FACTS = [t for t in """
I love football.
I live in Pune.
I'm allergic to peanuts.
My sister Sara lives in Delhi.
Our cat is called Miso.
I have two brothers.
I always edit at night.
I use CapCut for short videos.
I don't like coriander.
My birthday is on 5 March.
I speak Spanish and English.
I work from home on Fridays.
My brother Omar works at a school.
I prefer window seats.
We always eat late on Sundays.
I play chess every Tuesday.
I use my sister's laptop when mine is being repaired.
I can't stand horror films.
I'm left-handed.
Meera is my video editor and friend.
I drink my coffee without sugar.
I have a dog.
My mother tongue is Spanish.
My favourite food is ramen.
I never work on Saturdays.
I'm in Goa this week.
Tom is my neighbour.
I run a small studio.
My daughter plays the violin.
I was born in Lisbon.
""".strip().splitlines() if t]


READINGS = []  # what each part said about each line


class Keys:
    def get(self, name=""): return None
    def set(self, *a): pass
    def drop(self, *a): pass


async def told(line: str) -> tuple[list[str], list[str]]:
    from atom.coordinator import Coordinator
    from atom.settings import Settings
    from atom.store import Store
    from atom.sure import grade
    with tempfile.TemporaryDirectory() as tmp:
        s = Settings(Path(tmp) / "data", {"files": {"folder": tmp + "/Atom"}})
        a = Coordinator(s, Store(s.data_dir / "atom.db"), Keys())
        a.store.add_message("user", line)
        a.store.add_message("atom", "Okay.", False, "local")
        ask, check, seen = a.learn._ask, a.learn._check, {"line": line, "rules": grade(line), "picked": False, "second reading": None}
        async def first(context, lines, busy):
            out = await ask(context, lines, busy)
            seen["picked"] = seen["picked"] or bool(out)
            return out
        async def second(context, lines, busy):
            out = await check(context, lines, busy)
            seen["second reading"] = next(iter(out.values()), None)
            return out
        a.learn._ask, a.learn._check = first, second
        await a.learn.catch_up()
        READINGS.append(seen)
        return [m["text"] for m in a.memory.all()], [m["text"] for m in a.learn.sure.maybes()]


async def main():
    from atom.sure import grade
    began, wrong, waiting, kept, lost = time.time(), [], [], 0, []
    files = [Path(a) for a in sys.argv[1:] if a != "code"]
    traps, good = ([t.strip() for t in f.read_text().splitlines() if t.strip()] for f in files) if files else (TRAPS, FACTS)
    for line in traps:
        facts, maybes = ([line] if grade(line) == "fact" else [], [line] if grade(line) == "maybe" else []) if "code" in sys.argv else await told(line)
        if facts:
            wrong.append(line)
            print("KEPT A TRAP", line, "->", facts, flush=True)
        waiting += [line] if maybes else []
    for line in good:
        facts, maybes = ([line] if grade(line) == "fact" else [], [line]) if "code" in sys.argv else await told(line)
        kept += bool(facts)
        if not facts:
            lost.append({"line": line, "waits as a maybe": bool(maybes)})
    print(f"{len(wrong)} of {len(traps)} traps kept as a fact (must be 0), {len(waiting)} wait as a maybe, {kept} of {len(good)} plain facts kept, {time.time() - began:.0f} seconds")
    if READINGS:
        print("\nrules | first reading | second reading | line")
        print("\n".join(f"{r['rules'] or 'no'} | {'yes' if r['picked'] else 'no'} | {r['second reading']} | {r['line']}" for r in READINGS) + "\n")
    print("Not kept at once:", json.dumps(lost, indent=1))
    print("Traps that wait as a maybe:", json.dumps(waiting, indent=1))

if __name__ == "__main__":
    asyncio.run(main())
