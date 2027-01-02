"""Spots private text before it can leave the Mac, and hides passwords, keys and card numbers from every AI.

These are fixed patterns. They are fast and predictable, and they will miss things. A second check
by the local AI is in the backlog.
"""

import re

REMOVED = "[removed]"
AILMENTS = (r"\b(?:adhd|autis(?:m|tic)|asperger\w*|dyslexi[ac]|dyspraxia|ocd|ptsd|bipolar|schizo\w+|anxiety|panic\ attacks?|bulimi[ac]|anorexi[ac]|insomnia|epilep\w+|migraines?|asthma\w*"
            r"|diabet\w+|cancer|tumou?r|arthritis|thyroid|pcos|endometriosis|hepatitis|tuberculosis|cholesterol|hypertension|blood\ (?:pressure|sugar)|celiac|coeliac|crohn'?s|alcoholi\w+|addict(?:ed|ion)\ to)\b")
HIDDEN = "[hidden from AI by Atom, still there in the original]"

_PRIVATE = re.compile(
    r"""
    \b[A-Z]{5}\d{4}[A-Z]\b                                   # PAN
    | \b(?:aadhaar|aadhar|passport|driving\ licen[cs]e|voter\ id|pan\ card|social\ security)\b
    | \b(?:diagnos(?:is|ed)|prescription|medical|blood\ (?:test|report)|biopsy|lab\ report)\b
    | \b(?:therap(?:y|ist)|depress(?:ed|ion)|suicid\w+|self-harm|pregnan\w+|miscarriage|medications?|antidepressants?|hiv|divorce)\b
    | """ + AILMENTS + r"""
    | \b(?:tax\ (?:return|filing|notice)|income\ tax|form\ 16|itr)\b
    | \b(?:bank\ (?:statement|account)|account\ number|ifsc|salary\ slip|payslip|cvv)\b
    | \b(?:credit\ card|debit\ card|card\ (?:number|details)|net\ ?banking|upi\ (?:id|pin)|iban|cibil|credit\ score)\b
    | \b(?:invoices?|payments?\ (?:due|received|failed|details)|account\ balance|available\ balance|transactions?|loan|emi)\b
    | \b(?:salary|net\ worth|investments?|mutual\ funds?|demat|insurance\ policy|gst(?:in)?)\b
    | \b(?:password|passcode|api[ -]?key|access\ token|secret\ key|private\ key|recovery\ (?:key|code)|seed\ phrase|one-time\ code)\b
    """,
    re.VERBOSE | re.IGNORECASE,
)
# Email that stays shut: money, and anything that opens an account. Judged by who sent it and its subject.
_SHUT = re.compile(
    r"""
    \b\w*bank\w*\b | \b(?:paypal|razorpay|stripe|paytm|phonepe|gpay|google\ pay|zerodha|groww|upstox|visa|mastercard|amex|amazon\ pay)\b
    | \b(?:e-?)?statements?\b(?!\ of\ work) | \b(?:credit|debit)\ card\b | \bcard\ ending\b | \b(?:net\ ?banking|upi|iban|ifsc|neft|rtgs|imps|cvv|cibil)\b
    | \b(?:invoices?|payments?|receipts?|transactions?|refunds?|billing|your\ bill|balance|loan|emi|salary|pay\ ?slips?|wire\ transfer|withdrawals?|deposits?)\b
    | \b(?:tax(?:es|ation)?|itr|form\ 16|gst|demat|mutual\ funds?|investments?|dividends?|insurance)\b | \b(?:debited|credited)\b
    | \b(?:otp|pin|pass(?:word|code|key)s?|api\ key|access\ token|one-time|two-factor|2fa)\b
    | \b(?:verification|security|login|log-in|sign-in|access|confirmation|recovery|backup)\ (?:codes?|link)\b | \bverify\ your\b | \breset\ your\b
    """, re.VERBOSE | re.IGNORECASE)
# Signs inside an ordinary-looking email. Merely mentioning an invoice doesn't shut it.
_SHUT_INSIDE = re.compile(
    r"""
    \b(?:account|a/c)\ (?:number|no\b|ending|balance) | \b(?:available|outstanding|closing)\ balance\b | \b(?:debited|credited)\b
    | \bifsc\b | \biban\b | \bcvv\b | \bcard\ (?:number|ending) | \bbank\ (?:statement|details|account) | \bupi\ (?:id|pin|ref)
    | \b(?:otp|one-time\ (?:code|password|pin)|(?:verification|security|login|sign-in)\ code)\b
    """, re.VERBOSE | re.IGNORECASE)
# Never in what Claude reads about the owner's memory, even where it may read private notes.
_MONEY = re.compile(
    r"""
    [$€£₹]\s?\d | \b\d[\d,.]*\s?(?:k|usd|inr|eur|gbp|rs|lakhs?|crores?|dollars?|rupees?|euros?)\b | \brs\.?\s?\d
    | \b(?:money|salar(?:y|ies)|earn(?:s|ed|ing|ings)?|income|wages?|paid|pays?|payments?|budgets?|savings?|debts?|loans?|emi|mortgage|rent|invest\w*|stocks?|shares?\ in|crypto\w*|bitcoin|funds?|pension|insurance|tax(?:es)?
      |bank\w*|credit|debit|upi|wealth\w*|net\ worth|afford\w*|broke|bankrupt\w*|financ\w+|expenses?|spend(?:s|ing)?\ (?:on|about|up)|costs?\ me|inherit\w*|dollars?|rupees?|euros?|lakhs?|crores?)\b
    """, re.VERBOSE | re.IGNORECASE)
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


def money_or_secret(text: str) -> bool:
    """Money, accounts, and anything that opens one. A long number counts too, whatever it is."""
    return hide_secrets(text) != text or REMOVED in text or bool(_MONEY.search(text) or _SHUT_INSIDE.search(text) or re.search(r"\d(?:[ -]?\d){6,}", text)
                                                                 or re.search(r"(?i)\b(?:pass(?:word|code|key)s?|pin(?= (?:is|code|number))|otp|cvv|api key|secret key|recovery (?:key|code)|seed phrase|passport|aadhaa?r|pan card)\b", text))


def stays_shut(about: str, inside: str = "") -> bool:
    """Is this email about money or a way into an account? `about` is the sender and the subject."""
    return bool(_SHUT.search(about.replace("_", " ")) or _SHUT_INSIDE.search(inside)) or any(p.search(about + " " + inside) for p in _SECRETS) \
        or any(_is_card(m) for m in _CARD.finditer(inside))


def hide_secrets(text: str) -> str:
    for pattern in _SECRETS:
        text = pattern.sub(REMOVED, text)
    return _CARD.sub(lambda m: REMOVED if _is_card(m) else m.group(), text)
