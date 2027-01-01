"""Atom's connections to the outside world, and the one place where the owner switches them on and off."""

import re
from pathlib import Path

from .. import backup
from ..ears import Ears
from ..inbox import Inbox
from ..phone import Phone
from ..tablet import Tablets
from ..tools import ToolError
from ..watch import Watch
from .channels import Channels
from .diary import Diary
from .drive import Drive
from .flows import Flows
from .google import OFFERED, SIDES, Google
from .mail import Mail


class Links:
    def __init__(self, settings, keys, hosts: dict | None = None):
        self.settings, self.keys = settings, keys
        self.google = Google(settings, keys, hosts)
        self.mail, self.diary, self.channels = Mail(self.google), Diary(self.google), Channels(self.google)
        self.flows = Flows(settings, keys)
        self.drive = Drive(self.google)
        self.all = [self.mail, self.diary, self.drive, self.channels, self.flows]

    def attach(self, atom, ears: Ears) -> None:
        self.atom = atom
        self.phone = atom.phone = Phone(atom, ears)
        self.tablets = Tablets(self.settings, atom.store, self.keys)
        self.inbox = self.mail.inbox = Inbox(self.mail, atom.store, atom.local)
        self.watch = Watch(atom, self.phone, self.mail, self.diary, self.channels, self.flows)
        atom.night.tell, atom.night.keep = self.watch.alert, self.watch.hold
        self.phone.first_contact = self.watch.first_contact

    def state(self) -> dict:
        """What Settings shows. Never a key."""
        note = self.atom.store.note
        return {
            "google": {"files": self.google.files(), "accounts": self.settings["google"]["accounts"],
                       "leave_out": self.settings["mail"]["leave_out"], "practice": self.inbox.practice(), "folders": self.settings["drive"]["folders"]},
            "n8n": {"on": self.flows.ready, "url": self.settings["n8n"]["url"], "admin": bool(self.keys.get("n8n-admin-url"))},
            "telegram": {"on": self.phone.ready, "bot": self.settings["telegram"]["bot"], "link": self.phone.link},
            "tablet": self.tablets.state(),
            "backup": {"folder": self.settings["backup"]["folder"], "last": note("backup") or ""},
            "reports": self.settings["reports"],
            "trouble": {name: text for name in ("n8n", "security") if (text := note(f"trouble:{name}"))},
        }

    # Each of these runs only when the owner presses something in Settings.
    def change(self, what: str, given: dict, back: str) -> dict:
        def text(name: str) -> str:
            return str(given.get(name) or "").strip()

        if what == "google-file":
            self.google.set_client(text("file"))
        elif what == "google":
            if text("kind") not in (*OFFERED, "youtube"):
                raise ToolError("I don't know that kind of account.")
            if text("kind") != "youtube" and text("side") not in SIDES:
                raise ToolError("Say first whether this account is Personal or Business.")
            return {"open": self.google.begin(text("kind"), text("file"), back, text("side"))}
        elif what == "google-side":
            self.google.set_side(text("id"), text("side"))
        elif what == "google-off":
            self.google.sign_out(text("id"))
            self.inbox.forget(text("id"))
            self.drive.remove(account=text("id"))
        elif what == "drive-add":
            self.drive.add(text("link"))
        elif what == "drive-remove":
            self.drive.remove(text("id"))
        elif what == "leave-out":
            self.settings.update({"mail": {"leave_out": [w.strip().lower().lstrip("@") for w in re.split(r"[\s,;]+", text("text")) if w.strip()]}})
            self.inbox.forget()
        elif what == "n8n":
            self.flows.connect(text("url"), text("key"))
        elif what == "n8n-off":
            self.flows.set_admin("")
            self.flows.disconnect()
        elif what == "n8n-admin":
            self.flows.set_admin(text("url"))
        elif what == "telegram-off":
            self.phone.disconnect()
        elif what.startswith("tablet"):
            return self.tablets.change(what, given)
        elif what == "backup":
            folder = Path(text("folder")).expanduser()
            if not text("folder") or not folder.is_dir():
                raise ToolError("I can't find that folder. Is the drive connected?")
            key = self.keys.get("backup-key") or backup.new_key()
            try:
                backup.make(self.settings, self.atom.store, key, folder)
            except backup.BackupError as e:
                raise ToolError(str(e)) from e
            self.keys.set(key, "backup-key")
            self.settings.update({"backup": {"folder": str(folder)}})
            for name in ("backup", "backup-started"):
                self.atom.store.note(name, self.watch.day)
            return {"key": key}
        elif what == "backup-key":
            return {"key": self.keys.get("backup-key") or ""}
        elif what == "backup-off":
            self.settings.update({"backup": {"folder": ""}})
        elif what == "reports":
            self.settings.update({"reports": {"morning": given.get("morning") is True, "evening": text("evening"),
                                              "question": given.get("question") is not False}})
        else:
            raise ToolError("Atom doesn't know that connection.")
        self.watch.look_again("mail", "n8n")
        return {}
