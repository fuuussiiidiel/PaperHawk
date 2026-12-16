"""Plugin-Schnittstelle für Sonderfälle, die sich nicht deklarativ im Profil abbilden lassen.

Ein Plugin bearbeitet das Abfrageergebnis nach der deklarativen Auswertung nach.
Quellen für Plugins (aus Sicherheitsgründen KEIN Hochladen über die Weboberfläche):
  1. mitgelieferte Module in paperhawk/plugins/
  2. installierte Python-Pakete über den Entry-Point "paperhawk.plugins"
"""

from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from paperhawk.profiles.result import ProbeResult
    from paperhawk.profiles.schema import Profile
    from paperhawk.snmp.source import SnmpSource

log = logging.getLogger(__name__)

_BUILTIN_MODULES = [
    "paperhawk.plugins.printer_mib",
    "paperhawk.plugins.brother",
    "paperhawk.plugins.ricoh",
    "paperhawk.plugins.kyocera",
]
_REGISTRY: dict[str, Plugin] = {}
_loaded = False


@dataclass
class PluginContext:
    source: SnmpSource  # für zusätzliche (lesende) Abfragen
    profile: Profile
    options: dict = field(default_factory=dict)  # Laufzeit-Einstellungen, z. B. low_supply_percent


class Plugin:
    """Basisklasse. Unterklassen setzen `name` und überschreiben `process`."""

    name: ClassVar[str]
    description: ClassVar[str] = ""

    async def process(self, result: ProbeResult, context: PluginContext) -> None:
        raise NotImplementedError


def register(cls: type[Plugin]) -> type[Plugin]:
    """Klassendekorator: registriert ein Plugin unter seinem `name`."""
    if not getattr(cls, "name", None):
        raise ValueError(f"Plugin {cls.__name__} hat keinen Namen")
    _REGISTRY[cls.name] = cls()
    return cls


def _load() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    for module in _BUILTIN_MODULES:
        importlib.import_module(module)
    for ep in entry_points(group="paperhawk.plugins"):
        try:
            ep.load()
        except Exception as exc:  # fehlerhafte Fremd-Plugins nicht fatal
            log.warning("Plugin %s konnte nicht geladen werden: %s", ep.name, exc)


def get_plugin(name: str) -> Plugin | None:
    _load()
    return _REGISTRY.get(name)


def available_plugins() -> dict[str, Plugin]:
    _load()
    return dict(_REGISTRY)
