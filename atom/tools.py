"""What Atom can do. Only the permission gate may call a tool's run function."""

import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .privacy import HIDDEN, REMOVED
from .settings import Settings

MAX_BYTES = 200_000
BETWEEN = "\n\n---\n\n"  # separates results that are judged private one by one


class ToolError(Exception):
    """Something Atom can explain to the owner in one sentence."""


class Unsure(ToolError):
    """It may or may not have happened. Never repeat it without checking."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    params: dict[str, str]  # every parameter is required text: name -> description
    rule: Callable[[dict], str]  # which permission rule applies to these arguments
    run: Callable[[dict], str]
    check: Callable[[dict, str], bool]  # looks at the real result afterwards
    preview: Callable[[dict], str] = lambda args: ""
    fingerprint: Callable[[dict], str] = lambda args: ""  # what the owner saw when asked
    outside: bool = False  # the result contains words written by other people
    noun: str = ""  # what it acts on, when no argument names it in plain words
    safe: bool = False  # harmless even if outside words asked for it, such as an unsent draft

    @property
    def schema(self) -> dict:
        return {
            "type": "object",
            "properties": {k: {"type": "string", "description": v} for k, v in self.params.items()},
            "required": list(self.params),
            "additionalProperties": False,
        }

    def target(self, args) -> str:
        """What this is about, in the owner's words."""
        if self.noun or not isinstance(args, dict):
            return self.noun
        return next((str(args[k])[:200] for k in ("name", "title", "subject", "text", "message", "query") if args.get(k)), "")

    def accepts(self, args) -> bool:
        return isinstance(args, dict) and set(args) == set(self.params) and all(isinstance(v, str) for v in args.values())


def build_tools(settings: Settings) -> dict[str, Tool]:
    def path_for(name: str) -> Path:
        parts = Path(name).parts
        if not parts or "\0" in name or Path(name).is_absolute() or any(p.startswith(".") for p in parts):
            raise ToolError("That file name isn't allowed. Atom only works with ordinary files in its own folder.")
        folder = settings.folder
        path = folder / name
        if not path.resolve().is_relative_to(folder) or path.is_symlink():
            raise ToolError("That file is outside the Atom folder.")
        return path

    def existing(name: str) -> Path:
        path = path_for(name)
        if not path.is_file():
            raise ToolError(f"There is no file called {name} in the Atom folder.")
        return path

    def read(name: str) -> str:
        path = existing(name)
        if path.stat().st_size > MAX_BYTES:
            raise ToolError(f"{name} is too large for Atom to read.")
        try:
            return path.read_bytes().decode()
        except UnicodeDecodeError as e:
            raise ToolError(f"{name} isn't a plain text file, so Atom can't read it yet.") from e

    def state(args: dict) -> str:
        path = path_for(args["name"])
        return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "absent"

    def list_files(args: dict) -> str:
        folder = settings.folder
        names = sorted(
            str(p.relative_to(folder)) for p in folder.rglob("*")
            if p.is_file() and not p.is_symlink() and not any(x.startswith(".") for x in p.relative_to(folder).parts)
        )
        return "\n".join(names[:500]) or "The Atom folder is empty."

    def save(args: dict) -> str:
        data = args["text"].encode()
        if len(data) > MAX_BYTES:
            raise ToolError("That is too long to save in one file.")
        path = path_for(args["name"])
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f".{path.name}.saving")
        temp.write_bytes(data)
        temp.replace(path)
        return f"Saved {args['name']}"

    def delete(args: dict) -> str:
        path = existing(args["name"])
        bin_folder = settings.folder / ".bin"
        bin_folder.mkdir(exist_ok=True)
        path.rename(bin_folder / f"{time.time_ns()}-{path.name}")
        return f"Deleted {args['name']}. A copy is in the hidden .bin folder inside the Atom folder"

    def save_rule(args: dict) -> str:
        exists = path_for(args["name"]).exists()
        if REMOVED in args["text"] or HIDDEN in args["text"]:
            raise ToolError("Part of that text is a password, key or card number that no AI may see, so I can't rewrite it.")
        return "files.replace" if exists else "files.save"

    def save_preview(args: dict) -> str:
        if path_for(args["name"]).is_file():
            return f"Replace {args['name']}.\n\nNow:\n{read(args['name'])}\n\nNew:\n{args['text']}"
        return f"Save {args['name']}:\n\n{args['text']}"

    tools = [
        Tool("list_files", "List the files in the owner's Atom folder.", {},
             rule=lambda a: "files.read", run=list_files, check=lambda a, out: True),
        Tool("read_file", "Read one text file from the Atom folder.", {"name": "File name, as listed"},
             rule=lambda a: path_for(a["name"]) and "files.read", run=lambda a: read(a["name"]), check=lambda a, out: True),
        Tool("save_file", "Save text to a file in the Atom folder. Replacing an existing file needs approval.",
             {"name": "File name, such as ideas.md", "text": "The complete text of the file"},
             rule=save_rule,
             run=save, check=lambda a, out: read(a["name"]) == a["text"], preview=save_preview, fingerprint=state),
        Tool("delete_file", "Ask to delete one file from the Atom folder. The owner must approve it.",
             {"name": "File name, as listed"},
             rule=lambda a: "files.delete", run=delete, check=lambda a, out: not path_for(a["name"]).exists(),
             preview=lambda a: f"Delete {a['name']}.\n\nIt says:\n{read(a['name'])[:2000]}", fingerprint=state),
    ]
    return {t.name: t for t in tools}
