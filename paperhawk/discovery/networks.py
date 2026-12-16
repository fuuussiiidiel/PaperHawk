"""Netzbereiche: Eingabe prüfen und in einzelne Adressen auflösen."""

from __future__ import annotations

import ipaddress

MAX_HOSTS = 4096  # Schutz vor versehentlich riesigen Bereichen (/20)


class RangeError(ValueError):
    pass


def _parse_part(part: str) -> list[ipaddress.IPv4Address]:
    part = part.strip()
    if not part:
        return []
    if "-" in part:
        start_text, end_text = (p.strip() for p in part.split("-", 1))
        try:
            start = ipaddress.IPv4Address(start_text)
            if "." not in end_text:  # Kurzform 192.168.1.10-50
                end_text = start_text.rsplit(".", 1)[0] + "." + end_text
            end = ipaddress.IPv4Address(end_text)
        except ValueError as exc:
            hint = "z. B. 192.168.1.10-192.168.1.50"
            raise RangeError(f"„{part}“ ist kein gültiger Bereich ({hint}).") from exc
        if end < start:
            raise RangeError(f"„{part}“: Ende liegt vor dem Anfang.")
        if int(end) - int(start) + 1 > MAX_HOSTS:
            raise RangeError(f"„{part}“ ist zu groß (höchstens {MAX_HOSTS} Adressen).")
        return [ipaddress.IPv4Address(i) for i in range(int(start), int(end) + 1)]
    try:
        network = ipaddress.IPv4Network(part, strict=False)
    except ValueError as exc:
        raise RangeError(f"„{part}“ ist kein gültiges Netz (z. B. 192.168.10.0/24).") from exc
    if network.num_addresses > MAX_HOSTS + 2:
        raise RangeError(f"„{part}“ ist zu groß (höchstens /20 bzw. {MAX_HOSTS} Adressen).")
    return list(network.hosts()) if network.prefixlen < 31 else list(network)


def parse_list(text: str) -> list[ipaddress.IPv4Address]:
    addresses: list[ipaddress.IPv4Address] = []
    for part in text.replace(";", ",").replace("\n", ",").split(","):
        addresses.extend(_parse_part(part))
    return addresses


def targets(network: str, exclude: str = "") -> list[str]:
    """Alle abzufragenden Adressen (sortiert, ohne Ausnahmen). Wirft RangeError."""
    included = parse_list(network)
    if not included:
        raise RangeError("Bitte ein Netz oder einen Bereich angeben.")
    excluded = set(parse_list(exclude))
    hosts = sorted(set(included) - excluded)
    if len(hosts) > MAX_HOSTS:
        raise RangeError(f"Zu viele Adressen ({len(hosts)}), höchstens {MAX_HOSTS}.")
    return [str(h) for h in hosts]


# ---------------------------------------------------------------- freigegebene Netze je Kunde
def parse_networks(values: list[str]) -> list[ipaddress.IPv4Network]:
    """Freigegebene Netze (CIDR oder einzelne Adresse). Wirft RangeError bei ungültigen Angaben."""
    out = []
    for value in values:
        text = value.strip()
        if not text:
            continue
        try:
            out.append(ipaddress.IPv4Network(text, strict=False))
        except ValueError as exc:
            raise RangeError(f"„{text}“ ist kein gültiges Netz (z. B. 192.168.10.0/24).") from exc
    return out


def resolve_host(host: str) -> list[ipaddress.IPv4Address]:
    """IP-Adresse direkt, Hostname per DNS (alle IPv4-Adressen)."""
    try:
        return [ipaddress.IPv4Address(host)]
    except ValueError:
        pass
    import socket

    try:
        infos = socket.getaddrinfo(host, None, socket.AF_INET)
    except OSError as exc:
        raise RangeError(f"„{host}“ lässt sich nicht auflösen.") from exc
    return sorted({ipaddress.IPv4Address(info[4][0]) for info in infos})


def check_allowed(addresses: list[ipaddress.IPv4Address], allowed: list[str]) -> None:
    """Alle Adressen müssen in einem freigegebenen Netz liegen – sonst RangeError."""
    networks = parse_networks(allowed)
    outside = [a for a in addresses if not any(a in n for n in networks)]
    if outside:
        sample = ", ".join(str(a) for a in outside[:3]) + (" …" if len(outside) > 3 else "")
        raise RangeError(
            f"{sample} liegt nicht in einem für diesen Kunden freigegebenen Netz. Der Oberadmin trägt "
            "freigegebene Netze unter System → Kunden ein – oder Abfrage über einen Sammler wählen."
        )
