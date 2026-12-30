"""API keys, kept in the macOS Keychain or Windows Credential Manager (service "mindspace", one entry per provider).

They never touch settings.json, logs or the repo, and the UI only ever learns whether a key is set.
"""

from __future__ import annotations

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

SERVICE = "mindspace"


def get_key(provider: str) -> str | None:
    try:
        return keyring.get_password(SERVICE, provider)
    except KeyringError:
        return None


def set_key(provider: str, key: str) -> None:
    keyring.set_password(SERVICE, provider, key.strip())


def delete_key(provider: str) -> None:
    try:
        keyring.delete_password(SERVICE, provider)
    except PasswordDeleteError:
        pass


def has_key(provider: str) -> bool:
    return bool(get_key(provider))
