"""Pydantic-Schema der YAML-Profile.

Dieselbe Prüfung gilt für mitgelieferte Profile, eigene Profile in profiles/custom/
und (später) Profile, die über das Adminmenü hochgeladen werden.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

OID_PATTERN = re.compile(r"^\.?\d+(\.\d+)+\.?$")
ID_PATTERN = r"^[a-z0-9][a-z0-9._-]*$"

ValueType = Literal["string", "int", "float", "bool", "hex", "mac", "bitmask", "oid"]
Aggregate = Literal["first", "first_nonempty", "sum", "list", "dict"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class ValueSpec(_Strict):
    """Gemeinsame Felder für Einzelwerte und Tabellenspalten."""

    label: str | None = None
    oid: str
    type: ValueType = "string"
    unit: str | None = None
    description: str | None = None
    # Transformationen – Reihenfolge: Typ -> regex -> scale -> map / bits
    regex: str | None = None
    scale: float | None = None
    map: dict[str, Any] | None = None
    bits: dict[int, str] | None = None

    @field_validator("oid")
    @classmethod
    def _check_oid(cls, value: str) -> str:
        if not OID_PATTERN.match(value.strip()):
            raise ValueError(f"ungültige OID '{value}' (erwartet z. B. 1.3.6.1.2.1.1.1.0)")
        return value.strip().strip(".")

    @field_validator("regex")
    @classmethod
    def _check_regex(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                re.compile(value)
            except re.error as exc:
                raise ValueError(f"ungültiger regulärer Ausdruck: {exc}") from exc
        return value

    @field_validator("map", mode="before")
    @classmethod
    def _map_keys_to_str(cls, value: Any) -> Any:
        # YAML liefert Zahlen-Schlüssel als int – intern immer als Text vergleichen.
        if isinstance(value, dict):
            return {str(k): v for k, v in value.items()}
        return value

    @model_validator(mode="after")
    def _check_bits(self) -> ValueSpec:
        if self.bits is not None and self.type != "bitmask":
            raise ValueError("'bits' ist nur bei type: bitmask erlaubt")
        return self


class MetricSpec(ValueSpec):
    """Ein Einzelwert, z. B. Seriennummer oder Firmware."""

    method: Literal["get", "walk"] = "get"
    aggregate: Aggregate = "first"


class ColumnSpec(ValueSpec):
    """Eine Tabellenspalte – wird immer per walk gelesen."""


class TableSpec(_Strict):
    """Tabelle: Spalten werden über den gemeinsamen OID-Index zusammengeführt."""

    label: str | None = None
    columns: dict[str, ColumnSpec | None] = Field(default_factory=dict)


class DetectSpec(_Strict):
    """Erkennung: Treffer, wenn EINE der Bedingungen zutrifft."""

    sysObjectID_prefix: list[str] = Field(default_factory=list)
    sysDescr_contains: list[str] = Field(default_factory=list)
    # Gerät hat Werte unterhalb dieser OID (z. B. Herstellerzweig 1.3.6.1.4.1.1347) – für Geräte,
    # die sysObjectID/sysDescr nicht sinnvoll befüllen. Kostet eine zusätzliche Anfrage.
    oid_present: list[str] = Field(default_factory=list)
    # Rückfallprofil: passt immer, aber mit niedrigster Rangfolge
    fallback: bool = False

    @field_validator("sysObjectID_prefix", "sysDescr_contains", "oid_present", mode="before")
    @classmethod
    def _to_list(cls, value: Any) -> Any:
        if isinstance(value, str):
            return [value]
        return value

    @field_validator("sysObjectID_prefix")
    @classmethod
    def _check_prefixes(cls, value: list[str]) -> list[str]:
        for prefix in value:
            if not OID_PATTERN.match(prefix.strip()):
                raise ValueError(f"ungültiger sysObjectID-Präfix '{prefix}'")
        return [p.strip().strip(".") for p in value]


class WebUiSpec(_Strict):
    url: str | None = None


class ProfileSpec(_Strict):
    """Ein Profil, wie es in der YAML-Datei steht (vor Auflösung der Vererbung)."""

    id: str = Field(pattern=ID_PATTERN)
    name: str
    description: str | None = None
    extends: str | None = None
    priority: int = 0
    enabled: bool = True
    detect: DetectSpec | None = None
    metrics: dict[str, MetricSpec | None] = Field(default_factory=dict)
    tables: dict[str, TableSpec | None] = Field(default_factory=dict)
    web_ui: WebUiSpec | None = None
    plugins: list[str] = Field(default_factory=list)


class Profile(_Strict):
    """Vollständig aufgelöstes Profil (Vererbung angewendet), bereit zur Auswertung."""

    id: str
    name: str
    description: str | None = None
    priority: int = 0
    enabled: bool = True
    detect: DetectSpec | None = None
    metrics: dict[str, MetricSpec] = Field(default_factory=dict)
    tables: dict[str, TableSpec] = Field(default_factory=dict)
    web_ui: WebUiSpec = Field(default_factory=WebUiSpec)
    plugins: list[str] = Field(default_factory=list)
    # Herkunft
    chain: list[str] = Field(default_factory=list)  # [eigene id, parent, grandparent, …]
    source: str | None = None  # Dateipfad
    origin: Literal["builtin", "custom", "inline"] = "inline"
