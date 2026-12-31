"""Spots private text before it can leave the Mac, and removes secrets before anything is stored.

These are fixed patterns. They are fast and predictable, and they will miss things. A second check
by the local AI is in the backlog.
"""

import re

_PRIVATE = re.compile(
    r"""
    \b[A-Z]{5}\d{4}[A-Z]\b                                   # PAN
    | \b(?:aadhaar|aadhar|passport|driving\ licen[cs]e|voter\ id|pan\ card|social\ security)\b
    | \b(?:diagnos(?:is|ed)|prescription|medical|blood\ (?:test|report)|biopsy|lab\ report)\b
    | \b(?:tax\ (?:return|filing|notice)|income\ tax|form\ 16|itr)\b
    | \b(?:bank\ (?:statement|account)|account\ number|ifsc|salary\ slip|payslip|cvv)\b
    | \b(?:password|passcode)\b
    """,
    re.VERBOSE | re.IGNORECASE,
)
_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
_SECRETS = [
    re.compile(r"\b(?:sk|pk|ghp|gho|xox[abp]|AIza)[-_]?[A-Za-z0-9_-]{12,}"),
    re.compile(r"(?i)\b(?:password|passcode|pin|cvv|otp)\s*(?:is|:|=)\s*\S+"),
]


def _is_card(match: re.Match) -> bool:
    digits = [int(c) for c in match.group() if c.isdigit()]
    doubled = [d if i % 2 == 0 else sum(divmod(2 * d, 10)) for i, d in enumerate(reversed(digits))]
    return sum(doubled) % 10 == 0


def looks_private(text: str) -> bool:
    return bool(_PRIVATE.search(text.replace("_", " "))) or any(_is_card(m) for m in _CARD.finditer(text))


def hide_secrets(text: str) -> str:
    for pattern in _SECRETS:
        text = pattern.sub("[removed]", text)
    return _CARD.sub(lambda m: "[removed]" if _is_card(m) else m.group(), text)
