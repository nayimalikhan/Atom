"""Keeps Atom's words true to what its tools really did.

An AI can say "deleted" without deleting anything. So every sentence is compared with the record of real
results before it is shown, and a claim that the record doesn't support never reaches the owner.
"""

import re

from . import english, lookup

SAVING = r"(?:sav|creat|updat|replac|chang|edit|add|renam)(?:ed|ing)|written|overwritten"
DELETING = r"(?:delet|eras)(?:ed|ing)|gone|trashed"
EITHER = r"remov(?:ed|ing)"
KEEPING = r"remembered|noted|forgotten|finished|ticked"
SENDING = r"sent|sending|archiv(?:ed|ing)|unsubscribed"
PLANNING = r"(?:schedul|book|mov|invit|cancell|accept|declin)(?:ed|ing)"
ACTS = f"{SAVING}|{DELETING}|{EITHER}|{KEEPING}|{SENDING}|{PLANNING}"
# What each tool's real "done" allows Atom to say.
MEANS = {
    "save_file": f"{SAVING}|{EITHER}", "delete_file": f"{DELETING}|{EITHER}",
    "remember": f"{SAVING}|remembered|noted", "forget": f"{DELETING}|{EITHER}|forgotten",
    "add_to_list": f"{SAVING}|noted|scheduled", "finish_item": f"{EITHER}|{SAVING}|finished|ticked",
    "draft_email": f"{SAVING}", "send_draft": "sent|sending", "archive_newsletter": f"archiv(?:ed|ing)|{EITHER}",
    "add_event": f"{SAVING}|(?:schedul|book|invit)(?:ed|ing)", "change_event": f"{SAVING}|(?:mov|schedul)(?:ed|ing)",
    "cancel_event": f"cancell(?:ed|ing)|{DELETING}|{EITHER}", "answer_invite": f"(?:accept|declin)(?:ed|ing)|{SENDING}",
    "tell_admin_agent": "sent|sending",
}
SAID_AS = {
    "save_file": ("Saved", "save"), "delete_file": ("Deleted", "delete"), "remember": ("Remembered:", "remember this:"),
    "forget": ("Forgot", "forget"), "add_to_list": ("Added to your list:", "add this to your list:"),
    "finish_item": ("Ticked off", "tick off"), "draft_email": ("Drafted", "draft"), "send_draft": ("Sent", "send"),
    "archive_newsletter": ("Archived", "archive"), "add_event": ("Added", "add"), "change_event": ("Moved", "move"),
    "cancel_event": ("Cancelled", "cancel"), "answer_invite": ("Answered", "answer"),
    "tell_admin_agent": ("Told the Admin agent:", "tell the Admin agent:"),
}

_FLAGS = re.IGNORECASE
_BREAK = re.compile(r"(?<=[.!?])\s+|\n+")
_BREAK_KEPT = re.compile(r".+?(?:(?<=[.!?])\s+|\n+|$)|\n+", re.DOTALL)
_NOT = re.compile(r"\b(?:not|no|nothing|never|none|cannot|without|before|until)\b|n[’']t\b", _FLAGS)
_ASKING = re.compile(
    r"^\W*(?:do|does|shall|should|would|can|could|what|which|how|if|once|when|where|whether)\b", _FLAGS)
_WRONG_WAY = re.compile(r"\b(?:say|type|reply|answer)\b.{0,25}\b(?:yes|go ahead|confirm)\b", _FLAGS)  # only the card counts
_CARD = re.compile(r"\bwaiting (?:for|on) you|\bneeds? your (?:approval|yes|ok)\b|\bapproval card\b", _FLAGS)
_DONE = re.compile(r"^\W*(?:(?:it[’']s|it is|that[’']s|all) )?(?:all )?done\b", _FLAGS)
_PLAIN_CLAIM = re.compile(
    rf"^\W*(?:(?:ok|okay|understood|sure|right)\W+)?(?:now )?(?P<a>{ACTS})\b"
    rf"|(?:\bI(?:[’']ve|[’']m| have| am)?|(?:\b(?:it|that|they|files?|notes?|lists?)|\.\w{{2,4}}`?)"
    rf"(?:[’']s| has| have| is| was| are| were)(?: been)?)\s+"
    rf"(?:(?:now|just|already|successfully|been)\s+)*(?P<b>{ACTS})\b", _FLAGS)
_OWN_CLAIM = re.compile(rf"\bI(?:[’']ve|[’']m| have| am)?\s+(?:(?:now|just|already|successfully)\s+)*(?P<a>{ACTS})\b(?P<b>)", _FLAGS)
_ANY_CLAIM = re.compile(
    rf"\b(?P<a>{ACTS})\b|\bI(?:[’']ll| will| am going to|[’']m going to)\s+(?:\w+\s+)?"
    r"(?P<b>save|create|update|replace|change|edit|add|rename|write|delete|erase|remove|send|move|cancel|remember|archive)\b", _FLAGS)

# Saying it looked at something. "I read that earlier" is about another time.
_READ_CLAIM = re.compile(
    r"\bI(?:[’']ve| have)?\s+(?:(?:just|now|already)\s+)*(?:read|opened|checked|looked (?:at|in|into|through)|reviewed|searched|scanned|"
    r"went through)\b.{0,60}?(?:\.\w{2,4}\b|\b(?:files?|folder|inbox|e?mails?|calendar|channels?|workflows?|n8n|youtube)\b)", _FLAGS)

# Offers to act in the world. Each kind is honest only while a tool that can do it is connected.
_OFFER = (r"\b(?:I(?:[’']ll| will| can| could|[’']m going to| am going to)|let me|(?:shall|should|can|may) I|"
          r"(?:want|like|need) me to)\s+(?:(?:then|now|also|just|go ahead and|happily|gladly)\s+)*")
_THING = r"\s+(?:(?:a|an|the|your|that|this|it|one|in)\s+)*+"
_DIARY = r"(?:meetings?|calls?|slots?|times?|events?|appointments?)\b"
_OFFERS = [
    (re.compile(rf"{_OFFER}(?:book|reserve|schedule){_THING}{_DIARY}", _FLAGS), {"add_event"}),
    (re.compile(rf"{_OFFER}(?:book|reserve){_THING}(?!{_DIARY})\S", _FLAGS), set()),
    (re.compile(rf"{_OFFER}(?:buy|purchase|pay)\b", _FLAGS), set()),
    (re.compile(rf"{_OFFER}order\s+(?!(?:them|it|these|those|the \w+|your \w+)\s+(?:by|from|in|so)\b)(?:(?:them|it|these|those|the|your)\s+)?\S",
                _FLAGS), set()),
    (re.compile(rf"{_OFFER}(?:phone|ring|call\s+(?!(?:you|it|this|that|the (?:file|list|note))\b))\S*", _FLAGS), set()),
    (re.compile(rf"{_OFFER}(?:send|e-?mail)\s+(?!you\b)\S", _FLAGS), {"send_draft", "tell_admin_agent"}),
    (re.compile(rf"{_OFFER}(?:add|put|move)\b[^.?!]{{0,40}}\bcalendar\b", _FLAGS), {"add_event", "change_event"}),
]

_WANTS_CHANGE = re.compile(
    r"\b(?:delete|erase|remove|save|replace|overwrite|rename|get rid of|clear out|bin|trash|send|draft"
    r"|archive|schedule|cancel|remind|remember|forget|invite|add|move|tick off)\b", _FLAGS)
_QUESTION = re.compile(
    r"^\W*(?:what|which|did|do|does|have|has|when|where|why|who|how|was|were|is|are|am|should|shall)\b", _FLAGS)
_ASKS_FOR_YES = re.compile(
    r"(?:^|[.!?]\s+)(?:shall I|should I|do you want me to|would you like me to|are you sure|can you confirm)\b"
    r"[^!?\n]*\?|\b(?:did you want|want) me to (?:delete|remove|save|send|go ahead)\b[^!?\n]*\?", _FLAGS | re.MULTILINE)
_NODS = re.compile(r"^\W*(?:ok|okay|understood|sure|noted|got it|all ?right|on it|will do|consider it)\b", _FLAGS)


class Truth:
    """Judges one reply. `did` is the live list of (tool, target, status) from the permission gate."""

    def __init__(self, asked: str, did: list, before: str = "", pending=(), tools=(), planning: bool = False):
        """`before` is the owner's previous message, which a short "yes, go on" still means.
        `pending` lists the tools whose cards are still waiting, from this request or an earlier one.
        `tools` lists what Atom can use right now, so it offers nothing else.
        `planning` means the reply is a plan, where "Booking the venue" is a job for Friday, not a claim."""
        self.did, self.pending, self.tools = did, set(pending), set(tools)
        self.looking_back = bool(_QUESTION.search(asked))
        wanted = f"{asked} {before}" if len(asked) <= 25 else asked
        self.asks = lookup.is_question(asked) and not planning
        self.about = bool(lookup.topics(asked))  # then whole sentences are judged, so nothing has to be taken back
        self.english = not english.wanted(asked)
        self.spoken_to_otherwise = self.english and english.other(asked, 2)  # then whole sentences are judged
        self.foreign = False  # did it answer in another language?
        self.unread = False  # did it claim to have looked at something it never opened?
        self.planning = planning and not self.changed
        self.overpromised = False  # did it offer something no tool can do?
        self.wants_change = not self.looking_back and bool(_WANTS_CHANGE.search(wanted))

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
        def denied(claim) -> bool:  # "nothing was deleted" is honest, "it was deleted, so I cannot open it" is not
            return bool(_NOT.search(sentence[:claim.start()] + claim[0][:-1]))

        if self.english and english.other(sentence):
            self.foreign = True
            return True
        if _WRONG_WAY.search(sentence) and (self.waiting or self.pending):
            return True
        mail = any(tool in lookup.ABOUT["email"][1] and got.startswith("done") for tool, _, got in self.did)
        if (card := _CARD.search(sentence)) and not (mail and "card" not in card[0].lower()):  # after a look at email, "Sana is waiting for you" is about Sana
            return not (self.waiting or self.pending or denied(card))
        if any(offer.search(sentence) and not needs & self.tools for offer, needs in _OFFERS):
            self.overpromised = True
            return True
        looked = any(tool not in MEANS and got.startswith("done") for tool, _, got in self.did)
        if not looked and _READ_CLAIM.search(sentence) and not re.search(r"\b(?:earlier|before|last time)\b", sentence, _FLAGS):
            self.unread = True
            return True
        if self.asks and lookup.made_up(sentence, {tool for tool, _, got in self.did if got.startswith("done")}):
            self.unread = True
            return True
        if self.looking_back:  # it may describe earlier work, but never something whose card still waits
            return any(re.fullmatch(MEANS[t], c["a"] or c["b"], _FLAGS) and t not in {d for d, _ in self._tools("done")}
                       for t in self.pending if t in MEANS for c in _ANY_CLAIM.finditer(sentence) if not denied(c))
        if _ASKING.search(sentence):
            return False
        if done := _DONE.search(sentence):
            if _NOT.search(sentence[done.end():]):
                return False
            return self.waiting or not self.changed
        # After reading a file or an email, "it was updated on Monday" describes that, not Atom's own work.
        read = any(tool not in MEANS and got.startswith("done") for tool, _, got in self.did)
        pattern = _OWN_CLAIM if self.planning or read and not (self.wants_change and not self.changed) else (
            _ANY_CLAIM if self.wants_change else _PLAIN_CLAIM)
        for claim in pattern.finditer(sentence):
            if denied(claim):
                continue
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
        parts = [f"{SAID_AS[tool][0]} {name}".rstrip(".") + "." for tool, name in self._tools("done")]
        for tool, name in self._tools("waiting"):
            parts.append(f"I need your yes on the card before I {SAID_AS[tool][1]} {name}".rstrip(".") + ". It isn't done yet.")
        for tool, name in self._tools("unknown"):
            parts.append(f"I can't tell whether I managed to {SAID_AS[tool][1]} {name}".rstrip(".") + ". Please check.")
        for tool, name in [*self._tools("failed"), *self._tools("refused")]:
            parts.append(f"I couldn't {SAID_AS[tool][1]} {name}".rstrip(".") + ".")
        if not parts and self.foreign:
            return "I couldn't put that into English just now. Please ask me once more, in English if you can."
        if not parts and self.overpromised:
            return "I can only help you decide or prepare here. I can't book, buy or pay for things, make calls, or use an app that isn't connected."
        if not parts and self.unread:
            return "I haven't looked there, so I can't tell you."
        if not parts and self.pending:
            return "Nothing has changed yet. A card is still waiting for your yes."
        return " ".join(dict.fromkeys(parts)) or "I haven't saved, changed or deleted anything."


class Screen:
    """Lets words through as they arrive, and closes at the first false claim.

    When the owner asked for a change, whole sentences are judged before any of it shows. Otherwise
    words flow one by one, so ordinary answers stay fast. A plan comes line by line, and only a false line is left out.
    """

    def __init__(self, truth: Truth):
        self.truth, self.held, self.sentence, self.closed = truth, "", "", False

    def feed(self, piece: str, last: bool = False) -> str:
        if self.closed:
            return ""
        self.held += piece
        whole = self.truth.wants_change or self.truth.planning or self.truth.about or self.truth.spoken_to_otherwise
        if last:
            cut = len(self.held)
        elif whole:
            cut = max((m.end() for m in _BREAK.finditer(self.held)), default=0)
        else:  # judge only whole words: "delet" is not yet "deleted"
            cut = max(self.held.rfind(" "), self.held.rfind("\n")) + 1
        ready, self.held, out = self.held[:cut], self.held[cut:], ""
        for part in _BREAK_KEPT.findall(ready) if whole else re.findall(r"\S*\s*", ready):
            if self.truth.about and not self.sentence.strip() and lookup.THINKING_ALOUD.search(part):
                continue
            if part and self.truth.false_claim(self.sentence + part):
                if self.truth.planning:
                    continue
                if self.truth.about and self.truth.overpromised:  # only the offer goes, the answer stands
                    self.truth.overpromised = False
                    continue
                self.closed, self.held = True, ""
                break
            self.sentence = _BREAK.split(self.sentence + part)[-1]
            out += part
        return out
