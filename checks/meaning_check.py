"""Tries finding notes by meaning with a small embedding model on the Mac. It changes nothing and uses only made-up lines.
Run: uv run python checks/meaning_check.py"""
import math
import time

import httpx

NOTES = ["I'm allergic to peanuts.", "My sister Sara lives in Delhi.", "I always edit at night.", "I prefer window seats.", "My cat Miso is scared of thunder.",
         "I never work on Saturdays.", "My brother Omar plays the violin.", "I use CapCut for short videos."]
# The question, and the note that should come first. None means that nothing should be close.
ASKED = [("What should I cook for dinner?", 0), ("Who could I visit in the capital?", 1), ("When should I plan the cutting of my video?", 2), ("Book me a flight", 3), ("There is a storm coming tonight", 4),
         ("Can we meet at the weekend?", 5), ("Who could write music for the intro?", 6), ("Which app do I need for a reel?", 7), ("What is the capital of Peru?", None), ("Write a poem about rain", None),
         ("How do I fix this Python error?", None), ("Explain inflation to me", None)]


def main():
    with httpx.Client(trust_env=False, timeout=60) as http:
        for url in ("http://127.0.0.1:1234/v1", "http://127.0.0.1:11434/v1"):
            try:
                models = [m["id"] for m in http.get(f"{url}/models").json()["data"] if "embed" in m["id"].lower()]
            except (httpx.HTTPError, ValueError, KeyError):
                continue
            print(url, "embedding models:", models or "none")
            for model in models:
                def embed(lines, kind, model=model, url=url):
                    lines = [f"{kind}: {line}" if "nomic" in model else line for line in lines]
                    return [d["embedding"] for d in http.post(f"{url}/embeddings", json={"model": model, "input": lines}).json()["data"]]
                began = time.time()
                notes = embed(NOTES, "search_document")
                first, began = time.time() - began, time.time()
                asked = embed([q for q, _ in ASKED], "search_query")
                print(f"{model}: first {first:.1f}s, then {(time.time() - began) / len(ASKED) * 1000:.0f} ms a question")
                for (q, want), v in zip(ASKED, asked, strict=True):
                    scores = sorted(((sum(a * b for a, b in zip(v, n, strict=True)) / (math.hypot(*v) * math.hypot(*n)), i) for i, n in enumerate(notes)), reverse=True)
                    hit = "-   " if want is None else "ok  " if scores[0][1] == want else "MISS"
                    print(hit, f"{scores[0][0]:.3f} {scores[1][0]:.3f}", q, "->", NOTES[scores[0][1]])


if __name__ == "__main__":
    main()
