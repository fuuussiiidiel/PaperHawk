"""Drucker verwalten und abfragen."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from paperhawk.collector.server import is_online, request_poll
from paperhawk.credentials import resolve
from paperhawk.db.models import Collector, CredentialKind, Customer, Printer, PrinterSnapshot, Site
from paperhawk.thresholds import low_supply
from paperhawk.web.access import Access, admin_access, get_access, require_allowed_network
from paperhawk.web.routes.credentials import build_secret
from paperhawk.web.routes.firmware import printer_firmware, target_map
from paperhawk.web.schemas import (
    AccessInfo,
    CollectorRef,
    CustomerRef,
    HistoryOut,
    MetricOut,
    PrinterCreate,
    PrinterDetail,
    PrinterSummary,
    PrinterUpdate,
    SiteRef,
    SnapshotOut,
    SupplyOut,
)
from paperhawk.web.security import DB

router = APIRouter(prefix="/api/printers", tags=["Drucker"])

# Werte, die bereits in den Stammdaten stehen bzw. intern sind
_HIDDEN_METRICS = {"overall_state"}


def _supplies(result: dict[str, Any]) -> list[SupplyOut]:
    rows = (result.get("tables") or {}).get("supplies") or []
    out = []
    for row in rows:
        out.append(
            SupplyOut(
                index=str(row.get("index", "")),
                description=row.get("description"),
                type=row.get("type") if isinstance(row.get("type"), str) else None,
                kind=row.get("class") if isinstance(row.get("class"), str) else None,
                color=row.get("color"),
                percent=row.get("percent"),
                state=row.get("state") or "unknown",
                level=row.get("level") if isinstance(row.get("level"), int) else None,
                max_capacity=row.get("max_capacity") if isinstance(row.get("max_capacity"), int) else None,
            )
        )
    return out


def _errors(result: dict[str, Any]) -> list[str]:
    metric = (result.get("metrics") or {}).get("error_state") or {}
    value = metric.get("value")
    return [str(v) for v in value] if isinstance(value, list) else []


def _metric_int(result: dict[str, Any], key: str) -> int | None:
    value = ((result.get("metrics") or {}).get(key) or {}).get("value")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _reasons(result: dict[str, Any]) -> list[str]:
    metric = (result.get("metrics") or {}).get("overall_state") or {}
    raw = metric.get("raw")
    return [str(v) for v in raw] if isinstance(raw, list) else []


def web_ui_url(printer: Printer, profile_url: str | None, runtime) -> str:
    """Adresse der Drucker-Weboberfläche: eigene Einstellung, sonst aus dem Profil – bei
    „Automatisch“ per HTTPS, wenn so voreingestellt (die meisten Drucker können beides)."""
    host = f"[{printer.host}]" if ":" in printer.host else printer.host
    choice = printer.web_ui_address
    if choice in ("http", "https"):
        return f"{choice}://{host}/"
    if choice:
        return choice.replace("{host}", host).replace("{ip}", host)
    url = profile_url or f"http://{host}/"
    if getattr(runtime, "printer_web_https", True) and url.startswith("http://"):
        url = "https://" + url.removeprefix("http://")
    return url


def _summary_fields(printer: Printer, request: Request, targets: dict | None = None) -> dict[str, Any]:
    result = printer.last_result or {}
    if targets is None:
        with request.app.state.db.session() as session:
            targets = target_map(session)
    fw_target, fw_status = printer_firmware(printer, targets)
    registry = request.app.state.registry
    profile = registry.get(printer.profile_id) if printer.profile_id else None
    return {
        "id": printer.id,
        "host": printer.host,
        "name": printer.name,
        "display_name": printer.name or printer.sys_name or printer.model or printer.host,
        "location": format_location(printer),
        "site": SiteRef(
            id=printer.site.id,
            city=printer.site.city,
            building=printer.site.building,
            label=printer.site.label,
        )
        if printer.site
        else None,
        "customer": CustomerRef(id=printer.customer.id, name=printer.customer.name)
        if printer.customer
        else None,
        "collector": CollectorRef(
            id=printer.collector.id,
            name=printer.collector.name,
            status=printer.collector.status,
            online=is_online(printer.collector),
        )
        if printer.collector
        else None,
        "floor": printer.floor,
        "room": printer.room,
        "user_name": printer.user_name,
        "enabled": printer.enabled,
        "state": printer.state if printer.enabled else "disabled",
        "reachable": printer.reachable,
        "last_poll_at": printer.last_poll_at,
        "last_success_at": printer.last_success_at,
        "profile_id": printer.profile_id,
        "profile_name": profile.name if profile else result.get("profile_name"),
        "model": printer.model,
        "serial": printer.serial,
        "mac": printer.mac,
        "firmware": printer.firmware,
        "sys_name": printer.sys_name,
        "sys_location": printer.sys_location,
        "page_count": printer.page_count,
        "page_count_mono": _metric_int(result, "page_count_mono"),
        "page_count_color": _metric_int(result, "page_count_color"),
        "supplies": _supplies(result),
        "errors": _errors(result),
        "state_reasons": _reasons(result),
        "web_ui_url": web_ui_url(printer, result.get("web_ui_url"), request.app.state.runtime),
        "firmware_target": fw_target,
        "firmware_status": fw_status,
    }


def format_location(printer: Printer) -> str:
    """z. B. "Musterstadt, Rathaus · 1. OG · Raum 104" """
    parts = [printer.site.label] if printer.site else []
    if printer.floor:
        parts.append(printer.floor)
    if printer.room:
        parts.append(printer.room if not printer.room[0].isdigit() else f"Raum {printer.room}")
    return " · ".join(parts)


def _access(printer: Printer, request: Request, kind: str) -> AccessInfo:
    with request.app.state.db.session() as session:
        resolved = resolve(
            session,
            request.app.state.secrets,
            printer,
            kind,
            request.app.state.registry,
            request.app.state.settings,
        )
    info = AccessInfo(
        source=resolved.source,
        label=resolved.label,
        summary=resolved.secret.summary() if resolved.secret else "–",
    )
    if resolved.source == "printer" and resolved.secret is not None:
        data = resolved.secret.model_dump()
        info.version, info.user = data.get("version"), data.get("user")
        info.auth_protocol, info.priv_protocol = data.get("auth_protocol"), data.get("priv_protocol")
        info.context = data.get("context")
        info.username = data.get("username")
    return info


def to_summary(printer: Printer, request: Request, targets: dict | None = None) -> PrinterSummary:
    return PrinterSummary(**_summary_fields(printer, request, targets))


def to_detail(printer: Printer, request: Request) -> PrinterDetail:
    result = printer.last_result or {}
    metrics = [
        MetricOut(
            key=key,
            label=m.get("label") or key,
            value=m.get("value"),
            unit=m.get("unit"),
            error=m.get("error"),
        )
        for key, m in (result.get("metrics") or {}).items()
        if key not in _HIDDEN_METRICS
    ]
    return PrinterDetail(
        **_summary_fields(printer, request),
        notes=printer.notes,
        snmp_access=_access(printer, request, CredentialKind.SNMP),
        web_access=_access(printer, request, CredentialKind.WEB),
        snmp_port=printer.snmp_port,
        snmp_port_effective=printer.snmp_port or request.app.state.runtime.snmp_port,
        web_ui_address=printer.web_ui_address,
        low_supply_percent=printer.low_supply_percent,
        low_supply_effective=low_supply(printer, request.app.state.runtime)[0],
        low_supply_source=low_supply(printer, request.app.state.runtime)[1],
        security_policy_id=printer.security_policy_id,
        profile_override=printer.profile_override,
        profile_chain=result.get("profile_chain") or [],
        sys_descr=result.get("sys_descr"),
        sys_object_id=result.get("sys_object_id"),
        duration_ms=result.get("duration_ms"),
        poll_messages=result.get("errors") or [],
        metrics=metrics,
        created_at=printer.created_at,
    )


def _get(db: Session, printer_id: int, access: Access | None = None) -> Printer:
    printer = db.get(Printer, printer_id)
    if printer is None or (access is not None and not access.sees(printer.customer_id)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Drucker nicht gefunden.")
    return printer


def get_visible_printer(db: Session, printer_id: int, access: Access) -> Printer:
    return _get(db, printer_id, access)


def _check_host_free(db: Session, host: str, customer_id: int, own_id: int | None = None) -> None:
    """Je Kunde eindeutig – verschiedene Kunden dürfen dieselbe (private) IP-Adresse haben."""
    other = db.scalar(select(Printer).where(Printer.host == host.lower(), Printer.customer_id == customer_id))
    if other and other.id != own_id:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Der Drucker {host} ist bereits eingetragen.")


@router.get("", response_model=list[PrinterSummary])
def list_printers(request: Request, access: Access = Depends(get_access), db: Session = DB):
    # Standort, Kunde und Sammler gleich mitladen (sonst eine Abfrage je Drucker)
    printers = db.scalars(
        select(Printer)
        .where(access.filter(Printer.customer_id))
        .options(selectinload(Printer.site), selectinload(Printer.customer), selectinload(Printer.collector))
    ).all()
    targets = target_map(db)
    return sorted(
        (to_summary(p, request, targets) for p in printers),
        key=lambda p: (p.location.lower(), p.display_name.lower()),
    )


@router.get("/{printer_id}", response_model=PrinterDetail)
def get_printer(printer_id: int, request: Request, access: Access = Depends(get_access), db: Session = DB):
    return to_detail(_get(db, printer_id, access), request)


def _check_site(session: Session, site_id: int | None, access: Access) -> Site:
    site = session.get(Site, site_id) if site_id is not None else None
    if site is None or not access.sees(site.customer_id):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Bitte einen Standort (Ort und Gebäude) auswählen."
        )
    access.require_edit(site.customer_id, "Standort")
    return site


def _check_network(
    session: Session, access: Access, customer_id: int, host: str, collector_id: int | None
) -> None:
    """Abfrage über den Server nur in freigegebenen Netzen des Kunden (Oberadmin: ohne Einschränkung)."""
    if collector_id is not None or access.is_superadmin:
        return
    from paperhawk.discovery.networks import RangeError, resolve_host

    try:
        addresses = resolve_host(host)
    except RangeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    require_allowed_network(access, session.get(Customer, customer_id), addresses)


def _check_collector(session: Session, collector_id: int | None, customer_id: int) -> int | None:
    """Sammler muss zum Kunden des Druckers gehören und darf nicht gesperrt sein."""
    if collector_id is None:
        return None
    collector = session.get(Collector, collector_id)
    if collector is None or collector.customer_id != customer_id or collector.status == "revoked":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Der Sammler gehört nicht zu diesem Kunden oder ist gesperrt.",
        )
    return collector.id


def _apply_overrides(
    printer: Printer, body: PrinterCreate | PrinterUpdate, fields: set[str], request: Request
) -> bool:
    """Zugangsdaten am Drucker setzen/entfernen. Rückgabe: SNMP geändert (-> neu abfragen)."""
    box = request.app.state.secrets
    changed = False
    if "snmp_override" in fields:
        if body.snmp_override is None:
            changed = printer.snmp_override is not None
            printer.snmp_override = None
        else:
            secret = build_secret(
                CredentialKind.SNMP, body.snmp_override, None, box.decrypt(printer.snmp_override)
            )
            printer.snmp_override = box.encrypt(secret.model_dump())
            changed = True
    if "web_override" in fields:
        if body.web_override is None:
            printer.web_override = None
        else:
            secret = build_secret(
                CredentialKind.WEB, None, body.web_override, box.decrypt(printer.web_override)
            )
            printer.web_override = box.encrypt(secret.model_dump())
    return changed


@router.post("", response_model=PrinterDetail, status_code=status.HTTP_201_CREATED)
async def create_printer(body: PrinterCreate, request: Request, access: Access = Depends(admin_access)):
    db = request.app.state.db
    with db.transaction() as session:
        site = _check_site(session, body.site_id, access)
        _check_host_free(session, body.host, site.customer_id)
        collector_id = _check_collector(session, body.collector_id, site.customer_id)
        _check_network(session, access, site.customer_id, body.host, collector_id)
        printer = Printer(
            customer_id=site.customer_id,
            collector_id=collector_id,
            host=body.host.lower(),
            name=body.name,
            site_id=body.site_id,
            floor=body.floor,
            room=body.room,
            user_name=body.user_name,
            notes=body.notes,
            enabled=body.enabled,
            snmp_port=body.snmp_port,
            low_supply_percent=body.low_supply_percent,
            web_ui_address=body.web_ui_address,
        )
        _apply_overrides(printer, body, body.model_fields_set & {"snmp_override", "web_override"}, request)
        session.add(printer)
        session.flush()
        printer_id = printer.id
        if collector_id is not None:
            request_poll(session, printer)  # der Sammler fragt beim nächsten Abruf ab
    # sofort abfragen, damit der Drucker direkt mit Werten erscheint
    if collector_id is None:
        await request.app.state.poller.poll_printer(printer_id)
    with db.session() as session:
        return to_detail(_get(session, printer_id), request)


@router.patch("/{printer_id}", response_model=PrinterDetail)
async def update_printer(
    printer_id: int, body: PrinterUpdate, request: Request, access: Access = Depends(admin_access)
):
    db = request.app.state.db
    fields = body.model_dump(exclude_unset=True)
    repoll = False
    with db.transaction() as session:
        printer = _get(session, printer_id, access)
        access.require_edit(printer.customer_id, "Drucker")
        if "collector_id" in fields and body.collector_id != printer.collector_id:
            printer.collector_id = _check_collector(session, body.collector_id, printer.customer_id)
            repoll = True
        if "site_id" in fields and body.site_id != printer.site_id:
            site = _check_site(session, body.site_id, access)
            if site.customer_id != printer.customer_id:
                _check_host_free(session, body.host or printer.host, site.customer_id, printer.id)
                # Zugangsdaten, Richtlinie und Sammler des alten Kunden gelten nicht mehr
                printer.security_policy_id = None
                printer.collector_id = None
                repoll = True
            printer.site_id, printer.customer_id = site.id, site.customer_id
        if "host" in fields and body.host and body.host.lower() != printer.host:
            _check_host_free(session, body.host, printer.customer_id, printer.id)
            printer.host = body.host.lower()
            repoll = True
        if repoll and printer.collector_id is None:
            # neue Adresse, anderer Kunde oder Wechsel auf „direkt vom Server“: Netzfreigabe prüfen
            _check_network(session, access, printer.customer_id, printer.host, None)
        for key in ("name", "floor", "room", "user_name", "notes"):
            if key in fields and fields[key] is not None:
                setattr(printer, key, fields[key])
        if _apply_overrides(printer, body, set(fields) & {"snmp_override", "web_override"}, request):
            repoll = True
        if "snmp_port" in fields and body.snmp_port != printer.snmp_port:
            printer.snmp_port = body.snmp_port
            repoll = True
        if "web_ui_address" in fields:
            printer.web_ui_address = body.web_ui_address
        if "low_supply_percent" in fields and body.low_supply_percent != printer.low_supply_percent:
            printer.low_supply_percent = body.low_supply_percent
            repoll = True  # Füllstände sofort mit der neuen Schwelle bewerten
        if "enabled" in fields and body.enabled is not None:
            repoll = repoll or (body.enabled and not printer.enabled)
            printer.enabled = body.enabled
        if "profile_override" in fields:
            override = body.profile_override or None
            if override and request.app.state.registry.get(override) is None:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT, f"Profil '{override}' gibt es nicht."
                )
            repoll = repoll or override != printer.profile_override
            printer.profile_override = override
    if repoll:
        with db.transaction() as session:
            printer = _get(session, printer_id)
            via_collector = printer.collector_id is not None
            if via_collector:
                request_poll(session, printer)
        if not via_collector:
            await request.app.state.poller.poll_printer(printer_id)
    with db.session() as session:
        return to_detail(_get(session, printer_id), request)


@router.delete("/{printer_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_printer(printer_id: int, access: Access = Depends(admin_access), db: Session = DB) -> Response:
    printer = _get(db, printer_id, access)
    access.require_edit(printer.customer_id, "Drucker")
    db.delete(printer)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{printer_id}/poll", response_model=PrinterDetail)
async def poll_now(printer_id: int, request: Request, access: Access = Depends(get_access)):
    """Fragt einen Drucker sofort ab (auch für Betrachter erlaubt – nur lesend)."""
    db = request.app.state.db
    with db.transaction() as session:
        printer = _get(session, printer_id, access)
        via_collector = printer.collector_id is not None
        if via_collector:
            request_poll(session, printer)  # Ergebnis kommt mit dem nächsten Abruf des Sammlers
    if not via_collector:
        await request.app.state.poller.poll_printer(printer_id, force_snapshot=True)
    with db.session() as session:
        return to_detail(_get(session, printer_id), request)


@router.post("/poll", status_code=status.HTTP_202_ACCEPTED)
async def poll_all_now(
    request: Request, access: Access = Depends(get_access), db: Session = DB
) -> dict[str, str]:
    # Drucker hinter Sammlern: beim nächsten Abruf des jeweiligen Sammlers
    for printer in db.scalars(
        select(Printer).where(
            access.filter(Printer.customer_id), Printer.enabled.is_(True), Printer.collector_id.is_not(None)
        )
    ):
        request_poll(db, printer)
    if access.ids is None:
        request.app.state.cluster.trigger_poller()
        return {"detail": "Abfrage aller Drucker gestartet."}
    # nur die eigenen Kunden abfragen
    ids = list(
        db.scalars(select(Printer.id).where(access.filter(Printer.customer_id), Printer.enabled.is_(True)))
    )
    poller = request.app.state.poller
    task = asyncio.create_task(_poll_some(poller, ids))
    _background.add(task)
    task.add_done_callback(_background.discard)
    return {"detail": f"Abfrage von {len(ids)} Drucker(n) gestartet."}


_background: set[asyncio.Task] = set()


async def _poll_some(poller, ids: list[int]) -> None:
    semaphore = asyncio.Semaphore(poller.config.concurrency)

    async def one(printer_id: int) -> None:
        async with semaphore:
            await poller.poll_printer(printer_id, force_snapshot=True)

    await asyncio.gather(*(one(i) for i in ids), return_exceptions=True)


MAX_POINTS = 1000


@router.get("/{printer_id}/history", response_model=HistoryOut)
def printer_history(
    printer_id: int,
    start: datetime | None = Query(None, description="Beginn (ISO 8601), Standard: vor 30 Tagen"),
    end: datetime | None = Query(None, description="Ende (ISO 8601), Standard: jetzt"),
    access: Access = Depends(get_access),
    db: Session = DB,
) -> HistoryOut:
    """Verlauf (Füllstände, Seitenzähler, Zustand). Große Zeiträume werden gleichmäßig ausgedünnt."""
    _get(db, printer_id, access)
    end = (end or datetime.now(UTC)).astimezone(UTC)
    start = (start or end - timedelta(days=30)).astimezone(UTC)
    if start >= end:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Der Beginn muss vor dem Ende liegen.")
    # Vergleich in UTC ohne Zeitzonenangabe (Datenbank-Sitzung läuft in UTC)
    rows = db.scalars(
        select(PrinterSnapshot)
        .where(
            PrinterSnapshot.printer_id == printer_id,
            PrinterSnapshot.taken_at >= start.replace(tzinfo=None),
            PrinterSnapshot.taken_at <= end.replace(tzinfo=None),
        )
        .order_by(PrinterSnapshot.taken_at)
    ).all()
    total = len(rows)
    if total > MAX_POINTS:
        step = total / MAX_POINTS
        picked = [rows[int(i * step)] for i in range(MAX_POINTS - 1)] + [rows[-1]]
        rows = picked
    return HistoryOut(
        start=start,
        end=end,
        total=total,
        points=[
            SnapshotOut(
                taken_at=r.taken_at,
                state=r.state,
                page_count=r.page_count,
                page_count_mono=r.page_count_mono,
                page_count_color=r.page_count_color,
                supplies=r.supplies,
            )
            for r in rows
        ],
    )
