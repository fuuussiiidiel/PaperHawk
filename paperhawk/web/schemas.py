"""Datenmodelle der REST-API."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from paperhawk.db.models import Role

# Zeitpunkte sind immer UTC (auch ohne Zeitzonenangabe) und werden so ausgegeben
Utc = Annotated[datetime, AfterValidator(lambda v: v if v.tzinfo else v.replace(tzinfo=UTC))]

USERNAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{1,63}$"
# bewusst einfach: interne Domains wie "verwaltung.local" müssen erlaubt sein
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+$"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _lower(value: str) -> str:
    return value.strip().lower()


def _email(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


class CustomerRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class CollectorRef(BaseModel):
    id: int
    name: str
    status: str  # pending | active | revoked
    online: bool


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    display_name: str
    email: str | None
    role: Role
    all_customers: bool = False
    customers: list[CustomerRef] = []
    auth_source: str
    is_active: bool
    created_at: Utc
    last_login_at: Utc | None
    two_factor: bool = False  # Zwei-Faktor-Anmeldung eingerichtet
    two_factor_required: bool = False  # laut Richtlinie Pflicht


class SetupStatus(BaseModel):
    needs_setup: bool
    version: str


class SetupRequest(_Model):
    username: str = Field(pattern=USERNAME_PATTERN)
    display_name: str = Field("", max_length=128)
    password: str = Field(max_length=256)

    _norm = field_validator("username")(_lower)


class LoginRequest(_Model):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


class PasswordChange(_Model):
    current_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


class UserCreate(_Model):
    username: str = Field(pattern=USERNAME_PATTERN)
    display_name: str = Field("", max_length=128)
    email: str | None = Field(None, max_length=255, pattern=EMAIL_PATTERN)
    role: Role = Role.VIEWER
    all_customers: bool = False
    customer_ids: list[int] = Field(default_factory=list, max_length=500)
    password: str = Field(max_length=256)

    _norm = field_validator("username")(_lower)
    _mail = field_validator("email", mode="before")(_email)


class UserUpdate(_Model):
    display_name: str | None = Field(None, max_length=128)
    email: str | None = Field(None, max_length=255, pattern=EMAIL_PATTERN)
    role: Role | None = None
    all_customers: bool | None = None
    customer_ids: list[int] | None = Field(None, max_length=500)
    is_active: bool | None = None
    password: str | None = Field(None, max_length=256)

    _mail = field_validator("email", mode="before")(_email)


class ProfileErrorOut(BaseModel):
    source: str
    message: str
    profile_id: str | None


class SystemInfo(BaseModel):
    version: str
    ca_days_left: int | None = None  # nur für Oberadmins: Restlaufzeit der eigenen CA
    ca_rotation: str | None = None  # none | prepared | switched
    profiles: int
    profile_errors: list[ProfileErrorOut]
    users: int
    poll_interval_seconds: int
    last_cycle_at: Utc | None
    database: str = ""  # z. B. „PostgreSQL 17.6“


# ---------------------------------------------------------------- Drucker
HOST_PATTERN = (
    r"^(\d{1,3}(\.\d{1,3}){3}|[0-9A-Fa-f:]+:[0-9A-Fa-f:]*"
    r"|[A-Za-z0-9]([A-Za-z0-9-]{0,62}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,62}[A-Za-z0-9])?)*)$"
)


class SupplyOut(BaseModel):
    index: str
    description: str | None = None
    type: str | None = None
    kind: str | None = None  # Verbrauchsmaterial / Auffangbehälter
    color: str | None = None
    percent: int | None = None
    state: str = "unknown"
    level: int | None = None
    max_capacity: int | None = None


class SiteRef(BaseModel):
    id: int
    city: str
    building: str
    label: str


class PrinterSummary(BaseModel):
    id: int
    host: str
    name: str
    display_name: str
    location: str  # zusammengesetzt: Ort, Gebäude · Etage · Raum
    site: SiteRef | None = None
    customer: CustomerRef | None = None
    collector: CollectorRef | None = None  # Abfrage über diesen Sammler (sonst direkt vom Server)
    floor: str = ""
    room: str = ""
    user_name: str = ""
    enabled: bool
    state: str
    reachable: bool | None
    last_poll_at: Utc | None
    last_success_at: Utc | None
    profile_id: str | None
    profile_name: str | None
    model: str | None
    serial: str | None
    mac: str | None
    firmware: str | None
    sys_name: str | None
    sys_location: str | None
    page_count: int | None
    page_count_mono: int | None = None  # nur wenn der Drucker getrennt zählt (Farbdrucker)
    page_count_color: int | None = None
    supplies: list[SupplyOut]
    errors: list[str]
    state_reasons: list[str]
    web_ui_url: str | None
    firmware_target: str | None = None
    firmware_status: str = "no_reference"


class MetricOut(BaseModel):
    key: str
    label: str
    value: Any = None
    unit: str | None = None
    error: str | None = None


class PrinterDetail(PrinterSummary):
    notes: str
    snmp_access: AccessInfo | None = None
    web_access: AccessInfo | None = None
    snmp_port: int | None = None  # eigener Port am Drucker (None = Standard)
    snmp_port_effective: int = 161
    web_ui_address: str | None = None  # eigene Einstellung (None = automatisch)
    low_supply_percent: int | None = None  # eigene Warnschwelle (None = Kunde/global)
    low_supply_effective: int = 15
    low_supply_source: str = "global"  # printer | customer | global
    security_policy_id: int | None = None  # eigene Sicherheitsrichtlinie (None = vom Standort/global)
    profile_override: str | None
    profile_chain: list[str]
    sys_descr: str | None
    sys_object_id: str | None
    duration_ms: int | None
    poll_messages: list[str]
    metrics: list[MetricOut]
    created_at: Utc


WEB_UI_ADDRESS_PATTERN = r"^(https?|https?://[^\s]+)$"


def _web_ui_address(value: object) -> object:
    """Leer = automatisch; „HTTPS“ -> "https"; Adresse ohne Schema bekommt https://."""
    if not isinstance(value, str):
        return value
    value = value.strip()
    if not value:
        return None
    if value.lower() in ("http", "https"):
        return value.lower()
    if "://" not in value:
        value = "https://" + value
    return value


class PrinterCreate(_Model):
    host: str = Field(max_length=255, pattern=HOST_PATTERN)
    name: str = Field("", max_length=128)
    site_id: int  # Standort (Ort + Gebäude) ist Pflicht
    floor: str = Field("", max_length=64)
    room: str = Field("", max_length=128)
    user_name: str = Field("", max_length=128)
    notes: str = Field("", max_length=5000)
    enabled: bool = True
    snmp_override: SnmpSecretIn | None = None
    web_override: WebSecretIn | None = None
    snmp_port: int | None = Field(None, ge=1, le=65535)  # leer = Standard aus den Einstellungen
    low_supply_percent: int | None = Field(None, ge=1, le=50)  # leer = Vorgabe von Kunde/global
    collector_id: int | None = None  # leer = direkt vom Server
    web_ui_address: str | None = Field(None, max_length=255, pattern=WEB_UI_ADDRESS_PATTERN)

    _strip = field_validator("host", mode="before")(lambda v: v.strip() if isinstance(v, str) else v)
    _web = field_validator("web_ui_address", mode="before")(_web_ui_address)


class PrinterUpdate(_Model):
    host: str | None = Field(None, max_length=255, pattern=HOST_PATTERN)
    name: str | None = Field(None, max_length=128)
    site_id: int | None = None
    floor: str | None = Field(None, max_length=64)
    room: str | None = Field(None, max_length=128)
    user_name: str | None = Field(None, max_length=128)
    notes: str | None = Field(None, max_length=5000)
    # fehlt = unverändert, null = entfernen, Objekt = setzen (leere Kennwörter = bisherige behalten)
    snmp_override: SnmpSecretIn | None = None
    web_override: WebSecretIn | None = None
    snmp_port: int | None = Field(None, ge=1, le=65535)  # leer = Standard aus den Einstellungen
    low_supply_percent: int | None = Field(None, ge=1, le=50)  # null = Vorgabe von Kunde/global
    collector_id: int | None = None  # fehlt = unverändert, null = direkt vom Server
    enabled: bool | None = None
    profile_override: str | None = Field(None, max_length=64)
    web_ui_address: str | None = Field(
        None, max_length=255, pattern=WEB_UI_ADDRESS_PATTERN
    )  # null = automatisch

    _strip = field_validator("host", mode="before")(lambda v: v.strip() if isinstance(v, str) else v)
    _web = field_validator("web_ui_address", mode="before")(_web_ui_address)


class SnapshotOut(BaseModel):
    taken_at: Utc
    state: str
    page_count: int | None
    page_count_mono: int | None = None
    page_count_color: int | None = None
    supplies: list[dict[str, Any]] | None


class HistoryOut(BaseModel):
    start: Utc
    end: Utc
    points: list[SnapshotOut]
    total: int  # Einträge im Zeitraum vor dem Ausdünnen


# ---------------------------------------------------------------- Firmware
class FirmwareTargetIn(_Model):
    model: str = Field(min_length=1, max_length=255)
    vendor: str = Field("", max_length=128)
    version: str = Field(min_length=1, max_length=128)
    released_on: date | None = None
    compare: Literal["natural", "exact"] = "natural"
    notes: str = Field("", max_length=5000)

    _strip = field_validator("model", "version", mode="before")(
        lambda v: v.strip() if isinstance(v, str) else v
    )


class FirmwareTargetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    model: str
    vendor: str
    version: str
    released_on: date | None
    compare: str
    notes: str
    file_name: str | None
    file_size: int | None
    file_sha256: str | None
    updated_at: Utc
    updated_by: str


class InstalledVersion(BaseModel):
    version: str | None
    count: int
    status: str


class FirmwareModelOut(BaseModel):
    model: str
    vendor: str
    printers: int
    installed: list[InstalledVersion]
    target: FirmwareTargetOut | None
    counts: dict[str, int]


# ---------------------------------------------------------------- Standorte
def _strip(value: Any) -> Any:
    return value.strip() if isinstance(value, str) else value


class SiteIn(_Model):
    customer_id: int | None = None  # leer = einziger verwaltbarer Kunde
    city: str = Field(min_length=1, max_length=128)  # Ort (Pflicht)
    building: str = Field(min_length=1, max_length=128)  # Gebäude (Pflicht)
    notes: str = Field("", max_length=2000)

    _s = field_validator("city", "building", "notes", mode="before")(_strip)


class SiteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_id: int
    customer_name: str = ""
    city: str
    building: str
    label: str
    notes: str
    printers: int = 0
    credentials: int = 0
    security_policy_id: int | None = None


# ---------------------------------------------------------------- Zugangsdaten
class SnmpSecretIn(_Model):
    version: Literal["1", "2c", "3"] = "2c"
    community: str | None = Field(None, max_length=128)
    user: str | None = Field(None, max_length=64)
    auth_protocol: Literal["MD5", "SHA", "SHA224", "SHA256", "SHA384", "SHA512"] | None = None
    auth_password: str | None = Field(None, max_length=128)
    priv_protocol: Literal["DES", "3DES", "AES", "AES192", "AES256"] | None = None
    priv_password: str | None = Field(None, max_length=128)
    context: str | None = Field(None, max_length=64)


class WebSecretIn(_Model):
    username: str = Field("", max_length=128)
    password: str | None = Field(None, max_length=256)


class CredentialIn(_Model):
    kind: Literal["snmp", "web"]
    customer_id: int | None = None  # leer und kein Standort = gemeinsam für alle Kunden (Oberadmin)
    site_id: int | None = None
    vendor: str | None = Field(None, max_length=64)
    model: str | None = Field(None, max_length=255)
    snmp: SnmpSecretIn | None = None
    web: WebSecretIn | None = None
    notes: str = Field("", max_length=2000)

    _s = field_validator("vendor", "model", mode="before")(
        lambda v: (v.strip() or None) if isinstance(v, str) else v
    )


class CredentialOut(BaseModel):
    id: int
    kind: str
    customer_id: int | None = None
    customer_name: str | None = None
    editable: bool = True
    site_id: int | None
    site_label: str | None
    vendor: str | None
    model: str | None
    scope: str
    summary: str
    notes: str
    updated_at: Utc
    # nicht geheime Felder zum Bearbeiten (Kennwörter/Communities nie)
    snmp_version: str | None = None
    snmp_user: str | None = None
    snmp_auth_protocol: str | None = None
    snmp_priv_protocol: str | None = None
    snmp_context: str | None = None
    web_username: str | None = None
    printers: int = 0  # Drucker, für die diese Regel gerade gilt


class AccessInfo(BaseModel):
    source: str  # printer | rule | config | none
    label: str
    summary: str
    # nicht geheime Felder der Angabe am Drucker (zum Bearbeiten)
    version: str | None = None
    user: str | None = None
    auth_protocol: str | None = None
    priv_protocol: str | None = None
    context: str | None = None
    username: str | None = None
