"""Auswertungen: gedruckte Seiten je Drucker im Zeitraum (gesamt, Schwarzweiß, Farbe)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from paperhawk.db.models import PrinterSnapshot

COLOR_NAMES = ("cyan", "magenta", "yellow", "gelb")


@dataclass
class PageUsage:
    total: int
    mono: int | None
    color: int | None
    split: str  # known | partial | mono_device | unknown
    unknown: int  # Seiten ohne Aufteilung (z. B. vor Beginn der getrennten Aufzeichnung)
    counter: int | None  # Zählerstand am Ende des Zeitraums
    first: datetime | None  # erster/letzter Messpunkt im Zeitraum (inkl. Basis vor dem Zeitraum)
    last: datetime | None


def _positive_deltas(values: list[int | None]) -> int | None:
    """Summe der Zuwächse – ein zurückgesetzter Zähler (Wert fällt) zählt nicht negativ."""
    known = [v for v in values if v is not None]
    if len(known) < 2:
        return None if not known else 0
    return sum(max(0, b - a) for a, b in zip(known, known[1:], strict=False))


def is_color_device(supplies: list[dict] | None) -> bool:
    for supply in supplies or []:
        text = f"{supply.get('color') or ''} {supply.get('description') or ''}".lower()
        if any(name in text for name in COLOR_NAMES):
            return True
    return False


def page_usage(snapshots: list[PrinterSnapshot], color_device: bool) -> PageUsage:
    """`snapshots`: chronologisch, inkl. des letzten Eintrags vor dem Zeitraum als Basis."""
    rows = [s for s in snapshots if s.page_count is not None]
    total = _positive_deltas([s.page_count for s in rows]) or 0
    has_split = any(s.page_count_color is not None for s in rows)
    if has_split:
        split_rows = [s for s in rows if s.page_count_color is not None and s.page_count_mono is not None]
        mono = _positive_deltas([s.page_count_mono for s in split_rows]) or 0
        color = _positive_deltas([s.page_count_color for s in split_rows]) or 0
        # Seiten aus der Zeit ohne getrennte Zähler (z. B. vor dem Update) nicht unterschlagen
        unknown = max(0, total - mono - color)
        split = "partial" if unknown else "known"
    elif not color_device:
        mono, color, split, unknown = total, 0, "mono_device", 0
    else:
        mono, color, split, unknown = None, None, "unknown", total
    return PageUsage(
        total=total,
        mono=mono,
        color=color,
        split=split,
        unknown=unknown,
        counter=rows[-1].page_count if rows else None,
        first=rows[0].taken_at if rows else None,
        last=rows[-1].taken_at if rows else None,
    )


def usage_from_parts(base, totals: dict | None, split: dict | None, color_device: bool) -> PageUsage | None:
    """Wie `page_usage`, aber aus in der Datenbank vorberechneten Teilen (Bericht über lange
    Zeiträume, ohne jeden Verlaufseintrag nach Python zu holen).

    `base`: letzter Eintrag vor dem Zeitraum (taken_at, page_count, page_count_mono, page_count_color)
    `totals`: Einträge im Zeitraum mit Zähler – sum (positive Zuwächse), count, first, last, start, end,
              colors (Anzahl mit Farbzähler)
    `split`: davon mit Schwarzweiß- und Farbzähler – mono, color (positive Zuwächse), count,
             first_mono, first_color
    Ergebnis identisch zu `page_usage` (Test: tests/test_supplies_reports.py)."""
    count = totals["count"] if totals else 0
    if base is None and not count:
        return None
    total = (totals["sum"] or 0) if count else 0
    if base is not None and count:
        total += max(0, totals["first"] - base.page_count)
    base_split = base is not None and base.page_count_mono is not None and base.page_count_color is not None
    has_split = bool(count and totals["colors"]) or (base is not None and base.page_count_color is not None)
    if has_split:
        n = split["count"] if split else 0
        mono = (split["mono"] or 0) if n else 0
        color = (split["color"] or 0) if n else 0
        if base_split and n:
            mono += max(0, split["first_mono"] - base.page_count_mono)
            color += max(0, split["first_color"] - base.page_count_color)
        unknown = max(0, total - mono - color)
        kind = "partial" if unknown else "known"
    elif not color_device:
        mono, color, kind, unknown = total, 0, "mono_device", 0
    else:
        mono, color, kind, unknown = None, None, "unknown", total
    return PageUsage(
        total=total,
        mono=mono,
        color=color,
        split=kind,
        unknown=unknown,
        counter=totals["last"] if count else base.page_count,
        first=base.taken_at if base is not None else totals["start"],
        last=totals["end"] if count else base.taken_at,
    )
