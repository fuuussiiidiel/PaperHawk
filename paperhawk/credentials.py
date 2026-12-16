"""Zugangsdaten (SNMP und Weboberfläche der Drucker) mit Geltungsbereichen.

Auswahl für einen Drucker:
  1. Angabe direkt am Drucker (überschreibt alles)
  2. die spezifischste passende Regel: Standort vor Kunde vor Modell vor Hersteller
     (Standort+Modell > Standort+Hersteller > Standort > Kunde+Modell > Kunde+Hersteller > Kunde
      > Modell > Hersteller > global)
  3. SNMP zusätzlich: Werte aus config.yaml (nur als letzte Rückfallebene)
Geheimnisse liegen verschlüsselt in der Datenbank (siehe paperhawk/secrets.py).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field, SecretStr, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from paperhawk.config import Settings
from paperhawk.db.models import CredentialKind, CredentialRule, Printer
from paperhawk.profiles import ProfileRegistry
from paperhawk.secrets import SecretBox
from paperhawk.snmp.credentials import SnmpCredentials, SnmpV1, SnmpV2c, SnmpV3

AuthProtocol = Literal["MD5", "SHA", "SHA224", "SHA256", "SHA384", "SHA512"]
PrivProtocol = Literal["DES", "3DES", "AES", "AES192", "AES256"]

# Anzeige wie in den Drucker-Oberflächen
PROTOCOL_LABEL = {
    "SHA": "SHA-1",
    "SHA224": "SHA-224",
    "SHA256": "SHA-256",
    "SHA384": "SHA-384",
    "SHA512": "SHA-512",
    "AES": "AES-128",
    "AES192": "AES-192",
    "AES256": "AES-256",
}


class SnmpSecret(BaseModel):
    version: Literal["1", "2c", "3"] = "2c"
    community: str | None = Field(None, max_length=128)
    user: str | None = Field(None, max_length=64)
    auth_protocol: AuthProtocol | None = None
    auth_password: str | None = Field(None, max_length=128)
    priv_protocol: PrivProtocol | None = None
    priv_password: str | None = Field(None, max_length=128)
    context: str | None = Field(None, max_length=64)  # SNMPv3-Kontextname, z. B. "Jetdirect" bei HP

    @model_validator(mode="after")
    def _check(self) -> SnmpSecret:
        if self.version in ("1", "2c"):
            if not self.community:
                raise ValueError("Für SNMP v1/v2c ist eine Community nötig.")
            self.user = self.auth_protocol = self.auth_password = None
            self.priv_protocol = self.priv_password = self.context = None
        else:
            if not self.user:
                raise ValueError("Für SNMPv3 ist ein Benutzername nötig.")
            if self.auth_password and len(self.auth_password) < 8:
                raise ValueError("SNMPv3-Kennwörter brauchen mindestens 8 Zeichen.")
            if self.priv_password and len(self.priv_password) < 8:
                raise ValueError("SNMPv3-Kennwörter brauchen mindestens 8 Zeichen.")
            if self.priv_password and not self.auth_password:
                raise ValueError("Verschlüsselung (priv) setzt Authentifizierung (auth) voraus.")
            self.community = None
        return self

    def summary(self) -> str:
        if self.version != "3":
            return f"SNMPv{self.version}"
        level = "authPriv" if self.priv_password else "authNoPriv" if self.auth_password else "noAuthNoPriv"
        detail = "/".join(
            PROTOCOL_LABEL.get(p, p)
            for p in (self.auth_protocol, self.priv_protocol if self.priv_password else None)
            if p and level != "noAuthNoPriv"
        )
        text = f"SNMPv3 · {self.user} · {level}" + (f" ({detail})" if detail else "")
        return text + (f" · Kontext {self.context}" if self.context else "")

    def credentials(self) -> SnmpCredentials:
        if self.version == "1":
            return SnmpV1(community=SecretStr(self.community or ""))
        if self.version == "2c":
            return SnmpV2c(community=SecretStr(self.community or ""))
        return SnmpV3(
            user=self.user or "",
            auth_protocol=self.auth_protocol or "SHA256",
            auth_password=SecretStr(self.auth_password) if self.auth_password else None,
            priv_protocol=self.priv_protocol or "AES",
            priv_password=SecretStr(self.priv_password) if self.priv_password else None,
            context=self.context or "",
        )

    def merged(self, previous: dict[str, Any] | None) -> SnmpSecret:
        """Leere Kennwortfelder übernehmen den bisherigen Wert (Oberfläche zeigt Geheimnisse nie)."""
        if not previous or previous.get("version") != self.version:
            return self
        data = self.model_dump()
        for key in ("community", "auth_password", "priv_password"):
            if not data.get(key) and previous.get(key):
                data[key] = previous[key]
        return SnmpSecret.model_validate(data)


class WebSecret(BaseModel):
    username: str = Field("", max_length=128)
    password: str | None = Field(None, max_length=256)

    def summary(self) -> str:
        return f"Benutzer {self.username}" if self.username else "nur Kennwort"

    def merged(self, previous: dict[str, Any] | None) -> WebSecret:
        if previous and not self.password and previous.get("password"):
            return WebSecret(username=self.username, password=previous["password"])
        return self


def parse_secret(kind: str, data: dict[str, Any]) -> SnmpSecret | WebSecret:
    return SnmpSecret.model_validate(data) if kind == CredentialKind.SNMP else WebSecret.model_validate(data)


# ---------------------------------------------------------------- Auswahl
def vendor_of(registry: ProfileRegistry, profile_id: str | None) -> str | None:
    """Herstellerprofil-id (das Profil direkt unter dem Basisprofil), z. B. "hp"."""
    profile = registry.get(profile_id) if profile_id else None
    if profile is None:
        return None
    return profile.chain[-2] if len(profile.chain) >= 2 else None


def printer_vendor(registry: ProfileRegistry, printer: Printer) -> str | None:
    """Hersteller eines Druckers – auch wenn (noch) kein Profil bekannt ist.

    Reihenfolge: erkanntes Profil › gespeicherte Kennung (sysObjectID/sysDescr) › Modellname.
    Wichtig für Zugangsdaten nach Hersteller: Sonst bliebe ein Drucker, der nur mit diesen
    Zugangsdaten antwortet, ohne Profil und bekäme sie nie (Henne-Ei-Problem).
    """
    vendor = vendor_of(registry, printer.profile_override) or vendor_of(registry, printer.profile_id)
    if vendor:
        return vendor
    last = printer.last_result or {}
    present = set(last.get("present") or [])
    candidates = [(last.get("sys_object_id"), last.get("sys_descr")), (None, printer.model)]
    for sys_object_id, sys_descr in candidates:
        if not sys_object_id and not sys_descr and not present:
            continue
        detected = registry.detect(sys_object_id, sys_descr, present)
        vendor = vendor_of(registry, detected.id) if detected else None
        if vendor:
            return vendor
    return None


def specificity(rule: CredentialRule) -> tuple[int, int, int, int]:
    return (
        rule.site_id is not None,
        rule.customer_id is not None,
        rule.model is not None,
        rule.vendor is not None,
    )


def scope_label(rule: CredentialRule) -> str:
    parts = []
    if rule.customer is not None and rule.site is None:
        parts.append(f"Kunde {rule.customer.name}")
    if rule.site is not None:
        parts.append(f"Standort {rule.site.label}")
    if rule.vendor:
        parts.append(f"Hersteller {rule.vendor}")
    if rule.model:
        parts.append(f"Modell {rule.model}")
    return " · ".join(parts) or "global"


def matching_rules(
    rules: list[CredentialRule],
    site_id: int | None,
    vendor: str | None,
    model: str | None,
    customer_id: int | None = None,
) -> list[CredentialRule]:
    hits = [
        r
        for r in rules
        if (r.customer_id is None or r.customer_id == customer_id)
        and (r.site_id is None or r.site_id == site_id)
        and (r.vendor is None or r.vendor == vendor)
        and (r.model is None or r.model == model)
    ]
    return sorted(hits, key=specificity, reverse=True)


@dataclass
class Resolved:
    secret: SnmpSecret | WebSecret | None
    source: Literal["printer", "rule", "config", "none"]
    label: str  # Herkunft für die Anzeige
    rule_id: int | None = None


def resolve(
    session: Session,
    box: SecretBox,
    printer: Printer,
    kind: str,
    registry: ProfileRegistry,
    settings: Settings | None = None,
) -> Resolved:
    override = printer.snmp_override if kind == CredentialKind.SNMP else printer.web_override
    if override:
        return Resolved(parse_secret(kind, box.decrypt(override) or {}), "printer", "am Drucker hinterlegt")
    rules = list(session.scalars(select(CredentialRule).where(CredentialRule.kind == kind)))
    hits = matching_rules(
        rules, printer.site_id, printer_vendor(registry, printer), printer.model, printer.customer_id
    )
    if hits:
        rule = hits[0]
        return Resolved(
            parse_secret(kind, box.decrypt(rule.secret) or {}), "rule", scope_label(rule), rule.id
        )
    if kind == CredentialKind.SNMP and settings is not None:
        return Resolved(config_snmp(settings), "config", "config.yaml")
    return Resolved(None, "none", "nicht hinterlegt")


def config_snmp(settings: Settings) -> SnmpSecret:
    snmp = settings.snmp
    if snmp.version == "3" and snmp.v3:
        return SnmpSecret(
            version="3",
            user=snmp.v3.user,
            auth_protocol=snmp.v3.auth_protocol,
            auth_password=snmp.v3.auth_password.get_secret_value() if snmp.v3.auth_password else None,
            priv_protocol=snmp.v3.priv_protocol,
            priv_password=snmp.v3.priv_password.get_secret_value() if snmp.v3.priv_password else None,
        )
    return SnmpSecret(version="2c", community=snmp.community.get_secret_value())


def snmp_candidates(
    session: Session, box: SecretBox, settings: Settings, customer_id: int | None = None
) -> list[SnmpSecret]:
    """Alle unterschiedlichen SNMP-Zugänge – zum Durchprobieren bei neuen Druckern.

    Nur gemeinsame Zugänge und die des eigenen Kunden: Zugangsdaten eines Kunden werden nie
    an Geräte eines anderen Kunden geschickt.
    """
    found: list[SnmpSecret] = []
    stmt = select(CredentialRule).where(
        CredentialRule.kind == CredentialKind.SNMP,
        (CredentialRule.customer_id.is_(None)) | (CredentialRule.customer_id == customer_id),
    )
    for rule in session.scalars(stmt):
        secret = SnmpSecret.model_validate(box.decrypt(rule.secret) or {})
        if secret not in found:
            found.append(secret)
    fallback = config_snmp(settings)
    if fallback not in found:
        found.append(fallback)
    return found


def seed_global_snmp(session: Session, box: SecretBox, settings: Settings) -> bool:
    """Beim ersten Start: SNMP-Werte aus config.yaml als globale Regel übernehmen."""
    exists = session.scalar(
        select(CredentialRule).where(
            CredentialRule.kind == CredentialKind.SNMP,
            CredentialRule.customer_id.is_(None),
            CredentialRule.site_id.is_(None),
            CredentialRule.vendor.is_(None),
            CredentialRule.model.is_(None),
        )
    )
    if exists:
        return False
    secret = config_snmp(settings)
    session.add(
        CredentialRule(
            kind=CredentialKind.SNMP,
            secret=box.encrypt(secret.model_dump()),
            summary=secret.summary(),
            notes="Beim ersten Start aus config.yaml übernommen.",
        )
    )
    return True
