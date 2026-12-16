"""Umwandlung roher SNMP-Werte anhand der Profilangaben (Typ, regex, scale, map, bits)."""

from __future__ import annotations

import re
from typing import Any

from paperhawk.profiles.schema import ValueSpec
from paperhawk.snmp.source import SnmpValue


class ConversionError(ValueError):
    pass


_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def decode_text(data: bytes) -> str:
    """Dekodiert Drucker-Texte robust (UTF-8, sonst Latin-1) und entfernt Steuerzeichen.

    Entfernt z. B. das Typ-Präfix 0x01 0x15, mit dem HP Texte in seinen eigenen OIDs liefert.
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    return _CONTROL.sub("", text).strip()


def bitmask_bits(raw: SnmpValue) -> list[int]:
    """Gesetzte Bits einer Bitmaske.

    OctetString: Bit 0 ist das höchstwertige Bit des ersten Bytes (SNMP-BITS-Konvention,
    z. B. hrPrinterDetectedErrorState). Integer: Bit 0 ist das niederwertigste Bit.
    """
    if isinstance(raw.value, bytes):
        bits = []
        for byte_index, byte in enumerate(raw.value):
            for bit in range(8):
                if byte & (0x80 >> bit):
                    bits.append(byte_index * 8 + bit)
        return bits
    if isinstance(raw.value, int):
        return [bit for bit in range(raw.value.bit_length()) if raw.value >> bit & 1]
    raise ConversionError("Bitmaske erwartet OctetString oder Integer")


def convert_type(raw: SnmpValue, value_type: str) -> Any:
    value = raw.value
    if value is None:
        return None
    match value_type:
        case "string":
            if isinstance(value, bytes):
                return decode_text(value)
            return str(value)
        case "int" | "float":
            if isinstance(value, bytes):
                text = decode_text(value)
                try:
                    number = float(text)
                except ValueError as exc:
                    raise ConversionError(f"'{text}' ist keine Zahl") from exc
            elif isinstance(value, int):
                number = value
            else:
                raise ConversionError(f"'{value}' ist keine Zahl")
            return int(number) if value_type == "int" else float(number)
        case "bool":
            if isinstance(value, int):
                return value == 1  # SNMP TruthValue: 1 = true, 2 = false
            return (
                decode_text(value).lower() in ("1", "true", "yes", "on")
                if isinstance(value, bytes)
                else bool(value)
            )
        case "hex":
            if isinstance(value, bytes):
                return value.hex()
            if isinstance(value, int):
                return format(value, "x")
            return str(value)
        case "mac":
            if isinstance(value, bytes):
                if len(value) == 6:
                    return ":".join(f"{b:02X}" for b in value)
                text = decode_text(value)
                if re.fullmatch(r"([0-9A-Fa-f]{2}[:\- ]?){5}[0-9A-Fa-f]{2}", text):
                    digits = re.sub(r"[^0-9A-Fa-f]", "", text)
                    return ":".join(digits[i : i + 2] for i in range(0, 12, 2)).upper()
                return None if not value else value.hex()
            return str(value)
        case "bitmask":
            return bitmask_bits(raw)
        case "oid":
            return str(value) if not isinstance(value, bytes) else decode_text(value)
    raise ConversionError(f"Unbekannter Typ '{value_type}'")


def apply_spec(raw: SnmpValue | None, spec: ValueSpec) -> tuple[Any, Any]:
    """Wendet Typ und Transformationen an. Ergebnis: (Anzeigewert, Wert vor map/bits)."""
    if raw is None:
        return None, None
    value = convert_type(raw, spec.type)
    if value is None:
        return None, None

    if spec.regex is not None and not isinstance(value, list):
        match = re.search(spec.regex, str(value))
        if match is None:
            value = None
        else:
            value = match.group(1) if match.groups() else match.group(0)
            if spec.type in ("int", "float") and value is not None:
                value = int(value) if spec.type == "int" else float(value)

    if spec.scale is not None and isinstance(value, (int, float)) and not isinstance(value, bool):
        value = value * spec.scale
        if spec.type == "int" and float(value).is_integer():
            value = int(value)

    raw_value = value
    if spec.type == "bitmask" and isinstance(value, list):
        if spec.bits:
            value = [spec.bits.get(bit, f"Bit {bit}") for bit in value]
    elif spec.map is not None and value is not None:
        value = spec.map.get(str(value), value)
    return value, raw_value


def is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == "00:00:00:00:00:00"
