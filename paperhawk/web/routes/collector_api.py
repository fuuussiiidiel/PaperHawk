"""Schnittstelle für Sammler: koppeln, Auftrag holen, Ergebnisse liefern.

Anmeldung per `Authorization: Bearer <Schlüssel>`. Jede Lieferung wird gegen den Sammler
geprüft: Drucker und Netzbereiche müssen ihm zugeordnet sein und zu seinem Kunden gehören.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from datetime import timedelta
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from paperhawk import __version__
from paperhawk.collector.server import (
    apply_update_report,
    hash_secret,
    load_require_mtls,
    load_server_url,
    new_token,
    normalize_code,
    pairing_valid,
    signals,
)
from paperhawk.credentials import resolve, snmp_candidates
from paperhawk.db.models import Collector, CredentialKind, CredentialRule, DiscoveryRange, Printer, utcnow
from paperhawk.discovery.networks import RangeError, targets
from paperhawk.legacy import old_header
from paperhawk.pki.service import (
    accepted_fingerprints,
    bundle_hash,
    ca_bundle,
    collector_cert_due,
    ensure_ca,
    issue_collector_cert,
    revoke_collector_certs,
)
from paperhawk.profiles import ProbeResult
from paperhawk.thresholds import low_supply
from paperhawk.web.security import DB

router = APIRouter(prefix="/api/collector", tags=["Sammler-Schnittstelle"])

VERSION_HEADER = "X-PaperHawk-Collector-Version"
CA_HASH_HEADER = "X-PaperHawk-CA-Hash"  # Prüfsumme der CA-Liste, der der Sammler gerade vertraut
SERVER_URL_HEADER = "X-PaperHawk-Server-Url"  # Adresse, über die der Sammler gerade verbindet


class EnrollIn(BaseModel):
    code: str = Field(min_length=4, max_length=32)
    hostname: str = Field("", max_length=255)
    version: str = Field("", max_length=32)
    csr: str | None = Field(None, max_length=8000)  # für das Client-Zertifikat (mTLS)


class CertificateIn(BaseModel):
    csr: str = Field(min_length=100, max_length=8000)


class PollIn(BaseModel):
    printer_id: int
    result: dict[str, Any]
    manual: bool = False


class FindingIn(BaseModel):
    host: str = Field(max_length=255)
    profile_id: str | None = Field(None, max_length=64)
    vendor: str | None = Field(None, max_length=128)
    model: str | None = Field(None, max_length=255)
    serial: str | None = Field(None, max_length=128)
    mac: str | None = Field(None, max_length=32)
    firmware: str | None = Field(None, max_length=128)
    sys_name: str | None = Field(None, max_length=255)
    sys_location: str | None = Field(None, max_length=255)
    snmp_summary: str = Field("", max_length=255)


class ScanIn(BaseModel):
    range_id: int
    found: list[FindingIn] = Field(default_factory=list, max_length=4096)
    scanned: int = 0
    responded: int = 0
    duration_s: float = 0
    error: str | None = Field(None, max_length=1000)


class RuleOutcomeIn(BaseModel):
    rule_id: str = Field(max_length=64)
    status: Literal["pass", "fail", "unknown"]
    detail: str = Field("", max_length=500)


class SecurityIn(BaseModel):
    printer_id: int
    policy_id: int | None
    results: list[RuleOutcomeIn] = Field(default_factory=list, max_length=200)


class WalkResultIn(BaseModel):
    id: str = Field(max_length=32)
    lines: str = Field("", max_length=8_000_000)  # snmprec-Zeilen
    error: str | None = Field(None, max_length=1000)
    duration_ms: int | None = None


class ResultsIn(BaseModel):
    polls: list[PollIn] = Field(default_factory=list, max_length=1000)
    walks: list[WalkResultIn] = Field(default_factory=list, max_length=20)
    security: list[SecurityIn] = Field(default_factory=list, max_length=200)
    scans: list[ScanIn] = Field(default_factory=list, max_length=50)
    error: str = Field("", max_length=2000)  # letzte Fehlermeldung des Sammlers


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _unauthorized(detail: str = "Sammler nicht angemeldet oder gesperrt – neu koppeln.") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


def client_certificate(request: Request) -> tuple[bool, str | None]:
    """(kam über das PaperHawk-HTTPS?, Fingerabdruck des vorgelegten Client-Zertifikats)."""
    tls = (request.scope.get("extensions") or {}).get("paperhawk_tls")
    if tls is None:
        return False, None
    der = tls.get("client_cert_der")
    if not der:
        return True, None
    digest = hashlib.sha256(der).hexdigest().upper()
    return True, ":".join(digest[i : i + 2] for i in range(0, len(digest), 2))


def authenticate(request: Request, db: Session) -> Collector:
    """Schlüssel prüfen, bei HTTPS zusätzlich das Client-Zertifikat (mTLS); Fehlversuche bremsen."""
    state = request.app.state
    throttle = state.login_throttle
    ip = _client_ip(request)
    wait = throttle.retry_after("collector-token", ip)
    if wait:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, f"Zu viele Fehlversuche – in {wait} s erneut.")
    header = request.headers.get("authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    collector = (
        db.scalar(select(Collector).where(Collector.token_hash == hash_secret(token))) if token else None
    )
    if collector is None or collector.status != "active":
        throttle.failure("collector-token", ip)
        raise _unauthorized()
    via_tls, fingerprint = client_certificate(request)
    accepted = accepted_fingerprints(collector)
    if fingerprint is not None and fingerprint not in accepted:
        throttle.failure("collector-token", ip)
        raise _unauthorized("Client-Zertifikat gehört nicht zu diesem Sammler oder ist gesperrt.")
    if fingerprint is None and accepted and via_tls:
        # direkt über das PaperHawk-HTTPS, Sammler hat ein Zertifikat – dann muss er es auch zeigen
        raise _unauthorized("Client-Zertifikat fehlt.")
    if fingerprint is None and load_require_mtls(db) and not request.url.path.endswith("/certificate"):
        raise _unauthorized(
            "Nur mit Client-Zertifikat über das PaperHawk-HTTPS erlaubt (Sammler → Globale Konfiguration)."
        )
    if not state.collector_rate.allow(collector.id):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Zu viele Anfragen dieses Sammlers.")
    if fingerprint is not None and fingerprint == collector.cert_fingerprint:
        collector.cert_fingerprint_prev = None  # neues Zertifikat ist angekommen, altes nicht mehr nötig
    collector.last_seen_at = utcnow()
    collector.last_ip = ip
    if collector.offline_notified:
        from paperhawk.notifications.engine import collector_back

        collector_back(db, collector)  # „Sammler wieder erreichbar“
    version = request.headers.get(VERSION_HEADER) or request.headers.get(old_header(VERSION_HEADER))
    collector.version = (version or collector.version or "")[:32]
    server_url = request.headers.get(SERVER_URL_HEADER)
    if server_url:
        collector.server_url = server_url[:255]
    ca_hash = request.headers.get(CA_HASH_HEADER)
    if ca_hash is not None:
        collector.ca_hash = ca_hash[:64] or None
    _update_report(request, collector)
    return collector


def _update_report(request: Request, collector: Collector) -> None:
    commit = request.headers.get("X-PaperHawk-Collector-Commit", "").strip().lower()
    result = None
    raw = request.headers.get("X-PaperHawk-Update-Result")
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                result = {k: parsed.get(k) for k in ("ok", "target", "message", "time")}
                result["message"] = str(result.get("message") or "")[:300]
        except ValueError:
            result = None
    apply_update_report(
        collector,
        commit if re.fullmatch(r"[0-9a-f]{40}", commit) else None,
        request.headers.get("X-PaperHawk-Updater") == "1",
        result,
    )


def current_collector(request: Request, db: Session = DB) -> Collector:
    return authenticate(request, db)


# ---------------------------------------------------------------- Kopplung
@router.get("/ca", response_class=PlainTextResponse)
def ca_certificate(request: Request, db: Session = DB) -> PlainTextResponse:
    """CA-Zertifikat (öffentlich). Der Sammler prüft es beim Koppeln gegen den Fingerabdruck aus
    PaperHawk – ein untergeschobenes Zertifikat wird so erkannt."""
    return PlainTextResponse(
        ensure_ca(db, request.app.state.secrets).cert_pem, media_type="application/x-pem-file"
    )


@router.post("/enroll")
def enroll(body: EnrollIn, request: Request, db: Session = DB) -> dict:
    """Einmal-Code gegen dauerhaften Schlüssel tauschen. Der Schlüssel wird nur hier einmal ausgegeben."""
    throttle = request.app.state.login_throttle
    ip = _client_ip(request)
    wait = throttle.retry_after("collector-enroll", ip)
    if wait:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, f"Zu viele Versuche – in {wait} s erneut.")
    code = normalize_code(body.code)
    collector = (
        db.scalar(select(Collector).where(Collector.pairing_hash == hash_secret(code))) if code else None
    )
    if collector is None or not pairing_valid(collector):
        throttle.failure("collector-enroll", ip)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Kopplungscode ungültig oder abgelaufen.")
    token = new_token()
    collector.token_hash = hash_secret(token)
    collector.pairing_hash = collector.pairing_expires_at = None
    collector.status = "active"
    collector.enrolled_at = collector.last_seen_at = utcnow()
    collector.last_ip = ip
    collector.hostname = body.hostname[:255] or None
    collector.version = body.version[:32] or None
    revoke_collector_certs(db, collector)  # Zertifikate einer früheren Kopplung sind ungültig
    client_cert = None
    if body.csr:
        try:
            client_cert = issue_collector_cert(db, request.app.state.secrets, collector, body.csr)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return {
        "token": token,
        "client_cert": client_cert,
        "collector": {"id": collector.id, "name": collector.name, "customer": collector.customer.name},
    }


@router.post("/certificate")
def certificate(
    body: CertificateIn,
    request: Request,
    collector: Collector = Depends(current_collector),
    db: Session = DB,
) -> dict:
    """Client-Zertifikat ausstellen bzw. erneuern. Der private Schlüssel bleibt auf dem Sammler –
    hier kommt nur die Zertifikatsanforderung (CSR) an."""
    if not request.app.state.cert_rate.allow(collector.id):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Zu viele Zertifikatsanforderungen.")
    try:
        pem = issue_collector_cert(db, request.app.state.secrets, collector, body.csr)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return {"client_cert": pem}


# ---------------------------------------------------------------- Auftrag
def _profiles(request: Request) -> dict[str, dict[str, str]]:
    settings = request.app.state.settings
    bundle: dict[str, dict[str, str]] = {"builtin": {}, "custom": {}}
    for key, directory in (
        ("builtin", settings.builtin_profiles_dir),
        ("custom", settings.profiles.custom_dir),
    ):
        base = Path(directory)
        if base.is_dir():
            for path in sorted(base.rglob("*.y*ml")):
                bundle[key][path.relative_to(base).as_posix()] = path.read_text(encoding="utf-8")
    return bundle


def _due(rng: DiscoveryRange, requested: set[int]) -> bool:
    if not rng.enabled:
        return False
    if rng.id in requested:
        return True
    if rng.interval_hours <= 0:
        return False
    last = rng.last_run_at
    if last is None:
        return True
    last = last if last.tzinfo else last.replace(tzinfo=utcnow().tzinfo)
    return utcnow() - last >= timedelta(hours=rng.interval_hours)


LONG_POLL_MAX = 55  # Sekunden; der Sammler fragt mit 25 s an (unter üblichen Proxy-Zeitlimits)


def _urgent(state, collector_id: int) -> bool:
    """Liegt schon etwas an, das nicht bis zum Ablauf der Wartezeit warten soll?"""
    with state.db.session() as session:
        c = session.get(Collector, collector_id)
        if c is None:
            return True
        if c.poll_requests or c.scan_requests or c.security_requests:
            return True
    return state.walks.has_pending(collector_id)


@router.get("/config")
async def config(request: Request, wait: int = Query(0, ge=0, le=LONG_POLL_MAX)) -> dict:
    """Auftrag holen. Mit `wait` (Long Polling) hält der Server die Anfrage bis zu so viele Sekunden
    offen und antwortet sofort, sobald etwas anliegt („Jetzt abfragen“, Suche, Prüfung …)."""
    state = request.app.state

    def login() -> int:
        with state.db.transaction() as session:
            return authenticate(request, session).id  # vor dem Warten speichern, keine offene Sperre

    collector_id = await asyncio.to_thread(login)
    if wait and not await asyncio.to_thread(_urgent, state, collector_id):
        await signals.wait(collector_id, wait)

    def build() -> dict:
        with state.db.transaction() as session:
            collector = session.get(Collector, collector_id)
            if collector is None or collector.status != "active":
                raise _unauthorized()
            signals.clear(collector_id)
            return _config(request, collector, session)

    return await asyncio.to_thread(build)


CONFIG_CACHE_SECONDS = 600  # Sicherheitsnetz; sonst gilt die Prüfsumme


def _fingerprint(db: Session, collector: Collector, runtime) -> tuple:
    """Billige Prüfsumme über alles, wovon Drucker-Liste und Zugangsdaten abhängen (ohne JSON,
    ohne Entschlüsselung)."""
    printers = db.execute(
        select(
            Printer.id,
            Printer.host,
            Printer.snmp_port,
            Printer.profile_override,
            Printer.low_supply_percent,
            Printer.snmp_override,
            Printer.model,
            Printer.profile_id,
            Printer.site_id,
            Printer.enabled,
        )
        .where(Printer.collector_id == collector.id, Printer.customer_id == collector.customer_id)
        .order_by(Printer.id)
    ).all()
    rule = CredentialRule
    rules = db.execute(select(func.count(rule.id), func.max(rule.updated_at), func.sum(rule.id))).one()
    customer = collector.customer.low_supply_percent if collector.customer else None
    return tuple(map(tuple, printers)), tuple(rules), customer, getattr(runtime, "low_supply_percent", None)


def _printers_for(request: Request, collector: Collector, db: Session) -> tuple[list[dict], list[dict]]:
    """Drucker (mit Zugangsdaten) und SNMP-Kandidaten eines Sammlers – zwischengespeichert,
    solange sich Drucker, Zugangsdaten-Regeln und Warnschwellen nicht ändern.

    Jeder Long-Poll-Abruf (bei 30 Sammlern alle paar Sekunden einer) hätte sonst für jeden Drucker
    die Zugangsdaten neu aufgelöst und entschlüsselt (Lasttest)."""
    state = request.app.state
    try:
        cache = state.collector_printers
    except AttributeError:
        cache = state.collector_printers = {}
    runtime = state.runtime
    key = _fingerprint(db, collector, runtime)
    hit = cache.get(collector.id)
    if hit and hit[0] > time.monotonic() and hit[1] == key:
        return hit[2], hit[3]
    printers = []
    for p in db.scalars(
        select(Printer).where(
            Printer.collector_id == collector.id,
            Printer.customer_id == collector.customer_id,
            Printer.enabled.is_(True),
        )
    ):
        secret = resolve(db, state.secrets, p, CredentialKind.SNMP, state.registry, state.settings).secret
        printers.append(
            {
                "id": p.id,
                "host": p.host,
                "port": p.snmp_port,
                "profile_override": p.profile_override,
                # Warnschwelle dieses Druckers (Drucker › Kunde › global)
                "probe_options": {"low_supply_percent": low_supply(p, runtime)[0]},
                "snmp": secret.model_dump() if secret else None,
            }
        )
    candidates = [
        c.model_dump() for c in snmp_candidates(db, state.secrets, state.settings, collector.customer_id)
    ]
    cache[collector.id] = (time.monotonic() + CONFIG_CACHE_SECONDS, key, printers, candidates)
    return printers, candidates


def _config(request: Request, collector: Collector, db: Session) -> dict:
    state = request.app.state
    runtime = state.runtime
    printers, candidates = _printers_for(request, collector, db)
    requested = set(collector.scan_requests or [])
    scans = []
    for rng in db.scalars(
        select(DiscoveryRange).where(
            DiscoveryRange.collector_id == collector.id, DiscoveryRange.customer_id == collector.customer_id
        )
    ):
        if not _due(rng, requested):
            continue
        try:
            hosts = targets(rng.network, rng.exclude)
        except RangeError:
            continue
        scans.append({"range_id": rng.id, "hosts": hosts, "candidates": candidates})
    poll_now = [i for i in (collector.poll_requests or []) if any(p["id"] == i for p in printers)]
    bundle = ca_bundle(db)
    collector.poll_requests, collector.scan_requests = [], []
    return {
        "server_version": __version__,
        "collector": {"id": collector.id, "name": collector.name, "customer": collector.customer.name},
        "poll_interval_seconds": runtime.poll_interval_minutes * 60,
        "snmp": runtime.snmp_options().model_dump(),
        "probe_options": state.poller.probe_options,
        "wake": runtime.wake_printers,
        "profiles": _profiles(request),
        "printers": printers,
        "poll_now": poll_now,
        "scans": scans,
        # Sicherheitsprüfung vor Ort: Kontext und Regeln der gültigen Richtlinie je Drucker
        "security": state.security.collector_jobs(db, collector),
        # SNMP-Rohwerte (Oberadmin, Profilarbeit): Zweig einmalig auslesen
        "walks": state.walks.for_collector(collector.id, {p["id"] for p in printers}),
        # CA-Liste: während eines CA-Wechsels alte und neue CA – der Sammler übernimmt sie selbst
        # festgelegte Server-Adresse: der Sammler wechselt selbst, sobald sie geprüft erreichbar ist
        "server_url": load_server_url(db),
        "ca_bundle": bundle,
        "ca_bundle_hash": bundle_hash(bundle),
        "long_poll": True,
        # Aktualisierung angefordert: Stand, auf den der Update-Dienst des Geräts wechseln soll
        "update": {"commit": collector.update_target}
        if collector.update_target and collector.updater
        else None,  # Server unterstützt `wait` – der Sammler braucht keine Pause mehr
        "client_cert_due": collector_cert_due(db, state.secrets, collector),
        "time": time.time(),
    }


# ---------------------------------------------------------------- Ergebnisse
@router.post("/results")
async def results(body: ResultsIn, request: Request) -> dict:
    state = request.app.state

    def login() -> tuple[int, int, dict[int, str], set[int]]:
        # Anmeldung und Zuordnung in einer kurzen, eigenen Transaktion – im Hintergrund-Thread.
        # Nie über eine Sitzung, die bis zum Ende der Anfrage offen bleibt: die hielte sonst die
        # Schreibsperre (bzw. eine Verbindung) fest, während unten die Ergebnisse gespeichert werden.
        with state.db.transaction() as session:
            collector = authenticate(request, session)
            collector.last_error = body.error
            cid, customer = collector.id, collector.customer_id
            printers = {
                p.id: p.host
                for p in session.scalars(
                    select(Printer).where(Printer.collector_id == cid, Printer.customer_id == customer)
                )
            }
            ranges = set(
                session.scalars(
                    select(DiscoveryRange.id).where(
                        DiscoveryRange.collector_id == cid, DiscoveryRange.customer_id == customer
                    )
                )
            )
            return cid, customer, printers, ranges

    collector_id, customer_id, own_printers, own_ranges = await asyncio.to_thread(login)
    accepted, rejected = 0, 0
    poller = state.poller
    for poll in body.polls:
        host = own_printers.get(poll.printer_id)
        if host is None:
            rejected += 1
            continue
        try:
            result = ProbeResult.model_validate(poll.result)
        except ValueError:
            rejected += 1
            continue
        if result.host.lower() != host.lower():
            rejected += 1  # Ergebnis passt nicht zur Adresse des Druckers
            continue
        await asyncio.to_thread(poller._store, poll.printer_id, result, poll.manual)
        accepted += 1
    discovery = state.discovery
    for scan in body.scans:
        if scan.range_id not in own_ranges:
            rejected += 1
            continue
        if scan.error:
            await asyncio.to_thread(discovery.finish, scan.range_id, None, {"error": scan.error})
            continue
        found = [f.model_dump() for f in scan.found]
        stats = await asyncio.to_thread(discovery.store, scan.range_id, customer_id, found)
        stats.pop("moved_ids", None)  # Sammler fragt sie über request_poll sofort neu ab
        await asyncio.to_thread(
            discovery.finish,
            scan.range_id,
            None,
            {
                "scanned": scan.scanned,
                "responded": scan.responded,
                "printers": len(scan.found),
                "duration_s": round(scan.duration_s, 1),
                **stats,
            },
        )
        accepted += 1
    for walk in body.walks:
        # unbekannte/abgelaufene Aufträge still verwerfen – sonst würde die ganze Lieferung abgewiesen
        accepted += int(state.walks.deliver(collector_id, walk.id, walk.lines, walk.error, walk.duration_ms))
    scanner = state.security
    for item in body.security:
        if item.printer_id not in own_printers:
            rejected += 1
            continue
        outcome = {r.rule_id: (r.status, r.detail) for r in item.results}
        stored = await asyncio.to_thread(
            scanner.store_from_collector, item.printer_id, collector_id, item.policy_id, outcome
        )
        accepted += int(stored)
    if rejected:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"{rejected} Lieferung(en) abgewiesen – gehören nicht zu diesem Sammler.",
        )
    return {"accepted": accepted}
