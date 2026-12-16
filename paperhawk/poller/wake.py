"""Drucker im Energiesparmodus erkennen und kurz aufwecken.

Viele Drucker beantworten im Tiefschlaf kein SNMP mehr, reagieren aber auf eingehende
Verbindungen (z. B. einen Druckauftrag auf Port 9100) und wachen davon auf. PaperHawk
„klopft“ deshalb nur an (TCP-Verbindungsaufbau, es werden keine Daten gesendet), wartet kurz
und fragt erneut ab. Antwortet das Gerät auf das Anklopfen, aber weiter nicht per SNMP, gilt es
als „im Energiesparmodus“ – nicht als ausgefallen.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable

from paperhawk.profiles import ProbeResult

WAKE_PORTS = (9100, 80, 443, 631)  # RAW-Druck, Weboberfläche, IPP
KNOCK_TIMEOUT = 3.0
WAKE_DELAY = 10.0  # Sekunden zum Aufwachen vor der zweiten Abfrage
SNMP_SILENT_HINT = (
    "Gerät antwortet im Netz, aber nicht per SNMP – entweder im Energiesparmodus oder SNMP ist am "
    "Gerät aus bzw. Zugangsdaten/Kontext passen nicht."
)
NEVER_SNMP_HINT = (
    "Gerät ist im Netz erreichbar, hat aber noch nie per SNMP geantwortet: SNMP am Gerät aktivieren "
    "(bei SNMPv3: Benutzer, Kennwörter, Verfahren und Kontext genau wie am Gerät) und Zugangsdaten prüfen."
)


async def _knock_port(host: str, port: int, timeout: float) -> bool:
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except ConnectionRefusedError:
        return True  # Gerät lebt, der Dienst ist nur aus
    except (OSError, TimeoutError):
        return False
    writer.close()
    with contextlib.suppress(Exception):
        await writer.wait_closed()
    return True


async def knock(host: str, ports: tuple[int, ...] = WAKE_PORTS, timeout: float = KNOCK_TIMEOUT) -> bool:
    """Klopft an allen Ports gleichzeitig an. True, wenn das Gerät irgendwie antwortet."""
    answers = await asyncio.gather(*(_knock_port(host, p, timeout) for p in ports))
    return any(answers)


async def wake_and_retry(
    host: str,
    result: ProbeResult,
    retry: Callable[[], Awaitable[ProbeResult]],
    delay: float = WAKE_DELAY,
    knocker: Callable[[str], Awaitable[bool]] = knock,
) -> ProbeResult:
    """Nach einer Abfrage ohne Antwort: anklopfen, kurz warten, noch einmal abfragen."""
    if result.reachable or result.access_denied:
        return result
    if not await knocker(host):
        result.host_alive = False
        return result
    await asyncio.sleep(delay)
    second = await retry()
    if second.reachable:
        second.woken = True
    else:
        second.host_alive = True
        second.errors.append(SNMP_SILENT_HINT)
    return second
