"""Verbrauchsmaterial-Übersicht: was ist unter der Warnschwelle, was muss bestellt werden."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from paperhawk.db.models import Customer, Printer, PrinterSnapshot, SupplyOrder, SupplyPart
from paperhawk.supplies import estimate_days_left, extract_part_number
from paperhawk.web.access import Access, admin_access, get_access
from paperhawk.web.routes.printers import format_location
from paperhawk.web.schemas import Utc
from paperhawk.web.security import DB

router = APIRouter(prefix="/api/supplies", tags=["Verbrauchsmaterial"])

ALERT_STATES = {"low", "empty"}


class OrderOut(BaseModel):
    ordered_at: Utc
    ordered_by: str
    note: str


class SupplyRow(BaseModel):
    printer_id: int
    customer_id: int
    customer_name: str
    printer_name: str
    host: str
    location: str
    user_name: str
    model: str | None
    printer_state: str
    index: str
    description: str | None
    type: str | None
    kind: str | None
    color: str | None
    percent: int | None
    state: str
    part_number: str | None
    part_source: str | None  # customer (eigene Angabe) | shared (gemeinsame Vorgabe) | auto
    part_notes: str
    days_left: int | None
    order: OrderOut | None


class PartIn(BaseModel):
    customer_id: int | None = None  # leer = gemeinsame Vorgabe für alle Kunden (Oberadmin)
    model: str = Field(min_length=1, max_length=255)
    supply: str = Field(min_length=1, max_length=255)
    part_number: str = Field("", max_length=128)  # leer = eigene Angabe löschen (automatisch erkannte gilt)
    notes: str = Field("", max_length=1000)


class OrderIn(BaseModel):
    printer_id: int
    supply_index: str = Field(max_length=32)
    note: str = Field("", max_length=1000)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


HISTORY_POINTS = 240  # höchstens so viele Verlaufspunkte je Drucker für die Restlaufzeit


def _supply_history(db: Session, printer_id: int) -> list[tuple[datetime, list]]:
    """Füllstände der letzten 60 Tage, gleichmäßig ausgedünnt auf höchstens HISTORY_POINTS.

    Erst nur Zeitpunkte lesen (billig), dann die Füllstände der ausgewählten Einträge – bei
    stündlichem Verlauf wären es sonst ~1.440 JSON-Einträge je Drucker und Aufruf (Lasttest)."""
    since = (datetime.now(UTC) - timedelta(days=60)).replace(tzinfo=None)
    ids = list(
        db.scalars(
            select(PrinterSnapshot.id)
            .where(PrinterSnapshot.printer_id == printer_id, PrinterSnapshot.taken_at >= since)
            .order_by(PrinterSnapshot.taken_at)
        )
    )
    if not ids:
        return []
    step = -(-len(ids) // HISTORY_POINTS)  # aufrunden
    chosen = set(ids[::step]) | {ids[-1]}
    rows = db.execute(
        select(PrinterSnapshot.taken_at, PrinterSnapshot.supplies)
        .where(PrinterSnapshot.id.in_(chosen))
        .order_by(PrinterSnapshot.taken_at)
    ).all()
    return [(_aware(taken_at), supplies or []) for taken_at, supplies in rows]


def supply_days(db: Session, printer_id: int, supplies: list[dict] | None) -> dict[str, int]:
    """Restlaufzeit je Verbrauchsmaterial unter der Warnschwelle – berechnet der Poller beim
    Speichern eines Verlaufseintrags (höchstens stündlich) und legt sie im Abfrageergebnis ab.
    So muss die Seite *Verbrauchsmaterial* beim Anzeigen keinen Verlauf lesen."""
    alerts = [s for s in supplies or [] if (s.get("state") or "unknown") in ALERT_STATES]
    if not alerts:
        return {}
    history = _supply_history(db, printer_id)
    out: dict[str, int] = {}
    for supply in alerts:
        description = supply.get("description")
        days = _days_left(history, description)
        if days is not None and description:
            out[description] = days
    return out


def _days_left(history: list[tuple[datetime, list]], description: str | None) -> int | None:
    series = [
        (taken_at, supply.get("percent"))
        for taken_at, supplies in history
        for supply in supplies
        if supply.get("description") == description
    ]
    return estimate_days_left(series)


def collect(db: Session, access: Access, include_all: bool = False) -> list[SupplyRow]:
    """Restlaufzeit kommt fertig aus dem letzten Abfrageergebnis (`supply_days`)."""
    parts = {(p.customer_id, p.model, p.supply): p for p in db.scalars(select(SupplyPart))}
    orders = {(o.printer_id, o.supply_index): o for o in db.scalars(select(SupplyOrder))}
    rows: list[SupplyRow] = []
    for printer in db.scalars(
        select(Printer).where(Printer.enabled.is_(True), access.filter(Printer.customer_id))
    ):
        result = printer.last_result or {}
        days = result.get("supply_days") or {}
        for supply in (result.get("tables") or {}).get("supplies") or []:
            state = supply.get("state") or "unknown"
            if not include_all and state not in ALERT_STATES:
                continue
            description = supply.get("description")
            key = (printer.model or "", description or "")
            own = parts.get((printer.customer_id, *key))
            shared = parts.get((None, *key))
            manual = own or shared
            auto = extract_part_number(description)
            order = orders.get((printer.id, str(supply.get("index"))))
            days_left = days.get(description) if state in ALERT_STATES and description else None
            rows.append(
                SupplyRow(
                    printer_id=printer.id,
                    customer_id=printer.customer_id,
                    customer_name=printer.customer.name if printer.customer else "",
                    printer_name=printer.name or printer.sys_name or printer.model or printer.host,
                    host=printer.host,
                    location=format_location(printer),
                    user_name=printer.user_name,
                    model=printer.model,
                    printer_state=printer.state,
                    index=str(supply.get("index")),
                    description=description,
                    type=supply.get("type") if isinstance(supply.get("type"), str) else None,
                    kind=supply.get("class") if isinstance(supply.get("class"), str) else None,
                    color=supply.get("color"),
                    percent=supply.get("percent"),
                    state=state,
                    part_number=manual.part_number if manual else auto,
                    part_source="customer" if own else "shared" if shared else ("auto" if auto else None),
                    part_notes=manual.notes if manual else "",
                    days_left=days_left,
                    order=OrderOut(ordered_at=order.ordered_at, ordered_by=order.ordered_by, note=order.note)
                    if order
                    else None,
                )
            )
    urgency = {"empty": 0, "low": 1}
    rows.sort(
        key=lambda r: (urgency.get(r.state, 2), r.percent if r.percent is not None else 999, r.printer_name)
    )
    return rows


@router.get("", response_model=list[SupplyRow])
def list_supplies(all: bool = False, access: Access = Depends(get_access), db: Session = DB):
    """Verbrauchsmaterial unter der Warnschwelle (`all=true`: alles)."""
    return collect(db, access, include_all=all)


@router.get("/summary")
def summary(access: Access = Depends(get_access), db: Session = DB) -> dict[str, int]:
    rows = collect(db, access)
    return {
        "alerts": len(rows),
        "open": sum(1 for r in rows if r.order is None),
        "empty": sum(1 for r in rows if r.state == "empty"),
    }


@router.put("/parts", status_code=status.HTTP_204_NO_CONTENT)
def save_part(body: PartIn, access: Access = Depends(admin_access), db: Session = DB) -> Response:
    """Bestellnummer je Kunde (Administratoren des Kunden) oder als gemeinsame Vorgabe (Oberadmin)."""
    if body.customer_id is not None and db.get(Customer, body.customer_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Kunde nicht gefunden.")
    access.require_edit(body.customer_id, "Kunde")
    admin = access.user
    scope = (
        SupplyPart.customer_id.is_(None)
        if body.customer_id is None
        else SupplyPart.customer_id == body.customer_id
    )
    part = db.scalar(
        select(SupplyPart).where(scope, SupplyPart.model == body.model, SupplyPart.supply == body.supply)
    )
    number = body.part_number.strip()
    if not number:
        if part:
            db.delete(part)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if part is None:
        part = SupplyPart(customer_id=body.customer_id, model=body.model, supply=body.supply)
        db.add(part)
    part.part_number, part.notes, part.updated_by = number, body.notes, admin.username
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/orders", status_code=status.HTTP_204_NO_CONTENT)
def mark_ordered(body: OrderIn, access: Access = Depends(get_access), db: Session = DB) -> Response:
    user = access.user
    printer = db.get(Printer, body.printer_id)
    if printer is None or not access.sees(printer.customer_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Drucker nicht gefunden.")
    supplies = ((printer.last_result or {}).get("tables") or {}).get("supplies") or []
    supply = next((s for s in supplies if str(s.get("index")) == body.supply_index), None)
    if supply is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Verbrauchsmaterial nicht gefunden.")
    db.execute(
        delete(SupplyOrder).where(
            SupplyOrder.printer_id == printer.id, SupplyOrder.supply_index == body.supply_index
        )
    )
    db.add(
        SupplyOrder(
            printer_id=printer.id,
            supply_index=body.supply_index,
            description=supply.get("description") or "",
            ordered_by=user.username,
            note=body.note,
        )
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/orders/{printer_id}/{supply_index}", status_code=status.HTTP_204_NO_CONTENT)
def unmark_ordered(
    printer_id: int, supply_index: str, access: Access = Depends(get_access), db: Session = DB
) -> Response:
    printer = db.get(Printer, printer_id)
    if printer is None or not access.sees(printer.customer_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Drucker nicht gefunden.")
    db.execute(
        delete(SupplyOrder).where(
            SupplyOrder.printer_id == printer_id, SupplyOrder.supply_index == supply_index
        )
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def clear_fulfilled_orders(session: Session, printer: Printer, result: dict[str, Any]) -> None:
    """Nach einer Abfrage: Bestellmarkierungen entfernen, deren Material wieder ausreichend ist."""
    supplies = {str(s.get("index")): s for s in ((result.get("tables") or {}).get("supplies") or [])}
    for order in session.scalars(select(SupplyOrder).where(SupplyOrder.printer_id == printer.id)):
        supply = supplies.get(order.supply_index)
        if supply is not None and supply.get("state") not in ALERT_STATES | {"unknown"}:
            session.delete(order)
