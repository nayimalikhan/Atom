"""Questions about the owner's real email, calendar, files, channels and workflows are answered only from a real look.

An AI can make up an inbox as easily as a story. So code reads from the question which accounts it is about, and no answer
reaches the owner before a tool has really looked there. What needs them in their email is told by code alone.
"""

import re
from datetime import date, datetime, time, timedelta

_WRITES = re.compile(r"^\W*(?:(?:hey|hi|ok|okay|so|and|atom|please|can you|could you|will you|help me(?: to)?|i (?:want|need) to|claude|gpt|ask|to)\W+)*"
                     r"(?:write|draft|compose|reword|rewrite|improve|send|design|create|make|build|translate|explain|remember|remind|add|put|book|move|cancel|delete|archive|forget|plan|discuss|brainstorm)\b|^\W*(?:how (?:do|can|could|should|would|to)|should|why (?:do|should))\b",
                     re.IGNORECASE)
_ASKS = re.compile(r"\?|^\W*(?:(?:hey|hi|ok|okay|so|and|atom|please|now|quickly|just)\W+)*(?:what|which|who|when|where|how|any(?:thing|one|body)?|is|are|am|do|does|did|has|have|can|could|will|find|search|show|check|"
                   r"look|read|list|open|tell|see|give|summari[sz]e|sum up|go through)\b", re.IGNORECASE)
_MINE = r"\b(?:my|our)\s+(?:(?!own\b)[\w'’-]+\s+){0,3}?"
_MAIL = r"(?:e-?mails?|inbox(?:es)?|mailbox(?:es)?|gmail|mail)\b"
ABOUT = {  # what the question is about -> what has to be looked at before there is an answer
    "email": (re.compile(
        rf"{_MINE}{_MAIL}|\binbox\b|\b(?:any|new|unread|latest|recent|last|important|urgent)\s+(?:[\w'’-]+\s+){{0,2}}?(?:e-?mails?|mail)\b"
        rf"|\b(?:which|what|how many)\s+(?:[\w'’-]+\s+){{0,2}}?e-?mails?\s+(?:need|needs|came|come|arrived|did|do|have|has|are|were|is|was|still|from)\b"
        r"|\be-?mails?\s+(?:from|about|need\w*|that need\w*)\b|\b(?:did|has|have)\b.{1,40}\b(?:e-?mail(?:ed)?|writ(?:e|ten)|repl(?:y|ied)|answer(?:ed)?)\s+(?:to\s+)?(?:me|my)\b"
        r"|\bwho(?:['’]s| has| have| did| is|)\s+(?:\w+\s+)?(?:wrote|written|write|e-?mail(?:ed)?|mailed|repl(?:y|ied)|responded|contacted|messag(?:ed|ing))\s+(?:(?:back )?to\s+)?(?:me|us|back|today|yesterday|this|last|lately|recently)\b"
        r"|\b(?:did|has|have|is|are) (?:there )?(?:any(?:thing|one|body)|something) (?:[\w'’-]+ ){0,3}?(?:arrive[ds]?|come in|came in|land(?:ed)?|for me to (?:answer|reply)|(?:wr(?:ote|itten|ite)|e-?mail(?:ed)?) (?:to )?(?:me|us)|repl(?:y|ied))\b|\b(?:anyone|anybody|someone) waiting (?:for|on) (?:me|my)\b"
        r"|\b(?:did|has|have)\b.{1,40}\b(?:got(?:ten)?|get|come|came) back to me\b|\b(?:did|has|have) (?!(?:i|you|we|it|atom|claude|gpt|chatgpt)\b)(?:the |my )?[\w'’-]+(?: [\w'’-]+)? (?:repl(?:y|ied)|respond(?:ed)?|answer(?:ed)?|writ(?:e|ten)|e-?mail(?:ed)?)(?: (?:yet|already|back|today|to (?:me|us)))?\W*$"
        r"|\b(?:forgotten|forgot|yet|still (?:have|need)|need|have(?:n['’]t)?) to (?:answer|reply|respond)\b|\bhaven['’]t (?:answered|replied)\b"
        r"|\b(?:quiet|busy)\b.{0,25}\b(?:messages|e-?mails?)\b|\b(?:any|new|unread) messages\b", re.IGNORECASE),
        {"find_email", "read_email"}),
    "calendar": (re.compile(
        rf"{_MINE}(?:calendar|schedule|agenda|diary|meetings?|appointments?)\b(?!\s+(?:app|tool)s?\b)|\b(?:on|in) the calendar\b|\bam i (?:free|busy)\b"
        r"|\b(?:do|did) (?:i|we) have (?:\w+ ){0,3}?(?:meetings?|calls?|events?|appointments?)\b"
        r"|\bwhat (?:have|do) i (?:got |have )?(?:on|planned|coming up)\b|\bwhat(?:['’]s| is) (?:on|happening|coming up)(?: for me)? (?:today|tomorrow|tonight|this|next|on)\b|\bwhen (?:am i|do i|are we|will i) (?:\w+ )?(?:meet\w*|seeing|calling|talking)\b", re.IGNORECASE), {"see_calendar"}),
    "Drive": (re.compile(rf"{_MINE}(?<!hard )(?<!external )(?:google )?drive\b(?! (?:home|to)\b)|\bgoogle drive\b|\b(?:in|on|from) drive\b", re.IGNORECASE), {"find_in_drive", "read_drive_file"}),
    "YouTube channels": (re.compile(
        r"\bhow (?:is|are|did|does|do|was|were)\s+(?:my|our|the)\s+(?:[\w'’-]+\s+){0,3}?(?:channels?|videos?|uploads?)\s+(?:do\b|doing|perform\w*|go\b|going)"
        r"|\bhow many (?:\w+ )?(?:views|subscribers|subs)\b|\bdid (?:my|our|the|today['’]s)\s+(?:[\w'’-]+\s+){0,2}?(?:videos?|uploads?)\s+(?:go|get|come|upload|publish)\w*\b", re.IGNORECASE), {"see_channels"}),
    "n8n workflows": (re.compile(
        r"\b(?:did|has|have|is|are|which|what)\b.{0,40}\b(?:workflows?|n8n)\b.{0,40}\b(?:fail\w*|br(?:eak|oke|oken)|ran|run|running|work(?:ing|ed)?|stop(?:ped)?|ok|okay|wrong)\b", re.IGNORECASE),
        {"see_workflows", "see_failure"}),
}
# These can also be answered from the chat or from memory, so they only count while the mailbox is there to look in.
PERHAPS = re.compile(r"\bwhat (?:did|does|do) (?!(?:i|you|we|it|this|that|atom|claude|gpt)\b)[\w'’-]+(?: [\w'’-]+)? (?:want|write|ask(?: for)?|need|send)\b", re.IGNORECASE)
NEEDS_ME = re.compile(r"\b(?:forgotten|forgot|yet|still (?:have|need)|have(?:n['’]t)?) to (?:answer|reply|respond)\b|\bhaven['’]t (?:answered|replied)\b|\bneeds? (?:(?:a|an|my) (?:\w+ )?(?:reply|answer|response|attention)|me|to be answered|answering)\b|\bwaiting (?:for|on) (?:me|my (?:reply|answer))\b", re.IGNORECASE)
LOOK_FIRST = ("(Note from Atom's own checks: you answered without looking, so nothing of it was shown. Call {tools} now, and answer only from what it returns. "
              "Never make up an email, event, file or number. Don't mention this note.)")


# What an answer may only say after a look: what came in or didn't, and how the calendar stands.
_NEWS = r"(?:e-?mails?|mails?|messages?|repl(?:y|ies)|inbox(?:es)?|mailbox(?:es)?)"
_MANY = r"(?:no|none|one|two|three|four|five|six|several|\d+|(?:some |a |an )?(?:new|urgent|unread))"
CLAIMS = {
    "email": re.compile(rf"\b(?:you(?:['’]ve| have)(?: got)?|there (?:is|are|were|was)|i(?:['’]ve)? (?:see|found|have found)) (?:\w+ )?{_MANY}\b[^.?!]{{0,20}}\b{_NEWS}\b"
                        rf"|\b{_MANY}\b[^.?!]{{0,20}}\b{_NEWS}\b[^.?!]{{0,20}}\b(?:arrived|came in|come in|needs? (?:you|your)|waiting for you)\b"
                        rf"|\byour (?:\w+ )?(?:inbox|mailbox|e-?mail) (?:is (?:empty|clear|full)|has|shows|looks|contains)\b"
                        rf"|\b(?:has|have|hasn['’]t|haven['’]t|not|just|she|he|they|\w+['’]s) (?:\w+ )?(?:e-?mailed|written to|written back to|replied to|got(?:ten)? back to) you\b"
                        rf"|\b(?:nothing|no one|nobody)(?:['’]s| has)? (?:\w+ ){{0,2}}?(?:arrived|came in|come in|replied|written to you|wrote to you|e-?mailed)\b", re.IGNORECASE),
    "calendar": re.compile(r"\byour (?:\w+ )?(?:calendar|diary) (?:is (?:empty|clear|free|full|open)|has|shows|looks)\b"
                           r"|\byou(?:['’]ve| have)(?: got)? (?:no|nothing|two|three|four|\d+) (?:[\w'’-]+ ){0,2}?(?:meetings?|calls?|events?|appointments?)\b", re.IGNORECASE),
}
_HEDGED = re.compile(r"\bif\b|\?|\bcan['’]?t\b|\bcannot\b|\bdon['’]t have access\b|\byou (?:said|told|mentioned)\b", re.IGNORECASE)
# The small AI sometimes says its own thinking out loud.
THINKING_ALOUD = re.compile(r"^\W*(?:the (?:owner|user)(?:['’]s)? (?:is |has |wants|asks|asked|question|needs)|i (?:need|have|should|must)(?: to)? (?:first )?(?:search|check|look|use|call|find)\b|let me (?:search|check|look|find)\b)", re.IGNORECASE)


def is_question(text: str) -> bool:
    return len(text) <= 400 and bool(_ASKS.search(text)) and not _WRITES.search(text)


def topics(text: str, connected: bool = False) -> dict[str, set[str]]:
    """What this message asks Atom to look at, with the tools that can."""
    if not is_question(text):
        return {}
    return {name: tools for name, (asks, tools) in ABOUT.items() if asks.search(text) or connected and name == "email" and PERHAPS.search(text)}


def made_up(sentence: str, done: set[str]) -> str:
    """Does this tell how the mailbox or calendar stands, though no tool looked there? Then it names which."""
    return next((name for name, says in CLAIMS.items() if says.search(sentence) and not ABOUT[name][1] & done and not _HEDGED.search(sentence)), "")


def near(day: date) -> str:
    """So no AI has to work out which day a date is."""
    return {-1: " (yesterday)", 0: " (today)", 1: " (tomorrow)"}.get((day - date.today()).days, "")


_TODAY = re.compile(r"\b(?:today|tonight|this (?:morning|afternoon|evening))\b", re.IGNORECASE)
_PILE = re.compile(r"\bneeds? (?:me|reply)\b", re.IGNORECASE)


def mail_query(text: str, query: str) -> str:
    """The small AI likes to search for "needs me" whatever was asked. Code keeps that for the question it is meant for,
    because it would leave out every email that only tells the owner something."""
    rest = " ".join(_PILE.sub(" ", query).split())
    if rest == query.strip() or (not rest and NEEDS_ME.search(text)):
        return query
    days = [] if re.search(r"\b(?:newer_than|older_than|after|before):", rest) else \
        [f"after:{int(datetime.combine(date.today(), time()).timestamp())}"] if _TODAY.search(text) else \
        [f"after:{int(datetime.combine(date.today() - timedelta(1), time()).timestamp())}"] if re.search(r"\byesterday\b", text, re.IGNORECASE) else \
        ["newer_than:7d"] if re.search(r"\bthis week\b", text, re.IGNORECASE) else []
    return " ".join([rest or "in:inbox", *days])


def needs_me(text: str) -> bool:
    """Only the plain question which emails need the owner. Anything that asks for more is left to the usual way."""
    return bool("email" in topics(text) and NEEDS_ME.search(text) and len(text.split()) <= 14 and not re.search(r"\b(?:and|then|from|about|why|draft|reply to)\b", text, re.IGNORECASE))


def side(text: str) -> str:
    """Personal or business, if the owner named one of them."""
    said = {s for s in ("personal", "business") if re.search(
        rf"\b{s}\s+(?:google )?(?:e-?mails?|mail|inbox|mailbox|gmail|calendar|diary|schedule|agenda|drive|account|files?|folders?|side|one)\b|\b(?:my|the|in|on|for) {s}\W*$", text, re.IGNORECASE)}
    return said.pop() if len(said) == 1 else ""


def not_looked(names: list[str], failed: bool) -> str:
    what = " and ".join(names)
    return f"I couldn’t look at your {what} just now, so I won’t guess. Please try again in a moment." if failed else \
        f"I haven’t managed to look at your {what}, so I won’t guess what’s there. Ask me once more, or say exactly what to look for."
