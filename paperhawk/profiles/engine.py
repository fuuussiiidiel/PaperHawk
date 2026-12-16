"""Profil-Engine: erkennt das passende Profil und liest alle Werte eines Druckers aus."""

from __future__ import annotations

import time
from typing import Any

from paperhawk.plugins import PluginContext, get_plugin
from paperhawk.profiles.registry import ProfileRegistry
from paperhawk.profiles.result import MetricResult, ProbeResult
from paperhawk.profiles.schema import MetricSpec, Profile, TableSpec
from paperhawk.profiles.transform import ConversionError, apply_spec, decode_text, is_empty
from paperhawk.snmp.oid import oid_key, suffix
from paperhawk.snmp.source import SnmpAccessDenied, SnmpError, SnmpSource, SnmpTimeout, SnmpValue

SYS_DESCR = "1.3.6.1.2.1.1.1.0"
SYS_OBJECT_ID = "1.3.6.1.2.1.1.2.0"


class _WalkCache:
    """Jede Wurzel-OID nur einmal walken, auch wenn mehrere Werte sie nutzen."""

    def __init__(self, source: SnmpSource) -> None:
        self._source = source
        self._cache: dict[str, dict[str, SnmpValue] | SnmpError] = {}

    async def walk(self, root: str) -> dict[str, SnmpValue]:
        if root not in self._cache:
            try:
                self._cache[root] = await self._source.walk(root)
            except (SnmpTimeout, SnmpAccessDenied):
                raise
            except SnmpError as exc:
                self._cache[root] = exc
        cached = self._cache[root]
        if isinstance(cached, SnmpError):
            raise cached
        return cached


def _aggregate(values: list[tuple[str, Any]], how: str) -> Any:
    """Fasst walk-Ergebnisse [(index, wert), …] zusammen."""
    if how == "list":
        return [v for _, v in values if v is not None]
    if how == "dict":
        return {idx: v for idx, v in values}
    if how == "sum":
        numbers = [v for _, v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
        return sum(numbers) if numbers else None
    if how == "first_nonempty":
        return next((v for _, v in values if not is_empty(v)), None)
    return next((v for _, v in values if v is not None), None)


async def _eval_metric(
    name: str, spec: MetricSpec, gets: dict[str, SnmpValue | None], walks: _WalkCache
) -> MetricResult:
    result = MetricResult(label=spec.label or name, unit=spec.unit)
    try:
        if spec.method == "get":
            result.value, result.raw = apply_spec(gets.get(spec.oid), spec)
        else:
            rows = await walks.walk(spec.oid)
            converted = [(suffix(oid, spec.oid), apply_spec(value, spec)) for oid, value in rows.items()]
            result.value = _aggregate([(i, v[0]) for i, v in converted], spec.aggregate)
            result.raw = _aggregate([(i, v[1]) for i, v in converted], spec.aggregate)
    except (SnmpTimeout, SnmpAccessDenied):
        raise
    except (SnmpError, ConversionError) as exc:
        result.error = str(exc)
    return result


async def _eval_table(spec: TableSpec, walks: _WalkCache) -> tuple[list[dict[str, Any]], list[str]]:
    rows: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for col_name, col in spec.columns.items():
        try:
            data = await walks.walk(col.oid)
        except (SnmpTimeout, SnmpAccessDenied):
            raise
        except SnmpError as exc:
            errors.append(f"Spalte {col_name}: {exc}")
            continue
        for oid, raw in data.items():
            index = suffix(oid, col.oid)
            row = rows.setdefault(index, {"index": index})
            try:
                value, raw_value = apply_spec(raw, col)
            except ConversionError as exc:
                errors.append(f"Spalte {col_name}[{index}]: {exc}")
                continue
            row[col_name] = value
            if col.map is not None or col.bits is not None:
                row[f"{col_name}_raw"] = raw_value
    ordered = [rows[k] for k in sorted(rows, key=oid_key)]
    return ordered, errors


async def has_subtree(source: SnmpSource, root: str) -> bool:
    """Liefert das Gerät mindestens einen Wert unterhalb von `root`? (eine GETNEXT-Anfrage)"""
    first = getattr(source, "first_under", None)
    if first is not None:
        return await first(root)
    return bool(await source.walk(root))


async def present_roots(source: SnmpSource, roots: list[str]) -> set[str]:
    found = set()
    for root in roots:
        try:
            if await has_subtree(source, root):
                found.add(root)
        except (SnmpTimeout, SnmpAccessDenied):
            raise
        except SnmpError:
            continue
    return found


async def identify(source: SnmpSource) -> tuple[str | None, str | None]:
    """Liest sysObjectID und sysDescr (wirft SnmpTimeout, wenn das Gerät nicht antwortet)."""
    ident = await source.get([SYS_OBJECT_ID, SYS_DESCR])
    oid_value = ident.get(SYS_OBJECT_ID)
    descr_value = ident.get(SYS_DESCR)
    sys_object_id = str(oid_value.value) if oid_value and oid_value.value is not None else None
    sys_descr = None
    if descr_value is not None and descr_value.value is not None:
        sys_descr = (
            decode_text(descr_value.value) if isinstance(descr_value.value, bytes) else str(descr_value.value)
        )
    return sys_object_id, sys_descr


async def evaluate(
    source: SnmpSource, profile: Profile, result: ProbeResult, options: dict | None = None
) -> ProbeResult:
    """Liest alle Werte eines Profils und füllt `result`."""
    walks = _WalkCache(source)
    get_oids = sorted({m.oid for m in profile.metrics.values() if m.method == "get"}, key=oid_key)
    gets = await source.get(get_oids) if get_oids else {}

    for name, spec in profile.metrics.items():
        result.metrics[name] = await _eval_metric(name, spec, gets, walks)

    for name, spec in profile.tables.items():
        rows, errors = await _eval_table(spec, walks)
        result.tables[name] = rows
        result.table_labels[name] = spec.label or name
        result.errors.extend(f"Tabelle {name}: {e}" for e in errors)

    if profile.web_ui.url:
        result.web_ui_url = profile.web_ui.url.format(ip=result.host, host=result.host)

    context = PluginContext(source=source, profile=profile, options=options or {})
    for plugin_name in profile.plugins:
        plugin = get_plugin(plugin_name)
        if plugin is None:
            result.errors.append(f"Plugin '{plugin_name}' nicht gefunden")
            continue
        try:
            await plugin.process(result, context)
        except (SnmpTimeout, SnmpAccessDenied):
            raise
        except Exception as exc:  # Plugin-Fehler dürfen die Abfrage nicht abbrechen
            result.errors.append(f"Plugin '{plugin_name}': {exc}")
    return result


async def probe(
    source: SnmpSource,
    registry: ProfileRegistry,
    host: str,
    profile_id: str | None = None,
    options: dict | None = None,
) -> ProbeResult:
    """Fragt einen Drucker vollständig ab: Erkennung -> Profil -> Werte -> Plugins.

    `options`: Laufzeit-Einstellungen für Plugins (z. B. low_supply_percent)."""
    started = time.monotonic()
    result = ProbeResult(host=host)
    try:
        result.sys_object_id, result.sys_descr = await identify(source)
        if result.sys_object_id is None and result.sys_descr is None:
            result.errors.append("Gerät liefert weder sysObjectID noch sysDescr")

        if profile_id:
            profile = registry.get(profile_id)
            if profile is None:
                result.errors.append(f"Profil '{profile_id}' nicht gefunden")
                return result
        else:
            profile = registry.detect(result.sys_object_id, result.sys_descr)
            if profile is None or (profile.detect and profile.detect.fallback):
                # nichts Eindeutiges: Herstellerzweige nachsehen (Geräte mit leerer sysObjectID)
                present = await present_roots(source, registry.presence_roots())
                result.present = sorted(present)
                if present:
                    profile = registry.detect(result.sys_object_id, result.sys_descr, present) or profile
            if profile is None:
                result.errors.append("Kein passendes Profil gefunden")
                return result

        result.profile_id = profile.id
        result.profile_name = profile.name
        result.profile_chain = profile.chain
        await evaluate(source, profile, result, options)
    except SnmpTimeout as exc:
        result.reachable = False
        result.errors.append(str(exc))
    except SnmpAccessDenied as exc:
        # keine verwertbaren Daten -> wie nicht erreichbar behandeln, aber eigener Zustand
        result.reachable = False
        result.access_denied = True
        result.errors.append(str(exc))
    except SnmpError as exc:
        result.errors.append(str(exc))
    finally:
        result.duration_ms = int((time.monotonic() - started) * 1000)
    return result
