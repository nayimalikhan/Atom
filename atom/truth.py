"""Keeps Atom's words true to what its tools really did.

An AI can say "deleted" without deleting anything. So every sentence is compared with the record of real
results before it is shown, and a claim that the record doesn't support never reaches the owner.
"""

import re

SAVING = r"(?:sav|creat|updat|replac|chang|edit|add|renam)(?:ed|ing)|written|overwritten"
DELETING = r"(?:delet|eras)(?:ed|ing)|gone|trashed"
EITHER = r"remov(?:ed|ing)"
ACTS = f"{SAVING}|{DELETING}|{EITHER}"
# What each tool's real "done" allows Atom to say.
MEANS = {"save_file": f"{SAVING}|{EITHER}", "delete_file": f"{DELETING}|{EITHER}"}
SAID_AS = {"save_file": ("Saved", "save"), "delete_file": ("Deleted", "delete")}

_FLAGS = re.IGNORECASE
_BREAK = re.compile(r"(?<=[.!?])\s+|\n+")
_BREAK_KEPT = re.compile(r".+?(?:(?<=[.!?])\s+|\n+|$)|\n+", re.DOTALL)
_NOT = re.compile(r"\b(?:not|no|nothing|never|none|cannot|without|before|until)\b|n[’']t\b", _FLAGS)
_ASKING = re.compile(
    r"^\W*(?:do|does|shall|should|would|can|could|what|which|how|if|once|when|where|whether)\b", _FLAGS)
_CARD = re.compile(r"\bwaiting (?:for|on) you|\bneeds? your (?:approval|yes|ok)\b|\bapproval card\b", _FLAGS)
_DONE = re.compile(r"^\W*(?:(?:it[’']s|it is|that[’']s|all) )?(?:all )?done\b", _FLAGS)
_PLAIN_CLAIM = re.compile(
    rf"^\W*(?:(?:ok|okay|understood|sure|right)\W+)?(?:now )?(?P<a>{ACTS})\b"
    rf"|(?:\bI(?:[’']ve|[’']m| have| am)?|(?:\b(?:it|that|they|files?|notes?|lists?)|\.\w{{2,4}}`?)"
    rf"(?:[’']s| has| have| is| was| are| were)(?: been)?)\s+"
    rf"(?:(?:now|just|already|successfully|been)\s+)*(?P<b>{ACTS})\b", _FLAGS)
_ANY_CLAIM = re.compile(
    rf"\b(?P<a>{ACTS})\b|\bI(?:[’']ll| will| am going to|[’']m going to)\s+(?:\w+\s+)?"
    r"(?P<b>save|create|update|replace|change|edit|add|rename|write|delete|erase|remove)\b", _FLAGS)

_WANTS_CHANGE = re.compile(
    r"\b(?:delete|erase|remove|save|replace|overwrite|rename|get rid of|clear out|bin|trash)\b", _FLAGS)
_LOOKING_BACK = re.compile(r"^\W*(?:what|which|did|have|has|when|where|why|who|was|were|is|are)\b", _FLAGS)
_ASKS_FOR_YES = re.compile(
    r"(?:^|[.!?]\s+)(?:shall I|should I|do you want me to|would you like me to|are you sure|can you confirm)\b"
    r"[^.!?\n]*\?", _FLAGS | re.MULTILINE)
_NODS = re.compile(r"^\W*(?:ok|okay|understood|sure|noted|got it|all ?right|on it|will do|consider it)\b", _FLAGS)


class Truth:
    """Judges one reply. `did` is the live list of (tool, target, status) from the permission gate."""

    def __init__(self, asked: str, did: list):
        self.did = did
        self.looking_back = bool(_LOOKING_BACK.search(asked))
        self.wants_change = not self.looking_back and bool(_WANTS_CHANGE.search(asked))

    def _tools(self, status: str) -> list[tuple[str, str]]:
        return [(tool, name) for tool, name, got in self.did if tool in MEANS and got.startswith(status)]

    @property
    def changed(self) -> bool:
        return bool(self._tools("done"))

    @property
    def waiting(self) -> bool:
        return bool(self._tools("waiting"))

    def false_claim(self, sentence: str) -> bool:
        """Does this sentence say something happened that the record doesn't show?"""
        if self.looking_back or _NOT.search(sentence):
            return False
        if _CARD.search(sentence):
            return not self.waiting
        if _ASKING.search(sentence):
            return False
        if _DONE.search(sentence):
            return self.waiting or not self.changed
        for claim in (_ANY_CLAIM if self.wants_change else _PLAIN_CLAIM).finditer(sentence):
            word = claim["a"] or claim["b"]
            waiting = {tool for tool, _ in self._tools("waiting")}
            allowed = [MEANS[tool] for tool, _ in self._tools("done") if tool not in waiting]
            if not any(re.fullmatch(means, word, _FLAGS) for means in allowed):
                return True
        return False

    def empty_words(self, reply: str) -> bool:
        """The owner asked for a change. Did the reply only nod, or ask for a yes that needs a card?"""
        if not self.wants_change or self.changed or self.waiting:
            return False
        nod = len(reply) < 80 and "?" not in reply and _NODS.search(reply)
        return bool(nod or _ASKS_FOR_YES.search(reply))

    @staticmethod
    def only_nods(text: str) -> bool:
        return len(text) < 40 and bool(_NODS.search(text))

    def facts(self) -> str:
        """What really happened, in Atom's own fixed words."""
        parts = [f"{SAID_AS[tool][0]} {name}." for tool, name in self._tools("done")]
        for tool, name in self._tools("waiting"):
            parts.append(f"I need your yes on the card before I {SAID_AS[tool][1]} {name}. It isn't done yet.")
        for tool, name in [*self._tools("failed"), *self._tools("refused")]:
            parts.append(f"I couldn't {SAID_AS[tool][1]} {name}.")
        return " ".join(dict.fromkeys(parts)) or "I haven't saved, changed or deleted anything."


class Screen:
    """Lets words through as they arrive, and closes at the first false claim.

    When the owner asked for a change, whole sentences are judged before any of it shows. Otherwise
    words flow one by one, so ordinary answers stay fast.
    """

    def __init__(self, truth: Truth):
        self.truth, self.held, self.sentence, self.closed = truth, "", "", False

    def feed(self, piece: str, last: bool = False) -> str:
        if self.closed:
            return ""
        self.held += piece
        if last:
            cut = len(self.held)
        elif self.truth.wants_change:
            cut = max((m.end() for m in _BREAK.finditer(self.held)), default=0)
        else:  # judge only whole words: "delet" is not yet "deleted"
            cut = max(self.held.rfind(" "), self.held.rfind("\n")) + 1
        ready, self.held, out = self.held[:cut], self.held[cut:], ""
        for part in _BREAK_KEPT.findall(ready) if self.truth.wants_change else re.findall(r"\S*\s*", ready):
            if part and self.truth.false_claim(self.sentence + part):
                self.closed, self.held = True, ""
                break
            self.sentence = _BREAK.split(self.sentence + part)[-1]
            out += part
        return out
