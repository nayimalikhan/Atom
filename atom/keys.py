"""Atom's secrets, kept in the Mac's own Keychain. They never go into files, memory, logs or backups."""

import keyring
from keyring.errors import KeyringError

CLAUDE = "claude-api-key"
GPT = "openai-api-key"


class Keychain:
    def get(self, name: str = CLAUDE) -> str | None:
        try:
            return keyring.get_password("Atom", name)
        except KeyringError:
            return None

    def set(self, value: str, name: str = CLAUDE) -> None:
        keyring.set_password("Atom", name, value)

    def drop(self, name: str) -> None:
        try:
            keyring.delete_password("Atom", name)
        except KeyringError:
            pass
