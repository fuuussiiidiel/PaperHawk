"""Standorte (Ort + Gebäude)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paperhawk.db.models import CredentialRule, Customer, Printer, Site
from paperhawk.web.access import Access, admin_access, get_access
from paperhawk.web.schemas import SiteIn, SiteOut
from paperhawk.web.security import DB

router = APIRouter(prefix="/api/sites", tags=["Standorte"])


def _out(site: Site, db: Session) -> SiteOut:
    return SiteOut(
        id=site.id,
        customer_id=site.customer_id,
        customer_name=site.customer.name if site.customer else "",
        city=site.city,
        building=site.building,
        label=site.label,
        notes=site.notes,
        security_policy_id=site.security_policy_id,
        printers=db.scalar(select(func.count()).select_from(Printer).where(Printer.site_id == site.id)) or 0,
        credentials=db.scalar(
            select(func.count()).select_from(CredentialRule).where(CredentialRule.site_id == site.id)
        )
        or 0,
    )


def _get(db: Session, site_id: int, access: Access) -> Site:
    site = db.get(Site, site_id)
    if site is None or not access.sees(site.customer_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Standort nicht gefunden.")
    return site


def target_customer(db: Session, access: Access, customer_id: int | None) -> int:
    """Kunde für neue Einträge: angegeben, sonst der gewählte bzw. einzige verwaltbare Kunde."""
    if customer_id is None:
        customer_id = access.selected
    if customer_id is None:
        editable = access.editable_ids()
        if editable is None:
            editable = frozenset(db.scalars(select(Customer.id)))
        if len(editable) != 1:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Bitte einen Kunden auswählen.")
        customer_id = next(iter(editable))
    if db.get(Customer, customer_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Kunde nicht gefunden.")
    access.require_edit(customer_id, "Kunde")
    return customer_id


def _check_unique(db: Session, body: SiteIn, customer_id: int, own_id: int | None = None) -> None:
    other = db.scalar(
        select(Site).where(
            Site.customer_id == customer_id,
            func.lower(Site.city) == body.city.lower(),
            func.lower(Site.building) == body.building.lower(),
        )
    )
    if other and other.id != own_id:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Den Standort „{other.label}“ gibt es bereits.")


@router.get("", response_model=list[SiteOut])
def list_sites(access: Access = Depends(get_access), db: Session = DB):
    sites = db.scalars(
        select(Site)
        .where(access.filter(Site.customer_id))
        .order_by(func.lower(Site.city), func.lower(Site.building))
    )
    return [_out(s, db) for s in sites]


@router.post("", response_model=SiteOut, status_code=status.HTTP_201_CREATED)
def create_site(body: SiteIn, access: Access = Depends(admin_access), db: Session = DB):
    customer_id = target_customer(db, access, body.customer_id)
    _check_unique(db, body, customer_id)
    site = Site(customer_id=customer_id, city=body.city, building=body.building, notes=body.notes)
    db.add(site)
    db.flush()
    db.refresh(site)
    return _out(site, db)


@router.patch("/{site_id}", response_model=SiteOut)
def update_site(site_id: int, body: SiteIn, access: Access = Depends(admin_access), db: Session = DB):
    site = _get(db, site_id, access)
    access.require_edit(site.customer_id, "Standort")
    customer_id = site.customer_id
    if body.customer_id is not None and body.customer_id != site.customer_id:
        customer_id = target_customer(db, access, body.customer_id)
        in_use = db.scalar(select(func.count()).select_from(Printer).where(Printer.site_id == site.id)) or 0
        if in_use:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Ein Standort mit Druckern kann nicht zu einem anderen Kunden wechseln.",
            )
    _check_unique(db, body, customer_id, site.id)
    site.customer_id = customer_id
    site.city, site.building, site.notes = body.city, body.building, body.notes
    db.flush()
    db.refresh(site)
    return _out(site, db)


@router.delete("/{site_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_site(site_id: int, access: Access = Depends(admin_access), db: Session = DB) -> Response:
    site = _get(db, site_id, access)
    access.require_edit(site.customer_id, "Standort")
    in_use = db.scalar(select(func.count()).select_from(Printer).where(Printer.site_id == site.id)) or 0
    if in_use:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Der Standort wird noch von {in_use} Drucker(n) verwendet – erst umziehen oder entfernen.",
        )
    db.delete(site)  # Zugangsdaten-Regeln dieses Standorts werden mitgelöscht
    return Response(status_code=status.HTTP_204_NO_CONTENT)
