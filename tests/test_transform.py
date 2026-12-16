import pytest

from paperhawk.profiles.schema import MetricSpec
from paperhawk.profiles.transform import ConversionError, apply_spec, bitmask_bits, convert_type
from paperhawk.snmp.source import SnmpValue


def spec(**kwargs) -> MetricSpec:
    return MetricSpec(oid="1.3.6.1", **kwargs)


def test_string_strips_nul_and_falls_back_to_latin1():
    assert apply_spec(SnmpValue(4, b"  Text\x00\x00 "), spec())[0] == "Text"
    assert apply_spec(SnmpValue(4, "Größe".encode("latin-1")), spec())[0] == "Größe"


def test_numbers():
    assert apply_spec(SnmpValue(2, 42), spec(type="int"))[0] == 42
    assert apply_spec(SnmpValue(4, b"42"), spec(type="int"))[0] == 42
    assert apply_spec(SnmpValue(67, 12345), spec(type="int", scale=0.01))[0] == pytest.approx(123.45)
    assert apply_spec(SnmpValue(2, 500), spec(type="int", scale=0.1))[0] == 50
    with pytest.raises(ConversionError):
        convert_type(SnmpValue(4, b"abc"), "int")


def test_bool_truthvalue():
    assert apply_spec(SnmpValue(2, 1), spec(type="bool"))[0] is True
    assert apply_spec(SnmpValue(2, 2), spec(type="bool"))[0] is False


def test_hex_and_mac():
    assert apply_spec(SnmpValue(4, b"\x01\xab"), spec(type="hex"))[0] == "01ab"
    assert (
        apply_spec(SnmpValue(4, bytes([0, 0x1B, 0xA9, 1, 2, 3])), spec(type="mac"))[0] == "00:1B:A9:01:02:03"
    )
    assert apply_spec(SnmpValue(4, b"00-1b-a9-01-02-03"), spec(type="mac"))[0] == "00:1B:A9:01:02:03"
    assert apply_spec(SnmpValue(4, b""), spec(type="mac"))[0] is None


def test_regex_and_map():
    value, raw = apply_spec(SnmpValue(4, b"Firmware Ver.1.23 (2024)"), spec(regex=r"Ver\.(\S+)"))
    assert value == "1.23"
    assert apply_spec(SnmpValue(4, b"nix"), spec(regex=r"Ver\.(\S+)"))[0] is None
    value, raw = apply_spec(SnmpValue(2, 3), spec(type="int", map={"3": "bereit"}))
    assert (value, raw) == ("bereit", 3)
    # unbekannte Werte bleiben erhalten
    assert apply_spec(SnmpValue(2, 9), spec(type="int", map={"3": "bereit"}))[0] == 9


def test_bitmask_octetstring_msb_first():
    # 0x20 = Bit 2 (lowToner), 0x01 im 2. Byte = Bit 15
    assert bitmask_bits(SnmpValue(4, bytes([0x20, 0x01]))) == [2, 15]
    assert bitmask_bits(SnmpValue(4, bytes([0x80]))) == [0]
    assert bitmask_bits(SnmpValue(4, b"\x00")) == []


def test_bitmask_integer_lsb_first():
    assert bitmask_bits(SnmpValue(2, 0b101)) == [0, 2]


def test_bitmask_labels():
    value, raw = apply_spec(SnmpValue(4, bytes([0x24])), spec(type="bitmask", bits={2: "Toner fast leer"}))
    assert raw == [2, 5]
    assert value == ["Toner fast leer", "Bit 5"]


def test_missing_value():
    assert apply_spec(None, spec()) == (None, None)
