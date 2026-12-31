"""Gmail: search, read and draft freely. Sending exactly what the owner saw, once, and only after a yes."""

import base64
import hashlib
import html
import re
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from email.utils import formataddr, getaddresses, parsedate_to_datetime

from ..tools import BETWEEN, Tool, ToolError, Unsure
from .google import Google

SHOWN = ("From", "To", "Cc", "Subject", "Date", "Reply-To", "Message-ID", "References", "List-Unsubscribe")


def _headers(message: dict) -> dict:
    return {h["name"].lower(): h["value"] for h in message.get("payload", {}).get("headers", [])}


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")


def _body(part: dict) -> str:
    """The plain text of an email, or its web version with the code taken out."""
    texts = {"text/plain": "", "text/html": ""}

    def walk(p):
        kind = p.get("mimeType", "")
        if kind in texts and not p.get("filename") and (data := p.get("body", {}).get("data")):
            texts[kind] += _decode(data)
        for inner in p.get("parts", []):
            walk(inner)

    walk(part)
    if texts["text/plain"].strip():
        return texts["text/plain"].strip()
    plain = re.sub(r"(?is)<(style|script|head).*?</\1>|<!--.*?-->", " ", texts["text/html"])
    plain = re.sub(r"(?i)<(br|/p|/div|/tr|/li|/h\d)\b[^>]*>", "\n", plain)
    plain = html.unescape(re.sub(r"<[^>]+>", " ", plain))
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t\u200b\u200c\xa0]+", " ", plain)).strip()


def _when(headers: dict) -> str:
    try:
        return parsedate_to_datetime(headers["date"]).astimezone().strftime("%a %d %b, %H:%M")
    except (KeyError, ValueError, TypeError):
        return "unknown time"


class Mail:
    name = "Gmail"

    def __init__(self, google: Google):
        self.google = google

    @property
    def ready(self) -> bool:
        return bool(self.google.accounts("mail"))

    def _split(self, email_id: str) -> tuple[str, str]:
        account, _, one = email_id.strip().partition("/")
        if not re.fullmatch(r"[\w-]+", one):
            raise ToolError("I need the email's id, as shown in the list.")
        return self.google.account(account)["id"], one

    def _get(self, email_id: str, full: bool = False) -> dict:
        account, one = self._split(email_id)
        params = {"format": "full"} if full else {"format": "metadata", "metadataHeaders": list(SHOWN)}
        return self.google.call(account, "GET", "gmail", f"/messages/{one}", params=params)

    def search(self, query: str, most: int = 12) -> list[dict]:
        """Newest first, across every inbox."""
        def ids(account):
            found = self.google.call(account["id"], "GET", "gmail", "/messages", params={"q": query, "maxResults": most})
            return [f"{account['id']}/{m['id']}" for m in found.get("messages", [])]

        with ThreadPoolExecutor(8) as pool:
            wanted = [i for group in pool.map(ids, self.google.accounts("mail")) for i in group]
            raw = list(pool.map(self._get, wanted))
        rows = []
        for email_id, message in zip(wanted, raw, strict=True):
            head, labels = _headers(message), message.get("labelIds", [])
            rows.append({
                "id": email_id, "at": int(message.get("internalDate", 0)) / 1000, "from": head.get("from", ""),
                "subject": head.get("subject", "(no subject)"), "when": _when(head), "unread": "UNREAD" in labels,
                "snippet": html.unescape(message.get("snippet", "")), "newsletter": "list-unsubscribe" in head,
                "thread": message.get("threadId"), "mine": "SENT" in labels,
            })
        return sorted(rows, key=lambda r: -r["at"])

    def needing_a_reply(self, days: int = 3) -> list[dict]:
        """Email from people, still in the inbox, where the last word isn't the owner's. No AI is involved."""
        rows = self.search(f"in:inbox newer_than:{days}d -category:promotions -category:social -category:updates "
                           "-category:forums -from:me", 25)
        robots = re.compile(r"no-?_?reply|do-?not-?reply|notifications?@|mailer-daemon", re.IGNORECASE)
        latest = {}
        for row in rows:
            if not row["newsletter"] and not robots.search(row["from"]):
                latest.setdefault(row["thread"], row)

        def unanswered(row):
            account, _ = self._split(row["id"])
            thread = self.google.call(account, "GET", "gmail", f"/threads/{row['thread']}", params={"format": "minimal"})
            real = [m for m in thread.get("messages", []) if "DRAFT" not in m.get("labelIds", [])]
            return not (real and "SENT" in real[-1].get("labelIds", []))

        with ThreadPoolExecutor(8) as pool:
            keep = list(pool.map(unanswered, latest.values()))
        return [row for row, yes in zip(latest.values(), keep, strict=True) if yes]

    # Tools
    def _find(self, args: dict) -> str:
        query = args["query"].strip()
        rows = self.needing_a_reply() if query.lower() == "needs reply" else self.search(query or "in:inbox")
        if not rows:
            return "No email matches."
        return BETWEEN.join(
            f"id: {r['id']}\nFrom: {r['from']}\nSubject: {r['subject']}\n{r['when']}{', unread' if r['unread'] else ''}"
            f"{', newsletter' if r['newsletter'] else ''}\n{r['snippet'][:200]}" for r in rows)

    def _read(self, args: dict) -> str:
        message = self._get(args["id"], full=True)
        head, body = _headers(message), _body(message["payload"])
        long = "\n[The rest is cut. Open Gmail to read all of it.]" if len(body) > 8000 else ""
        return (f"id: {args['id']}\nFrom: {head.get('from', '')}\nTo: {head.get('to', '')}\n"
                f"Subject: {head.get('subject', '')}\n{_when(head)}\n\n{body[:8000]}{long}")

    def _draft(self, args: dict) -> str:
        message, body = EmailMessage(), {}
        if args["reply_to"].strip():
            account, _ = self._split(args["reply_to"])
            original = self._get(args["reply_to"])
            head = _headers(original)
            me = self.google.account(account)["name"].lower()
            sender = head.get("reply-to") or head.get("from", "")
            # Replies go only to whoever wrote the email. The AI does not choose the address.
            to = head.get("to", "") if me in sender.lower() else sender
            subject = head.get("subject", "")
            message["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
            if about := head.get("message-id"):
                message["In-Reply-To"] = about
                message["References"] = f"{head.get('references', '')} {about}".strip()
            body["threadId"] = original["threadId"]
        else:
            chosen = args["from"].strip().lower()
            mine = self.google.accounts("mail")
            account = next((a["id"] for a in mine if a["id"] == chosen), mine[0]["id"])
            to, message["Subject"] = args["to"], " ".join(args["subject"].split())
        people = [(n, a) for n, a in getaddresses([to]) if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", a)]
        if not people:
            raise ToolError("I need the full email address it goes to.")
        message["To"] = ", ".join(formataddr(p) for p in people)
        message.set_content(args["text"])
        body["raw"] = base64.urlsafe_b64encode(message.as_bytes()).decode()
        made = self.google.call(account, "POST", "gmail", "/drafts", body={"message": body})
        return (f"Saved as a draft in Gmail. It has not been sent.\ndraft id: {account}/{made['id']}\n"
                f"To: {message['To']}\nSubject: {message['Subject']}\n\n{args['text']}")

    def _get_draft(self, draft_id: str) -> tuple[str, dict]:
        account, one = self._split(draft_id)
        return account, self.google.call(account, "GET", "gmail", f"/drafts/{one}", params={"format": "full"})

    def _people(self, message: dict) -> list[str]:
        head = _headers(message)
        return [a.lower() for _, a in getaddresses([head[k] for k in ("to", "cc", "bcc") if head.get(k)]) if a]

    def _send_rule(self, args: dict) -> str:
        account, draft = self._get_draft(args["draft_id"])
        people = self._people(draft["message"])
        if not people:
            raise ToolError("That draft has nobody to go to.")
        for person in people:
            if not self.google.call(account, "GET", "gmail", "/messages",
                                    params={"q": f"in:sent to:{person}", "maxResults": 1}).get("messages"):
                return "mail.send_new"
        return "mail.send"

    def _send_preview(self, args: dict) -> str:
        account, draft = self._get_draft(args["draft_id"])
        head = _headers(draft["message"])
        copies = "".join(f"{k}: {head[k.lower()]}\n" for k in ("Cc", "Bcc") if head.get(k.lower()))
        names = [p["filename"] for p in draft["message"]["payload"].get("parts", []) if p.get("filename")]
        files = f"Attached: {', '.join(names)}\n" if names else ""
        return (f"Send this email.\n\nFrom: {self.google.account(account)['name']}\nTo: {head.get('to', '')}\n{copies}"
                f"Subject: {head.get('subject', '')}\n{files}\n{_body(draft['message']['payload'])}")

    def _send_print(self, args: dict) -> str:
        return hashlib.sha256(self._send_preview(args).encode()).hexdigest()

    def _send(self, args: dict) -> str:
        account, one = self._split(args["draft_id"])
        try:
            sent = self.google.call(account, "POST", "gmail", "/drafts/send", body={"id": one})
        except Unsure as e:
            try:  # Gmail removes a draft when it sends it, so look before saying anything
                self.google.call(account, "GET", "gmail", f"/drafts/{one}")
            except Unsure:
                raise
            except ToolError as gone:
                if "can't find" in str(gone):
                    raise Unsure("The draft has left Gmail's drafts, so it was probably sent. Check your Sent folder. "
                                 "I won't send it again.") from e
            raise ToolError("It wasn't sent. The draft is still in Gmail.") from e
        return f"Sent. message id: {account}/{sent['id']}"

    def _was_sent(self, args: dict, out: str) -> bool:
        return "SENT" in self._get(out.rsplit(" ", 1)[1]).get("labelIds", [])

    def _newsletter(self, email_id: str) -> dict:
        message = self._get(email_id)
        if "list-unsubscribe" not in _headers(message):
            raise ToolError("That isn't a newsletter, so I left it where it is.")
        return message

    def _archive(self, args: dict) -> str:
        subject = _headers(self._newsletter(args["id"])).get("subject", "")
        account, one = self._split(args["id"])
        self.google.call(account, "POST", "gmail", f"/messages/{one}/modify", body={"removeLabelIds": ["INBOX"]})
        return f"Archived “{subject}”. It is still in All Mail"

    def tools(self) -> list[Tool]:
        return [
            Tool("find_email", "Search the owner's inboxes, newest first. For questions about what needs a reply, use the "
                 "exact query: needs reply", {"query": "A Gmail search such as from:sana newer_than:7d, or: needs reply"},
                 rule=lambda a: "mail.read", run=self._find, check=lambda a, out: True, outside=True),
            Tool("read_email", "Read one email in full.", {"id": "Its id from find_email"}, rule=lambda a: "mail.read",
                 run=self._read, check=lambda a, out: True, outside=True, noun="an email"),
            Tool("draft_email", "Write an email and keep it as an unsent draft. Write it in the owner's voice. Nothing is sent.",
                 {"reply_to": "The id of the email this answers, or empty for a new one", "text": "The message itself",
                  "to": "Address for a new email, or empty for a reply", "subject": "Subject for a new email, or empty",
                  "from": "Which of the owner's addresses to use for a new email, or empty"},
                 rule=lambda a: "mail.draft", run=self._draft, noun="the email", safe=True, outside=True,
                 check=lambda a, out: bool(self._get_draft(re.search(r"draft id: (\S+)", out)[1]))),
            Tool("send_draft", "Send a draft. The owner sees it and must approve it first.",
                 {"draft_id": "The draft id from draft_email"}, rule=self._send_rule, run=self._send, check=self._was_sent,
                 preview=self._send_preview, fingerprint=self._send_print, noun="the email"),
            Tool("archive_newsletter", "Move one newsletter out of the inbox. Works only for newsletters.",
                 {"id": "Its id from find_email"}, rule=lambda a: "mail.archive", run=self._archive, noun="the newsletter",
                 check=lambda a, out: "INBOX" not in self._get(a["id"]).get("labelIds", []), safe=True),
        ]
