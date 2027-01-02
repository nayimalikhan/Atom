"""Does a sentence an AI wrote say only what the owner said? Code decides, by the words.

An AI may tidy the owner's words, fix a typo and join sentences. It may not bring in a fact, a name or a number, and it
may not lose or move a "never". Small joining words are free. Everything else has to come from the owner.
"""

import re
from difflib import SequenceMatcher
from itertools import pairwise

from .learn_words import GLUE

# Joining words and plain verbs that claim nothing by themselves.
FREE = GLUE | frozenset(re.findall(r"\S+", """
    you your yours yourself yourselves i'm i've i'd i'll you're you've you'd you'll he she it they one ones
    so too also as well both while though although yet still because since given when whenever where wherever while until than then there here these those them
    what whatever how why if whether into onto over under through about around between among within during after before up down out off again
    can could will would may might should must do does did done doing being having get gets got getting go goes going gone come comes coming
    make makes made making take takes took taking keep keeps kept keeping find finds found finding give gives giving let lets
    say says said tell tells told mean means call calls see sees put puts turn turns bring brings
    thing things something someone everything way ways kind sort part side bit lot much many more most less few some any all each every other another own same such very really quite rather
    just even especially particularly simply truly clearly apart along together alongside once above matter matters fit fits moment point
    feel feels seem seems
    that's it's there's who's what's who whose whom which time times case fact rest reason result course
    first second finally meanwhile otherwise instead beyond besides across toward towards per etc mine ours
    """))
# Not missed when they are gone.
CHATTER = FREE | frozenset(re.findall(r"\S+", "honestly actually basically literally anyway well yeah yes ok okay think guess suppose know definitely absolutely totally story btw lol hmm um uh oh plus please thanks"))
NOTS = {"im": "I'm", "ive": "I've", "youre": "you're", "thats": "that's", "theyre": "they're", "hes": "he's", "shes": "she's", "whats": "what's",
        "cant": "can't", "dont": "don't", "wont": "won't", "isnt": "isn't", "arent": "aren't", "wasnt": "wasn't", "didnt": "didn't", "doesnt": "doesn't", "couldnt": "couldn't",
        "wouldnt": "wouldn't", "shouldnt": "shouldn't", "havent": "haven't", "hasnt": "hasn't", "werent": "weren't", "cannot": "can't",
        "nite": "night", "tonite": "tonight", "coz": "because", "cos": "because", "bcoz": "because", "thru": "through", "fav": "favourite", "fave": "favourite"}
TURN = re.compile(r"(?i)\b(?:(?:do|does|did|are|is|was|were|ca|could|wo|would|have|has|had|should|need)n't|not(?! only\b)|never|no longer|no|nobody|nothing|none|nowhere|neither|nor|hardly|rarely|seldom|barely"
                  r"|hat(?:e|es|ed|ing)|dislik(?:e|es|ed|ing)|detests?|loathes?|avoid(?:s|ed|ing)?|stop(?:s|ped|ping)?|quit|gave up|give up|used to|refuses?|without|except|unless)\b")
# What makes a statement less than certain or not so yet. "I want to learn chess" is not "I learn chess".
HEDGE = re.compile(r"(?i)\b(?:wants?|wanted|hop(?:e|es|ing)|plan(?:s|ning)?|try(?:ing)?|tries|would|'d like|might|may|maybe|perhaps|probably|could|should|need(?:s)? to|dream(?:s|ing)?|wish(?:es)?|almost|nearly|usually|often|sometimes|mostly|only|going to|will|'ll)\b")
# What may be said where the owner said one of these instead.
MEANS = {"like": "love prefer enjoy favourite favorite adore fond", "enjoy": "like love favourite favorite", "prefer": "like rather favourite favorite", "love": "adore", "choose": "prefer like pick", "pick": "choose prefer",
         "mind": "think focus", "think": "mind", "sleep": "asleep", "asleep": "sleep", "want": "hope plan dream would", "hope": "want plan", "plan": "want going", "home": "live house", "film": "movie", "movie": "film",
         "mother": "mum mom", "mum": "mother mom", "mom": "mother mum", "father": "dad", "dad": "father", "live": "home based", "hate": "stand"}
NUMBER = {w: str(n) for n, w in enumerate(["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]) if n != 1}


def plain(text: str) -> str:
    text = text.replace("’", "'").replace("‘", "'")
    return re.sub(r"[A-Za-z]+", lambda m: NOTS.get(m[0].lower(), m[0]), text)


def root(word: str) -> str:
    """ "calming" and "calm", "designs" and "designed", "love" and "loving" are one word here."""
    word = NUMBER.get(re.sub(r"'s$|'$", "", word.lower()), re.sub(r"'s$|'$", "", word.lower()))
    if word.isdigit():
        return word
    for end in ("fulness", "ations", "ation", "ingly", "iness", "ative", "ings", "ing", "ies", "ied", "ier", "ful", "est", "ers", "ive", "ily", "ed", "es", "er", "ly", "al", "s", "e", "y"):
        if word.endswith(end) and len(word) - len(end) >= 3:
            word = word[:-len(end)]
            break
    return word[:-1] if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "aeiouls" else word.rstrip("ei") if len(word) > 4 else word


MEANT = {root(k): {root(w) for w in v.split()} for k, v in MEANS.items()}


def _tokens(text: str) -> list[str]:
    return [t.strip("'") for t in re.findall(r"[^\W_]+(?:'[^\W_]+)?", plain(text)) if t.strip("'")]


def content(text: str, free=FREE) -> list[str]:
    """The words that carry meaning, as written."""
    return [t for t in _tokens(text) if t.lower() not in free and not TURN.fullmatch(t)]


def _near(word: str, known: list[str], roots: set[str]) -> bool:
    """The same word, or the same one with a typo put right. A name or a number has to be exact."""
    own = root(word)
    if own in roots or roots & MEANT.get(own, set()):
        return True
    if word[:1].isupper() or any(c.isdigit() for c in word) or len(word) < 4:
        return False
    return any(len(k) >= 4 and not k[:1].isupper() and k[0].lower() == word[0] and SequenceMatcher(None, word.lower(), k.lower()).ratio() >= 0.84 for k in known)


def _turned(text: str, by: re.Pattern = TURN, reach: int = 2) -> tuple[set[str], set[str]]:
    """The roots that a "never" or "don't" turns around here, and those that stand without one."""
    text, turned, straight = plain(text), set(), set()
    for clause in re.split(r"[.;:!?,]+(?:\s+|$)|\s(?:but|because|so|while|though|although|and)\s", text):
        marks = list(by.finditer(clause))
        after = content(clause[marks[0].end():])[:reach] if marks else []
        if marks and not after:  # "crowds are not for me", "coffee, never"
            after = content(clause[:marks[0].start()])[-1:]
        for w in content(clause):
            low = w.lower()
            if low.startswith("un") and len(low) > 6:
                turned.add(root(low[2:]))
            (turned if w in after else straight).add(root(w))
    return turned, straight


def added(text: str, source: str) -> list[str]:
    """Words in the text that the owner never said."""
    known = _tokens(source)
    roots = {root(k) for k in known}
    joined = {root(a + b) for a, b in pairwise(known)}  # "foot ball"
    return [w for w in content(text) if not _near(w, known, roots | joined) and not (w.lower().startswith("un") and len(w) > 6 and _near(w[2:], known, roots))]


def turned_round(text: str, source: str) -> bool:
    """Has a "never" got lost, or landed on something else?"""
    here, plainly = _turned(text)
    there, straight = _turned(source)
    return bool(here - there or (plainly & there) - here - straight)


def surer(text: str, source: str) -> bool:
    """Has "want to", "usually" or "only" got lost?"""
    here, plainly = _turned(text, HEDGE, 1)
    there, straight = _turned(source, HEDGE, 1)
    return bool((plainly & there) - here - straight)


def lost(said: str, texts: list[str]) -> list[str]:
    """Words the owner said that are in none of the texts."""
    known = [t for text in texts for t in _tokens(text)]
    roots = {root(k) for k in known}
    return [w for w in content(said, CHATTER) if not _near(w.lower(), [k.lower() for k in known], roots)]


def wrong(text: str, source: str) -> str:
    """What is wrong with it, in words an AI can act on, or nothing."""
    if more := added(text, source):
        return f"“{text}” adds words that aren't in the notes: {', '.join(dict.fromkeys(more))}"
    if turned_round(text, source):
        return f"“{text}” loses or moves a “not” or “never”"
    if surer(text, source):
        return f"“{text}” is surer than the notes, which say “want to”, “usually”, “only” or the like"
    return ""
