"""Verbrauchsmaterial: Bestellnummern erkennen, Restlaufzeit schätzen."""

from __future__ import annotations

import re
from datetime import datetime

# Typische Bestellnummern: HP CF380A / W2410A / CE285A, Brother TN-2420 / DR-2400, Epson T9441 / C13T…,
# Kyocera TK-5240K, Lexmark 78C2XK0 … – mind. ein Buchstabe und eine Ziffer, 5–15 Zeichen.
_PART = re.compile(r"\b(?=[A-Z0-9-]*\d)(?=[A-Z0-9-]*[A-Z])[A-Z0-9]{1,6}(?:-[A-Z0-9]{2,8})?\b")
_IGNORE = {"HP", "USB", "A4", "A3", "LED", "ID"}


def extract_part_number(description: str | None) -> str | None:
    """Bestellnummer aus der Bezeichnung, z. B. "Black Cartridge HP CF380A" -> "CF380A"."""
    if not description:
        return None
    candidates = [
        m.group(0)
        for m in _PART.finditer(description.upper())
        if 5 <= len(m.group(0).replace("-", "")) <= 15 and m.group(0) not in _IGNORE
    ]
    return candidates[-1] if candidates else None


def estimate_days_left(series: list[tuple[datetime, int | None]], now: datetime | None = None) -> int | None:
    """Restlaufzeit in Tagen aus dem Verlauf (Zeitpunkt, Prozent) seit dem letzten Wechsel.

    Linear aus dem Verbrauch der letzten Wochen; None, wenn zu wenig Daten oder kein Verbrauch.
    """
    points = [(t, p) for t, p in sorted(series) if p is not None]
    if len(points) < 2:
        return None
    # nur seit dem letzten Wechsel (Sprung nach oben um mehr als 5 Prozentpunkte)
    start = 0
    for i in range(1, len(points)):
        if points[i][1] > points[i - 1][1] + 5:
            start = i
    points = points[start:]
    if len(points) < 2:
        return None
    (t0, p0), (t1, p1) = points[0], points[-1]
    days = (t1 - t0).total_seconds() / 86400
    used = p0 - p1
    if days < 1 or used <= 0:
        return None
    rate = used / days  # Prozentpunkte pro Tag
    return max(0, round(p1 / rate))
