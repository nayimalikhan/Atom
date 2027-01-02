"""Gmail: search and read. With more than reading allowed, also draft freely. Sending exactly what the owner saw, once, and only after a yes."""

import base64
import hashlib
import html
import re
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from email.utils import formataddr, getaddresses, parsedate_to_datetime
from urllib.parse import urlencode

from ..lookup import near
from ..privacy import stays_shut
from ..senders import address, checked
from ..tools import BETWEEN, Tool, ToolError, Unsure
from .google import WHICH, Google

SHOWN = ("From", "To", "Cc", "Subject", "Date", "Reply-To", "Message-ID", "References", "List-Unsubscribe",
         "Auto-Submitted", "Precedence", "Authentication-Results")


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
        at = parsedate_to_datetime(headers["date"]).astimezone()
        return f"{at:%A %d %b}{near(at.date())}, {at:%H:%M}"
    except (KeyError, ValueError, TypeError):
        return "unknown time"


class Mail:
    name = "Gmail"

    def __init__(self, google: Google):
        self.google, self.inbox = google, None  # what needs the owner, once Atom is put together

    @property
    def ready(self) -> bool:
        return bool(self.google.accounts("mail"))

    def _split(self, email_id: str) -> tuple[str, str]:
        account, _, one = email_id.strip().partition("/")
        if not re.fullmatch(r"[\w-]+", one):
            raise ToolError("I need the email's id, as shown in the list.")
        return self.google.account(account)["id"], one

    def _left_out(self, head: dict) -> bool:
        return self.google.left_out([a for _, a in getaddresses([head[k] for k in ("from", "to", "cc", "reply-to") if head.get(k)])])

    def _get(self, email_id: str) -> dict:
        """The sender and subject, without a word of what is inside. Anything the owner keeps from Atom stops here."""
        account, one = self._split(email_id)
        params = {"format": "metadata", "metadataHeaders": list(SHOWN), "fields": "id,threadId,labelIds,internalDate,payload/headers"}
        message = self.google.call(account, "GET", "gmail", f"/messages/{one}", params=params)
        if self._left_out(_headers(message)):
            raise ToolError("You asked me to leave email from there alone, so I haven't opened it.")
        return message

    def ids(self, query: str, most: int, which: str = "") -> tuple[list[str], bool]:
        """Every match across the mailboxes, and whether there were more than this."""
        skip = "".join(f" -from:{w} -to:{w}" for w in self.google.settings["mail"]["leave_out"])

        def one(account):
            found = self.google.call(account["id"], "GET", "gmail", "/messages", params={"q": query + skip, "maxResults": most})
            return [f"{account['id']}/{m['id']}" for m in found.get("messages", [])], bool(found.get("nextPageToken"))

        with ThreadPoolExecutor(8) as pool:
            each = list(pool.map(one, self.google.accounts("mail", which=which)))
        return [i for group, _ in each for i in group], any(more for _, more in each)

    def headers(self, wanted: list[str]) -> list[dict]:
        """Who wrote, and about what. None of the words inside."""
        def one(email_id):
            try:
                message = self._get(email_id)
            except ToolError as e:
                if "can't find" in str(e) or "leave email" in str(e):
                    return None
                raise
            head, labels, account = _headers(message), message.get("labelIds", []), email_id.partition("/")[0]
            sender, subject = head.get("from", ""), head.get("subject", "(no subject)")
            # Gmail puts its own result on top. Any other further down came with the email, so it proves nothing.
            result = next((h["value"] for h in message["payload"].get("headers", []) if h["name"].lower() == "authentication-results"), "")
            return {
                "id": email_id, "at": int(message.get("internalDate", 0)) / 1000, "from": sender, "subject": subject, "when": _when(head),
                "unread": "UNREAD" in labels, "newsletter": "list-unsubscribe" in head, "labels": labels,
                "automatic": head.get("auto-submitted", "no").lower() != "no" or head.get("precedence", "").lower() in ("bulk", "list", "junk"),
                "direct": account in [a.lower() for _, a in getaddresses([head.get("to", "")])],
                "thread": f"{account}/{message.get('threadId')}", "checked": checked(result, address(sender)[1]), "shut": stays_shut(f"{sender}\n{subject}"),
            }

        with ThreadPoolExecutor(8) as pool:
            return [row for row in pool.map(one, wanted) if row]

    def threads(self, wanted: list[str]) -> dict[str, list[dict]]:
        """Only where each message of a conversation is now: sent, in the inbox, read or not. A deleted one is empty."""
        def one(thread_id):
            account, thread = self._split(thread_id)
            try:
                found = self.google.call(account, "GET", "gmail", f"/threads/{thread}",
                                         params={"format": "minimal", "fields": "messages(id,labelIds)"})
            except ToolError as e:
                if "can't find" in str(e):
                    return []
                raise
            return [{"id": m["id"], "labels": m.get("labelIds", [])} for m in found.get("messages", [])]

        wanted = list(dict.fromkeys(wanted))
        with ThreadPoolExecutor(8) as pool:
            return dict(zip(wanted, pool.map(one, wanted), strict=True))

    def words(self, email_id: str) -> str | None:
        """What an email says, or None if it is about money or a way into an account."""
        head = _headers(self._get(email_id))
        about = f"{head.get('from', '')}\n{head.get('subject', '')}"
        if stays_shut(about):
            return None
        account, one = self._split(email_id)
        text = _body(self.google.call(account, "GET", "gmail", f"/messages/{one}", params={"format": "full"})["payload"])
        return None if stays_shut(about, text) else text

    def link(self, email_id: str, thread: str) -> str:
        """Where the owner can open it in Gmail."""
        return f"https://mail.google.com/mail/?{urlencode({'authuser': email_id.partition('/')[0]})}#all/{thread.partition('/')[2]}"

    def search(self, query: str, most: int = 12, which: str = "") -> list[dict]:
        """Newest first, across every inbox."""
        return sorted(self.headers(self.ids(query, most, which)[0]), key=lambda r: -r["at"])

    # Tools
    def _find(self, args: dict) -> str:
        query = args["query"].strip()
        if query.lower() in ("needs me", "needs reply"):
            return self._needs(args["account"])
        rows = self.search(query or "in:inbox", which=args["account"])
        seen = [r for r in rows if not r["shut"]]
        out = [f"id: {r['id']}\n{self._side(r['id'])}From: {r['from']}\nSubject: {r['subject']}\n{r['when']}{', unread' if r['unread'] else ''}"
               f"{', newsletter' if r['newsletter'] else ''}" for r in seen]
        if shut := len(rows) - len(seen):
            out.append(f"{shut} more about money or signing in. Atom never opens those, so the owner has to look in Gmail.")
        if seen:
            out.append("(Only this is known. A subject doesn't say what the email says, whether it is urgent or when in the day it came. Read the email if that matters.)")
        return BETWEEN.join(out) or "No email matches."

    def _side(self, email_id: str) -> str:
        side = self.google.side(email_id.partition("/")[0])
        return f"Account: {side}\n" if side else ""

    def _needs(self, which: str) -> str:
        piles, wanted = self.inbox.fresh(), {a["id"] for a in self.google.accounts("mail", which=which)}
        out = [f"{title}: {r['why']}\nid: {r['id']}\n{self._side(r['id'])}From: {r['from']}\nSubject: {r['subject']}"
               for name, title in (("needs", "Seems to need the owner"), ("unsure", "Not sure")) for r in piles[name] if r["id"].partition("/")[0] in wanted]
        return BETWEEN.join([*(out or ["Nothing seems to need the owner."]),
                             f"Across all mailboxes: {self.inbox.rest(piles)} Tell the owner about the not sure ones too, and never say that nothing else matters."])

    def _read(self, args: dict) -> str:
        body = self.words(args["id"])
        if body is None:
            raise ToolError("That one is about money or signing in, so I leave it closed. Open it yourself in Gmail.")
        head = _headers(self._get(args["id"]))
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
            mine = self.google.accounts("mail", "write")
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
        tools = [
            Tool("find_email", "Search the owner's inboxes, newest first. For questions about what needs the owner or a reply, use the "
                 "exact query: needs me", {"query": "A Gmail search such as from:sana newer_than:7d, or: needs me", "account": WHICH},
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
        return tools if self.google.accounts("mail", "write") or not self.ready else tools[:2]
