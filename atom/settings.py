"""Settings: defaults that ship with Atom, plus the owner's own choices, kept on the Mac."""

import copy
import json
import math
import os
import re
import sys
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

OLD_RUPEES_PER_USD = 93 * 1.18  # early versions counted rupees, with tax
LEVELS = ["go", "tell", "ask", "confirm", "never"]


class SettingsError(ValueError):
    """A setting that Atom will not accept, in words the owner can act on."""


def default_data_dir() -> Path:
    if os.environ.get("ATOM_DATA"):
        return Path(os.environ["ATOM_DATA"])
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Atom"
    return Path.home() / ".atom"


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in extra.items():
        out[key] = _merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def _amount(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


class Settings:
    def __init__(self, data_dir: Path | None = None, changes: dict | None = None):
        self.data_dir = Path(data_dir or default_data_dir())
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.chmod(0o700)
        self._file = self.data_dir / "settings.json"
        self._defaults = tomllib.loads((Path(__file__).parent / "defaults.toml").read_text())
        try:
            self._own = json.loads(self._file.read_text()) if self._file.exists() else {}
        except ValueError as e:
            raise SettingsError(f"The settings file is damaged: {self._file}") from e
        changes = {**self._from_rupees(), **(changes or {})}
        self._values = self._checked(self._own)
        if changes:
            self.update(changes)

    def _from_rupees(self) -> dict:
        """An old rupee limit must never be read as dollars. Convert it once, rounding down."""
        old = self._own.pop("limits", None) if isinstance(self._own, dict) else None
        if not isinstance(old, dict):
            return {}
        new = {k: math.floor(v / OLD_RUPEES_PER_USD * 100) / 100 for k, v in old.items() if _amount(v)}
        return {"monthly_usd": new}

    def __getitem__(self, key):
        return self._values[key]

    @property
    def folder(self) -> Path:
        path = Path(self["files"]["folder"]).expanduser()
        path.mkdir(parents=True, exist_ok=True)
        return path.resolve()

    def update(self, changes: dict) -> None:
        own = _merge(self._own, changes)
        self._values = self._checked(own)
        self._own = own
        temp = self._file.with_suffix(".tmp")
        temp.write_text(json.dumps(own, indent=2))
        temp.chmod(0o600)
        temp.replace(self._file)

    def _checked(self, own: dict) -> dict:
        if not isinstance(own, dict):
            raise SettingsError("The settings are not in a form Atom understands.")
        values = _merge(self._defaults, own)
        try:
            warn, stop = values["monthly_usd"]["warn"], values["monthly_usd"]["stop"]
            if not (_amount(warn) and _amount(stop)):
                raise SettingsError("Spending limits must be numbers, zero or more.")
            if warn > stop:
                raise SettingsError("The warning amount must not be higher than the stop amount.")
            if any(level not in LEVELS for level in values["rules"].values()):
                raise SettingsError("Each rule must be one of: " + ", ".join(LEVELS) + ".")
            if not isinstance(values["name"], str) or len(values["name"]) > 60:
                raise SettingsError("The name must be short text.")
            begin, end = values["reports"]["quiet"]
            at = values["reports"]["evening"]
            if not (type(begin) is int and type(end) is int and 0 <= begin <= end <= 24):
                raise SettingsError("Quiet hours must be two whole hours, such as 1 and 8.")
            if at and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at):
                raise SettingsError("The evening summary needs a time such as 21:30.")
            first, last = values["night"]["hours"]
            if not (type(first) is int and type(last) is int and 0 <= first <= 23 and 0 <= last <= 23 and first != last):
                raise SettingsError("The night shift needs two different whole hours, such as 23 and 8.")
            if not _amount(values["night"]["usd"]):
                raise SettingsError("The nightly limit must be a number, zero or more.")
            if type(values["telegram"]["owner"]) is not int or not isinstance(values["google"]["accounts"], list) or not isinstance(values["drive"]["folders"], list):
                raise SettingsError("The settings are not in a form Atom understands.")
            out = values["mail"]["leave_out"]
            if not isinstance(out, list) or not all(isinstance(w, str) and re.fullmatch(r"[^\s@\"(){}]+(@[^\s@\"(){}]+)?", w) and "." in w for w in out):
                raise SettingsError("Each address to leave out must look like company.com or name@company.com.")
            if type(values["reports"]["question"]) is not bool:
                raise SettingsError("The question must be on or off.")
            if type(values["memory"]["claude"]) is not bool:
                raise SettingsError("Claude's help with memory must be on or off.")
            if type(values["tablet"]["on"]) is not bool:
                raise SettingsError("Tablet access must be on or off.")
            url = values["local"]["url"]
            if url and (urlsplit(url).scheme != "http" or urlsplit(url).hostname not in ("127.0.0.1", "localhost")):
                raise SettingsError("The local AI must be on this Mac, such as http://127.0.0.1:11434/v1.")
        except SettingsError:
            raise
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise SettingsError("The settings are not in a form Atom understands.") from e
        return values
