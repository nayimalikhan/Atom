"""Atom's one secret so far, the Claude API key, kept in the Mac's own Keychain."""

import keyring
from keyring.errors import KeyringError


class Keychain:
    def get(self) -> str | None:
        try:
            return keyring.get_password("Atom", "claude-api-key")
        except KeyringError:
            return None

    def set(self, key: str) -> None:
        keyring.set_password("Atom", "claude-api-key", key)
