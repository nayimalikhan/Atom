"""Spots private text before it can leave the Mac, and hides passwords, keys and card numbers from every AI.

These are fixed patterns. They are fast and predictable, and they will miss things. A second check
by the local AI is in the backlog.
"""

import re

REMOVED = "[removed]"
HIDDEN = "[hidden from AI by Atom, still there in the original]"

_PRIVATE = re.compile(
    r"""
    \b[A-Z]{5}\d{4}[A-Z]\b                                   # PAN
    | \b(?:aadhaar|aadhar|passport|driving\ licen[cs]e|voter\ id|pan\ card|social\ security)\b
    | \b(?:diagnos(?:is|ed)|prescription|medical|blood\ (?:test|report)|biopsy|lab\ report)\b
    | \b(?:therap(?:y|ist)|depress(?:ed|ion)|suicid\w+|self-harm|pregnan\w+|miscarriage|medications?|antidepressants?|hiv|divorce)\b
    | \b(?:tax\ (?:return|filing|notice)|income\ tax|form\ 16|itr)\b
    | \b(?:bank\ (?:statement|account)|account\ number|ifsc|salary\ slip|payslip|cvv)\b
    | \b(?:credit\ card|debit\ card|card\ (?:number|details)|net\ ?banking|upi\ (?:id|pin)|iban|cibil|credit\ score)\b
    | \b(?:invoices?|payments?\ (?:due|received|failed|details)|account\ balance|available\ balance|transactions?|loan|emi)\b
    | \b(?:salary|net\ worth|investments?|mutual\ funds?|demat|insurance\ policy|gst(?:in)?)\b
    | \b(?:password|passcode|api[ -]?key|access\ token|secret\ key|private\ key|recovery\ (?:key|code)|seed\ phrase|one-time\ code)\b
    """,
    re.VERBOSE | re.IGNORECASE,
)
_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
_SECRETS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL),
    re.compile(r"\b(?:sk|pk|ghp|gho|github_pat|glpat|xox[abp]|AIza|GOCSPX)[-_]?[A-Za-z0-9_-]{12,}"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]+|\b\d{8,10}:[\w-]{35}\b"),
    re.compile(r"(?i)\b(?:password|passcode|pin|cvv|otp|(?:api|secret|access|private)[ _-]?key|(?:access|auth|bearer|api)[ _-]?token|"
               r"client[ _-]?secret)[\"']?\s*(?:is|:|=)\s*\S+"),
]


def _is_card(match: re.Match) -> bool:
    digits = [int(c) for c in match.group() if c.isdigit()]
    doubled = [d if i % 2 == 0 else sum(divmod(2 * d, 10)) for i, d in enumerate(reversed(digits))]
    return sum(doubled) % 10 == 0


def looks_private(text: str) -> bool:
    return REMOVED in text or HIDDEN in text or any(p.search(text) for p in _SECRETS) or bool(_PRIVATE.search(text.replace("_", " "))) or any(_is_card(m) for m in _CARD.finditer(text))


def hide_secrets(text: str) -> str:
    for pattern in _SECRETS:
        text = pattern.sub(REMOVED, text)
    return _CARD.sub(lambda m: REMOVED if _is_card(m) else m.group(), text)
