"""Alle mitgelieferten Profile müssen fehlerfrei laden."""

import pytest


def test_builtin_profiles_load_without_errors(builtin_registry):
    assert builtin_registry.errors == []
    assert {"generic-printer-mib", "brother", "hp", "ricoh", "epson"} <= set(builtin_registry.profiles)


@pytest.mark.parametrize(
    ("sys_object_id", "sys_descr", "expected"),
    [
        ("1.3.6.1.4.1.2435.2.3.9.1", "", "brother"),
        ("1.3.6.1.4.1.11.2.3.9.1", "", "hp"),
        ("1.3.6.1.4.1.367.1.1", "", "ricoh"),
        ("1.3.6.1.4.1.1248.1.1", "", "epson"),
        ("1.3.6.1.4.1.99999.1", "RICOH MP C3004", "ricoh"),
        ("1.3.6.1.4.1.99999.1", "HP LaserJet Pro M404", "hp"),
        ("1.3.6.1.4.1.99999.1", "Unbekannter Drucker", "generic-printer-mib"),
        (None, None, "generic-printer-mib"),
    ],
)
def test_vendor_detection(builtin_registry, sys_object_id, sys_descr, expected):
    assert builtin_registry.detect(sys_object_id, sys_descr).id == expected


def test_vendor_profiles_inherit_generic_metrics(builtin_registry):
    for vendor in ("brother", "hp", "ricoh", "epson"):
        profile = builtin_registry.get(vendor)
        assert profile.chain == [vendor, "generic-printer-mib"]
        assert {"serial", "firmware", "page_count", "error_state"} <= set(profile.metrics)
        assert "supplies" in profile.tables
        assert profile.plugins[0] == "printer_mib"  # Hersteller-Plugins laufen danach
    assert builtin_registry.get("brother").plugins == ["printer_mib", "brother"]
