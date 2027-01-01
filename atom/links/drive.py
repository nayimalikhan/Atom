"""Google Drive, Docs and Sheets, for reading only, and only inside the folders the owner picked.

Google's reading permission covers the whole Drive, so the narrower limit is kept here, in code: a file outside the
chosen folders is never listed, named or opened, whoever asks.
"""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from ..privacy import stays_shut
from ..tools import BETWEEN, Tool, ToolError
from .google import WHICH, Google

FOLDER = "application/vnd.google-apps.folder"
DOC, SLIDES, SHEET = (f"application/vnd.google-apps.{k}" for k in ("document", "presentation", "spreadsheet"))
KINDS = {DOC: "Google Doc", SLIDES: "Google Slides", SHEET: "Google Sheet", "application/pdf": "PDF"}
ABOUT = "id,name,mimeType,parents,size,modifiedTime,owners(emailAddress),sharingUser(emailAddress)"
MOST_FOLDERS, MOST_BYTES, TABS = 300, 1_000_000, 5
SHUT_NAME = re.compile(
    r"\b(?:budget|payroll|finances?|financial|expenses?|accounts|net worth|passwords?|credentials?|secrets?|(?:private|secret|api|ssh) keys?|keys|env|pem|p12|"
    r"aadhaa?r|passport|pan card|driving licen[cs]e|voter id|id (?:scan|card|proof)|identity)\b", re.IGNORECASE)


def shut_name(name: str) -> bool:
    """Is this file or folder about money, a way into an account or an identity paper, going by its name?"""
    plain = re.sub(r"[_\-.]+", " ", name)
    return bool(SHUT_NAME.search(plain)) or stays_shut(name) or stays_shut(plain)


class Drive:
    name = "Google Drive"

    def __init__(self, google: Google):
        self.google = google
        self._trees: dict[str, tuple[float, set[str]]] = {}

    @property
    def folders(self) -> list[dict]:
        allowed = {a["id"] for a in self.google.accounts("mail", "drive")}
        return [f for f in self.google.settings["drive"]["folders"] if f["account"] in allowed]

    @property
    def ready(self) -> bool:
        return bool(self.folders)

    # What the owner picks in Settings
    def add(self, link: str) -> None:
        found = re.search(r"/folders/([\w-]{10,})", link) or re.fullmatch(r"([\w-]{10,})", link)
        if not found or "my-drive" in link:
            raise ToolError("I need the link of one folder. Open the folder in Google Drive and copy the address from your browser.")
        accounts = self.google.accounts("mail", "drive")
        if not accounts:
            raise ToolError("Sign in to Google with Drive ticked first.")
        for account in accounts:
            try:
                about = self._about(account["id"], found[1])
            except ToolError as e:
                if "can't find" in str(e):
                    continue
                raise
            if about["mimeType"] != FOLDER:
                raise ToolError("That is a file, not a folder. Put it in a folder and give me that one.")
            if shut_name(about["name"]):
                raise ToolError("That folder sounds like money, passwords or identity papers, so I keep out of it.")
            self._check_owner(about)
            others = [f for f in self.google.settings["drive"]["folders"] if f["id"] != about["id"]]
            self._save([*others, {"id": about["id"], "name": about["name"], "account": account["id"]}])
            return
        raise ToolError("None of your signed-in accounts can open that folder.")

    def remove(self, folder_id: str = "", account: str = "") -> None:
        self._save([f for f in self.google.settings["drive"]["folders"] if f["id"] != folder_id and f["account"] != account])

    def _save(self, folders: list[dict]) -> None:
        self.google.settings.update({"drive": {"folders": folders}})
        self._trees.clear()

    # The limits
    def _about(self, account: str, one: str) -> dict:
        return self.google.call(account, "GET", "drive", f"/files/{one}", params={"fields": ABOUT, "supportsAllDrives": "true"})

    def _left_out(self, about: dict) -> bool:
        people = [*about.get("owners", []), about.get("sharingUser") or {}]
        return self.google.left_out([p.get("emailAddress", "") for p in people])

    def _check_owner(self, about: dict) -> None:
        if self._left_out(about):
            raise ToolError("You asked me to leave anything from there alone, so I haven't opened it.")

    def _list(self, account: str, query: str, most: int, fields: str = ABOUT) -> list[dict]:
        out, page = [], ""
        while len(out) < most:
            found = self.google.call(account, "GET", "drive", "/files", params={
                "q": query, "pageSize": min(most, 100), "fields": f"nextPageToken,files({fields})", "orderBy": "modifiedTime desc",
                "supportsAllDrives": "true", "includeItemsFromAllDrives": "true", **({"pageToken": page} if page else {})})
            out += found.get("files", [])
            page = found.get("nextPageToken", "")
            if not page:
                break
        return out[:most]

    @staticmethod
    def _inside(parents: list[str]) -> str:
        return "(" + " or ".join(f"'{p}' in parents" for p in parents) + ")"

    def _tree(self, account: str) -> set[str]:
        """The chosen folders and everything under them, without any that sound like money or passwords."""
        at, tree = self._trees.get(account, (0.0, set()))
        if time.time() - at < 600:
            return tree
        level = [f["id"] for f in self.folders if f["account"] == account]
        tree = set(level)
        while level and len(tree) < MOST_FOLDERS:
            found = []
            for n in range(0, len(level), 40):
                found += self._list(account, f"{self._inside(level[n:n + 40])} and mimeType='{FOLDER}' and trashed=false", MOST_FOLDERS)
            level = [f["id"] for f in found if f["id"] not in tree and not shut_name(f["name"]) and not self._left_out(f)][:MOST_FOLDERS - len(tree)]
            tree |= set(level)
        self._trees[account] = (time.time(), tree)
        return tree

    # Tools
    def _find(self, args: dict) -> str:
        words = args["words"].strip().replace("\\", "\\\\").replace("'", "\\'")
        matching = f" and (name contains '{words}' or fullText contains '{words}')" if words else ""

        def one(account):
            tree = sorted(self._tree(account))
            rows = []
            for n in range(0, len(tree), 40):
                rows += self._list(account, f"{self._inside(tree[n:n + 40])} and mimeType!='{FOLDER}' and trashed=false{matching}", 20)
            return [{**r, "account": account} for r in rows if set(r.get("parents", [])) & set(tree) and not self._left_out(r)]

        wanted_side = {a["id"] for a in self.google.accounts("mail", "drive", args["account"])}
        wanted = {f["account"] for f in self.folders} & wanted_side
        with ThreadPoolExecutor(4) as pool:
            rows = [r for group in pool.map(one, wanted) for r in group]
        rows.sort(key=lambda r: r.get("modifiedTime", ""), reverse=True)
        seen = [r for r in rows if not shut_name(r["name"])]
        out = [f"id: {r['account']}/{r['id']}\nName: {r['name']}\n{KINDS.get(r['mimeType'], 'File')}, {self.google.side(r['account']) or 'Drive'}, changed {self._day(r)}" for r in seen[:20]]
        if shut := len(rows) - len(seen):
            out.append(f"{shut} more about money, passwords or identity papers. Atom never opens those, so the owner has to look in Drive.")
        return BETWEEN.join(out) or f"Nothing like that in the folders Atom may read: {', '.join(f['name'] for f in self.folders)}."

    @staticmethod
    def _day(about: dict) -> str:
        try:
            return f"{datetime.fromisoformat(about['modifiedTime']).astimezone():%d %b %Y}"
        except (KeyError, ValueError):
            return "at an unknown time"

    def _read(self, args: dict) -> str:
        account, _, one = args["id"].strip().partition("/")
        if not re.fullmatch(r"[\w-]+", one) or account not in {f["account"] for f in self.folders}:
            raise ToolError("I need the file's id, as shown in the list.")
        about = self._about(account, one)
        if not set(about.get("parents", [])) & self._tree(account):
            raise ToolError("That file isn't in a folder you let me read.")
        self._check_owner(about)
        closed = "That one is about money, passwords or identity papers, so I leave it closed. Open it yourself in Drive."
        if shut_name(about["name"]):
            raise ToolError(closed)
        text = self._text(account, about)
        if stays_shut(about["name"], text):
            raise ToolError(closed)
        long = "\n[The rest is cut. Open Drive to read all of it.]" if len(text) > 20_000 else ""
        return f"id: {args['id']}\nName: {about['name']}\nChanged {self._day(about)}\n\n{text[:20_000]}{long}"

    def _text(self, account: str, about: dict) -> str:
        kind, one = about["mimeType"], about["id"]
        if kind in (DOC, SLIDES):
            return self.google.call(account, "GET", "drive", f"/files/{one}/export", params={"mimeType": "text/plain"}, raw=True).lstrip("\ufeff")
        if kind == SHEET:
            return self._sheet(account, one)
        if kind.startswith("text/") or kind == "application/json":
            if int(about.get("size", 0)) > MOST_BYTES:
                raise ToolError("That file is too large for me to read.")
            return self.google.call(account, "GET", "drive", f"/files/{one}", params={"alt": "media", "supportsAllDrives": "true"}, raw=True)
        raise ToolError("I can read Google Docs, Sheets, Slides and plain text in Drive, but not this kind of file yet.")

    def _sheet(self, account: str, one: str) -> str:
        about = self.google.call(account, "GET", "sheets", f"/{one}", params={"fields": "sheets.properties(title,sheetType)"})
        tabs = [s["properties"]["title"] for s in about.get("sheets", []) if s["properties"].get("sheetType", "GRID") == "GRID"]
        if not tabs:
            return "The sheet is empty."
        ranges = ["'" + t.replace("'", "''") + "'!A1:Z200" for t in tabs[:TABS]]
        found = self.google.call(account, "GET", "sheets", f"/{one}/values:batchGet", params={"ranges": ranges})
        parts = [f"Tab: {t}\n" + "\n".join(" | ".join(map(str, row)) for row in r.get("values", [])) for t, r in zip(tabs, found.get("valueRanges", []), strict=False)]
        note = f"\n\n(Only the first {TABS} of {len(tabs)} tabs.)" if len(tabs) > TABS else ""
        return "\n\n".join(parts) + note + "\n\n(At most the first 200 rows and 26 columns of a tab.)"

    def tools(self) -> list[Tool]:
        return [
            Tool("find_in_drive", "Find files in the Google Drive folders the owner lets Atom read, newest first.",
                 {"words": "A word or phrase in the name or the text, or empty for the newest", "account": WHICH}, rule=lambda a: "drive.read", run=self._find,
                 check=lambda a, out: True, outside=True, noun="Google Drive"),
            Tool("read_drive_file", "Read one Google Doc, Sheet, Slides or text file from Drive.", {"id": "Its id from find_in_drive"},
                 rule=lambda a: "drive.read", run=self._read, check=lambda a, out: True, outside=True, noun="a Drive file"),
        ]
