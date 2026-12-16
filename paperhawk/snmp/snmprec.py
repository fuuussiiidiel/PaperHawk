"""Lesen/Schreiben von SNMP-Aufzeichnungen im snmprec-Format (kompatibel zu snmpsim).

Format je Zeile:  OID|TAG|WERT
  TAG 4  -> Text,  TAG 4x -> Hex-kodierte Bytes,  6 -> OID,  64 -> IP,  2/65/66/67/70 -> Zahl
Kommentarzeilen beginnen mit '#'. Die Zeilen müssen nach OID sortiert sein (snmpsim).
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from paperhawk.snmp.oid import is_under, normalize_oid, oid_key
from paperhawk.snmp.source import SnmpValue

_NUMERIC_TAGS = {
    SnmpValue.INTEGER,
    SnmpValue.COUNTER32,
    SnmpValue.GAUGE32,
    SnmpValue.TIMETICKS,
    SnmpValue.COUNTER64,
}


def _is_printable(data: bytes) -> bool:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return all(ch.isprintable() or ch in "\t" for ch in text) and "|" not in text


def format_line(oid: str, value: SnmpValue) -> str:
    oid = normalize_oid(oid)
    if value.tag in (SnmpValue.OCTET_STRING, SnmpValue.OPAQUE):
        data = value.value if isinstance(value.value, bytes) else str(value.value).encode()
        if _is_printable(data):
            return f"{oid}|{value.tag}|{data.decode('utf-8')}"
        return f"{oid}|{value.tag}x|{data.hex()}"
    if value.tag == SnmpValue.NULL:
        return f"{oid}|{value.tag}|"
    return f"{oid}|{value.tag}|{value.value}"


def parse_line(line: str) -> tuple[str, SnmpValue] | None:
    line = line.rstrip("\r\n")
    if not line.strip() or line.lstrip().startswith("#"):
        return None
    oid, tag_text, raw = line.split("|", 2)
    is_hex = tag_text.endswith("x")
    tag = int(tag_text.rstrip("x").split(":")[0])
    if is_hex:
        data = bytes.fromhex(raw)
        if tag in (SnmpValue.OCTET_STRING, SnmpValue.OPAQUE):
            return normalize_oid(oid), SnmpValue(tag, data)
        raw = data.decode("ascii")
    if tag in _NUMERIC_TAGS:
        return normalize_oid(oid), SnmpValue(tag, int(raw))
    if tag in (SnmpValue.OCTET_STRING, SnmpValue.OPAQUE):
        return normalize_oid(oid), SnmpValue(tag, raw.encode("utf-8"))
    if tag == SnmpValue.NULL:
        return normalize_oid(oid), SnmpValue(tag, None)
    return normalize_oid(oid), SnmpValue(tag, raw)


def load(path: str | Path) -> dict[str, SnmpValue]:
    data: dict[str, SnmpValue] = {}
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            try:
                parsed = parse_line(line)
            except (ValueError, IndexError) as exc:
                raise ValueError(f"{path}:{number}: ungültige Zeile ({exc})") from exc
            if parsed:
                data[parsed[0]] = parsed[1]
    return data


def dump(data: dict[str, SnmpValue], path: str | Path, header: Iterable[str] = ()) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        for line in header:
            handle.write(f"# {line}\n")
        for oid in sorted(data, key=oid_key):
            handle.write(format_line(oid, data[oid]) + "\n")


class RecordedSource:
    """`SnmpSource` auf Basis einer Aufzeichnung – für Tests und Offline-Auswertung."""

    def __init__(self, data: dict[str, SnmpValue]) -> None:
        self._data = {normalize_oid(k): v for k, v in data.items()}

    @classmethod
    def from_file(cls, path: str | Path) -> RecordedSource:
        return cls(load(path))

    async def get(self, oids: list[str]) -> dict[str, SnmpValue | None]:
        return {normalize_oid(o): self._data.get(normalize_oid(o)) for o in oids}

    async def walk(self, root: str) -> dict[str, SnmpValue]:
        items = {oid: v for oid, v in self._data.items() if is_under(oid, root)}
        return dict(sorted(items.items(), key=lambda item: oid_key(item[0])))

    async def close(self) -> None:
        return None
