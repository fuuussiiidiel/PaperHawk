import pytest

from paperhawk.profiles import parse_profile

VALID = """
id: test-vendor
name: Test
extends: generic-printer-mib
detect:
  sysObjectID_prefix: "1.3.6.1.4.1.9999"
metrics:
  firmware:
    oid: .1.3.6.1.4.1.9999.1.0.
    map: {1: an, 2: aus}
"""


def test_valid_profile_is_normalized():
    spec = parse_profile(VALID)
    assert spec.detect.sysObjectID_prefix == ["1.3.6.1.4.1.9999"]
    assert spec.metrics["firmware"].oid == "1.3.6.1.4.1.9999.1.0"
    assert spec.metrics["firmware"].map == {"1": "an", "2": "aus"}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("id: x\nname: X\nmetrics:\n  fw: {oid: '<per snmpwalk verifizieren>'}", "ungültige OID"),
        ("id: x\nname: X\nunbekannt: 1", "unbekannt"),
        ("id: X Y\nname: X", "id"),
        ("name: X", "id"),
        ("id: x\nname: X\nmetrics:\n  a: {oid: 1.3.6, regex: '('}", "regulärer Ausdruck"),
        ("id: x\nname: X\nmetrics:\n  a: {oid: 1.3.6, bits: {0: x}}", "bitmask"),
        ("id: x\nname: X\nmetrics:\n  a: {oid: 1.3.6, method: set}", "method"),
        ("- nur eine Liste", "YAML-Objekt"),
        ("id: [kaputt", "YAML-Fehler"),
    ],
)
def test_invalid_profiles_have_clear_messages(text, message):
    with pytest.raises(ValueError, match=message):
        parse_profile(text)
