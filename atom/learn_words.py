"""Words that carry meaning, and words that turn a sentence around."""

import re

FILLER = {"hones", "actua", "reall", "just", "also", "anywa", "basic", "think", "gues", "know", "well", "so", "very", "much", "then", "now", "too"}
DENIES = re.compile(r"\b(?:no|not|never|none|stopped|quit|used to|hate|dislike|except|unless|only|without|former|ex)\b|n['’]t\b", re.IGNORECASE)
GLUE = frozenset(re.findall(r"\S+", "i me my mine we our us a an the and or but is are am was were be been has have had do does of to in on at for with by from as it its this that who "
           "which he she they his her their him them s ali ali's named called name"))



def _words(text: str) -> set[str]:
    return {w if len(w) < 4 else w[:5].rstrip("s") for w in re.findall(r"[a-z0-9]+", text.lower().replace("’", "'")) if w not in GLUE}
