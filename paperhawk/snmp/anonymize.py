"""Anonymisierung von SNMP-Aufzeichnungen vor dem Einchecken als Test-Fixture.

Ersetzt Hostname, Kontakt, Standort, Seriennummern, MAC- und IP-Adressen – auch dort, wo
sie in herstellerspezifischen OIDs als Text wiederholt werden. Das Ergebnis trotzdem
immer von Hand prüfen, bevor es ins Repository kommt!
"""

from __future__ import annotations

import re

from paperhawk.snmp.oid import is_under
from paperhawk.snmp.source import SnmpValue

# Teilbäume, deren OIDs selbst IP-Adressen enthalten -> komplett entfernen
DROP_SUBTREES = [
    "1.3.6.1.2.1.3",  # atTable
    "1.3.6.1.2.1.4.20",  # ipAddrTable
    "1.3.6.1.2.1.4.21",  # ipRouteTable
    "1.3.6.1.2.1.4.22",  # ipNetToMediaTable
    "1.3.6.1.2.1.4.24",  # ipForward
    "1.3.6.1.2.1.4.30",  # ipv6InterfaceTable (Kennung aus MAC abgeleitet)
    "1.3.6.1.2.1.4.31",  # ipSystemStats / ipIfStats
    "1.3.6.1.2.1.4.32",  # ipAddressPrefixTable
    "1.3.6.1.2.1.4.34",  # ipAddressTable
    "1.3.6.1.2.1.4.35",  # ipNetToPhysicalTable
    "1.3.6.1.2.1.6.13",  # tcpConnTable
    "1.3.6.1.2.1.6.19",  # tcpConnectionTable
    "1.3.6.1.2.1.6.20",  # tcpListenerTable
    "1.3.6.1.2.1.7.5",  # udpTable
    "1.3.6.1.2.1.7.7",  # udpEndpointTable
    "1.3.6.1.2.1.55",  # IPV6-MIB
]

TEXT_REPLACEMENTS = {
    "1.3.6.1.2.1.1.4.0": "admin@example.invalid",  # sysContact
    "1.3.6.1.2.1.1.5.0": "PRINTER-ANON",  # sysName
    "1.3.6.1.2.1.1.6.0": "Standort anonymisiert",  # sysLocation
}
SERIAL_ROOTS = [
    "1.3.6.1.2.1.43.5.1.1.17",  # prtGeneralSerialNumber
    "1.3.6.1.2.1.47.1.1.1.1.11",  # entPhysicalSerialNum
]
MAC_ROOT = "1.3.6.1.2.1.2.2.1.6"  # ifPhysAddress

_KEEP_IPS = re.compile(r"^(0\.0\.0\.0|127\.|255\.)")
# Telefonnummern, z. B. in Kontaktfeldern der Hersteller ("05721 99532", "+49 5721 …")
_PHONE = re.compile(r"(?<![\w.])(?:\+|00|0)\d[\d /-]{6,18}\d(?![\w.])")
# interne Domänennamen (Active Directory, Fritzbox …), z. B. in DNS-/WINS-Einstellungen der Hersteller
_INTERNAL_DOMAIN = re.compile(
    r"(?<![\w.-])[\w-]+(?:\.[\w-]+)*\.(?:local|lan|intern|internal|corp|home|localdomain|fritz\.box)(?![\w.-])",
    re.IGNORECASE,
)


def _eui64(mac: bytes) -> bytes:
    """IPv6-Schnittstellenkennung, die aus einer MAC-Adresse abgeleitet ist (RFC 4291)."""
    return bytes([mac[0] ^ 0x02, mac[1], mac[2], 0xFF, 0xFE, mac[3], mac[4], mac[5]])


def _text(value: SnmpValue) -> str | None:
    if isinstance(value.value, bytes):
        try:
            return value.value.decode("utf-8")
        except UnicodeDecodeError:
            return None
    return None


def _mac_variants(mac: bytes) -> list[str]:
    hexes = [f"{b:02x}" for b in mac]
    variants = []
    for sep in (":", "-", "", " ", "."):
        joined = sep.join(hexes)
        variants += [joined, joined.upper()]
    return variants


def anonymize(data: dict[str, SnmpValue], host: str | None = None) -> dict[str, SnmpValue]:
    """Liefert eine anonymisierte Kopie der Aufzeichnung."""
    result: dict[str, SnmpValue] = {}
    secrets: dict[str, str] = {}  # Originaltext -> Ersatz
    binary: dict[bytes, bytes] = {}  # Bytefolgen -> Ersatz (z. B. EUI-64 aus MAC)
    ip_map: dict[str, str] = {}

    def fake_ip(ip: str) -> str:
        if _KEEP_IPS.match(ip):
            return ip
        if ip not in ip_map:
            ip_map[ip] = f"192.0.2.{len(ip_map) + 10}"  # TEST-NET-1 (RFC 5737)
        return ip_map[ip]

    if host:
        secrets[host] = (
            fake_ip(host) if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", host) else "printer.example.invalid"
        )

    # 1. bekannte Felder einsammeln und ersetzen
    serial_counter = 0
    mac_counter = 0
    for oid, value in data.items():
        if any(is_under(oid, root) for root in DROP_SUBTREES):
            continue
        new_value = value
        text = _text(value)
        if oid in TEXT_REPLACEMENTS:
            if text and text.strip():
                secrets[text.strip()] = TEXT_REPLACEMENTS[oid]
                # einzelne Wörter (z. B. Nachname) auch für sich ersetzen
                for word in re.findall(r"[^\W\d_][\w-]{3,}", text):
                    if word.lower() not in _HARMLESS_WORDS:
                        secrets.setdefault(word, "ANON")
            new_value = SnmpValue(value.tag, TEXT_REPLACEMENTS[oid].encode())
        elif any(is_under(oid, root) for root in SERIAL_ROOTS):
            if text and text.strip():
                if text.strip() not in secrets:
                    serial_counter += 1
                    secrets[text.strip()] = f"ANONSERIAL{serial_counter:04d}"
                new_value = SnmpValue(value.tag, secrets[text.strip()].encode())
        elif is_under(oid, MAC_ROOT) and isinstance(value.value, bytes) and len(value.value) == 6:
            if any(value.value):
                mac_counter += 1
                fake = bytes([0x02, 0, 0, 0, 0, mac_counter])
                for variant, fake_variant in zip(
                    _mac_variants(value.value), _mac_variants(fake), strict=True
                ):
                    secrets[variant] = fake_variant
                # Hostnamen enthalten oft die letzten 3 Bytes der MAC (z. B. „NMC5C369“, „BRN…“)
                tail, fake_tail = value.value[3:].hex(), fake[3:].hex()
                secrets.setdefault(tail.upper(), fake_tail.upper())
                secrets.setdefault(tail, fake_tail)
                eui, fake_eui = _eui64(value.value), _eui64(fake)
                binary[eui] = fake_eui
                for variant, fake_variant in zip(_mac_variants(eui), _mac_variants(fake_eui), strict=True):
                    secrets[variant] = fake_variant
                new_value = SnmpValue(value.tag, fake)
        elif value.tag == SnmpValue.IP_ADDRESS and isinstance(value.value, str):
            new_value = SnmpValue(value.tag, fake_ip(value.value))
        result[oid] = new_value

    # 2. Wiederholungen der Geheimnisse in allen Texten ersetzen (z. B. Seriennummer in Hersteller-OIDs)
    for ip in list(ip_map):
        secrets.setdefault(ip, ip_map[ip])
    ordered = sorted((s for s in secrets if len(s) >= 4), key=len, reverse=True)
    if ordered:
        pattern = re.compile("|".join(re.escape(s) for s in ordered))
        for oid, value in result.items():
            text = _text(value)
            if text and pattern.search(text):
                replaced = pattern.sub(lambda m: secrets[m.group(0)], text)
                result[oid] = SnmpValue(value.tag, replaced.encode())
            elif isinstance(value.value, bytes) and text is None:
                raw = value.value
                for secret in ordered:
                    raw = raw.replace(secret.encode(), secrets[secret].encode())
                if raw != value.value:
                    result[oid] = SnmpValue(value.tag, raw)

    # 3. Bytefolgen (EUI-64) und Telefonnummern
    for oid, value in result.items():
        if not isinstance(value.value, bytes):
            continue
        raw = value.value
        for secret, fake in binary.items():
            raw = raw.replace(secret, fake)
        text = raw.decode("latin-1")
        if _PHONE.search(text):
            text = _PHONE.sub(lambda m: re.sub(r"\d", "0", m.group(0)), text)
            raw = text.encode("latin-1")
        if _INTERNAL_DOMAIN.search(text):
            raw = _INTERNAL_DOMAIN.sub("domain.example.invalid", text).encode("latin-1")
        if raw != value.value:
            result[oid] = SnmpValue(value.tag, raw)
    return result


# Wörter aus Kontakt/Standort, die harmlos sind und nicht ersetzt werden müssen
_HARMLESS_WORDS = {"location_not_printable", "printer", "drucker", "admin", "administrator", "unknown"}
