"""Gemeinsame Schnittstelle aller SNMP-Datenquellen (echtes Gerät, Aufzeichnung, …)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class SnmpError(Exception):
    """Fehler bei einer SNMP-Abfrage (Gerät antwortet mit Fehler, Netzwerkproblem …)."""


class SnmpTimeout(SnmpError):
    """Gerät antwortet nicht (offline, falsche Community, Firewall …)."""


class SnmpAccessDenied(SnmpError):
    """Gerät antwortet, verweigert aber den Zugriff (SNMPv3-Zugangsdaten, Kontext, Leserechte)."""


@dataclass(frozen=True, slots=True)
class SnmpValue:
    """Ein SNMP-Wert, unabhängig von der Bibliothek.

    tag:   ASN.1/SMI-Typ wie im snmprec-Format (2=Integer, 4=OctetString, 6=OID,
           64=IpAddress, 65=Counter32, 66=Gauge32, 67=TimeTicks, 70=Counter64, 5=Null)
    value: int (Zahlentypen), bytes (OctetString) oder str (OID, IpAddress)
    """

    tag: int
    value: int | bytes | str | None

    INTEGER = 2
    OCTET_STRING = 4
    NULL = 5
    OBJECT_IDENTIFIER = 6
    IP_ADDRESS = 64
    COUNTER32 = 65
    GAUGE32 = 66
    TIMETICKS = 67
    OPAQUE = 68
    COUNTER64 = 70


@runtime_checkable
class SnmpSource(Protocol):
    """Lesender Zugriff auf einen SNMP-Agenten.

    Fehlende Objekte (noSuchObject/noSuchInstance) werden bei `get` als None geliefert,
    nicht als Fehler. Nicht erreichbare Geräte lösen `SnmpTimeout` aus.
    """

    async def get(self, oids: list[str]) -> dict[str, SnmpValue | None]:
        """Liest einzelne OIDs. Ergebnis: OID -> Wert (None, wenn nicht vorhanden)."""
        ...

    async def walk(self, root: str) -> dict[str, SnmpValue]:
        """Liest alle OIDs unterhalb von `root`. Ergebnis: vollständige OID -> Wert."""
        ...

    async def close(self) -> None:
        """Gibt Ressourcen frei."""
        ...
