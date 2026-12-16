import pytest

from paperhawk.plugins.printer_mib import supply_percent, supply_state


@pytest.mark.parametrize(
    ("level", "max_capacity", "expected"),
    [
        (2400, 3000, 80),
        (0, 3000, 0),
        (3000, 3000, 100),
        (3500, 3000, 100),  # unplausibel -> auf 100 begrenzt
        (-1, 3000, None),  # sonstiges
        (-2, 3000, None),  # unbekannt
        (-3, 3000, None),  # noch etwas vorhanden
        (50, -2, None),  # Max. unbekannt
        (50, 0, None),
        (None, 100, None),
    ],
)
def test_supply_percent(level, max_capacity, expected):
    assert supply_percent(level, max_capacity) == expected


def test_supply_state():
    assert supply_state(80, 80) == "ok"
    assert supply_state(10, 10) == "low"
    assert supply_state(0, 0) == "empty"
    assert supply_state(-3, None) == "some_remaining"
    assert supply_state(-2, None) == "unknown"
