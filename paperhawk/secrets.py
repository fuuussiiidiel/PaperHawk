"""Verschlüsselung von Zugangsdaten (SNMP-Communities, Kennwörter der Drucker-Weboberflächen).

Schlüssel (Fernet, AES-128-CBC + HMAC-SHA256), in dieser Reihenfolge:
  1. Umgebungsvariable PAPERHAWK_SECRET_KEY
  2. Datei <data_dir>/secret.key – wird beim ersten Start erzeugt (Rechte 600)

Ohne den Schlüssel sind gespeicherte Zugangsdaten nicht lesbar: secret.key immer zusammen
mit der Datenbank sichern (liegt beides in data/).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from paperhawk.legacy import env_with_fallback


class SecretError(Exception):
    pass


class SecretBox:
    def __init__(self, key: bytes) -> None:
        self._fernet = Fernet(key)

    @classmethod
    def for_data_dir(cls, data_dir: Path) -> SecretBox:
        env_key = env_with_fallback(dict(os.environ)).get("PAPERHAWK_SECRET_KEY")
        if env_key:
            return cls(env_key.encode())
        path = Path(data_dir) / "secret.key"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            key = Fernet.generate_key()
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(key)
        return cls(path.read_bytes().strip())

    def encrypt(self, data: dict[str, Any]) -> str:
        return self._fernet.encrypt(json.dumps(data, ensure_ascii=False).encode()).decode()

    def decrypt(self, token: str | None) -> dict[str, Any] | None:
        if not token:
            return None
        try:
            return json.loads(self._fernet.decrypt(token.encode()))
        except InvalidToken as exc:
            raise SecretError("Zugangsdaten nicht lesbar – falscher Schlüssel (secret.key)?") from exc
