"""Laden, Vererbung und Erkennung von Profilen."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml
from pydantic import ValidationError

from paperhawk.profiles.schema import Profile, ProfileSpec, TableSpec, WebUiSpec
from paperhawk.snmp.oid import is_under

log = logging.getLogger(__name__)

Origin = Literal["builtin", "custom", "inline"]


@dataclass
class ProfileError:
    """Ein Profil konnte nicht geladen werden – die Anwendung läuft trotzdem weiter."""

    source: str
    message: str
    profile_id: str | None = None

    def __str__(self) -> str:
        who = f" [{self.profile_id}]" if self.profile_id else ""
        return f"{self.source}{who}: {self.message}"


def format_validation_error(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors():
        location = ".".join(str(p) for p in err["loc"]) or "(Profil)"
        parts.append(f"{location}: {err['msg']}")
    return "; ".join(parts)


def parse_profile(text: str, source: str = "<text>") -> ProfileSpec:
    """Prüft einen YAML-Text und liefert das Profil – wirft ValueError mit klarer Meldung."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"YAML-Fehler: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("Profil muss ein YAML-Objekt (Schlüssel: Wert) sein")
    try:
        return ProfileSpec.model_validate(data)
    except ValidationError as exc:
        raise ValueError(format_validation_error(exc)) from exc


@dataclass
class _Entry:
    spec: ProfileSpec
    source: str
    origin: Origin


@dataclass
class ProfileRegistry:
    """Alle geladenen Profile. Fehlerhafte Profile landen in `errors` statt abzubrechen."""

    profiles: dict[str, Profile] = field(default_factory=dict)
    errors: list[ProfileError] = field(default_factory=list)

    # ------------------------------------------------------------------ Laden
    @classmethod
    def load(
        cls,
        builtin_dir: str | Path | None = None,
        custom_dir: str | Path | None = None,
        known_plugins: Iterable[str] | None = None,
    ) -> ProfileRegistry:
        registry = cls()
        entries: dict[str, _Entry] = {}
        for directory, origin in ((builtin_dir, "builtin"), (custom_dir, "custom")):
            if directory is None:
                continue
            layer: dict[str, _Entry] = {}
            for path in _profile_files(Path(directory)):
                entry = registry._read_file(path, origin)  # type: ignore[arg-type]
                if entry is None:
                    continue
                if entry.spec.id in layer:
                    registry.errors.append(
                        ProfileError(
                            str(path),
                            f"id doppelt vergeben (bereits in {layer[entry.spec.id].source})",
                            entry.spec.id,
                        )
                    )
                    continue
                layer[entry.spec.id] = entry
            # eigene Profile überschreiben mitgelieferte gleicher id
            entries.update(layer)
        registry._resolve_all(entries, known_plugins)
        return registry

    @classmethod
    def from_specs(
        cls, specs: Iterable[ProfileSpec], known_plugins: Iterable[str] | None = None
    ) -> ProfileRegistry:
        registry = cls()
        entries = {s.id: _Entry(s, f"<{s.id}>", "inline") for s in specs}
        registry._resolve_all(entries, known_plugins)
        return registry

    def _read_file(self, path: Path, origin: Origin) -> _Entry | None:
        try:
            spec = parse_profile(path.read_text(encoding="utf-8"), str(path))
        except (OSError, ValueError) as exc:
            self.errors.append(ProfileError(str(path), str(exc)))
            log.warning("Profil übersprungen: %s: %s", path, exc)
            return None
        return _Entry(spec, str(path), origin)

    # ------------------------------------------------------------- Vererbung
    def _resolve_all(self, entries: dict[str, _Entry], known_plugins: Iterable[str] | None) -> None:
        known = set(known_plugins) if known_plugins is not None else None
        cache: dict[str, Profile | None] = {}

        def resolve(pid: str, stack: tuple[str, ...]) -> Profile | None:
            if pid in cache:
                return cache[pid]
            entry = entries[pid]
            spec = entry.spec
            parent: Profile | None = None
            if spec.extends:
                if spec.extends in stack:
                    loop = " -> ".join((*stack, spec.extends))
                    self.errors.append(ProfileError(entry.source, f"Zirkuläre Vererbung: {loop}", pid))
                    cache[pid] = None
                    return None
                if spec.extends not in entries:
                    self.errors.append(
                        ProfileError(entry.source, f"Basisprofil '{spec.extends}' nicht gefunden", pid)
                    )
                    cache[pid] = None
                    return None
                parent = resolve(spec.extends, (*stack, pid))
                if parent is None:
                    if pid not in {e.profile_id for e in self.errors}:
                        self.errors.append(
                            ProfileError(entry.source, f"Basisprofil '{spec.extends}' ist fehlerhaft", pid)
                        )
                    cache[pid] = None
                    return None
            profile = merge(parent, spec, source=entry.source, origin=entry.origin)
            if known is not None:
                unknown = [p for p in profile.plugins if p not in known]
                if unknown:
                    self.errors.append(
                        ProfileError(entry.source, f"Unbekannte Plugins: {', '.join(unknown)}", pid)
                    )
                    cache[pid] = None
                    return None
            cache[pid] = profile
            return profile

        for pid in entries:
            profile = resolve(pid, ())
            if profile is not None:
                self.profiles[pid] = profile

    # ------------------------------------------------------------- Erkennung
    def presence_roots(self) -> list[str]:
        """Alle OIDs, deren Vorhandensein ein aktives Profil zur Erkennung nutzt."""
        roots = {r for p in self.profiles.values() if p.enabled and p.detect for r in p.detect.oid_present}
        return sorted(roots)

    def detect(
        self,
        sys_object_id: str | None,
        sys_descr: str | None,
        present: set[str] | frozenset[str] = frozenset(),
    ) -> Profile | None:
        """Wählt das am besten passende aktive Profil.

        Rangfolge: echter Treffer vor Rückfallprofil, dann höhere `priority`,
        dann längerer sysObjectID-Präfix (spezifischer).
        """
        best: tuple[tuple[int, int, int], Profile] | None = None
        descr = (sys_descr or "").lower()
        for profile in self.profiles.values():
            if not profile.enabled or profile.detect is None:
                continue
            det = profile.detect
            prefix_len = 0
            if sys_object_id:
                for prefix in det.sysObjectID_prefix:
                    if is_under(sys_object_id, prefix):
                        prefix_len = max(prefix_len, len(prefix.split(".")))
            text_hit = any(word.lower() in descr for word in det.sysDescr_contains if word)
            present_hit = any(root in present for root in det.oid_present)
            if prefix_len or text_hit or present_hit:
                score = (1, profile.priority, prefix_len)
            elif det.fallback:
                score = (0, profile.priority, 0)
            else:
                continue
            if best is None or score > best[0]:
                best = (score, profile)
        return best[1] if best else None

    def get(self, profile_id: str) -> Profile | None:
        return self.profiles.get(profile_id)


def _profile_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    files = [p for p in directory.rglob("*") if p.suffix in (".yaml", ".yml") and p.is_file()]
    return sorted(files)


def merge(
    parent: Profile | None,
    spec: ProfileSpec,
    source: str | None = None,
    origin: Origin = "inline",
) -> Profile:
    """Wendet ein Kindprofil auf ein (aufgelöstes) Elternprofil an."""
    metrics = dict(parent.metrics) if parent else {}
    for name, metric in spec.metrics.items():
        if metric is None:
            metrics.pop(name, None)
        else:
            metrics[name] = metric

    tables: dict[str, TableSpec] = {
        k: v.model_copy(deep=True) for k, v in (parent.tables if parent else {}).items()
    }
    for name, table in spec.tables.items():
        if table is None:
            tables.pop(name, None)
            continue
        base = tables.get(name)
        columns = dict(base.columns) if base else {}
        for col_name, col in table.columns.items():
            if col is None:
                columns.pop(col_name, None)
            else:
                columns[col_name] = col
        tables[name] = TableSpec(label=table.label or (base.label if base else None), columns=columns)

    web_ui = WebUiSpec(
        url=(spec.web_ui.url if spec.web_ui and spec.web_ui.url else None)
        or (parent.web_ui.url if parent else None)
    )

    plugins = list(parent.plugins) if parent else []
    for plugin in spec.plugins:
        if plugin not in plugins:
            plugins.append(plugin)

    return Profile(
        id=spec.id,
        name=spec.name,
        description=spec.description,
        priority=spec.priority,
        enabled=spec.enabled,
        detect=spec.detect,
        metrics=metrics,
        tables=tables,
        web_ui=web_ui,
        plugins=plugins,
        chain=[spec.id, *(parent.chain if parent else [])],
        source=source,
        origin=origin,
    )
