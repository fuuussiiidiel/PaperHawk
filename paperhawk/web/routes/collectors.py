"""Sammler verwalten (nur Oberadmin): anlegen, Kopplungscode, sperren, löschen.

Administratoren eines Kunden sehen die Sammler ihres Kunden (zur Auswahl des Abfragewegs),
verwalten können sie sie nicht.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paperhawk import __version__
from paperhawk.collector.server import (
    is_online,
    is_outdated,
    load_auto_update,
    load_require_mtls,
    load_server_url,
    new_pairing_code,
    normalize_server_url,
    pairing_valid,
    request_update,
    save_auto_update,
    save_require_mtls,
    save_server_url,
)
from paperhawk.db.models import Collector, Customer, DiscoveryRange, Printer, Site, User
from paperhawk.pki.service import collector_cert, ensure_ca, load_tls, revoke_collector_certs
from paperhawk.web.access import Access, admin_access, require_superadmin
from paperhawk.web.schemas import Utc
from paperhawk.web.security import DB

router = APIRouter(prefix="/api/collectors", tags=["Sammler"])


class CollectorIn(BaseModel):
    customer_id: int
    site_id: int | None = None
    name: str = Field(min_length=1, max_length=128)
    notes: str = Field("", max_length=2000)

    _s = field_validator("name", "notes", mode="before")(lambda v: v.strip() if isinstance(v, str) else v)


class CollectorOut(BaseModel):
    id: int
    customer_id: int
    customer_name: str
    site_id: int | None
    site_label: str | None
    name: str
    notes: str
    status: str
    online: bool
    pairing_open: bool
    pairing_expires_at: Utc | None
    enrolled_at: Utc | None
    last_seen_at: Utc | None
    last_ip: str | None
    hostname: str | None
    version: str | None
    last_error: str
    server_url: str | None  # Adresse, über die der Sammler zuletzt verbunden hat
    cert_expires_at: Utc | None  # Client-Zertifikat (mTLS), None = noch keins
    commit: str | None  # Code-Stand laut Update-Dienst
    updater: bool  # Update-Dienst auf dem Gerät eingerichtet
    outdated: bool | None  # anderer Stand als der Server (None = nicht feststellbar)
    update_pending: bool  # Aktualisierung angefordert, noch nicht gemeldet
    update_result: dict | None  # letzte Aktualisierung: ok, message, time
    printers: int
    ranges: int


class PairingOut(BaseModel):
    collector: CollectorOut
    code: str
    expires_at: Utc
    ca_fingerprint: str  # für den Kopplungsbefehl (Sammler vertraut nur dieser CA)
    https_url: str | None  # wenn PaperHawk selbst HTTPS anbietet


def _out(db: Session, c: Collector, full: bool = True) -> CollectorOut:
    def count(model) -> int:
        return db.scalar(select(func.count()).select_from(model).where(model.collector_id == c.id)) or 0

    return CollectorOut(
        id=c.id,
        customer_id=c.customer_id,
        customer_name=c.customer.name if c.customer else "",
        site_id=c.site_id,
        site_label=c.site.label if c.site else None,
        name=c.name,
        notes=c.notes if full else "",
        status=c.status,
        online=is_online(c),
        pairing_open=pairing_valid(c),
        pairing_expires_at=c.pairing_expires_at if full else None,
        enrolled_at=c.enrolled_at,
        last_seen_at=c.last_seen_at,
        last_ip=c.last_ip if full else None,
        hostname=c.hostname if full else None,
        version=c.version,
        last_error=c.last_error if full else "",
        server_url=c.server_url if full else None,
        commit=c.commit,
        updater=c.updater,
        outdated=is_outdated(c, _server_commit()),
        update_pending=bool(c.update_target),
        update_result=c.update_result if full else None,
        cert_expires_at=(cert.not_after if (cert := collector_cert(db, c)) else None) if full else None,
        printers=count(Printer),
        ranges=count(DiscoveryRange),
    )


def _tls_url(db: Session, request: Request) -> str | None:
    tls = load_tls(db)
    if tls.enabled and tls.hostnames:
        return f"https://{tls.hostnames[0]}:{request.app.state.settings.web.https_port}"
    return None


def server_url_for_collectors(db: Session, request: Request) -> str | None:
    """Festgelegte Adresse, sonst die aus den HTTPS-Einstellungen abgeleitete."""
    return load_server_url(db) or _tls_url(db, request)


def _pairing(db: Session, request: Request, c: Collector, code: str, expires) -> PairingOut:
    ca_row = ensure_ca(db, request.app.state.secrets)
    https_url = server_url_for_collectors(db, request)
    return PairingOut(
        collector=_out(db, c),
        code=code,
        expires_at=expires,
        ca_fingerprint=ca_row.fingerprint,
        https_url=https_url,
    )


def _server_commit() -> str | None:
    """Stand des laufenden Servers (beim Start ermittelt) – Ziel jeder Aktualisierung."""
    from paperhawk.buildinfo import RUNNING

    return RUNNING["commit"]


def _get(db: Session, collector_id: int) -> Collector:
    c = db.get(Collector, collector_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sammler nicht gefunden.")
    return c


def _check(db: Session, body: CollectorIn) -> None:
    if db.get(Customer, body.customer_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Kunde nicht gefunden.")
    if body.site_id is not None:
        site = db.get(Site, body.site_id)
        if site is None or site.customer_id != body.customer_id:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Der Standort gehört nicht zu diesem Kunden."
            )


class CollectorSettingsIn(BaseModel):
    server_url: str | None = Field(None, max_length=255)
    require_mtls: bool | None = None  # None = unverändert
    auto_update: bool | None = None  # None = unverändert


class CollectorSettingsOut(BaseModel):
    server_url: str | None  # festgelegt
    suggestion: str | None  # aus den HTTPS-Einstellungen
    effective: str | None  # gilt für Kopplung und Sammler
    require_mtls: bool  # nur noch mit Client-Zertifikat
    with_cert: int  # aktive Sammler mit Client-Zertifikat
    active: int
    auto_update: bool  # veraltete Sammler nachts selbst aktualisieren
    server_commit: str | None  # Stand des Servers (Ziel jeder Aktualisierung)
    server_version: str
    outdated: int  # aktive Sammler mit anderem Stand
    with_updater: int  # aktive Sammler mit Update-Dienst


def _settings(db: Session, request: Request) -> CollectorSettingsOut:
    active = list(db.scalars(select(Collector).where(Collector.status == "active")))
    return CollectorSettingsOut(
        server_url=load_server_url(db),
        suggestion=_tls_url(db, request),
        effective=server_url_for_collectors(db, request),
        require_mtls=load_require_mtls(db),
        with_cert=sum(1 for c in active if c.cert_fingerprint),
        active=len(active),
        auto_update=load_auto_update(db),
        server_commit=_server_commit(),
        server_version=__version__,
        outdated=sum(1 for c in active if is_outdated(c, _server_commit())),
        with_updater=sum(1 for c in active if c.updater),
    )


@router.get("/settings", response_model=CollectorSettingsOut)
def get_settings(request: Request, _: User = Depends(require_superadmin), db: Session = DB):
    return _settings(db, request)


@router.put("/settings", response_model=CollectorSettingsOut)
def put_settings(
    body: CollectorSettingsIn,
    request: Request,
    user: User = Depends(require_superadmin),
    db: Session = DB,
):
    """Server-Adresse für alle Sammler. Gekoppelte Sammler wechseln selbst, sobald sie die neue
    Adresse mit gültigem Zertifikat erreichen – sonst bleiben sie bei der bisherigen."""
    url = None
    if body.server_url and body.server_url.strip():
        try:
            url = normalize_server_url(body.server_url)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    save_server_url(db, url, user.username)
    if body.require_mtls is not None:
        save_require_mtls(db, body.require_mtls, user.username)
    if body.auto_update is not None:
        save_auto_update(db, body.auto_update, user.username)
    db.flush()
    return _settings(db, request)


@router.get("", response_model=list[CollectorOut])
def list_collectors(access: Access = Depends(admin_access), db: Session = DB):
    rows = db.scalars(select(Collector).where(access.filter(Collector.customer_id)).order_by(Collector.name))
    return [_out(db, c, full=access.is_superadmin) for c in rows]


@router.post("", response_model=PairingOut, status_code=status.HTTP_201_CREATED)
def create_collector(
    body: CollectorIn,
    request: Request,
    user: User = Depends(require_superadmin),
    db: Session = DB,
):
    _check(db, body)
    c = Collector(
        customer_id=body.customer_id,
        site_id=body.site_id,
        name=body.name,
        notes=body.notes,
        created_by=user.username,
    )
    code, expires = new_pairing_code(c)
    db.add(c)
    db.flush()
    db.refresh(c)
    return _pairing(db, request, c, code, expires)


@router.patch("/{collector_id}", response_model=CollectorOut)
def update_collector(
    collector_id: int, body: CollectorIn, _: User = Depends(require_superadmin), db: Session = DB
):
    c = _get(db, collector_id)
    if body.customer_id != c.customer_id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Ein Sammler kann den Kunden nicht wechseln."
        )
    _check(db, body)
    c.site_id, c.name, c.notes = body.site_id, body.name, body.notes
    db.flush()
    db.refresh(c)
    return _out(db, c)


@router.post("/{collector_id}/pairing", response_model=PairingOut)
def new_pairing(collector_id: int, request: Request, _: User = Depends(require_superadmin), db: Session = DB):
    """Neuer Kopplungscode, z. B. nach Neuinstallation. Der bisherige Schlüssel wird sofort ungültig."""
    c = _get(db, collector_id)
    code, expires = new_pairing_code(c)
    revoke_collector_certs(db, c)  # altes Client-Zertifikat sofort ungültig
    db.flush()
    return _pairing(db, request, c, code, expires)


@router.post("/{collector_id}/update", response_model=CollectorOut)
def update_collector_now(collector_id: int, _: User = Depends(require_superadmin), db: Session = DB):
    """Aktualisierung auf den Stand des Servers anstoßen (Update-Dienst auf dem Gerät nötig)."""
    c = _get(db, collector_id)
    target = _server_commit()
    if not target:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Stand des Servers unbekannt (kein Git-Klon unter app/)."
        )
    if not c.updater:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Auf diesem Sammler ist der Update-Dienst noch nicht eingerichtet."
        )
    if not request_update(db, c, target):
        raise HTTPException(status.HTTP_409_CONFLICT, "Sammler ist nicht aktiv.")
    db.flush()
    return _out(db, c)


@router.post("/update-outdated")
def update_outdated(_: User = Depends(require_superadmin), db: Session = DB) -> dict:
    """Alle veralteten Sammler mit Update-Dienst aktualisieren."""
    target = _server_commit()
    if not target:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Stand des Servers unbekannt (kein Git-Klon unter app/)."
        )
    count = 0
    for c in db.scalars(select(Collector).where(Collector.status == "active", Collector.updater.is_(True))):
        if is_outdated(c, target) and not c.update_target:
            count += request_update(db, c, target)
    without = sum(
        1
        for c in db.scalars(
            select(Collector).where(Collector.status == "active", Collector.updater.is_(False))
        )
        if is_outdated(c, target)
    )
    return {"requested": count, "without_updater": without}


@router.post("/{collector_id}/revoke", response_model=CollectorOut)
def revoke(collector_id: int, _: User = Depends(require_superadmin), db: Session = DB):
    """Sperren: Schlüssel und offener Kopplungscode werden sofort ungültig."""
    c = _get(db, collector_id)
    c.status, c.token_hash, c.pairing_hash, c.pairing_expires_at = "revoked", None, None, None
    revoke_collector_certs(db, c)  # Client-Zertifikat auf die Sperrliste
    db.flush()
    return _out(db, c)


@router.delete("/{collector_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_collector(collector_id: int, _: User = Depends(require_superadmin), db: Session = DB) -> Response:
    c = _get(db, collector_id)
    printers = db.scalar(select(func.count()).select_from(Printer).where(Printer.collector_id == c.id)) or 0
    if printers:
        # sonst fragt der Server die Adressen selbst ab – ggf. ein Gerät in einem anderen Netz
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Dem Sammler sind noch {printers} Drucker zugeordnet – erst einem anderen Abfrageweg zuordnen.",
        )
    revoke_collector_certs(db, c)
    db.delete(c)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
