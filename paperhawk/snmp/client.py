"""SNMP-Zugriff auf echte Geräte über pysnmp (asyncio). Ausschließlich lesend."""

from __future__ import annotations

from pyasn1.type import univ
from pysnmp.hlapi.v3arch import asyncio as hl
from pysnmp.proto import rfc1902, rfc1905
from pysnmp.smi.rfc1902 import ObjectIdentity

from paperhawk.snmp.credentials import SnmpCredentials, SnmpOptions, SnmpV1, SnmpV2c, SnmpV3
from paperhawk.snmp.oid import is_under, normalize_oid
from paperhawk.snmp.source import SnmpAccessDenied, SnmpError, SnmpTimeout, SnmpValue

_AUTH_PROTOCOLS = {
    None: hl.usmNoAuthProtocol,
    "MD5": hl.usmHMACMD5AuthProtocol,
    "SHA": hl.usmHMACSHAAuthProtocol,
    "SHA224": hl.usmHMAC128SHA224AuthProtocol,
    "SHA256": hl.usmHMAC192SHA256AuthProtocol,
    "SHA384": hl.usmHMAC256SHA384AuthProtocol,
    "SHA512": hl.usmHMAC384SHA512AuthProtocol,
}
_PRIV_PROTOCOLS = {
    None: hl.usmNoPrivProtocol,
    "DES": hl.usmDESPrivProtocol,
    "3DES": hl.usm3DESEDEPrivProtocol,
    "AES": hl.usmAesCfb128Protocol,
    "AES192": hl.usmAesCfb192Protocol,
    "AES256": hl.usmAesCfb256Protocol,
}

# Reihenfolge beachten: speziellere Typen vor allgemeineren (IpAddress erbt von OctetString).
# Am Ende die pyasn1-Basistypen, da pysnmp je nach Weg (z. B. sysObjectID) auch diese liefert.
_TAGS: list[tuple[type, int]] = [
    (rfc1902.IpAddress, SnmpValue.IP_ADDRESS),
    (rfc1902.Counter32, SnmpValue.COUNTER32),
    (rfc1902.Gauge32, SnmpValue.GAUGE32),
    (rfc1902.TimeTicks, SnmpValue.TIMETICKS),
    (rfc1902.Counter64, SnmpValue.COUNTER64),
    (rfc1902.Opaque, SnmpValue.OPAQUE),
    (univ.ObjectIdentifier, SnmpValue.OBJECT_IDENTIFIER),
    (univ.Integer, SnmpValue.INTEGER),
    (univ.OctetString, SnmpValue.OCTET_STRING),
]


def convert_value(value: object) -> SnmpValue | None:
    """Wandelt einen pysnmp-Wert in einen bibliotheksneutralen `SnmpValue`."""
    if isinstance(value, (rfc1905.NoSuchObject, rfc1905.NoSuchInstance, rfc1905.EndOfMibView)):
        return None
    if isinstance(value, ObjectIdentity):  # nur bei aktiver MIB-Auflösung
        return SnmpValue(SnmpValue.OBJECT_IDENTIFIER, str(value.get_oid()))
    for cls, tag in _TAGS:
        if isinstance(value, cls):
            if tag == SnmpValue.IP_ADDRESS:
                return SnmpValue(tag, ".".join(str(b) for b in value.asOctets()))
            if tag in (SnmpValue.OCTET_STRING, SnmpValue.OPAQUE):
                return SnmpValue(tag, bytes(value.asOctets()))
            if tag == SnmpValue.OBJECT_IDENTIFIER:
                return SnmpValue(tag, str(value))
            return SnmpValue(tag, int(value))
    if isinstance(value, univ.Null):
        return SnmpValue(SnmpValue.NULL, None)
    return SnmpValue(SnmpValue.OCTET_STRING, str(value).encode())


# Verständliche Hinweise zu SNMPv3-/Zugriffsfehlern (Texte von pysnmp, siehe pysnmp.proto.errind)
_ACCESS_HINTS: list[tuple[str, str]] = [
    # SNMPv3-Report-OIDs (manche Geräte liefern nur die OID statt eines Textes)
    ("1.3.6.1.6.3.12.1.5.0", "Kontextname unbekannt – Kontext genau wie am Drucker eintragen (oft leer)."),
    ("1.3.6.1.6.3.12.1.4.0", "Kontext nicht verfügbar – Kontextnamen am Drucker prüfen."),
    ("1.3.6.1.6.3.15.1.1.1.0", "Sicherheitsstufe passt nicht – mit/ohne Verschlüsselung prüfen."),
    ("1.3.6.1.6.3.15.1.1.3.0", "SNMPv3-Benutzer unbekannt – Benutzernamen prüfen."),
    ("1.3.6.1.6.3.15.1.1.5.0", "Auth-Kennwort oder Authentifizierungsverfahren passt nicht."),
    ("1.3.6.1.6.3.15.1.1.6.0", "Priv-Kennwort oder Verschlüsselungsverfahren passt nicht."),
    ("unknown usm user", "SNMPv3-Benutzer unbekannt – Benutzernamen prüfen."),
    ("unknown snmp security name", "SNMPv3-Benutzer unbekannt – Benutzernamen prüfen."),
    (
        "wrong snmp pdu digest",
        "Auth-Kennwort oder Authentifizierungsverfahren (z. B. SHA-1/SHA-256) passt nicht.",
    ),
    (
        "authenticator mismatched",
        "Auth-Kennwort oder Authentifizierungsverfahren (z. B. SHA-1/SHA-256) passt nicht.",
    ),
    ("ciphertext is broken", "Priv-Kennwort oder Verschlüsselungsverfahren (z. B. AES-128) passt nicht."),
    (
        "ciphering services not available",
        "Priv-Kennwort oder Verschlüsselungsverfahren (z. B. AES-128) passt nicht.",
    ),
    (
        "unsupported snmp security level",
        "Sicherheitsstufe passt nicht – mit/ohne Verschlüsselung (Priv-Kennwort) prüfen.",
    ),
    (
        "context now found",
        "Kontextname unbekannt – Feld „Kontext“ leeren oder genau wie am Drucker eintragen.",
    ),
    (
        "context not found",
        "Kontextname unbekannt – Feld „Kontext“ leeren oder genau wie am Drucker eintragen.",
    ),
]
# error-status, die "Antwort ja, aber kein Lesezugriff" bedeuten (RFC 3416)
_ACCESS_STATUS = {
    6: "noAccess",
    16: "authorizationError",
}


_DENIED_HINT = (
    "die Zugangsdaten wurden akzeptiert, aber dieser Benutzer bzw. Kontext darf die Werte nicht lesen. "
    "Kontextnamen prüfen (leer lassen oder genau wie am Drucker, z. B. „Jetdirect“) "
    "und die Leserechte des Benutzers am Drucker."
)


def describe_access_error(host: str, raw: str) -> str | None:
    lowered = raw.lower()
    for needle, hint in _ACCESS_HINTS:
        if needle in lowered:
            return f"{host}: Kein Zugriff – {hint} ({raw})"
    return None


def _auth_data(credentials: SnmpCredentials) -> hl.CommunityData | hl.UsmUserData:
    if isinstance(credentials, SnmpV1):
        return hl.CommunityData(credentials.community.get_secret_value(), mpModel=0)
    if isinstance(credentials, SnmpV2c):
        return hl.CommunityData(credentials.community.get_secret_value(), mpModel=1)
    if isinstance(credentials, SnmpV3):
        auth_key = credentials.auth_password.get_secret_value() if credentials.auth_password else None
        priv_key = credentials.priv_password.get_secret_value() if credentials.priv_password else None
        return hl.UsmUserData(
            credentials.user,
            authKey=auth_key,
            privKey=priv_key,
            authProtocol=_AUTH_PROTOCOLS[credentials.auth_protocol if auth_key else None],
            privProtocol=_PRIV_PROTOCOLS[credentials.priv_protocol if priv_key else None],
        )
    raise TypeError(f"Unbekannte Zugangsdaten: {type(credentials)!r}")


class PysnmpClient:
    """`SnmpSource` für ein echtes Gerät. Bietet bewusst nur get und walk (kein SET)."""

    def __init__(
        self,
        host: str,
        credentials: SnmpCredentials | None = None,
        options: SnmpOptions | None = None,
    ) -> None:
        self.host = host
        self.credentials = credentials or SnmpV2c()
        self.options = options or SnmpOptions()
        self._engine = hl.SnmpEngine()
        self._auth = _auth_data(self.credentials)
        self._context = hl.ContextData(
            contextName=self.credentials.context if isinstance(self.credentials, SnmpV3) else ""
        )
        self._target: hl.UdpTransportTarget | None = None

    async def _get_target(self) -> hl.UdpTransportTarget:
        if self._target is None:
            try:
                self._target = await hl.UdpTransportTarget.create(
                    (self.host, self.options.port),
                    timeout=self.options.timeout,
                    retries=self.options.retries,
                )
            except Exception as exc:  # z. B. DNS-Fehler
                raise SnmpError(f"{self.host}: Ziel nicht auflösbar ({exc})") from exc
        return self._target

    def _check(self, error_indication: object, error_status: object, error_index: object) -> None:
        if error_indication:
            text = str(error_indication)
            if "timeout" in text.lower() or "no snmp response" in text.lower():
                raise SnmpTimeout(f"{self.host}: keine Antwort ({text})")
            hint = describe_access_error(self.host, text)
            if hint:
                raise SnmpAccessDenied(hint)
            raise SnmpError(f"{self.host}: {text}")
        if error_status and int(error_status) != 0:
            if int(error_status) in _ACCESS_STATUS:
                code = _ACCESS_STATUS[int(error_status)]
                raise SnmpAccessDenied(f"{self.host}: Kein Zugriff ({code}) – {_DENIED_HINT}")
            raise SnmpError(f"{self.host}: {error_status.prettyPrint()} (Index {error_index})")

    async def get(self, oids: list[str]) -> dict[str, SnmpValue | None]:
        if not oids:
            return {}
        target = await self._get_target()
        result: dict[str, SnmpValue | None] = {}
        # In kleinen Blöcken abfragen – manche Drucker vertragen keine großen PDUs.
        for start in range(0, len(oids), 10):
            chunk = [normalize_oid(o) for o in oids[start : start + 10]]
            error_indication, error_status, error_index, var_binds = await hl.get_cmd(
                self._engine,
                self._auth,
                target,
                self._context,
                *(hl.ObjectType(hl.ObjectIdentity(o)) for o in chunk),
                lookupMib=False,
            )
            if error_status and int(error_status) == 2 and len(chunk) > 1:
                # noSuchName (v1-Verhalten mancher Geräte): einzeln nachfragen
                for oid in chunk:
                    result.update(await self.get([oid]) if oid else {})
                continue
            if error_status and int(error_status) == 2:
                result[chunk[0]] = None
                continue
            self._check(error_indication, error_status, error_index)
            for name, value in var_binds:
                result[normalize_oid(str(name))] = convert_value(value)
        return result

    async def walk(self, root: str) -> dict[str, SnmpValue]:
        return await self.walk_into(root, {})

    async def walk_into(self, root: str, result: dict[str, SnmpValue]) -> dict[str, SnmpValue]:
        """Wie walk, füllt aber `result` laufend – bei einem Abbruch (Zeitlimit) bleibt das
        bereits Gelesene erhalten."""
        root = normalize_oid(root)
        target = await self._get_target()
        if isinstance(self.credentials, SnmpV1):
            # SNMPv1 kennt kein GETBULK -> GETNEXT
            walker = hl.walk_cmd(
                self._engine,
                self._auth,
                target,
                self._context,
                hl.ObjectType(hl.ObjectIdentity(root)),
                lexicographicMode=False,
                lookupMib=False,
            )
        else:
            walker = hl.bulk_walk_cmd(
                self._engine,
                self._auth,
                target,
                self._context,
                0,
                self.options.max_repetitions,
                hl.ObjectType(hl.ObjectIdentity(root)),
                lexicographicMode=False,
                lookupMib=False,
            )
        async for error_indication, error_status, error_index, var_binds in walker:
            self._check(error_indication, error_status, error_index)
            for name, value in var_binds:
                oid = normalize_oid(str(name))
                if not is_under(oid, root):
                    return result
                converted = convert_value(value)
                if converted is not None:
                    result[oid] = converted
        return result

    async def first_under(self, root: str) -> bool:
        """Eine GETNEXT-Anfrage: gibt es unterhalb von `root` mindestens einen Wert?"""
        root = normalize_oid(root)
        target = await self._get_target()
        error_indication, error_status, error_index, var_binds = await hl.next_cmd(
            self._engine,
            self._auth,
            target,
            self._context,
            hl.ObjectType(hl.ObjectIdentity(root)),
            lookupMib=False,
        )
        if error_status and int(error_status) == 2:  # noSuchName (v1): Ende erreicht
            return False
        self._check(error_indication, error_status, error_index)
        for name, value in var_binds:
            if is_under(normalize_oid(str(name)), root) and convert_value(value) is not None:
                return True
        return False

    async def close(self) -> None:
        self._engine.close_dispatcher()

    async def __aenter__(self) -> PysnmpClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()


def timeout_note(count: int, timeout: float) -> str:
    """Hinweis, wenn ein Zweig nicht vollständig gelesen werden konnte."""
    if not count:
        return f"Keine Antwort innerhalb von {int(timeout)} s."
    return (
        f"Zeitlimit von {int(timeout)} s erreicht – nur die ersten {count} Werte. Für den Rest einen "
        "kleineren Zweig wählen (z. B. den Herstellerzweig)."
    )


async def walk_partial(source, root: str, timeout: float) -> tuple[dict[str, SnmpValue], bool]:
    """Zweig lesen, höchstens `timeout` Sekunden. Rückgabe: (Werte, vollständig?) – bei Zeitablauf
    die bis dahin gelesenen Werte statt nichts."""
    import asyncio

    collected: dict[str, SnmpValue] = {}
    walk_into = getattr(source, "walk_into", None)
    try:
        if walk_into is not None:
            await asyncio.wait_for(walk_into(root, collected), timeout)
        else:
            collected.update(await asyncio.wait_for(source.walk(root), timeout))
        return collected, True
    except TimeoutError:
        return collected, False
