"""SNMP-Zugangsdaten. v3 ist von Anfang an vorgesehen (Ziel: authPriv)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, SecretStr


class SnmpV1(BaseModel):
    version: Literal["1"] = "1"
    community: SecretStr = SecretStr("public")


class SnmpV2c(BaseModel):
    version: Literal["2c"] = "2c"
    community: SecretStr = SecretStr("public")


class SnmpV3(BaseModel):
    version: Literal["3"] = "3"
    user: str
    auth_protocol: Literal["MD5", "SHA", "SHA224", "SHA256", "SHA384", "SHA512"] | None = "SHA256"
    auth_password: SecretStr | None = None
    priv_protocol: Literal["DES", "3DES", "AES", "AES192", "AES256"] | None = "AES"
    priv_password: SecretStr | None = None
    context: str = ""


SnmpCredentials = SnmpV1 | SnmpV2c | SnmpV3


class SnmpOptions(BaseModel):
    """Transport-Optionen für eine Abfrage."""

    port: int = Field(161, ge=1, le=65535)
    timeout: float = Field(2.0, gt=0)
    retries: int = Field(1, ge=0, le=10)
    max_repetitions: int = Field(25, ge=1, le=200)
