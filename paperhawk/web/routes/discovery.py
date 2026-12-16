"""Druckersuche: Netzbereiche je Kunde, Suche starten, Funde übernehmen oder ignorieren.

Bereiche anlegen und Suchen starten dürfen der Oberadmin und die Administratoren des Kunden.
"""

from __future__ import annotations

import ipaddress

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from paperhawk.collector.server import request_scan
from paperhawk.db.models import Collector, Customer, DiscoveryFinding, DiscoveryRange, Site
from paperhawk.discovery.networks import RangeError, targets
from paperhawk.web.access import Access, admin_access, require_allowed_network
from paperhawk.web.routes.printers import create_printer
from paperhawk.web.schemas import PrinterCreate, Utc
from paperhawk.web.security import DB

router = APIRouter(prefix="/api/discovery", tags=["Druckersuche"])


class RangeIn(BaseModel):
    customer_id: int
    site_id: int | None = None
    collector_id: int | None = None  # leer = Suche vom Server aus
    name: str = Field("", max_length=128)
    network: str = Field(min_length=1, max_length=255)
    exclude: str = Field("", max_length=2000)
    interval_hours: int = Field(0, ge=0, le=24 * 30)
    enabled: bool = True

    _s = field_validator("name", "network", "exclude", mode="before")(
        lambda v: v.strip() if isinstance(v, str) else v
    )


class RangeOut(BaseModel):
    id: int
    customer_id: int
    customer_name: str
    site_id: int | None
    site_label: str | None
    collector_id: int | None
    collector_name: str | None
    name: str
    network: str
    exclude: str
    addresses: int
    interval_hours: int
    enabled: bool
    last_run_at: Utc | None
    last_result: dict | None
    running: dict | None  # Fortschritt, falls gerade aktiv
    findings_new: int


class FindingOut(BaseModel):
    id: int
    customer_id: int
    customer_name: str
    range_id: int | None
    range_name: str | None
    default_site_id: int | None
    host: str
    status: str
    printer_id: int | None
    vendor: str | None
    model: str | None
    serial: str | None
    mac: str | None
    firmware: str | None
    sys_name: str | None
    sys_location: str | None
    snmp_summary: str
    first_seen: Utc
    last_seen: Utc


class AdoptIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    site_id: int | None = None  # leer = Standort des Bereichs


class IdsIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)


# ---------------------------------------------------------------- Hilfen
def _progress(request: Request, range_id: int) -> dict | None:
    from paperhawk.discovery.service import progress_of

    return progress_of(request.app.state.db.engine, range_id)


def _range_out(db: Session, request: Request, r: DiscoveryRange) -> RangeOut:
    collector = db.get(Collector, r.collector_id) if r.collector_id else None
    try:
        addresses = len(targets(r.network, r.exclude))
    except RangeError:
        addresses = 0
    new = len(
        list(
            db.scalars(
                select(DiscoveryFinding.id).where(
                    DiscoveryFinding.range_id == r.id, DiscoveryFinding.status == "new"
                )
            )
        )
    )
    return RangeOut(
        id=r.id,
        customer_id=r.customer_id,
        customer_name=r.customer.name if r.customer else "",
        site_id=r.site_id,
        site_label=r.site.label if r.site else None,
        collector_id=r.collector_id,
        collector_name=collector.name if collector else None,
        name=r.name,
        network=r.network,
        exclude=r.exclude,
        addresses=addresses,
        interval_hours=r.interval_hours,
        enabled=r.enabled,
        last_run_at=r.last_run_at,
        last_result=r.last_result,
        running=_progress(request, r.id),
        findings_new=new,
    )


def _get_range(db: Session, range_id: int, access: Access) -> DiscoveryRange:
    r = db.get(DiscoveryRange, range_id)
    if r is None or not access.sees(r.customer_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Netzbereich nicht gefunden.")
    access.require_edit(r.customer_id, "Netzbereich")
    return r


def _apply(db: Session, access: Access, r: DiscoveryRange, body: RangeIn) -> None:
    if db.get(Customer, body.customer_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Kunde nicht gefunden.")
    access.require_edit(body.customer_id, "Kunde")
    if body.site_id is not None:
        site = db.get(Site, body.site_id)
        if site is None or site.customer_id != body.customer_id:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Der Standort gehört nicht zu diesem Kunden."
            )
    if body.collector_id is not None:
        collector = db.get(Collector, body.collector_id)
        if collector is None or collector.customer_id != body.customer_id or collector.status == "revoked":
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Der Sammler gehört nicht zu diesem Kunden oder ist gesperrt.",
            )
    try:
        hosts = targets(body.network, body.exclude)
    except RangeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if body.collector_id is None:  # über den Server: nur in freigegebenen Netzen des Kunden
        import ipaddress

        require_allowed_network(
            access, db.get(Customer, body.customer_id), [ipaddress.IPv4Address(h) for h in hosts]
        )
    r.collector_id = body.collector_id
    r.customer_id, r.site_id, r.name = body.customer_id, body.site_id, body.name
    r.network, r.exclude, r.interval_hours, r.enabled = (
        body.network,
        body.exclude,
        body.interval_hours,
        body.enabled,
    )


# ---------------------------------------------------------------- Netzbereiche
@router.get("/ranges", response_model=list[RangeOut])
def list_ranges(request: Request, access: Access = Depends(admin_access), db: Session = DB):
    rows = db.scalars(select(DiscoveryRange).where(access.filter(DiscoveryRange.customer_id)))
    out = [_range_out(db, request, r) for r in rows]
    return sorted(out, key=lambda r: (r.customer_name.lower(), (r.name or r.network).lower()))


@router.post("/ranges", response_model=RangeOut, status_code=status.HTTP_201_CREATED)
def create_range(body: RangeIn, request: Request, access: Access = Depends(admin_access), db: Session = DB):
    r = DiscoveryRange(created_by=access.user.username)
    _apply(db, access, r, body)
    db.add(r)
    db.flush()
    db.refresh(r)
    return _range_out(db, request, r)


@router.put("/ranges/{range_id}", response_model=RangeOut)
def update_range(
    range_id: int,
    body: RangeIn,
    request: Request,
    access: Access = Depends(admin_access),
    db: Session = DB,
):
    r = _get_range(db, range_id, access)
    _apply(db, access, r, body)
    db.flush()
    db.refresh(r)
    return _range_out(db, request, r)


@router.delete("/ranges/{range_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_range(range_id: int, access: Access = Depends(admin_access), db: Session = DB) -> Response:
    db.delete(_get_range(db, range_id, access))  # Funde bleiben (ohne Bereich) erhalten
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/ranges/{range_id}/scan", status_code=status.HTTP_202_ACCEPTED)
async def scan_range(range_id: int, request: Request, access: Access = Depends(admin_access)) -> dict:
    with request.app.state.db.transaction() as session:
        r = _get_range(session, range_id, access)
        if not r.enabled:
            raise HTTPException(status.HTTP_409_CONFLICT, "Der Netzbereich ist pausiert.")
        if r.collector_id is not None:
            if not request_scan(session, r):
                raise HTTPException(status.HTTP_409_CONFLICT, "Der Sammler ist gesperrt.")
            return {"detail": "Suche beim Sammler angefordert – Ergebnis nach dem nächsten Abruf."}
    if not request.app.state.discovery.trigger(range_id):
        return {"detail": "Die Suche läuft bereits."}
    return {"detail": "Suche gestartet."}


# ---------------------------------------------------------------- Funde
def _finding_out(
    f: DiscoveryFinding, customers: dict[int, str], ranges: dict[int, DiscoveryRange]
) -> FindingOut:
    rng = ranges.get(f.range_id or 0)
    return FindingOut(
        id=f.id,
        customer_id=f.customer_id,
        customer_name=customers.get(f.customer_id, ""),
        range_id=f.range_id,
        range_name=(rng.name or rng.network) if rng else None,
        default_site_id=rng.site_id if rng else None,
        host=f.host,
        status=f.status,
        printer_id=f.printer_id,
        vendor=f.vendor,
        model=f.model,
        serial=f.serial,
        mac=f.mac,
        firmware=f.firmware,
        sys_name=f.sys_name,
        sys_location=f.sys_location,
        snmp_summary=f.snmp_summary,
        first_seen=f.first_seen,
        last_seen=f.last_seen,
    )


@router.get("/findings", response_model=list[FindingOut])
def list_findings(access: Access = Depends(admin_access), db: Session = DB):
    customers = {c.id: c.name for c in db.scalars(select(Customer))}
    ranges = {r.id: r for r in db.scalars(select(DiscoveryRange))}
    rows = db.scalars(select(DiscoveryFinding).where(access.filter(DiscoveryFinding.customer_id)))
    order = {"new": 0, "known": 1, "adopted": 1, "ignored": 2}
    out = [_finding_out(f, customers, ranges) for f in rows]
    return sorted(out, key=lambda f: (order.get(f.status, 3), f.customer_name, _ip_key(f.host)))


def _ip_key(host: str) -> tuple:
    try:
        return (0, int(ipaddress.IPv4Address(host)))
    except ValueError:
        return (1, host)


def _findings(db: Session, ids: list[int], access: Access) -> list[DiscoveryFinding]:
    rows = list(db.scalars(select(DiscoveryFinding).where(DiscoveryFinding.id.in_(ids))))
    if len(rows) != len(set(ids)) or any(not access.sees(f.customer_id) for f in rows):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Fund nicht gefunden.")
    for f in rows:
        access.require_edit(f.customer_id, "Fund")
    return rows


@router.post("/findings/ignore", status_code=status.HTTP_204_NO_CONTENT)
def ignore_findings(body: IdsIn, access: Access = Depends(admin_access), db: Session = DB) -> Response:
    for f in _findings(db, body.ids, access):
        if f.status == "new":
            f.status = "ignored"
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/findings/restore", status_code=status.HTTP_204_NO_CONTENT)
def restore_findings(body: IdsIn, access: Access = Depends(admin_access), db: Session = DB) -> Response:
    for f in _findings(db, body.ids, access):
        if f.status == "ignored":
            f.status = "new"
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/findings/adopt")
async def adopt_findings(body: AdoptIn, request: Request, access: Access = Depends(admin_access)) -> dict:
    """Funde als Drucker übernehmen (wie „Drucker hinzufügen“, inkl. sofortiger Abfrage)."""
    db = request.app.state.db
    with db.session() as session:
        rows = _findings(session, body.ids, access)
        ranges = {r.id: r for r in session.scalars(select(DiscoveryRange))}
        plan = []
        for f in rows:
            if f.status != "new":
                continue
            site_id = body.site_id or (ranges[f.range_id].site_id if f.range_id in ranges else None)
            if site_id is None:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    f"Für {f.host} ist kein Standort festgelegt – bitte einen Standort wählen.",
                )
            site = session.get(Site, site_id)
            if site is None or site.customer_id != f.customer_id:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    f"Der Standort passt nicht zum Kunden von {f.host}.",
                )
            collector_id = ranges[f.range_id].collector_id if f.range_id in ranges else None
            plan.append((f.id, f.host, site_id, collector_id))
    adopted, failed = [], []
    for finding_id, host, site_id, collector_id in plan:
        body = PrinterCreate(host=host, site_id=site_id, collector_id=collector_id)
        try:
            printer = await create_printer(body, request, access)
        except HTTPException as exc:
            failed.append({"host": host, "detail": exc.detail})
            continue
        with db.transaction() as session:
            f = session.get(DiscoveryFinding, finding_id)
            if f is not None:
                f.status, f.printer_id = "adopted", printer.id
        adopted.append({"host": host, "printer_id": printer.id})
    return {"adopted": adopted, "failed": failed}
