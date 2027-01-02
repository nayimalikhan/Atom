"""Who an email is really from, and which group it belongs to. Only code, and only from the sender and subject."""

import hashlib
import re
from email.utils import parseaddr

# Many unrelated people write from these, so there the whole address is the sender.
SHARED = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com", "yahoo.co.in", "icloud.com", "me.com", "proton.me", "protonmail.com",
          "aol.com", "zoho.com", "rediffmail.com", "substack.com", "beehiiv.com", "ghost.io", "medium.com", "mailchimpapp.com", "google.com", "googlegroups.com"}
KINDS = {"offers": "offers", "news": "news", "updates": "updates", "social": "social updates", "alerts": "alerts", "person": "emails"}
# About getting into an account. No rule may ever quiet these.
GUARD = re.compile(r"\b(?:security (?:alert|notice|warning)|(?:new|unusual|suspicious) (?:sign-?in|login|log-in|device|activity)|signed in|"
                   r"password|unauthori[sz]ed|hacked|compromised)\b", re.IGNORECASE)


def address(sender: str) -> tuple[str, str]:
    name, mail = parseaddr(sender)
    return " ".join(name.split()).strip("'\"")[:40], mail.lower()


def house(domain: str) -> str:
    """shop.example for both news.shop.example and shop.example."""
    parts = domain.lower().strip(".").split(".")
    both = len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in ("co", "com", "net", "org", "gov", "ac", "edu", "gen", "firm", "ind")
    return ".".join(parts[-3 if both else -2:])


def sender(mail: str) -> str:
    home = house(mail.rpartition("@")[2])
    return mail if home in SHARED else home


def checked(results: str, mail: str) -> str:
    """What Gmail itself found when the email arrived: pass, fail or nothing certain."""
    if not results.strip().lower().startswith("mx.google.com"):
        return ""
    found = re.search(r"\bdmarc=(pass|fail)\b", results, re.IGNORECASE)
    if found:
        about = re.search(r"header\.from=([\w.-]+)", results, re.IGNORECASE)
        return found[1].lower() if not about or house(about[1]) == house(mail.rpartition("@")[2]) else "fail"
    signed = re.findall(r"\bdkim=pass\b[^;]*?header\.[id]=@?([\w.@-]+)", results, re.IGNORECASE)
    return "pass" if any(house(s.rpartition("@")[2]) == house(mail.rpartition("@")[2]) for s in signed) else ""


def shape(subject: str) -> str:
    """The same for "Order 123 is on its way" and "Order 456 is on its way". Kept as a code, so no words are stored."""
    words = [w for w in re.findall(r"[^\W_]+", subject.lower()) if not any(c.isdigit() for c in w)]
    return hashlib.sha256(" ".join(words).encode()).hexdigest()[:16]


def called(name: str, kind: str) -> str:
    """SwiftCrate updates, but not "Shop News news"."""
    word = KINDS[kind]
    return name if name.lower().endswith(word) else f"{name} {word}"
