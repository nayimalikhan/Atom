"""A nightly locked copy of everything Atom knows, and the way to bring it back."""

import base64
import io
import json
import os
import sqlite3
import tempfile
import time
import zipfile
from pathlib import Path

from .settings import Settings
from .store import Store

MARK, KEEP, FILE_LIMIT, ALL_LIMIT = b"ATOM1", 30, 1_000_000, 50_000_000


class BackupError(Exception):
    """In words for the owner."""


def new_key() -> str:
    """A recovery key the owner can write down: 52 letters and digits in groups of four."""
    plain = base64.b32encode(os.urandom(32)).decode().rstrip("=")
    return "-".join(plain[i:i + 4] for i in range(0, len(plain), 4))


def _lock(key: str):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # slow to load, so only when needed

    plain = key.replace("-", "").replace(" ", "").upper()
    try:
        raw = base64.b32decode(plain + "=" * (-len(plain) % 8))
    except ValueError as e:
        raise BackupError("That recovery key isn't complete.") from e
    if len(raw) != 32:
        raise BackupError("That recovery key isn't complete.")
    return AESGCM(raw)


def _open(path: Path, key: str) -> zipfile.ZipFile:
    from cryptography.exceptions import InvalidTag

    data = path.read_bytes()
    if not data.startswith(MARK):
        raise BackupError("That isn't an Atom backup.")
    try:
        return zipfile.ZipFile(io.BytesIO(_lock(key).decrypt(data[5:17], data[17:], MARK)))
    except InvalidTag as e:
        raise BackupError("The recovery key doesn't fit this backup, or the backup is damaged.") from e


def _count(database: bytes) -> int:
    """Open a copy for real and count what is in it."""
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "atom.db"
        path.write_bytes(database)
        db = sqlite3.connect(path)
        try:
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupError("The copy is damaged.")
            return sum(db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("messages", "memories", "items"))
        finally:
            db.close()


def make(settings: Settings, store: Store, key: str, folder: Path) -> Path:
    """Write one backup, then open it again to prove that it works."""
    if not folder.is_dir():
        raise BackupError("The backup drive isn't connected.")
    inside, room = io.BytesIO(), ALL_LIMIT
    with tempfile.TemporaryDirectory() as temp, zipfile.ZipFile(inside, "w", zipfile.ZIP_DEFLATED) as bundle:
        copy = sqlite3.connect(Path(temp) / "atom.db")
        with store.db.turn:
            store.db.backup(copy)
        copy.close()
        database = (Path(temp) / "atom.db").read_bytes()
        bundle.writestr("atom.db", database)
        bundle.writestr("settings.json", (settings.data_dir / "settings.json").read_text()
                        if (settings.data_dir / "settings.json").exists() else "{}")
        for path in sorted(settings.folder.rglob("*")):
            if path.is_file() and not path.is_symlink() and path.stat().st_size <= min(FILE_LIMIT, room):
                room -= path.stat().st_size
                bundle.write(path, f"files/{path.relative_to(settings.folder)}")
    place = folder / "Atom backups"
    nonce = os.urandom(12)
    try:
        place.mkdir(exist_ok=True)
        target, temp_file = place / f"atom-{time.strftime('%Y-%m-%d')}.atombackup", place / ".atom-saving"
        temp_file.write_bytes(MARK + nonce + _lock(key).encrypt(nonce, inside.getvalue(), MARK))
        with _open(temp_file, key) as again:
            if _count(again.read("atom.db")) != _count(database) or again.testzip():
                raise BackupError("The copy didn't match, so I kept the older one.")
        temp_file.replace(target)
        for old in sorted(place.glob("atom-????-??-??.atombackup"))[:-KEEP]:
            old.unlink()
    except OSError as e:
        raise BackupError("I couldn't write to the backup drive.") from e
    return target


def restore(settings: Settings, path: Path, key: str) -> str:
    """Bring a backup back. What is here now is set aside, never deleted."""
    if not path.is_file():
        raise BackupError("There is no file there.")
    with _open(path, key) as bundle:
        database, chosen = bundle.read("atom.db"), bundle.read("settings.json")
        json.loads(chosen)
        found = _count(database)
        aside = settings.data_dir / f"before-restore-{time.strftime('%Y-%m-%d-%H%M%S')}"
        aside.mkdir()
        for name in ("atom.db", "atom.db-wal", "atom.db-shm", "atom.db-journal", "settings.json"):
            if (settings.data_dir / name).exists():
                (settings.data_dir / name).rename(aside / name)
        for name, data in (("atom.db", database), ("settings.json", chosen)):
            (settings.data_dir / name).write_bytes(data)
            (settings.data_dir / name).chmod(0o600)
        folder, back = Settings(settings.data_dir).folder, 0
        for name in bundle.namelist():
            target = (folder / name.removeprefix("files/")).resolve()
            if name.startswith("files/") and target.is_relative_to(folder) and not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(bundle.read(name))
                back += 1
    return f"Restored {found} messages, memories and list items, and {back} missing files. Your old data is in {aside}."
