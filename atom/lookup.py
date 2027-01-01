"""Questions about the owner's real email, calendar, files, channels and workflows are answered only from a real look.

An AI can make up an inbox as easily as a story. So code reads from the question which accounts it is about, and no answer
reaches the owner before a tool has really looked there. What needs them in their email is told by code alone.
"""

import re

_WRITES = re.compile(r"^\W*(?:(?:hey|hi|ok|okay|so|and|atom|please|can you|could you|will you|help me(?: to)?|i (?:want|need) to|claude|gpt|ask|to)\W+)*"
                     r"(?:write|draft|compose|reword|rewrite|improve|send|design|create|make|build|translate|explain|remember|remind|add|put|book|move|cancel|delete|archive|forget|plan|discuss|brainstorm)\b|^\W*(?:how (?:do|can|could|should|would|to)|should|why (?:do|should))\b",
                     re.IGNORECASE)
_ASKS = re.compile(r"\?|^\W*(?:(?:hey|hi|ok|okay|so|and|atom|please|now|quickly|just)\W+)*(?:what|which|who|when|where|how|any|is|are|am|do|does|did|has|have|can|could|will|find|search|show|check|"
                   r"look|read|list|open|tell|see|give|summari[sz]e|sum up|go through)\b", re.IGNORECASE)
_MINE = r"\b(?:my|our)\s+(?:(?!own\b)[\w'’-]+\s+){0,3}?"
_MAIL = r"(?:e-?mails?|inbox(?:es)?|mailbox(?:es)?|gmail|mail)\b"
ABOUT = {  # what the question is about -> what has to be looked at before there is an answer
    "email": (re.compile(
        rf"{_MINE}{_MAIL}|\binbox\b|\b(?:any|new|unread|latest|recent|last|important|urgent)\s+(?:[\w'’-]+\s+){{0,2}}?(?:e-?mails?|mail)\b"
        rf"|\b(?:which|what|how many)\s+(?:[\w'’-]+\s+){{0,2}}?e-?mails?\s+(?:need|needs|came|come|arrived|did|do|have|has|are|were|is|was|still|from)\b"
        r"|\be-?mails?\s+(?:from|about|need\w*|that need\w*)\b|\b(?:did|has|have)\b.{1,40}\b(?:e-?mail(?:ed)?|writ(?:e|ten)|repl(?:y|ied)|answer(?:ed)?)\s+(?:to\s+)?(?:me|my)\b", re.IGNORECASE),
        {"find_email", "read_email"}),
    "calendar": (re.compile(
        rf"{_MINE}(?:calendar|schedule|agenda|diary|meetings?|appointments?)\b(?!\s+(?:app|tool)s?\b)|\b(?:on|in) the calendar\b|\bam i (?:free|busy)\b"
        r"|\b(?:do|did) (?:i|we) have (?:\w+ ){0,3}?(?:meetings?|calls?|events?|appointments?)\b", re.IGNORECASE), {"see_calendar"}),
    "Drive": (re.compile(rf"{_MINE}(?<!hard )(?<!external )(?:google )?drive\b(?! (?:home|to)\b)|\bgoogle drive\b|\b(?:in|on|from) drive\b", re.IGNORECASE), {"find_in_drive", "read_drive_file"}),
    "YouTube channels": (re.compile(
        r"\bhow (?:is|are|did|does|do|was|were)\s+(?:my|our|the)\s+(?:[\w'’-]+\s+){0,3}?(?:channels?|videos?|uploads?)\s+(?:do\b|doing|perform\w*|go\b|going)"
        r"|\bhow many (?:\w+ )?(?:views|subscribers|subs)\b|\bdid (?:my|our|the|today['’]s)\s+(?:[\w'’-]+\s+){0,2}?(?:videos?|uploads?)\s+(?:go|get|come|upload|publish)\w*\b", re.IGNORECASE), {"see_channels"}),
    "n8n workflows": (re.compile(
        r"\b(?:did|has|have|is|are|which|what)\b.{0,40}\b(?:workflows?|n8n)\b.{0,40}\b(?:fail\w*|br(?:eak|oke|oken)|ran|run|running|work(?:ing|ed)?|stop(?:ped)?|ok|okay|wrong)\b", re.IGNORECASE),
        {"see_workflows", "see_failure"}),
}
NEEDS_ME = re.compile(r"\bneeds? (?:(?:a|an|my) (?:\w+ )?(?:reply|answer|response|attention)|me|to be answered|answering)\b|\bwaiting (?:for|on) (?:me|my (?:reply|answer))\b", re.IGNORECASE)
LOOK_FIRST = ("(Note from Atom's own checks: you answered without looking, so nothing of it was shown. Call {tools} now, and answer only from what it returns. "
              "Never make up an email, event, file or number. Don't mention this note.)")


def topics(text: str) -> dict[str, set[str]]:
    """What this message asks Atom to look at, with the tools that can."""
    if len(text) > 400 or _WRITES.search(text) or not _ASKS.search(text):
        return {}
    return {name: tools for name, (asks, tools) in ABOUT.items() if asks.search(text)}


def needs_me(text: str) -> bool:
    """Only the plain question which emails need the owner. Anything that asks for more is left to the usual way."""
    return bool("email" in topics(text) and NEEDS_ME.search(text) and len(text.split()) <= 14 and not re.search(r"\b(?:and|then|from|about|why|draft|reply to)\b", text, re.IGNORECASE))


def side(text: str) -> str:
    """Personal or business, if the owner named one of them."""
    said = {s for s in ("personal", "business") if re.search(rf"\b{s}\b", text, re.IGNORECASE)}
    return said.pop() if len(said) == 1 else ""


def not_looked(names: list[str], failed: bool) -> str:
    what = " and ".join(names)
    return f"I couldn’t look at your {what} just now, so I won’t guess. Please try again in a moment." if failed else \
        f"I haven’t managed to look at your {what}, so I won’t guess what’s there. Ask me once more, or say exactly what to look for."
