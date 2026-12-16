import pytest

from paperhawk.firmware import FirmwareStatus, compare_versions, firmware_status


@pytest.mark.parametrize(
    ("installed", "target", "expected"),
    [
        ("20210408", "20230115", -1),  # HP-Datumscode
        ("20230115", "20210408", 1),
        ("20210408", "20210408", 0),
        ("1.9", "1.10", -1),  # numerisch, nicht als Text
        ("1.03", "1.3", 0),  # führende Nullen sind gleichwertig
        ("Ver.P", "Ver.Q", -1),  # Brother-Buchstaben
        ("ver.q", "Ver.Q", 0),
        ("V2.0", "V2.0.1", -1),
        ("RD14I8", "RD15A1", -1),  # Epson-artig
        ("abc", "", None),
    ],
)
def test_compare_natural(installed, target, expected):
    assert compare_versions(installed, target) == expected


def test_compare_exact():
    assert compare_versions("1.9", "1.10", "exact") is None
    assert compare_versions("1.10", "1.10", "exact") == 0


def test_status():
    assert firmware_status("20210408", None) == FirmwareStatus.NO_REFERENCE
    assert firmware_status(None, "20230115") == FirmwareStatus.UNKNOWN
    assert firmware_status("20210408", "20230115") == FirmwareStatus.OUTDATED
    assert firmware_status("20230115", "20230115") == FirmwareStatus.CURRENT
    assert firmware_status("20240101", "20230115") == FirmwareStatus.NEWER
    assert firmware_status("1.9", "1.10", "exact") == FirmwareStatus.DIFFERENT
