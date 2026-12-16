"""Verlauf ausdünnen: ältere Einträge nur noch einer je Tag, Seitenzähler bleiben genau."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from paperhawk.db import Database
from paperhawk.db.models import Customer, Printer, PrinterSnapshot, Site
from paperhawk.history import thin_history
from tests.conftest import new_database


def _db(tmp_path) -> tuple[Database, int]:
    db = new_database()
    db.migrate()
    with db.transaction() as s:
        customer = s.scalar(select(Customer)) or Customer(name="K")
        s.add(customer)
        s.flush()
        site = Site(customer_id=customer.id, city="O", building="R")
        s.add(site)
        s.flush()
        printer = Printer(customer_id=customer.id, site_id=site.id, host="192.0.2.1")
        s.add(printer)
        s.flush()
        return db, printer.id


def test_old_history_is_thinned_to_one_per_day(tmp_path):
    db, pid = _db(tmp_path)
    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    with db.transaction() as s:
        pages = 1000
        for h in range(200 * 24, 0, -1):  # 200 Tage stündlich
            pages += 3
            s.add(
                PrinterSnapshot(
                    printer_id=pid, taken_at=now - timedelta(hours=h), state="ok", page_count=pages
                )
            )
    removed = thin_history(db, 90, now=now)
    with db.session() as s:
        old = s.scalars(
            select(PrinterSnapshot)
            .where(PrinterSnapshot.taken_at < (now - timedelta(days=90)).replace(tzinfo=None))
            .order_by(PrinterSnapshot.taken_at)
        ).all()
        recent = s.scalar(
            select(func.count()).where(
                PrinterSnapshot.taken_at >= (now - timedelta(days=90)).replace(tzinfo=None)
            )
        )
    assert removed > 2500
    assert len(old) in (110, 111)  # einer je Tag
    assert recent == 90 * 24  # die letzten 90 Tage vollständig
    assert old[-1].page_count == 1000 + 3 * (200 * 24 - 90 * 24)  # letzter Stand des Tages bleibt
    assert thin_history(db, 90, now=now) == 0  # zweiter Lauf: nichts mehr zu tun


def test_zero_keeps_everything(tmp_path):
    db, pid = _db(tmp_path)
    now = datetime.now(UTC)
    with db.transaction() as s:
        for h in range(48):
            s.add(PrinterSnapshot(printer_id=pid, taken_at=now - timedelta(days=400, hours=h), state="ok"))
    assert thin_history(db, 0) == 0
