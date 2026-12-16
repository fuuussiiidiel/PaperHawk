"""Kunden (Mandanten). Anlegen, umbenennen und löschen darf nur der Oberadmin."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paperhawk.db.models import Customer, Printer, Site, User, UserCustomer
from paperhawk.web.access import Access, admin_access, get_access, require_superadmin
from paperhawk.web.schemas import Utc
from paperhawk.web.security import DB

router = APIRouter(prefix="/api/customers", tags=["Kunden"])


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    notes: str = Field("", max_length=2000)
    allowed_networks: list[str] | None = Field(None, max_length=100)  # None = unverändert
    require_2fa: bool | None = None  # None = unverändert (nur Oberadmin – Bearbeiten ist Oberadmin-Sache)

    _s = field_validator("name", "notes", mode="before")(lambda v: v.strip() if isinstance(v, str) else v)


class CustomerOut(BaseModel):
    id: int
    name: str
    notes: str
    created_at: Utc
    security_policy_id: int | None
    sites: int
    printers: int
    users: int  # direkt zugeordnete Benutzer
    low_supply_percent: int | None  # eigene Warnschwelle (None = globale Vorgabe)
    allowed_networks: list[str]  # über den Server abfragbar (für Administratoren des Kunden)
    require_2fa: bool  # Zwei-Faktor-Pflicht für Benutzer dieses Kunden
    editable: bool  # darf der Angemeldete Standorte/Drucker/Zugangsdaten dieses Kunden verwalten


def _count(db: Session, stmt) -> int:
    return db.scalar(stmt) or 0


def to_out(db: Session, customer: Customer, access: Access) -> CustomerOut:
    return CustomerOut(
        id=customer.id,
        name=customer.name,
        notes=customer.notes,
        created_at=customer.created_at,
        security_policy_id=customer.security_policy_id,
        sites=_count(db, select(func.count()).select_from(Site).where(Site.customer_id == customer.id)),
        printers=_count(
            db, select(func.count()).select_from(Printer).where(Printer.customer_id == customer.id)
        ),
        users=_count(
            db,
            select(func.count()).select_from(UserCustomer).where(UserCustomer.customer_id == customer.id),
        ),
        low_supply_percent=customer.low_supply_percent,
        allowed_networks=list(customer.allowed_networks or []),
        require_2fa=bool(customer.require_2fa),
        editable=access.can_edit(customer.id),
    )


def _get(db: Session, customer_id: int, access: Access) -> Customer:
    customer = db.get(Customer, customer_id)
    if customer is None or not access.sees(customer.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kunde nicht gefunden.")
    return customer


def _networks(values: list[str]) -> list[str]:
    from paperhawk.discovery.networks import RangeError, parse_networks

    try:
        return [str(n) for n in parse_networks(values)]
    except RangeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


def _check_unique(db: Session, name: str, own_id: int | None = None) -> None:
    other = db.scalar(select(Customer).where(func.lower(Customer.name) == name.lower()))
    if other and other.id != own_id:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Den Kunden „{other.name}“ gibt es bereits.")


@router.get("", response_model=list[CustomerOut])
def list_customers(access: Access = Depends(get_access), db: Session = DB):
    """Alle Kunden, die der Angemeldete sehen darf (unabhängig von der Auswahl in der Oberfläche)."""
    stmt = select(Customer).order_by(func.lower(Customer.name))
    if access.allowed is not None:
        stmt = stmt.where(Customer.id.in_(access.allowed))
    return [to_out(db, c, access) for c in db.scalars(stmt)]


@router.post("", response_model=CustomerOut, status_code=status.HTTP_201_CREATED)
def create_customer(
    body: CustomerIn,
    user: User = Depends(require_superadmin),
    access: Access = Depends(get_access),
    db: Session = DB,
):
    _check_unique(db, body.name)
    customer = Customer(
        name=body.name, notes=body.notes, allowed_networks=_networks(body.allowed_networks or [])
    )
    db.add(customer)
    db.flush()
    return to_out(db, customer, access)


@router.patch("/{customer_id}", response_model=CustomerOut)
def update_customer(
    customer_id: int,
    body: CustomerIn,
    _: User = Depends(require_superadmin),
    access: Access = Depends(get_access),
    db: Session = DB,
):
    customer = _get(db, customer_id, access)
    _check_unique(db, body.name, customer.id)
    customer.name, customer.notes = body.name, body.notes
    if body.allowed_networks is not None:
        customer.allowed_networks = _networks(body.allowed_networks)
    if body.require_2fa is not None:
        customer.require_2fa = body.require_2fa
    db.flush()
    return to_out(db, customer, access)


class CustomerSettingsIn(BaseModel):
    low_supply_percent: int | None = Field(None, ge=1, le=50)  # leer = globale Vorgabe


@router.put("/{customer_id}/settings", response_model=CustomerOut)
def update_customer_settings(
    customer_id: int,
    body: CustomerSettingsIn,
    request: Request,
    access: Access = Depends(admin_access),
    db: Session = DB,
):
    """Einstellungen des Kunden – auch durch Administratoren des Kunden (nicht nur Oberadmin)."""
    customer = _get(db, customer_id, access)
    access.require_edit(customer.id)
    changed = customer.low_supply_percent != body.low_supply_percent
    customer.low_supply_percent = body.low_supply_percent
    db.flush()
    if changed:
        _repoll(request, db, customer.id)
    return to_out(db, customer, access)


def _repoll(request: Request, db: Session, customer_id: int) -> None:
    """Neue Schwelle sofort anwenden: Server-Drucker in der nächsten Runde, Sammler-Drucker sofort."""
    from paperhawk.collector.server import request_poll

    for printer in db.scalars(select(Printer).where(Printer.customer_id == customer_id)):
        if printer.collector_id is not None:
            request_poll(db, printer)
    request.app.state.cluster.trigger_poller()  # beim leitenden Prozess, thread-sicher


@router.get("/settings/defaults")
def customer_defaults(request: Request, _: Access = Depends(admin_access)) -> dict:
    """Globale Vorgaben, die gelten, solange beim Kunden nichts eingetragen ist."""
    return {"low_supply_percent": int(request.app.state.runtime.low_supply_percent)}


@router.delete("/{customer_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_customer(
    customer_id: int,
    _: User = Depends(require_superadmin),
    access: Access = Depends(get_access),
    db: Session = DB,
) -> Response:
    customer = _get(db, customer_id, access)
    sites = _count(db, select(func.count()).select_from(Site).where(Site.customer_id == customer.id))
    if sites:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Der Kunde hat noch {sites} Standort(e) – erst Drucker und Standorte entfernen.",
        )
    if _count(db, select(func.count()).select_from(Customer)) <= 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "Der letzte Kunde kann nicht gelöscht werden.")
    db.delete(customer)  # Zuordnungen, eigene Zugangsdaten und Richtlinien werden mitgelöscht
    return Response(status_code=status.HTTP_204_NO_CONTENT)
