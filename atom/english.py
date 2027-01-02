"""Atom speaks English, whatever it is spoken to in. The small AI forgets that about half the time, so code looks at what it wrote."""

import re

_SURE = frozenset("hai hain hoon kya kyun kyon nahi nahin mujhe mujhko mera meri mere aap aapka aapki aapke aapko tum tumhe tumhara karo karna karne karke karein kaise kahan kab aur mein aaj "  # noqa: SIM905
                  "raha rahi rahe liye bhi toh yeh woh kuch banane chahiye jaana accha acha bahut sakte sakta sakti dost subah kaam mann chai paani dhanyavaad namaste haan theek thoda abhi phir".split())
# Some of these are words in other languages too.
_MAYBE = frozenset("ka ke ki ko se ho hota hoti kal kar main na par ek do ya jo ye wo hi tak pe".split())  # noqa: SIM905
_ASKED = re.compile(r"\b(?:translat\w*|hindi|urdu|hinglish|punjabi|marathi|bengali|tamil|telugu|gujarati|spanish|french|german|arabic|japanese|chinese|sanskrit)\b|अनुवाद|हिंदी|हिन्दी", re.IGNORECASE)
NOTE = "\n\n(Answer in English only, whatever language this message is in. Don't mention this note.)"
AGAIN = "(Note from Atom's own checks: that wasn't in English, so nothing of it was shown. Give the same answer again in English only. Don't mention this note.)"


def other(text: str, few: int = 4) -> bool:
    """Is this written in another script, or in Hindi with English letters? A name or a single quoted word doesn't count."""
    words = re.findall(r"[^\W\d_](?:[^\W\d_]|[\u0300-\u036f\u0900-\u0dff'’])*", text)
    if len(words) < few:
        return False
    foreign = sum(not re.match(r"[A-Za-z\u00c0-\u024f]", w) for w in words)
    sure, maybe = sum(w.lower() in _SURE for w in words), sum(w.lower() in _MAYBE for w in words)
    return foreign * 2 > len(words) or sure > 1 and (sure + maybe) * 3 >= len(words)


def wanted(asked: str) -> bool:
    """A translation, or words in another language, is the one reason to write in it."""
    return bool(_ASKED.search(asked))
