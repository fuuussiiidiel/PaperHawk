"""Eigene CA und Zertifikate verwalten (nur Oberadmin)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from paperhawk.collector.server import is_online
from paperhawk.db.models import Certificate, Collector, User, utcnow
from paperhawk.pki import ca as pki
from paperhawk.pki.service import (
    TlsSettings,
    abort_rotation,
    accepted_fingerprints,
    bundle_hash,
    ca_bundle,
    crl_bundle,
    ensure_ca,
    ensure_server_cert,
    finish_rotation,
    load_ca,
    load_tls,
    revoke_collector_certs,
    rotation_state,
    save_tls,
    server_cert,
    start_rotation,
    switch_rotation,
    trusted_cas,
)
from paperhawk.web.access import require_superadmin
from paperhawk.web.schemas import Utc
from paperhawk.web.security import DB, current_user

router = APIRouter(prefix="/api/pki", tags=["Zertifikate"])


class CertOut(BaseModel):
    id: int
    kind: str
    status: str
    common_name: str
    sans: list[str]
    serial: str
    fingerprint: str
    not_before: Utc
    not_after: Utc
    days_left: int
    notes: str
    created_at: Utc
    created_by: str


class TlsIn(BaseModel):
    enabled: bool
    hostnames: list[str] = Field(default_factory=list, max_length=50)
    redirect_http: bool = False
    hsts: bool = False

    _s = field_validator("hostnames", mode="before")(
        lambda v: [h.strip() for h in v if isinstance(h, str) and h.strip()] if isinstance(v, list) else v
    )


class IssueIn(BaseModel):
    common_name: str = Field(min_length=1, max_length=64)
    names: list[str] = Field(min_length=1, max_length=50)
    days: int = Field(pki.SERVER_DAYS, ge=1, le=pki.MAX_DAYS)
    client_auth: bool = False
    notes: str = Field("", max_length=1000)


def _out(c: Certificate) -> CertOut:
    not_after = c.not_after if c.not_after.tzinfo else c.not_after.replace(tzinfo=utcnow().tzinfo)
    return CertOut(
        id=c.id,
        kind=c.kind,
        status=c.status,
        common_name=c.common_name,
        sans=c.sans or [],
        serial=c.serial,
        fingerprint=c.fingerprint,
        not_before=c.not_before,
        not_after=c.not_after,
        days_left=(not_after - utcnow()).days,
        notes=c.notes,
        created_at=c.created_at,
        created_by=c.created_by,
    )


def _rotation(db: Session) -> dict:
    """Stand eines CA-Wechsels inkl. „hat die neue CA-Liste schon?“ je Sammler."""
    state = rotation_state(db)
    cas = {r.status: r for r in trusted_cas(db)}
    expected = bundle_hash(ca_bundle(db))
    collectors = []
    for c in db.scalars(select(Collector).where(Collector.status == "active").order_by(Collector.name)):
        collectors.append(
            {
                "id": c.id,
                "name": c.name,
                "customer": c.customer.name if c.customer else "",
                "online": is_online(c),
                # None: alte Sammler-Version oder eigene CA-Datei – nicht automatisch prüfbar
                "ready": None if not c.ca_hash else c.ca_hash == expected,
            }
        )
    return {
        "state": state,
        "pending": _out(cas["pending"]) if "pending" in cas else None,
        "previous": _out(cas["previous"]) if "previous" in cas else None,
        "collectors": collectors,
    }


def refresh_tls_policy(app) -> None:
    """Umleitung/HSTS für die Middleware bereithalten (wird je Anfrage gelesen, nicht je Anfrage
    aus der Datenbank geladen)."""
    with app.state.db.session() as session:
        app.state.tls_policy = load_tls(session)


def _state(request: Request, db: Session) -> dict:
    ca_row = ensure_ca(db, request.app.state.secrets)
    tls = load_tls(db)
    https = request.app.state.https
    server = server_cert(db)
    settings = request.app.state.settings
    return {
        "ca": _out(ca_row),
        "rotation": _rotation(db),
        "tls": {
            **tls.model_dump(),
            "port": settings.web.https_port,  # Sammler
            "browser_port": settings.web.browser_https_port,
            "running": bool(https and https.running),
            "available": https is not None,
            "error": https.error if https else None,
            "certificate": _out(server) if server else None,
        },
        "certificates": [
            _out(c)
            for c in db.scalars(
                select(Certificate)
                .where((Certificate.kind != "ca") | Certificate.status.in_(("retired", "discarded")))
                .order_by(Certificate.id.desc())
            )
        ],
    }


@router.get("")
def overview(request: Request, _: User = Depends(require_superadmin), db: Session = DB) -> dict:
    return _state(request, db)


@router.get("/ca.pem", response_class=PlainTextResponse)
def ca_pem(
    request: Request, which: str = "active", _: User = Depends(current_user), db: Session = DB
) -> PlainTextResponse:
    """CA-Zertifikat (öffentlich unbedenklich) – zum Verteilen an Browser/Rechner (z. B. per GPO).

    `which`: active (Standard) | pending (neue CA während eines Wechsels) | bundle (alle vertrauten)"""
    ensure_ca(db, request.app.state.secrets)
    cas = {r.status: r for r in trusted_cas(db)}
    if which == "bundle":
        body = ca_bundle(db)
    elif which in cas:
        body = cas[which].cert_pem
    else:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dieses CA-Zertifikat gibt es gerade nicht.")
    suffix = "" if which == "active" else f"-{which}"
    return PlainTextResponse(
        body,
        media_type="application/x-pem-file",
        headers={"Content-Disposition": f'attachment; filename="paperhawk-ca{suffix}.crt"'},
    )


@router.get("/crl.pem", response_class=PlainTextResponse)
def crl(request: Request, db: Session = DB) -> PlainTextResponse:
    """Sperrliste (CRL) aller vertrauten CAs – öffentlich, wie bei jeder CA üblich (z. B. für einen
    Reverse-Proxy, der Client-Zertifikate prüft). 7 Tage gültig, bei jedem Abruf neu erzeugt."""
    ensure_ca(db, request.app.state.secrets)
    return PlainTextResponse(
        crl_bundle(db, request.app.state.secrets),
        media_type="application/pkix-crl",
        headers={"Content-Disposition": 'attachment; filename="paperhawk-crl.pem"'},
    )


@router.put("/tls")
async def put_tls(body: TlsIn, request: Request, user: User = Depends(require_superadmin)) -> dict:
    if body.enabled and not body.hostnames:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Bitte mindestens einen Hostnamen oder eine IP-Adresse angeben.",
        )
    try:
        pki.parse_names(body.hostnames or ["platzhalter.invalid"])
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    state = request.app.state
    with state.db.transaction() as session:
        save_tls(
            session,
            TlsSettings(
                enabled=body.enabled,
                hostnames=body.hostnames,
                # Umleitung und HSTS nur zusammen mit HTTPS
                redirect_http=body.enabled and body.redirect_http,
                hsts=body.enabled and body.hsts,
            ),
            user.username,
        )
        if body.enabled:
            ensure_server_cert(session, state.secrets, body.hostnames)
    if state.https is not None:
        await state.https.apply()
    refresh_tls_policy(request.app)
    state.cluster.apply_tls()  # die übrigen Server-Prozesse ebenfalls
    with state.db.session() as session:
        return _state(request, session)


@router.post("/tls/renew")
async def renew_tls(request: Request, _: User = Depends(require_superadmin)) -> dict:
    state = request.app.state
    with state.db.transaction() as session:
        tls = load_tls(session)
        if not tls.hostnames:
            raise HTTPException(status.HTTP_409_CONFLICT, "Erst Hostnamen für HTTPS festlegen.")
        ensure_server_cert(session, state.secrets, tls.hostnames, force=True)
    if state.https is not None:
        await state.https.apply()
    state.cluster.apply_tls()  # die übrigen Server-Prozesse ebenfalls
    with state.db.session() as session:
        return _state(request, session)


@router.post("/certificates", status_code=status.HTTP_201_CREATED)
def issue_certificate(
    body: IssueIn, request: Request, user: User = Depends(require_superadmin), db: Session = DB
) -> dict:
    """Weiteres Zertifikat (z. B. für einen Reverse-Proxy). Der Schlüssel wird NUR jetzt ausgegeben."""
    ca = load_ca(db, request.app.state.secrets)
    try:
        issued = pki.issue(ca, body.common_name, body.names, body.days, body.client_auth)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    from paperhawk.pki.service import _row

    row = _row("custom", issued, None, user.username, body.notes)  # Schlüssel wird nicht gespeichert
    db.add(row)
    db.flush()
    return {
        "certificate": _out(row),
        "cert_pem": pki.cert_pem(issued.cert),
        "chain_pem": pki.cert_pem(issued.cert) + pki.cert_pem(ca.cert),
        "key_pem": pki.key_pem(issued.key),
    }


@router.get("/certificates/{cert_id}/cert.pem", response_class=PlainTextResponse)
def certificate_pem(
    cert_id: int, request: Request, _: User = Depends(require_superadmin), db: Session = DB
) -> PlainTextResponse:
    row = db.get(Certificate, cert_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Zertifikat nicht gefunden.")
    ca_row = ensure_ca(db, request.app.state.secrets)
    body = row.cert_pem + ("" if row.kind == "ca" else ca_row.cert_pem)  # mit Kette
    name = "".join(ch if ch.isalnum() or ch in "-." else "_" for ch in row.common_name)
    return PlainTextResponse(
        body,
        media_type="application/x-pem-file",
        headers={"Content-Disposition": f'attachment; filename="{name}.crt"'},
    )


@router.post("/certificates/{cert_id}/revoke")
def revoke(cert_id: int, request: Request, _: User = Depends(require_superadmin), db: Session = DB) -> dict:
    row = db.get(Certificate, cert_id)
    if row is None or row.kind == "ca":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Zertifikat nicht gefunden.")
    if row.kind == "server" and row.status == "active":
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Das aktive HTTPS-Zertifikat bitte über „Neu ausstellen“ ersetzen."
        )
    row.status, row.revoked_at = "revoked", utcnow()
    if row.kind == "collector" and row.collector_id is not None:
        collector = db.get(Collector, row.collector_id)
        if collector is not None and row.fingerprint in accepted_fingerprints(collector):
            # Sammler fliegt sofort raus und braucht eine neue Kopplung (Zertifikat und Schlüssel)
            revoke_collector_certs(db, collector)
            collector.status, collector.token_hash = "revoked", None
    db.flush()
    return _state(request, db)


# ---------------------------------------------------------------- CA-Wechsel
class RotateIn(BaseModel):
    years: int = Field(10, ge=1, le=20)


async def _after_switch(request: Request) -> None:
    if request.app.state.https is not None:
        await request.app.state.https.apply()  # neues Serverzertifikat sofort ausliefern
    request.app.state.cluster.apply_tls()  # die übrigen Server-Prozesse ebenfalls


@router.post("/ca/rotate")
def rotate_start(
    body: RotateIn, request: Request, user: User = Depends(require_superadmin), db: Session = DB
) -> dict:
    """Schritt 1: neue CA anlegen. Die alte signiert weiter; Sammler erhalten beide automatisch."""
    try:
        start_rotation(db, request.app.state.secrets, body.years, user.username)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return _state(request, db)


@router.post("/ca/switch")
async def rotate_switch(request: Request, _: User = Depends(require_superadmin)) -> dict:
    """Schritt 2: neue CA signiert ab jetzt (neues HTTPS-Zertifikat), alte wird noch vertraut."""
    state = request.app.state
    with state.db.transaction() as session:
        try:
            switch_rotation(session, state.secrets)
        except ValueError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    await _after_switch(request)
    with state.db.session() as session:
        return _state(request, session)


@router.post("/ca/finish")
def rotate_finish(request: Request, _: User = Depends(require_superadmin), db: Session = DB) -> dict:
    """Schritt 3: alte CA aus allen Vertrauenslisten entfernen."""
    if rotation_state(db) != "switched":
        raise HTTPException(status.HTTP_409_CONFLICT, "Erst auf die neue CA umschalten.")
    finish_rotation(db)
    db.flush()
    return _state(request, db)


@router.post("/ca/abort")
def rotate_abort(request: Request, _: User = Depends(require_superadmin), db: Session = DB) -> dict:
    """Vorbereiteten Wechsel verwerfen (nur vor dem Umschalten)."""
    if rotation_state(db) != "prepared":
        raise HTTPException(status.HTTP_409_CONFLICT, "Kein vorbereiteter CA-Wechsel.")
    abort_rotation(db)
    db.flush()
    return _state(request, db)
