"""Ergebnis einer Druckerabfrage."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class MetricResult(BaseModel):
    label: str
    value: Any = None
    raw: Any = None  # Wert vor map/bits (z. B. Statuscode, Bitnummern)
    unit: str | None = None
    error: str | None = None


class ProbeResult(BaseModel):
    host: str
    reachable: bool = True
    access_denied: bool = False  # Gerät antwortet, verweigert aber den Zugriff
    sys_object_id: str | None = None
    sys_descr: str | None = None
    profile_id: str | None = None
    profile_name: str | None = None
    profile_chain: list[str] = Field(default_factory=list)
    present: list[str] = Field(default_factory=list)  # gefundene Erkennungs-OIDs (detect.oid_present)
    metrics: dict[str, MetricResult] = Field(default_factory=dict)
    tables: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    table_labels: dict[str, str] = Field(default_factory=dict)
    web_ui_url: str | None = None
    errors: list[str] = Field(default_factory=list)
    duration_ms: int | None = None
    # Aufwecken (nur bei fehlender SNMP-Antwort): antwortet das Gerät überhaupt im Netz?
    host_alive: bool | None = None
    woken: bool = False  # erst nach dem Aufwecken geantwortet

    def value(self, name: str, default: Any = None) -> Any:
        metric = self.metrics.get(name)
        return default if metric is None or metric.value is None else metric.value

    def raw(self, name: str, default: Any = None) -> Any:
        metric = self.metrics.get(name)
        return default if metric is None or metric.raw is None else metric.raw
