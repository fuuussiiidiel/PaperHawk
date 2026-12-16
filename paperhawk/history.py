"""Verlauf ausdünnen: neuere Einträge im Detail, ältere nur noch einer je Tag.

Ohne Ausdünnen wächst der Verlauf um rund 8.760 Einträge je Drucker und Jahr (stündlich) –
im Lasttest ≈ 4 GB je 1.000 Drucker und Jahr. Behalten wird je Drucker und Kalendertag (UTC)
der letzte Eintrag: Seitenzähler bleiben damit genau (Berichte rechnen mit Zählerständen),
Füllstandsverläufe werden für alte Zeiträume gröber.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select

from paperhawk.db import Database
from paperhawk.db.models import Printer, PrinterSnapshot

log = logging.getLogger(__name__)
BATCH = 500


def _day(value: datetime) -> tuple[int, int, int]:
    value = value if value.tzinfo is None else value.astimezone(UTC)
    return value.year, value.month, value.day


def thin_printer(db: Database, printer_id: int, cutoff: datetime) -> int:
    """Einträge eines Druckers vor `cutoff` auf einen je Tag reduzieren. Rückgabe: gelöscht."""
    with db.session() as session:
        rows = session.execute(
            select(PrinterSnapshot.id, PrinterSnapshot.taken_at)
            .where(PrinterSnapshot.printer_id == printer_id, PrinterSnapshot.taken_at < cutoff)
            .order_by(PrinterSnapshot.taken_at, PrinterSnapshot.id)
        ).all()
    keep: dict[tuple[int, int, int], int] = {}
    for snapshot_id, taken_at in rows:
        keep[_day(taken_at)] = snapshot_id  # letzter Eintrag des Tages gewinnt
    kept = set(keep.values())
    drop = [snapshot_id for snapshot_id, _ in rows if snapshot_id not in kept]
    # in kleinen Transaktionen: hält die Schreibsperre jeweils nur kurz
    for i in range(0, len(drop), BATCH):
        with db.transaction() as session:
            session.execute(delete(PrinterSnapshot).where(PrinterSnapshot.id.in_(drop[i : i + BATCH])))
    return len(drop)


def thin_history(db: Database, detail_days: int, now: datetime | None = None) -> int:
    """Alle Drucker ausdünnen. `detail_days` = 0: nichts tun (alles behalten)."""
    if detail_days <= 0:
        return 0
    cutoff = ((now or datetime.now(UTC)) - timedelta(days=detail_days)).replace(tzinfo=None)
    with db.session() as session:
        ids = list(session.scalars(select(Printer.id)))
    removed = sum(thin_printer(db, printer_id, cutoff) for printer_id in ids)
    if removed:
        log.info("Verlauf ausgedünnt: %d Einträge älter als %d Tage entfernt", removed, detail_days)
    return removed
