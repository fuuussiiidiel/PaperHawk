"""Zwei-Faktor-Anmeldung mit TOTP (RFC 6238) – Codes aus Authenticator-Apps.

- Schlüssel verschlüsselt gespeichert (SecretBox), QR-Code wird lokal erzeugt (kein Online-Dienst)
- jeder Code nur einmal (gespeicherter Zeitschritt), Toleranz ±1 Schritt (30 s) für Uhrabweichung
- 10 Wiederherstellungscodes, nur als Argon2-Hash gespeichert, je einmal verwendbar
- Pflicht steuert nur der Oberadmin: je Rolle (global) und je Kunde
"""

from __future__ import annotations

import io
import secrets
import time
from dataclasses import dataclass

import pyotp
import segno
from sqlalchemy import select
from sqlalchemy.orm import Session

from paperhawk.db.models import AppSetting, Customer, Role, User, utcnow
from paperhawk.secrets import SecretBox
from paperhawk.web.security import hash_password, verify_password

ISSUER = "PaperHawk"
POLICY_KEY = "two_factor"
RECOVERY_COUNT = 10
ROLES = (Role.SUPERADMIN, Role.ADMIN, Role.VIEWER)


# ---------------------------------------------------------------- Richtlinie (nur Oberadmin)
def load_policy(session: Session) -> list[str]:
    row = session.get(AppSetting, POLICY_KEY)
    roles = row.value.get("roles", []) if row and isinstance(row.value, dict) else []
    return [r for r in roles if r in [str(x) for x in ROLES]]


def save_policy(session: Session, roles: list[str], user: str) -> None:
    row = session.get(AppSetting, POLICY_KEY)
    if row is None:
        row = AppSetting(key=POLICY_KEY, value={})
        session.add(row)
    row.value, row.updated_by, row.updated_at = {"roles": sorted(set(roles))}, user, utcnow()


def required_for(session: Session, user: User) -> bool:
    """Pflicht für diesen Benutzer? Rolle (global) oder ein zugeordneter Kunde mit Pflicht."""
    if str(user.role) in load_policy(session):
        return True
    if user.is_superadmin:
        return False  # Oberadmins: nur über die Rollen-Einstellung
    if user.all_customers:
        return bool(session.scalar(select(Customer.id).where(Customer.require_2fa.is_(True)).limit(1)))
    return any(c.require_2fa for c in user.customers)


def mark_required(session: Session, user: User) -> User:
    user.two_factor_required = required_for(session, user)
    return user


# ---------------------------------------------------------------- Einrichtung
@dataclass
class Enrollment:
    secret: str
    uri: str
    qr_svg: str


def start_enrollment(user: User, box: SecretBox) -> Enrollment:
    secret = pyotp.random_base32()  # 160 Bit
    user.totp_pending_enc = box.encrypt({"secret": secret})
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.username, issuer_name=ISSUER)
    buffer = io.BytesIO()
    # eigenständiges SVG (mit Namensraum) – die Oberfläche zeigt es als Bild an
    segno.make(uri, error="m").save(
        buffer, kind="svg", scale=5, border=2, dark="#111827", light="#ffffff", xmldecl=False, svgns=True
    )
    return Enrollment(secret, uri, buffer.getvalue().decode())


def _secret(enc: str | None, box: SecretBox) -> str | None:
    data = box.decrypt(enc) if enc else None
    return data.get("secret") if isinstance(data, dict) else None


def _match_step(secret: str, code: str, now: float | None = None) -> int | None:
    """Zeitschritt, zu dem der Code passt (±1 Schritt), sonst None."""
    code = "".join(ch for ch in code if ch.isdigit())
    if len(code) != 6:
        return None
    totp = pyotp.TOTP(secret)
    now = time.time() if now is None else now
    step = int(now // 30)
    for candidate in (step - 1, step, step + 1):
        if secrets.compare_digest(totp.at(candidate * 30), code):
            return candidate
    return None


def activate(user: User, box: SecretBox, code: str) -> list[str] | None:
    """Einrichtung mit einem gültigen Code abschließen. Liefert die Wiederherstellungscodes (einmalig)."""
    secret = _secret(user.totp_pending_enc, box)
    step = _match_step(secret, code) if secret else None
    if step is None:
        return None
    user.totp_secret_enc, user.totp_pending_enc = user.totp_pending_enc, None
    user.totp_enabled_at, user.totp_last_step = utcnow(), step
    return new_recovery_codes(user)


def new_recovery_codes(user: User) -> list[str]:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    codes = [
        "".join(secrets.choice(alphabet) for _ in range(4))
        + "-"
        + "".join(secrets.choice(alphabet) for _ in range(4))
        for _ in range(RECOVERY_COUNT)
    ]
    user.recovery_codes = [hash_password(c) for c in codes]
    return codes


def disable(user: User) -> None:
    user.totp_secret_enc = user.totp_pending_enc = None
    user.totp_enabled_at = user.totp_last_step = None
    user.recovery_codes = []


# ---------------------------------------------------------------- Prüfung bei der Anmeldung
def verify(user: User, box: SecretBox, code: str) -> str | None:
    """Code oder Wiederherstellungscode prüfen. Rückgabe: "totp" | "recovery" | None."""
    secret = _secret(user.totp_secret_enc, box)
    if secret:
        step = _match_step(secret, code)
        if step is not None and step > (user.totp_last_step or -1):  # jeder Code nur einmal
            user.totp_last_step = step
            return "totp"
    cleaned = code.strip().lower()
    if len(cleaned) == 9 and "-" in cleaned:
        for i, hashed in enumerate(user.recovery_codes or []):
            if verify_password(hashed, cleaned):
                user.recovery_codes = [h for j, h in enumerate(user.recovery_codes) if j != i]
                return "recovery"
    return None
