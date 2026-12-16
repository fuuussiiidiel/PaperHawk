"""Laufzeit-Einstellungen: in der Weboberfläche änderbar, ohne Neustart wirksam.

Startwerte kommen aus config.yaml; in der Weboberfläche geänderte Werte liegen in der
Datenbank (Tabelle app_settings) und haben Vorrang.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from paperhawk.config import PollerConfig, Settings
from paperhawk.db.models import AppSetting, utcnow
from paperhawk.snmp.credentials import SnmpOptions


class RuntimeSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Abfrage
    poll_interval_minutes: int = Field(5, ge=1, le=1440)
    poll_concurrency: int = Field(20, ge=1, le=200)
    history_minutes: int = Field(60, ge=5, le=1440)
    wake_printers: bool = True  # Drucker im Energiesparmodus vor der Abfrage aufwecken
    history_detail_days: int = Field(90, ge=0, le=3650)  # danach ein Verlaufseintrag je Tag; 0 = alle
    # SNMP
    snmp_timeout: float = Field(2.0, ge=0.5, le=30)
    snmp_retries: int = Field(1, ge=0, le=5)
    snmp_port: int = Field(161, ge=1, le=65535)
    # Warnschwellen
    low_supply_percent: int = Field(15, ge=1, le=50)
    # Sicherheitsprüfung
    security_scan_hours: int = Field(24, ge=0, le=168)  # 0 = nur manuell
    security_timeout: float = Field(3.0, ge=0.5, le=30)
    # Drucker-Weboberflächen
    printer_web_https: bool = True  # „Automatisch“ öffnet per HTTPS (sonst wie im Profil, meist HTTP)

    def poller_config(self, enabled: bool = True) -> PollerConfig:
        return PollerConfig(
            enabled=enabled,
            interval_seconds=self.poll_interval_minutes * 60,
            concurrency=self.poll_concurrency,
            history_minutes=self.history_minutes,
            wake_printers=self.wake_printers,
            history_detail_days=self.history_detail_days,
        )

    def snmp_options(self) -> SnmpOptions:
        return SnmpOptions(port=self.snmp_port, timeout=self.snmp_timeout, retries=self.snmp_retries)

    def probe_options(self) -> dict[str, Any]:
        return {"low_supply_percent": self.low_supply_percent}


def defaults(settings: Settings) -> RuntimeSettings:
    """Startwerte aus config.yaml."""
    return RuntimeSettings(
        poll_interval_minutes=max(1, round(settings.poller.interval_seconds / 60)),
        poll_concurrency=settings.poller.concurrency,
        history_minutes=settings.poller.history_minutes,
        wake_printers=settings.poller.wake_printers,
        history_detail_days=settings.poller.history_detail_days,
        snmp_timeout=max(0.5, settings.snmp.timeout),
        snmp_retries=min(5, settings.snmp.retries),
        snmp_port=settings.snmp.port,
    )


def stored(session: Session) -> dict[str, Any]:
    return {row.key: row.value for row in session.scalars(select(AppSetting))}


def load(session: Session, settings: Settings) -> RuntimeSettings:
    """Startwerte + gespeicherte Änderungen. Ungültige gespeicherte Werte werden ignoriert."""
    values = defaults(settings).model_dump()
    for key, value in stored(session).items():
        if key not in values:
            continue
        try:
            RuntimeSettings.model_validate({**values, key: value})
        except ValidationError:
            continue
        values[key] = value
    return RuntimeSettings.model_validate(values)


def save(session: Session, settings: Settings, new: RuntimeSettings, username: str) -> RuntimeSettings:
    """Speichert nur Werte, die von den Startwerten abweichen (Rest folgt config.yaml)."""
    base = defaults(settings).model_dump()
    existing = {row.key: row for row in session.scalars(select(AppSetting))}
    for key, value in new.model_dump().items():
        if value == base[key]:
            if key in existing:
                session.delete(existing[key])
        elif key in existing:
            existing[key].value = value
            existing[key].updated_at = utcnow()
            existing[key].updated_by = username
        else:
            session.add(AppSetting(key=key, value=value, updated_by=username))
    session.flush()
    return load(session, settings)
