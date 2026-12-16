"""Berichte: gedruckte Seiten im Zeitraum, gruppiert nach Drucker, Standort, Modell oder Nutzer."""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import case, func, select, true
from sqlalchemy.orm import Session, selectinload

from paperhawk.credentials import printer_vendor
from paperhawk.db.models import Printer, PrinterSnapshot
from paperhawk.reports import is_color_device, usage_from_parts
from paperhawk.web.access import Access, get_access
from paperhawk.web.schemas import Utc
from paperhawk.web.security import DB

router = APIRouter(prefix="/api/reports", tags=["Berichte"])

Group = Literal["printer", "customer", "site", "model", "user", "vendor"]


class PrinterUsage(BaseModel):
    printer_id: int
    customer: str
    name: str
    host: str
    location: str
    user_name: str
    model: str | None
    group: str
    total: int
    mono: int | None
    color: int | None
    split: str
    unknown: int  # Seiten ohne Aufteilung
    counter: int | None  # Zählerstand am Ende des Zeitraums
    per_day: float
    covered_days: float  # Zeitraum mit Messwerten


class GroupUsage(BaseModel):
    key: str
    label: str
    printers: int
    total: int
    mono: int
    color: int
    unknown: int  # Seiten von Farbdruckern ohne getrennte Zähler
    per_day: float
    color_share: float | None


class PagesReport(BaseModel):
    start: Utc
    end: Utc
    days: float
    group: Group
    groups: list[GroupUsage]
    printers: list[PrinterUsage]
    total: GroupUsage


def _group_of(printer: Printer, group: Group, request: Request) -> tuple[str, str]:
    if group == "printer":
        return str(printer.id), printer.name or printer.sys_name or printer.model or printer.host
    if group == "customer":
        return str(printer.customer_id), printer.customer.name if printer.customer else "–"
    if group == "site":
        return (str(printer.site_id), printer.site.label) if printer.site else ("-", "ohne Standort")
    if group == "model":
        return printer.model or "-", printer.model or "unbekanntes Modell"
    if group == "vendor":
        vendor = printer_vendor(request.app.state.registry, printer)
        profile = request.app.state.registry.get(vendor) if vendor else None
        return vendor or "-", profile.name if profile else "unbekannt"
    return printer.user_name or "-", printer.user_name or "ohne Nutzer"


COUNTER_COLUMNS = (
    PrinterSnapshot.taken_at,
    PrinterSnapshot.page_count,
    PrinterSnapshot.page_count_mono,
    PrinterSnapshot.page_count_color,
)


def _aggregates(db: Session, printer_ids, s: datetime, e: datetime) -> tuple[dict, dict]:
    """Zuwächse je Drucker im Zeitraum, in der Datenbank berechnet (Fensterfunktionen).
    Ein Jahresbericht über 1.000 Drucker liest so nicht ~9 Mio. Zeilen."""
    ps = PrinterSnapshot
    order = (ps.taken_at, ps.id)

    def window(fn, *, whole: bool = False):
        # whole: Rahmen über alle Zeilen des Druckers (für den letzten Wert) – gleiche Sortierung,
        # damit die Datenbank nur einmal sortiert
        frame = {"rows": (None, None)} if whole else {}
        return fn.over(partition_by=ps.printer_id, order_by=order, **frame)

    where = (
        ps.printer_id.in_(printer_ids),
        ps.taken_at >= s,
        ps.taken_at <= e,
        ps.page_count.is_not(None),
    )
    t = (
        select(
            ps.printer_id.label("pid"),
            ps.taken_at.label("t"),
            (ps.page_count - window(func.lag(ps.page_count))).label("d"),
            window(func.first_value(ps.page_count)).label("f"),
            window(func.last_value(ps.page_count), whole=True).label("l"),
            ps.page_count_color.label("c"),
        )
        .where(*where)
        .subquery()
    )
    totals = {
        row.pid: row._asdict()
        for row in db.execute(
            select(
                t.c.pid,
                func.sum(case((t.c.d > 0, t.c.d), else_=0)).label("sum"),
                func.count().label("count"),
                func.max(t.c.f).label("first"),
                func.max(t.c.l).label("last"),
                func.min(t.c.t).label("start"),
                func.max(t.c.t).label("end"),
                func.count(t.c.c).label("colors"),
            ).group_by(t.c.pid)
        )
    }
    x = (
        select(
            ps.printer_id.label("pid"),
            (ps.page_count_mono - window(func.lag(ps.page_count_mono))).label("dm"),
            (ps.page_count_color - window(func.lag(ps.page_count_color))).label("dc"),
            window(func.first_value(ps.page_count_mono)).label("fm"),
            window(func.first_value(ps.page_count_color)).label("fc"),
        )
        .where(*where, ps.page_count_mono.is_not(None), ps.page_count_color.is_not(None))
        .subquery()
    )
    split = {
        row.pid: row._asdict()
        for row in db.execute(
            select(
                x.c.pid,
                func.sum(case((x.c.dm > 0, x.c.dm), else_=0)).label("mono"),
                func.sum(case((x.c.dc > 0, x.c.dc), else_=0)).label("color"),
                func.count().label("count"),
                func.max(x.c.fm).label("first_mono"),
                func.max(x.c.fc).label("first_color"),
            ).group_by(x.c.pid)
        )
    }
    return totals, split


def _baselines(db: Session, printer_ids, s: datetime) -> dict:
    """Letzter Zählerstand vor dem Zeitraum für alle Drucker in EINER Abfrage (LATERAL: je
    Drucker ein Indexzugriff in der Datenbank statt einer Abfrage je Drucker)."""
    ps = PrinterSnapshot
    last = (
        select(*COUNTER_COLUMNS)
        .where(ps.printer_id == Printer.id, ps.taken_at < s, ps.page_count.is_not(None))
        .order_by(ps.taken_at.desc())
        .limit(1)
        .lateral("b")
    )
    rows = db.execute(
        select(
            Printer.id, last.c.taken_at, last.c.page_count, last.c.page_count_mono, last.c.page_count_color
        )
        .select_from(Printer)
        .join(last, true())
        .where(Printer.id.in_(printer_ids))
    )
    return {row.id: row for row in rows}


def build_report(
    request: Request, db: Session, start: datetime, end: datetime, group: Group, access: Access
) -> PagesReport:
    from paperhawk.web.routes.printers import format_location

    days = max((end - start).total_seconds() / 86400, 1 / 24)
    s, e = start.astimezone(UTC).replace(tzinfo=None), end.astimezone(UTC).replace(tzinfo=None)
    printers_out: list[PrinterUsage] = []
    groups: dict[str, dict] = defaultdict(
        lambda: {"total": 0, "mono": 0, "color": 0, "unknown": 0, "printers": 0}
    )
    labels: dict[str, str] = {}
    visible = select(Printer.id).where(access.filter(Printer.customer_id))
    totals, split = _aggregates(db, visible, s, e)
    baselines = _baselines(db, visible, s)
    printers = db.scalars(
        select(Printer)
        .where(access.filter(Printer.customer_id))
        .options(selectinload(Printer.site), selectinload(Printer.customer))
    )
    for printer in printers:
        baseline = baselines.get(printer.id)
        supplies = ((printer.last_result or {}).get("tables") or {}).get("supplies")
        usage = usage_from_parts(
            baseline, totals.get(printer.id), split.get(printer.id), is_color_device(supplies)
        )
        if usage is None:
            continue
        covered = ((usage.last - usage.first).total_seconds() / 86400) if usage.first and usage.last else 0
        key, label = _group_of(printer, group, request)
        labels[key] = label
        g = groups[key]
        g["printers"] += 1
        g["total"] += usage.total
        g["unknown"] += usage.unknown
        g["mono"] += usage.mono or 0
        g["color"] += usage.color or 0
        printers_out.append(
            PrinterUsage(
                printer_id=printer.id,
                customer=printer.customer.name if printer.customer else "",
                name=printer.name or printer.sys_name or printer.model or printer.host,
                host=printer.host,
                location=format_location(printer),
                user_name=printer.user_name,
                model=printer.model,
                group=key,
                total=usage.total,
                mono=usage.mono,
                color=usage.color,
                split=usage.split,
                unknown=usage.unknown,
                counter=usage.counter,
                per_day=round(usage.total / days, 1),
                covered_days=round(covered, 1),
            )
        )

    def to_group(key: str, label: str, g: dict) -> GroupUsage:
        split_known = g["mono"] + g["color"]
        return GroupUsage(
            key=key,
            label=label,
            printers=g["printers"],
            total=g["total"],
            mono=g["mono"],
            color=g["color"],
            unknown=g["unknown"],
            per_day=round(g["total"] / days, 1),
            color_share=round(g["color"] / split_known * 100, 1) if split_known else None,
        )

    group_rows = sorted((to_group(k, labels[k], g) for k, g in groups.items()), key=lambda x: -x.total)
    totals = {
        k: sum(g[k] for g in groups.values()) for k in ("total", "mono", "color", "unknown", "printers")
    }
    printers_out.sort(key=lambda p: -p.total)
    return PagesReport(
        start=start,
        end=end,
        days=round(days, 2),
        group=group,
        groups=group_rows,
        printers=printers_out,
        total=to_group("gesamt", "Gesamt", totals),
    )


def _range(start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
    end = (end or datetime.now(UTC)).astimezone(UTC)
    start = (start or end - timedelta(days=30)).astimezone(UTC)
    if start >= end:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Der Beginn muss vor dem Ende liegen.")
    return start, end


@router.get("/pages", response_model=PagesReport)
def pages_report(
    request: Request,
    start: datetime | None = Query(None),
    end: datetime | None = Query(None),
    group: Group = "printer",
    access: Access = Depends(get_access),
    db: Session = DB,
):
    s, e = _range(start, end)
    return build_report(request, db, s, e, group, access)


@router.get("/pages.csv")
def pages_report_csv(
    request: Request,
    start: datetime | None = Query(None),
    end: datetime | None = Query(None),
    group: Group = "printer",
    access: Access = Depends(get_access),
    db: Session = DB,
) -> Response:
    """CSV für Excel (Semikolon, UTF-8 mit BOM, deutsche Dezimalzeichen)."""
    s, e = _range(start, end)
    report = build_report(request, db, s, e, group, access)
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["Zeitraum", f"{s:%d.%m.%Y %H:%M}", f"{e:%d.%m.%Y %H:%M}", "UTC"])
    writer.writerow([])
    writer.writerow(
        [
            "Kunde",
            "Drucker",
            "Adresse",
            "Standort",
            "Nutzer",
            "Modell",
            "Seiten",
            "S/W",
            "Farbe",
            "ohne Aufteilung",
            "Seiten/Tag",
            "Zählerstand",
        ]
    )
    split_note = {"unknown": "keine Aufteilung"}
    for p in report.printers:
        writer.writerow(
            [
                p.customer,
                p.name,
                p.host,
                p.location,
                p.user_name,
                p.model or "",
                p.total,
                p.mono if p.mono is not None else split_note.get(p.split, ""),
                p.color if p.color is not None else split_note.get(p.split, ""),
                p.unknown,
                f"{p.per_day:.1f}".replace(".", ","),
                p.counter if p.counter is not None else "",
            ]
        )
    t = report.total
    writer.writerow(["Gesamt", "", "", "", "", "", t.total, t.mono, t.color, t.unknown, "", ""])
    filename = f"paperhawk-seiten-{s:%Y%m%d}-{e:%Y%m%d}.csv"
    return Response(
        content="﻿" + out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
