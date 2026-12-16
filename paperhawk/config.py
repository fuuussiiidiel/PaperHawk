"""Konfiguration aus config.yaml + Umgebungsvariablen.

Reihenfolge (spätere gewinnt): Standardwerte -> config.yaml -> Umgebungsvariablen -> CLI-Optionen.
Zugangsdaten gehören NIE ins Repository – nur in config.yaml (git-ignoriert) oder in die Umgebung.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from paperhawk.legacy import env_with_fallback
from paperhawk.snmp.credentials import SnmpCredentials, SnmpOptions, SnmpV2c, SnmpV3

PACKAGE_DIR = Path(__file__).resolve().parent


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SnmpV3Config(_Strict):
    user: str
    auth_protocol: Literal["MD5", "SHA", "SHA224", "SHA256", "SHA384", "SHA512"] = "SHA256"
    auth_password: SecretStr | None = None
    priv_protocol: Literal["DES", "3DES", "AES", "AES192", "AES256"] = "AES"
    priv_password: SecretStr | None = None


class SnmpConfig(_Strict):
    version: Literal["2c", "3"] = "2c"
    community: SecretStr = SecretStr("public")
    port: int = Field(161, ge=1, le=65535)
    timeout: float = Field(2.0, gt=0)
    retries: int = Field(1, ge=0, le=10)
    v3: SnmpV3Config | None = None

    def credentials(self, community: str | None = None) -> SnmpCredentials:
        if self.version == "3":
            if self.v3 is None:
                raise ValueError("snmp.version ist 3, aber snmp.v3 fehlt in der Konfiguration")
            return SnmpV3(
                user=self.v3.user,
                auth_protocol=self.v3.auth_protocol,
                auth_password=self.v3.auth_password,
                priv_protocol=self.v3.priv_protocol,
                priv_password=self.v3.priv_password,
            )
        return SnmpV2c(community=SecretStr(community) if community else self.community)

    def options(self, **overrides: object) -> SnmpOptions:
        values = {"port": self.port, "timeout": self.timeout, "retries": self.retries}
        values.update({k: v for k, v in overrides.items() if v is not None})
        return SnmpOptions(**values)


class ProfilesConfig(_Strict):
    builtin_dir: Path | None = None
    custom_dir: Path = Path("profiles/custom")


class WebConfig(_Strict):
    host: str = "0.0.0.0"
    port: int = Field(8089, ge=1, le=65535)
    # HTTPS mit Zertifikat der eigenen CA (System → Zertifikate):
    # Sammler-Port – erbittet ein Client-Zertifikat (mTLS), Browser fragen dort nach einem Zertifikat
    https_port: int = Field(8443, ge=1, le=65535)
    # Browser-Port – gleiche Oberfläche, aber ohne Frage nach einem Client-Zertifikat
    browser_https_port: int = Field(8444, ge=1, le=65535)
    session_hours: int = Field(12, ge=1, le=24 * 30)
    # nur aktivieren, wenn PaperHawk per HTTPS (z. B. hinter einem Reverse-Proxy) läuft
    secure_cookies: bool = False
    # Server-Prozesse: 0 = automatisch (Prozessorkerne, höchstens 4)
    workers: int = Field(0, ge=0, le=32)

    def worker_count(self) -> int:
        import os

        return self.workers or max(1, min(4, os.cpu_count() or 1))


class PollerConfig(_Strict):
    enabled: bool = True
    interval_seconds: int = Field(300, ge=30, le=86400)  # alle 5 Minuten
    concurrency: int = Field(20, ge=1, le=200)  # gleichzeitige Abfragen
    history_minutes: int = Field(60, ge=5, le=1440)  # Verlauf höchstens so oft speichern
    wake_printers: bool = True  # schlafende Drucker vor der Abfrage aufwecken
    history_detail_days: int = Field(90, ge=0, le=3650)  # danach Verlauf je Tag (0 = alles behalten)


class Settings(_Strict):
    snmp: SnmpConfig = Field(default_factory=SnmpConfig)
    web: WebConfig = Field(default_factory=WebConfig)
    poller: PollerConfig = Field(default_factory=PollerConfig)
    profiles: ProfilesConfig = Field(default_factory=ProfilesConfig)
    data_dir: Path = Path("data")
    recordings_dir: Path = Path("recordings")
    # PostgreSQL, z. B. postgresql+psycopg://paperhawk:…@db:5432/paperhawk (Docker: aus .env);
    database_url: str | None = Field(default=None, repr=False)
    config_file: Path | None = Field(default=None, exclude=True)

    @property
    def builtin_profiles_dir(self) -> Path:
        """Mitgelieferte Profile: Konfiguration -> Repository-Checkout -> Docker-Image."""
        if self.profiles.builtin_dir:
            return self.profiles.builtin_dir
        for candidate in (PACKAGE_DIR.parent / "profiles", Path("/app/profiles")):
            if candidate.is_dir():
                return candidate
        return PACKAGE_DIR.parent / "profiles"


_ENV_MAP = {
    "PAPERHAWK_SNMP_COMMUNITY": ("snmp", "community"),
    "PAPERHAWK_SNMP_VERSION": ("snmp", "version"),
    "PAPERHAWK_PROFILES_BUILTIN_DIR": ("profiles", "builtin_dir"),
    "PAPERHAWK_PROFILES_CUSTOM_DIR": ("profiles", "custom_dir"),
    "PAPERHAWK_DATA_DIR": ("data_dir",),
    "PAPERHAWK_RECORDINGS_DIR": ("recordings_dir",),
    "PAPERHAWK_WEB_PORT": ("web", "port"),
    "PAPERHAWK_WEB_WORKERS": ("web", "workers"),
    "PAPERHAWK_DATABASE_URL": ("database_url",),
}
_ENV_V3 = {
    "PAPERHAWK_SNMP_USER": "user",
    "PAPERHAWK_SNMP_AUTH_PASSWORD": "auth_password",
    "PAPERHAWK_SNMP_PRIV_PASSWORD": "priv_password",
}


def _set(data: dict, path: tuple[str, ...], value: object) -> None:
    for key in path[:-1]:
        if not isinstance(data.get(key), dict):
            data[key] = {}
        data = data[key]
    data[path[-1]] = value


def load_settings(path: str | Path | None = None, env: dict[str, str] | None = None) -> Settings:
    env = env_with_fallback(dict(os.environ) if env is None else env)
    config_path = Path(path) if path else Path(env.get("PAPERHAWK_CONFIG", "config.yaml"))
    data: dict = {}
    if config_path.is_file():
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if not isinstance(loaded, dict):
            raise ValueError(f"{config_path}: Konfiguration muss ein YAML-Objekt sein")
        data = loaded
    elif path:
        raise FileNotFoundError(f"Konfigurationsdatei nicht gefunden: {config_path}")

    for var, target in _ENV_MAP.items():
        if env.get(var):
            _set(data, target, env[var])
    for var, field in _ENV_V3.items():
        if env.get(var):
            _set(data, ("snmp", "v3", field), env[var])

    settings = Settings.model_validate(data)
    # relative Pfade beziehen sich auf den Ordner der Konfigurationsdatei
    base = config_path.resolve().parent if config_path.is_file() else Path.cwd()
    settings.config_file = config_path.resolve() if config_path.is_file() else None
    settings.data_dir = _absolute(base, settings.data_dir)
    settings.recordings_dir = _absolute(base, settings.recordings_dir)
    settings.profiles.custom_dir = _absolute(base, settings.profiles.custom_dir)
    if settings.profiles.builtin_dir:
        settings.profiles.builtin_dir = _absolute(base, settings.profiles.builtin_dir)
    return settings


def _absolute(base: Path, value: Path) -> Path:
    return value if value.is_absolute() else (base / value).resolve()
