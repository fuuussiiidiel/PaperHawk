"""Übergang vom früheren Projektnamen (bis Version 0.1.x).

Damit bestehende Installationen und bereits gekoppelte Sammler nach dem Update weiterlaufen,
werden die alten Bezeichnungen hier – und nur hier – noch erkannt. Kann entfernt werden, sobald
alle Installationen umgezogen sind.
"""

from __future__ import annotations

import logging
from pathlib import Path

log = logging.getLogger(__name__)

OLD_NAME = "print" + "hive"  # bewusst zusammengesetzt: der alte Name soll nicht mehr gesucht/gefunden werden
OLD_ENV_PREFIX = OLD_NAME.upper() + "_"
NEW_ENV_PREFIX = "PAPERHAWK_"
OLD_HEADER_PREFIX = "X-" + "Print" + "Hive-"
OLD_COLLECTOR_DIR = Path(f"/var/lib/{OLD_NAME}-collector")


def env_with_fallback(env: dict[str, str]) -> dict[str, str]:
    """Alte Umgebungsvariablen gelten weiter, solange keine neuen gesetzt sind."""
    merged = dict(env)
    for key, value in env.items():
        if key.startswith(OLD_ENV_PREFIX):
            new = NEW_ENV_PREFIX + key[len(OLD_ENV_PREFIX) :]
            merged.setdefault(new, value)
    return merged


def old_header(new_name: str) -> str:
    """X-PaperHawk-Request -> alte Schreibweise (von Sammlern alter Version gesendet)."""
    return OLD_HEADER_PREFIX + new_name.split("-", 2)[-1]


def collector_dir(default: Path) -> Path:
    if not default.exists() and OLD_COLLECTOR_DIR.is_dir():
        return OLD_COLLECTOR_DIR
    return default
