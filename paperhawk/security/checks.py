"""Prüfarten für Sicherheitsrichtlinien.

Alle Prüfungen sind rein lesend: Verbindungsversuche (TCP), ein HTTP-GET, ein TLS-Handshake
oder eine SNMP-GET-Anfrage. Am Drucker wird nichts verändert. Neue Prüfarten: Klasse von
`Check` ableiten und mit `@register` eintragen.
"""

from __future__ import annotations

import asyncio
import re
import ssl
import warnings
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from paperhawk.snmp.client import PysnmpClient
from paperhawk.snmp.credentials import SnmpOptions, SnmpV1, SnmpV2c
from paperhawk.snmp.source import SnmpError, SnmpTimeout

Status = Literal["pass", "fail", "unknown"]


@dataclass
class CheckResult:
    status: Status
    detail: str


@dataclass
class CheckContext:
    host: str
    timeout: float = 3.0
    snmp_port: int = 161
    firmware_status: str | None = None
    firmware: str | None = None
    firmware_target: str | None = None
    snmp_summary: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


class NoParams(BaseModel):
    pass


class PortParams(BaseModel):
    port: int = Field(ge=1, le=65535)
    service: str = Field("", max_length=64)  # z. B. "FTP" – nur für die Anzeige


class TlsParams(BaseModel):
    port: int = Field(443, ge=1, le=65535)


class HttpParams(BaseModel):
    port: int = Field(80, ge=1, le=65535)


class CommunityParams(BaseModel):
    community: str = Field("public", min_length=1, max_length=128)


class Check:
    id: ClassVar[str]
    label: ClassVar[str]
    description: ClassVar[str]
    params_model: ClassVar[type[BaseModel]] = NoParams

    async def run(self, ctx: CheckContext, params: BaseModel) -> CheckResult:
        raise NotImplementedError

    def title(self, params: BaseModel) -> str:
        return self.label


REGISTRY: dict[str, Check] = {}


def register(cls: type[Check]) -> type[Check]:
    REGISTRY[cls.id] = cls()
    return cls


TcpState = Literal["open", "refused", "timeout", "unreachable", "dns"]


async def tcp_state(host: str, port: int, timeout: float) -> TcpState:
    """Wie reagiert der Port? open = angenommen, refused = abgelehnt (Dienst aus), timeout = keine
    Antwort (Firewall, Netz, Drucker zu langsam), unreachable = Netz/Host nicht erreichbar,
    dns = Name nicht auflösbar."""
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except TimeoutError:
        return "timeout"
    except ConnectionRefusedError:
        return "refused"
    except OSError as exc:
        if getattr(exc, "errno", None) in (-2, -3, -5):  # DNS
            return "dns"
        return "unreachable"
    writer.close()
    try:
        await writer.wait_closed()
    except Exception:  # pragma: no cover
        pass
    return "open"


async def tcp_open(host: str, port: int, timeout: float) -> bool | None:
    """True = Verbindung angenommen, False = abgelehnt/keine Antwort, None = Host nicht auflösbar."""
    state = await tcp_state(host, port, timeout)
    return None if state == "dns" else state == "open"


def _why(state: TcpState, timeout: float) -> str:
    """Grund, warum ein Port nicht erreichbar ist – hilft bei der Fehlersuche."""
    return {
        "refused": "Verbindung abgelehnt – Dienst am Gerät aus",
        "timeout": f"keine Antwort in {timeout:g} s – Firewall/Netz dazwischen oder Gerät zu langsam",
        "unreachable": "Gerät bzw. Netz nicht erreichbar",
    }.get(state, state)


def _service(params: PortParams) -> str:
    return f"{params.service} (Port {params.port})" if params.service else f"Port {params.port}"


@register
class PortClosed(Check):
    id = "port_closed"
    label = "Dienst abgeschaltet"
    description = "Der TCP-Port darf nicht erreichbar sein (z. B. FTP 21, Telnet 23, RAW 9100)."
    params_model = PortParams

    def title(self, params: PortParams) -> str:  # type: ignore[override]
        return f"{_service(params)} aus"

    async def run(self, ctx: CheckContext, params: PortParams) -> CheckResult:  # type: ignore[override]
        state = await tcp_open(ctx.host, params.port, ctx.timeout)
        if state is None:
            return CheckResult("unknown", "Adresse nicht auflösbar")
        if state:
            return CheckResult("fail", f"{_service(params)} ist erreichbar")
        return CheckResult("pass", f"{_service(params)} ist nicht erreichbar")


@register
class PortOpen(Check):
    id = "port_open"
    label = "Dienst verfügbar"
    description = "Der TCP-Port muss erreichbar sein (z. B. HTTPS 443)."
    params_model = PortParams

    def title(self, params: PortParams) -> str:  # type: ignore[override]
        return f"{_service(params)} an"

    async def run(self, ctx: CheckContext, params: PortParams) -> CheckResult:  # type: ignore[override]
        state = await tcp_state(ctx.host, params.port, ctx.timeout)
        if state == "dns":
            return CheckResult("unknown", "Adresse nicht auflösbar")
        if state == "open":
            return CheckResult("pass", f"{_service(params)} ist erreichbar")
        return CheckResult("fail", f"{_service(params)} ist nicht erreichbar ({_why(state, ctx.timeout)})")


@register
class HttpRedirectsToHttps(Check):
    id = "http_to_https"
    label = "HTTP aus oder Umleitung auf HTTPS"
    description = "Unverschlüsseltes HTTP ist abgeschaltet oder leitet sofort auf HTTPS um."
    params_model = HttpParams

    async def run(self, ctx: CheckContext, params: HttpParams) -> CheckResult:  # type: ignore[override]
        state = await tcp_open(ctx.host, params.port, ctx.timeout)
        if state is None:
            return CheckResult("unknown", "Adresse nicht auflösbar")
        if not state:
            return CheckResult("pass", f"HTTP (Port {params.port}) ist abgeschaltet")
        path, code = "/", None
        for _ in range(4):  # wie ein Browser: Weiterleitungen innerhalb von HTTP folgen
            try:
                code, headers, body = await _http_get(ctx.host, params.port, path, ctx.timeout)
            except (TimeoutError, OSError) as exc:
                return CheckResult("unknown", f"HTTP-Antwort nicht lesbar ({exc.__class__.__name__})")
            if code is None:
                return CheckResult("unknown", "keine gültige HTTP-Antwort")
            location = headers.get("location", "")
            if code in (301, 302, 303, 307, 308) and location:
                if location.lower().startswith("https://"):
                    return CheckResult("pass", f"HTTP leitet auf HTTPS um ({code})")
                target = urlsplit(location)
                if target.scheme and target.scheme.lower() != "http":
                    break
                if target.hostname and target.hostname.lower() != ctx.host.lower():
                    break
                path = (target.path or "/") + (f"?{target.query}" if target.query else "")
                continue
            if code == 200 and _HTML_HTTPS_REDIRECT.search(body):
                return CheckResult("pass", "HTTP leitet per Seiteninhalt auf HTTPS um")
            break
        return CheckResult("fail", f"Weboberfläche per HTTP ohne Umleitung erreichbar (Status {code})")


# Umleitung im Seiteninhalt: <meta http-equiv="refresh" content="0;url=https://…"> oder location = "https://…"
_HTML_HTTPS_REDIRECT = re.compile(
    r"""(http-equiv\s*=\s*["']?refresh[^>]*url\s*=\s*['"]?https://)"""
    r"""|((?:window\.|document\.|top\.)?location(?:\.href)?\s*(?:=|\.replace\(|\.assign\()\s*['"]https://)""",
    re.IGNORECASE,
)


async def _http_get(
    host: str, port: int, path: str, timeout: float
) -> tuple[int | None, dict[str, str], str]:
    """Minimaler HTTP/1.1-GET (manche Drucker lehnen HTTP/1.0 mit 505 ab). Liest höchstens 64 KB."""
    reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    try:
        writer.write(
            (
                f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: Mozilla/5.0 (PaperHawk)\r\n"
                "Accept: text/html,*/*\r\nConnection: close\r\n\r\n"
            ).encode()
        )
        await writer.drain()
        data = b""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while len(data) < 65536:
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            try:
                chunk = await asyncio.wait_for(reader.read(8192), remaining)
            except TimeoutError:
                break
            if not chunk:
                break
            data += chunk
            if (
                b"\r\n\r\n" in data
                and not data.startswith(b"HTTP/1.1 200")
                and not data.startswith(b"HTTP/1.0 200")
            ):
                break  # Weiterleitungen/Fehler: Kopf reicht
    finally:
        writer.close()
    if not data:
        raise TimeoutError("keine Antwort")
    head, _, body = data.partition(b"\r\n\r\n")
    lines = head.decode("latin-1", "replace").split("\r\n")
    parts = lines[0].split() if lines else []
    code = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            key, value = line.split(":", 1)
            headers[key.strip().lower()] = value.strip()
    return code, headers, body.decode("latin-1", "replace")


def _legacy_tls_context() -> ssl.SSLContext | None:
    """Client, der NUR TLS 1.0/1.1 spricht – bewusst veraltet, genau das wird geprüft."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            ctx.minimum_version = ssl.TLSVersion.TLSv1
            ctx.maximum_version = ssl.TLSVersion.TLSv1_1
        ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
    except (ValueError, ssl.SSLError):
        return None
    return ctx


@register
class LegacyTlsDisabled(Check):
    id = "tls_legacy_disabled"
    label = "Veraltete Verschlüsselung (TLS 1.0/1.1) aus"
    description = "Die HTTPS-Oberfläche darf keine Verbindungen mit TLS 1.0 oder 1.1 annehmen."
    params_model = TlsParams

    async def run(self, ctx: CheckContext, params: TlsParams) -> CheckResult:  # type: ignore[override]
        state = await tcp_state(ctx.host, params.port, ctx.timeout)
        if state != "open":
            return CheckResult(
                "unknown", f"HTTPS (Port {params.port}) nicht erreichbar ({_why(state, ctx.timeout)})"
            )
        legacy = _legacy_tls_context()
        if legacy is None:
            return CheckResult(
                "unknown", "Prüfung auf diesem Server nicht möglich (TLS 1.0/1.1 fehlt in OpenSSL)"
            )
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(ctx.host, params.port, ssl=legacy, server_hostname=None), ctx.timeout
            )
            version = writer.get_extra_info("ssl_object").version()
            writer.close()
            return CheckResult("fail", f"Verbindung mit {version} möglich")
        except ssl.SSLError:
            return CheckResult("pass", "TLS 1.0/1.1 werden abgelehnt")
        except (TimeoutError, OSError):
            return CheckResult("pass", "TLS 1.0/1.1 werden abgelehnt (keine Verbindung)")


@register
class SnmpCommunityRejected(Check):
    id = "snmp_community_rejected"
    label = "SNMP mit Standard-Community gesperrt"
    description = (
        "Der Drucker darf auf SNMP v1/v2c mit der angegebenen Community (z. B. „public“) nicht antworten. "
        "Wird „public“ für den Windows-Druckerstatus gebraucht: stattdessen „SNMP-Community nur lesend“."
    )
    params_model = CommunityParams

    def title(self, params: CommunityParams) -> str:  # type: ignore[override]
        return f"SNMP-Community „{params.community}“ gesperrt"

    async def run(self, ctx: CheckContext, params: CommunityParams) -> CheckResult:  # type: ignore[override]
        for creds, label in (
            (SnmpV2c(community=params.community), "v2c"),
            (SnmpV1(community=params.community), "v1"),
        ):
            client = PysnmpClient(
                ctx.host, creds, SnmpOptions(port=ctx.snmp_port, timeout=min(ctx.timeout, 2), retries=0)
            )
            try:
                await client.get(["1.3.6.1.2.1.1.5.0"])
                return CheckResult("fail", f"antwortet auf SNMP{label} mit Community „{params.community}“")
            except (SnmpTimeout, SnmpError):
                continue
            finally:
                await client.close()
        return CheckResult("pass", f"keine Antwort auf SNMP v1/v2c mit „{params.community}“")


SYS_CONTACT = "1.3.6.1.2.1.1.4.0"


async def snmp_write_test(host: str, port: int, community: str, mp_model: int, timeout: float) -> bool | None:
    """Darf diese Community schreiben? Liest sysContact und schreibt **genau denselben Wert**
    zurück – am Gerät ändert sich dadurch nichts. Die einzige Stelle in PaperHawk, die ein SNMP-SET
    sendet (der normale Client kann nur lesen).

    None = keine Antwort auf das Lesen (Community gilt nicht), True = Schreiben angenommen,
    False = Schreiben abgelehnt oder ignoriert."""
    from pysnmp.hlapi.v3arch import asyncio as hl

    engine = hl.SnmpEngine()
    try:
        auth = hl.CommunityData(community, mpModel=mp_model)
        target = await hl.UdpTransportTarget.create((host, port), timeout=timeout, retries=0)
        context = hl.ContextData()
        error, status, _, binds = await hl.get_cmd(
            engine, auth, target, context, hl.ObjectType(hl.ObjectIdentity(SYS_CONTACT)), lookupMib=False
        )
        if error or (status and int(status)) or not binds:
            return None
        value = binds[0][1]
        if type(value).__name__ in ("NoSuchObject", "NoSuchInstance", "EndOfMibView", "Null"):
            return None  # nichts zum Zurückschreiben – lieber nicht prüfen als etwas Neues schreiben
        error, status, _, _ = await hl.set_cmd(
            engine,
            auth,
            target,
            context,
            hl.ObjectType(hl.ObjectIdentity(SYS_CONTACT), value),
            lookupMib=False,
        )
        return not error and not (status and int(status))
    finally:
        engine.close_dispatcher()


@register
class SnmpCommunityReadOnly(Check):
    id = "snmp_community_readonly"
    label = "SNMP-Community nur lesend"
    description = (
        "Die Community (z. B. „public“, für den Windows-Druckerstatus) darf nur lesen, nicht schreiben. "
        "Geprüft wird, indem der Kontakt-Eintrag (sysContact) mit seinem eigenen Wert überschrieben "
        "wird – am Drucker ändert sich nichts."
    )
    params_model = CommunityParams

    def title(self, params: CommunityParams) -> str:  # type: ignore[override]
        return f"SNMP-Community „{params.community}“ nur lesend"

    async def run(self, ctx: CheckContext, params: CommunityParams) -> CheckResult:  # type: ignore[override]
        answered = False
        for mp_model, label in ((1, "v2c"), (0, "v1")):
            try:
                writable = await snmp_write_test(
                    ctx.host, ctx.snmp_port, params.community, mp_model, min(ctx.timeout, 2)
                )
            except Exception as exc:  # Netz-/Bibliotheksfehler: nicht als Ergebnis werten
                return CheckResult("unknown", f"Prüfung nicht möglich ({exc.__class__.__name__})")
            if writable:
                return CheckResult(
                    "fail", f"„{params.community}“ darf per SNMP{label} schreiben – auf nur lesend stellen"
                )
            answered = answered or writable is False
        if answered:
            return CheckResult("pass", f"„{params.community}“ darf nur lesen")
        return CheckResult("pass", f"keine Antwort auf SNMP v1/v2c mit „{params.community}“")


@register
class SnmpV3Used(Check):
    id = "snmp_v3"
    label = "Überwachung per SNMPv3"
    description = "PaperHawk fragt den Drucker mit SNMPv3 (verschlüsselt) ab."

    async def run(self, ctx: CheckContext, params: BaseModel) -> CheckResult:
        if ctx.snmp_summary.startswith("SNMPv3"):
            return CheckResult("pass", ctx.snmp_summary)
        return CheckResult("fail", f"Abfrage mit {ctx.snmp_summary or 'unbekannt'}")


@register
class FirmwareCurrent(Check):
    id = "firmware_current"
    label = "Firmware aktuell"
    description = (
        "Die installierte Firmware entspricht der hinterlegten neuesten Version (Verwaltung → Firmware)."
    )

    async def run(self, ctx: CheckContext, params: BaseModel) -> CheckResult:
        status = ctx.firmware_status
        if status in ("current", "newer"):
            return CheckResult("pass", f"Firmware {ctx.firmware}")
        if status in ("outdated", "different"):
            return CheckResult("fail", f"Firmware {ctx.firmware}, neueste {ctx.firmware_target}")
        if status == "unknown":
            return CheckResult("unknown", "Firmware nicht auslesbar")
        return CheckResult("unknown", "keine Referenzversion hinterlegt")


def describe_checks() -> list[dict[str, Any]]:
    """Für die Oberfläche: Prüfarten mit Parametern."""
    return [
        {
            "id": c.id,
            "label": c.label,
            "description": c.description,
            "params": c.params_model.model_json_schema().get("properties", {}),
        }
        for c in REGISTRY.values()
    ]


# ---------------------------------------------------------------- Ausführung (Server und Sammler)
async def run_rules(ctx: CheckContext, rules: list[dict[str, Any]]) -> list[tuple[dict, CheckResult]]:
    """Prüft alle Regeln nacheinander. Eine fehlerhafte Regel verhindert die übrigen nicht."""
    import logging

    log = logging.getLogger(__name__)
    results: list[tuple[dict, CheckResult]] = []
    for rule in rules:
        check = REGISTRY.get(rule.get("check", ""))
        if check is None:
            results.append((rule, CheckResult("unknown", "Prüfart nicht verfügbar")))
            continue
        try:
            params = check.params_model.model_validate(rule.get("params") or {})
            result = await asyncio.wait_for(check.run(ctx, params), ctx.timeout * 4 + 5)
        except Exception as exc:
            log.warning("Prüfung %s für %s fehlgeschlagen: %s", rule.get("check"), ctx.host, exc)
            result = CheckResult("unknown", f"Prüfung fehlgeschlagen: {exc.__class__.__name__}")
        results.append((rule, result))
    return results
