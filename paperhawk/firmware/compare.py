"""Versionsvergleich.

Hersteller nummerieren sehr unterschiedlich (HP: Datumscode 20210408, Brother: "Ver.Q",
Ricoh: "1.03", Epson: "RD14I8"). Deshalb zwei Modi, je Modell wählbar:

- natural: Zahlen als Zahlen, Buchstaben als Text vergleichen ("1.10" > "1.9", "Ver.Q" > "Ver.P")
- exact:   nur gleich/ungleich – für Schemata ohne erkennbare Reihenfolge
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Literal

_TOKEN = re.compile(r"\d+|[A-Za-z]+")


class FirmwareStatus(StrEnum):
    CURRENT = "current"  # entspricht der Referenz
    OUTDATED = "outdated"  # älter als die Referenz -> Update verfügbar
    NEWER = "newer"  # neuer als die Referenz (Referenz veraltet?)
    DIFFERENT = "different"  # abweichend (Modus exact)
    UNKNOWN = "unknown"  # Drucker liefert keine Firmware
    NO_REFERENCE = "no_reference"  # für dieses Modell ist nichts hinterlegt


def _key(version: str) -> list[tuple[int, int | str]]:
    # (0, Zahl) sortiert vor (1, Text), damit gemischte Vergleiche nie fehlschlagen
    return [(0, int(t)) if t.isdigit() else (1, t.lower()) for t in _TOKEN.findall(version)]


def compare_versions(
    installed: str, target: str, mode: Literal["natural", "exact"] = "natural"
) -> int | None:
    """-1: installed älter, 0: gleich, 1: installed neuer, None: nicht vergleichbar (nur ungleich)."""
    a, b = installed.strip(), target.strip()
    if a.lower() == b.lower():
        return 0
    if mode == "exact":
        return None
    ka, kb = _key(a), _key(b)
    if not ka or not kb:
        return None
    if ka == kb:  # z. B. "1.03" und "1.3"
        return 0
    return -1 if ka < kb else 1


def firmware_status(installed: str | None, target: str | None, mode: str = "natural") -> FirmwareStatus:
    if not target:
        return FirmwareStatus.NO_REFERENCE
    if not installed:
        return FirmwareStatus.UNKNOWN
    result = compare_versions(installed, target, "exact" if mode == "exact" else "natural")
    if result == 0:
        return FirmwareStatus.CURRENT
    if result is None:
        return FirmwareStatus.DIFFERENT
    return FirmwareStatus.OUTDATED if result < 0 else FirmwareStatus.NEWER
