from datetime import UTC, datetime, timedelta

import pytest

from paperhawk.db.models import PrinterSnapshot
from paperhawk.reports import is_color_device, page_usage
from paperhawk.supplies import estimate_days_left, extract_part_number
from tests.conftest import new_database


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("Black Cartridge HP CF380A", "CF380A"),
        ("Cyan Cartridge HP CF381A", "CF381A"),
        ("HP 59A Black Original LaserJet Toner Cartridge W2410A", "W2410A"),
        ("Toner Cartridge TN-2420", "TN-2420"),
        ("Drum Unit DR-2400", "DR-2400"),
        ("TK-5240K Toner Black", "TK-5240K"),
        ("Black Toner", None),
        ("Waste Toner Box", None),
        (None, None),
    ],
)
def test_extract_part_number(description, expected):
    assert extract_part_number(description) == expected


def test_estimate_days_left():
    now = datetime(2026, 11, 22, tzinfo=UTC)
    # 2 Prozentpunkte pro Tag, aktuell 20 % -> 10 Tage
    series = [(now - timedelta(days=d), 20 + 2 * d) for d in range(10, -1, -1)]
    assert estimate_days_left(series) == 10
    # Wechsel vor 3 Tagen: nur der Verlauf danach zählt
    series = [
        (now - timedelta(days=6), 5),
        (now - timedelta(days=4), 2),
        (now - timedelta(days=3), 100),
        (now, 94),
    ]
    assert estimate_days_left(series) == 47
    assert estimate_days_left([(now, 50)]) is None
    assert estimate_days_left([(now - timedelta(days=5), 50), (now, 50)]) is None  # kein Verbrauch


def _snap(day, total, mono=None, color=None):
    return PrinterSnapshot(
        taken_at=datetime(2026, 11, day, tzinfo=UTC),
        state="ok",
        page_count=total,
        page_count_mono=mono,
        page_count_color=color,
    )


def test_page_usage_split_and_reset():
    usage = page_usage([_snap(1, 1000, 600, 400), _snap(10, 1300, 800, 500), _snap(20, 1500, 900, 600)], True)
    assert (usage.total, usage.mono, usage.color, usage.split) == (500, 300, 200, "known")
    # Zähler zurückgesetzt (z. B. Formatter-Tausch): 1000 -> 1200 -> 50 -> 150 = 200 + 100
    usage = page_usage([_snap(1, 1000), _snap(5, 1200), _snap(6, 50), _snap(9, 150)], False)
    assert (usage.total, usage.mono, usage.color, usage.split) == (300, 300, 0, "mono_device")
    usage = page_usage([_snap(1, 1000), _snap(9, 1100)], True)
    assert (usage.total, usage.mono, usage.color, usage.split, usage.unknown) == (
        100,
        None,
        None,
        "unknown",
        100,
    )
    # Regression: getrennte Zähler erst ab Tag 9 (Update) -> 23 Seiten davor "ohne Aufteilung"
    usage = page_usage(
        [_snap(1, 5004), _snap(5, 5027), _snap(9, 5027, 2100, 2927), _snap(10, 5027, 2100, 2927)], True
    )
    assert (usage.total, usage.mono, usage.color, usage.unknown, usage.split) == (23, 0, 0, 23, "partial")
    assert usage.counter == 5027


def test_color_device():
    assert is_color_device([{"description": "Cyan Toner", "color": "cyan"}])
    assert not is_color_device([{"description": "Toner Cartridge", "color": "black"}])


def test_report_in_database_equals_python(tmp_path):
    """Bericht über die Datenbank (Fensterfunktionen) = bisherige Rechnung in Python – mit
    Zählerrücksetzung, fehlenden Werten, Beginn der Farbaufteilung mitten im Zeitraum."""
    import random
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from paperhawk.db.models import Customer, Printer, PrinterSnapshot, Site
    from paperhawk.reports import page_usage, usage_from_parts
    from paperhawk.web.routes.reports import COUNTER_COLUMNS, _aggregates, _baselines

    rnd = random.Random(7)
    db = new_database()
    db.migrate()
    now = datetime(2026, 11, 29, tzinfo=UTC)
    with db.transaction() as s:
        customer = s.scalar(select(Customer))
        site = Site(customer_id=customer.id, city="O", building="R")
        s.add(site)
        s.flush()
        ids = []
        for n in range(40):
            p = Printer(customer_id=customer.id, site_id=site.id, host=f"192.0.2.{n + 1}")
            s.add(p)
            s.flush()
            ids.append(p.id)
            pages, mono, color = rnd.randint(0, 5000), rnd.randint(0, 3000), rnd.randint(0, 2000)
            split_from = rnd.choice([None, 0, 15, 30])
            for h in range(rnd.randint(0, 60)):
                if rnd.random() < 0.05:
                    pages, mono, color = rnd.randint(0, 50), 0, 0  # Zähler zurückgesetzt
                pages += rnd.randint(0, 40)
                mono += rnd.randint(0, 25)
                color += rnd.randint(0, 15)
                has_split = split_from is not None and h >= split_from
                s.add(
                    PrinterSnapshot(
                        printer_id=p.id,
                        taken_at=now - timedelta(days=60 - h),
                        state="ok",
                        page_count=None if rnd.random() < 0.1 else pages,
                        page_count_mono=mono if has_split and rnd.random() > 0.1 else None,
                        page_count_color=color if has_split else None,
                    )
                )
    start = (now - timedelta(days=40)).replace(tzinfo=None)
    end = (now - timedelta(days=5)).replace(tzinfo=None)
    with db.session() as s:
        totals, split = _aggregates(s, ids, start, end)
        bases = _baselines(s, ids, start)  # alle Basiswerte in einer Abfrage
        for pid in ids:
            base = s.execute(
                select(*COUNTER_COLUMNS)
                .where(PrinterSnapshot.printer_id == pid, PrinterSnapshot.taken_at < start)
                .where(PrinterSnapshot.page_count.is_not(None))
                .order_by(PrinterSnapshot.taken_at.desc())
                .limit(1)
            ).first()
            inside = list(
                s.execute(
                    select(*COUNTER_COLUMNS)
                    .where(PrinterSnapshot.printer_id == pid)
                    .where(PrinterSnapshot.taken_at >= start, PrinterSnapshot.taken_at <= end)
                    .order_by(PrinterSnapshot.taken_at)
                )
            )
            fast_base = bases.get(pid)
            assert (tuple(fast_base[1:]) if fast_base else None) == (tuple(base) if base else None), pid
            rows = ([base] if base else []) + inside
            for color_device in (False, True):
                fast = usage_from_parts(base, totals.get(pid), split.get(pid), color_device)
                if not any(r.page_count is not None for r in rows):
                    assert fast is None
                    continue
                assert fast == page_usage(rows, color_device), pid
