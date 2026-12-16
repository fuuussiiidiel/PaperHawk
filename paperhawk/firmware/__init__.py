"""Firmware: Abgleich installierter Versionen mit der hinterlegten Referenz je Modell.

Später: Update-Aufträge und Update-Rezepte je Hersteller/Modell.
"""

from paperhawk.firmware.compare import FirmwareStatus, compare_versions, firmware_status

__all__ = ["FirmwareStatus", "compare_versions", "firmware_status"]
