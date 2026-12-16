"""Genauer Code-Stand (Git-Commit) der laufenden Installation – ohne git-Programm.

Server: Der Container sieht den Klon unter /paperhawk/app (eingebundener Ordner); der Pfad lässt
sich mit PAPERHAWK_SOURCE_DIR setzen. Sammler: der Update-Dienst schreibt den Stand nach
<Datenordner>/version.json.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

_SHA = re.compile(r"^[0-9a-f]{40}$")


def git_commit(repo: Path) -> str | None:
    """Commit von HEAD aus .git lesen (auch mit gepackten Referenzen). None, wenn unbekannt."""
    git = Path(repo) / ".git"
    try:
        head = (git / "HEAD").read_text().strip()
    except OSError:
        return None
    if _SHA.match(head):
        return head  # losgelöster Stand
    if not head.startswith("ref: "):
        return None
    ref = head[5:].strip()
    try:
        value = (git / ref).read_text().strip()
        return value if _SHA.match(value) else None
    except OSError:
        pass
    try:
        for line in (git / "packed-refs").read_text().splitlines():
            parts = line.strip().split(" ")
            if len(parts) == 2 and parts[1] == ref and _SHA.match(parts[0]):
                return parts[0]
    except OSError:
        pass
    return None


def source_dir(settings) -> Path:
    env = os.environ.get("PAPERHAWK_SOURCE_DIR")
    if env:
        return Path(env)
    candidates = []
    if getattr(settings, "config_file", None):
        candidates.append(Path(settings.config_file).parent / "app")  # /home/paperhawk/app
    candidates.append(Path(settings.data_dir).parent / "app")
    candidates.append(Path(__file__).resolve().parent.parent)  # Entwicklung: Repository selbst
    for path in candidates:
        if (path / ".git").exists():
            return path
    return candidates[0]


def server_commit(settings) -> str | None:
    return git_commit(source_dir(settings))


# Stand des laufenden Servers – beim Start einmal ermittelt (ein späteres „git pull“ ohne Neustart
# ändert den laufenden Code nicht, darf also auch nicht als Ziel für Sammler gelten)
RUNNING: dict[str, str | None] = {"commit": None}


def collector_version(directory: Path) -> dict:
    """Vom Update-Dienst geschrieben: {"commit": …, "updater": true, "result": {…}}."""
    try:
        data = json.loads((Path(directory) / "version.json").read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}
