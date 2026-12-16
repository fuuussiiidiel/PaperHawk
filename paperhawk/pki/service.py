"""CA und Zertifikate in der Datenbank verwalten; HTTPS-Einstellungen."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from paperhawk.db.models import AppSetting, Certificate, utcnow
from paperhawk.pki import ca as pki
from paperhawk.secrets import SecretBox

TLS_KEY = "tls"
RENEW_BEFORE = timedelta(days=30)


class TlsSettings(BaseModel):
    enabled: bool = False
    hostnames: list[str] = Field(default_factory=list, max_length=50)
    redirect_http: bool = False  # Aufrufe über HTTP (8089) auf den HTTPS-Browser-Port umleiten
    hsts: bool = False  # Browser merken sich: nur noch HTTPS (Strict-Transport-Security)


def load_tls(session: Session) -> TlsSettings:
    row = session.get(AppSetting, TLS_KEY)
    return TlsSettings.model_validate(row.value) if row and isinstance(row.value, dict) else TlsSettings()


def save_tls(session: Session, value: TlsSettings, user: str) -> None:
    row = session.get(AppSetting, TLS_KEY)
    if row is None:
        row = AppSetting(key=TLS_KEY, value={})
        session.add(row)
    row.value, row.updated_by, row.updated_at = value.model_dump(), user, utcnow()


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _cn(cert) -> str:
    from cryptography.x509.oid import NameOID

    names = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    return str(names[0].value) if names else cert.subject.rfc4514_string()


def _row(kind: str, issued: pki.Issued, box: SecretBox | None, user: str, notes: str = "") -> Certificate:
    cert = issued.cert
    return Certificate(
        kind=kind,
        common_name=_cn(cert)[:255],
        sans=pki.san_values(cert),
        serial=format(cert.serial_number, "X"),
        fingerprint=pki.fingerprint(cert),
        not_before=cert.not_valid_before_utc,
        not_after=cert.not_valid_after_utc,
        cert_pem=pki.cert_pem(cert),
        key_enc=box.encrypt({"pem": pki.key_pem(issued.key)}) if box else None,
        notes=notes,
        created_by=user,
    )


def ensure_ca(session: Session, box: SecretBox) -> Certificate:
    """Die CA dieser Installation – wird beim ersten Aufruf erzeugt."""
    row = session.scalar(select(Certificate).where(Certificate.kind == "ca", Certificate.status == "active"))
    if row is None:
        row = _row("ca", pki.create_ca(pki.installation_id()), box, "system", "automatisch erzeugt")
        session.add(row)
        session.flush()
    return row


# ---------------------------------------------------------------- CA-Wechsel
TRUSTED = ("active", "pending", "previous")


def trusted_cas(session: Session) -> list[Certificate]:
    """Alle CAs, denen Sammler gerade vertrauen sollen (aktive zuerst)."""
    order = {"active": 0, "pending": 1, "previous": 2}
    rows = session.scalars(
        select(Certificate).where(Certificate.kind == "ca", Certificate.status.in_(TRUSTED))
    )
    return sorted(rows, key=lambda r: order[r.status])


def ca_bundle(session: Session) -> str:
    return "".join(r.cert_pem for r in trusted_cas(session))


def bundle_hash(pem: str) -> str:
    import hashlib

    return hashlib.sha256(pem.encode()).hexdigest()


def rotation_state(session: Session) -> str:
    """none | prepared (neue CA wird verteilt) | switched (neue CA signiert, alte noch vertraut)"""
    statuses = {r.status for r in trusted_cas(session)}
    if "pending" in statuses:
        return "prepared"
    if "previous" in statuses:
        return "switched"
    return "none"


def start_rotation(session: Session, box: SecretBox, years: int, user: str) -> Certificate:
    if rotation_state(session) != "none":
        raise ValueError("Es läuft bereits ein CA-Wechsel.")
    ensure_ca(session, box)
    row = _row(
        "ca", pki.create_ca(pki.installation_id(), days=years * 365 + years // 4), box, user, "CA-Wechsel"
    )
    row.status = "pending"
    session.add(row)
    session.flush()
    return row


def switch_rotation(session: Session, box: SecretBox) -> None:
    """Neue CA signiert ab jetzt; die alte bleibt vorerst vertrauenswürdig."""
    rows = {r.status: r for r in trusted_cas(session)}
    if "pending" not in rows:
        raise ValueError("Kein vorbereiteter CA-Wechsel.")
    rows["active"].status = "previous"
    rows["pending"].status = "active"
    session.flush()
    tls = load_tls(session)
    if tls.hostnames:
        ensure_server_cert(session, box, tls.hostnames, force=True)


def finish_rotation(session: Session) -> None:
    for row in trusted_cas(session):
        if row.status == "previous":
            row.status = "retired"


def abort_rotation(session: Session) -> None:
    for row in trusted_cas(session):
        if row.status == "pending":
            row.status = "discarded"


def load_ca(session: Session, box: SecretBox) -> pki.Issued:
    row = ensure_ca(session, box)
    return pki.Issued(pki.load_cert(row.cert_pem), pki.load_key((box.decrypt(row.key_enc) or {})["pem"]))


def server_cert(session: Session) -> Certificate | None:
    return session.scalar(
        select(Certificate)
        .where(Certificate.kind == "server", Certificate.status == "active")
        .order_by(Certificate.id.desc())
    )


def ensure_server_cert(
    session: Session, box: SecretBox, hostnames: list[str], force: bool = False
) -> Certificate:
    """Serverzertifikat für HTTPS – neu ausstellen, wenn es fehlt, bald abläuft oder die Namen sich ändern."""
    current = server_cert(session)
    wanted = sorted({h.strip().lower() for h in hostnames if h.strip()})
    if (
        current is not None
        and not force
        and sorted(current.sans) == wanted
        and _aware(current.not_after) - utcnow() > RENEW_BEFORE
    ):
        return current
    ca = load_ca(session, box)
    first = next(h.strip().lower() for h in hostnames if h.strip())  # Name = erster eingetragener Hostname
    issued = pki.issue(ca, first, wanted, days=pki.SERVER_DAYS)
    if current is not None:
        current.status = "superseded"
    row = _row("server", issued, box, "system", "HTTPS von PaperHawk")
    session.add(row)
    session.flush()
    return row


@dataclass
class TlsFiles:
    cert: Path
    key: Path
    client_ca: Path | None = None  # vertraute CAs für Client-Zertifikate (mTLS)


def write_tls_files(
    data_dir: Path, row: Certificate, ca_row: Certificate, box: SecretBox, client_ca: str = ""
) -> TlsFiles:
    """Zertifikat (mit Kette), Schlüssel und vertraute CAs für Client-Zertifikate ablegen (Rechte 600)."""
    target = Path(data_dir) / "tls"
    target.mkdir(parents=True, exist_ok=True)
    files = TlsFiles(target / "server.crt", target / "server.key", target / "client-ca.pem")
    for path, content in (
        (files.cert, row.cert_pem + ca_row.cert_pem),
        (files.key, (box.decrypt(row.key_enc) or {})["pem"]),
        (files.client_ca, client_ca or ca_row.cert_pem),
    ):
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as handle:
            handle.write(content)
        os.replace(tmp, path)
    return files


# ---------------------------------------------------------------- Client-Zertifikate der Sammler
RENEW_CLIENT_DAYS = 30  # so lange vor Ablauf erneuert der Sammler sein Zertifikat selbst


def collector_cn(collector_id: int) -> str:
    return f"paperhawk-sammler-{collector_id}"


def collector_cert(session: Session, collector) -> Certificate | None:
    """Aktuelles Client-Zertifikat eines Sammlers (passend zum gespeicherten Fingerabdruck)."""
    if not collector.cert_fingerprint:
        return None
    return session.scalar(
        select(Certificate).where(
            Certificate.kind == "collector",
            Certificate.collector_id == collector.id,
            Certificate.fingerprint == collector.cert_fingerprint,
        )
    )


def collector_cert_due(session: Session, box: SecretBox, collector) -> bool:
    """Braucht der Sammler ein (neues) Client-Zertifikat? Fehlt, läuft bald ab, gesperrt oder von
    einer anderen als der aktiven CA (nach einem CA-Wechsel)."""
    row = collector_cert(session, collector)
    if row is None or row.status != "active":
        return True
    if (_aware(row.not_after) - datetime.now(UTC)).days < RENEW_CLIENT_DAYS:
        return True
    ca = load_ca(session, box)
    return not pki.issued_by(pki.load_cert(row.cert_pem), ca.cert)


def issue_collector_cert(session: Session, box: SecretBox, collector, csr_pem: str) -> str:
    """Client-Zertifikat für einen Sammler aus seinem CSR (Schlüssel verlässt den Sammler nie).
    Das bisherige bleibt als Übergang gültig, bis der Sammler das neue verwendet."""
    csr = pki.load_csr(csr_pem)  # ValueError bei ungültiger Anforderung
    ca = load_ca(session, box)
    cert = pki.issue_client(ca, csr, collector_cn(collector.id))
    row = Certificate(
        kind="collector",
        collector_id=collector.id,
        common_name=collector_cn(collector.id),
        sans=[],
        serial=format(cert.serial_number, "X"),
        fingerprint=pki.fingerprint(cert),
        not_before=cert.not_valid_before_utc,
        not_after=cert.not_valid_after_utc,
        cert_pem=pki.cert_pem(cert),
        key_enc=None,
        notes=f"Sammler „{collector.name}“",
        created_by="sammler",
    )
    session.add(row)
    previous = collector_cert(session, collector)
    if previous is not None and previous.status == "active":
        previous.status = "superseded"
    collector.cert_fingerprint_prev = collector.cert_fingerprint
    collector.cert_fingerprint = row.fingerprint
    return row.cert_pem


def revoke_collector_certs(session: Session, collector) -> int:
    """Sperrt alle Client-Zertifikate eines Sammlers (Sperren, Neu-Kopplung, Löschen)."""
    count = 0
    for row in session.scalars(
        select(Certificate).where(Certificate.kind == "collector", Certificate.collector_id == collector.id)
    ):
        if row.status != "revoked":
            row.status, row.revoked_at = "revoked", utcnow()
            count += 1
    collector.cert_fingerprint = collector.cert_fingerprint_prev = None
    return count


def accepted_fingerprints(collector) -> set[str]:
    return {fp for fp in (collector.cert_fingerprint, collector.cert_fingerprint_prev) if fp}


# ---------------------------------------------------------------- Sperrliste (CRL)
def _ca_from_row(row: Certificate, box: SecretBox) -> pki.Issued | None:
    secret = box.decrypt(row.key_enc) if row.key_enc else None
    if not secret or "pem" not in secret:
        return None
    return pki.Issued(pki.load_cert(row.cert_pem), pki.load_key(secret["pem"]))


def crl_bundle(session: Session, box: SecretBox) -> str:
    """Sperrlisten aller vertrauten CAs (PEM, aneinandergehängt) – je CA mit den von ihr
    ausgestellten, gesperrten Zertifikaten."""
    revoked = list(
        session.scalars(select(Certificate).where(Certificate.status == "revoked", Certificate.kind != "ca"))
    )
    parts = []
    for ca_row in trusted_cas(session):
        ca = _ca_from_row(ca_row, box)
        if ca is None:
            continue
        own = [
            (int(r.serial, 16), _aware(r.revoked_at or r.created_at))
            for r in revoked
            if pki.issued_by(pki.load_cert(r.cert_pem), ca.cert)
        ]
        parts.append(pki.crl_pem(pki.build_crl(ca, own)))
    return "".join(parts)
