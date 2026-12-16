"""Profilverwaltung über die Weboberfläche.

Eigene Profile werden als YAML-Dateien in profiles/custom/ gespeichert (auch per WinSCP
sichtbar). Mitgelieferte Profile sind schreibgeschützt; "Anpassen" legt eine eigene Datei mit
gleicher id an, die das mitgelieferte Profil überschreibt.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from paperhawk.db.models import Printer, User
from paperhawk.plugins import available_plugins
from paperhawk.profiles import ProbeResult, ProfileRegistry, ProfileSpec, parse_profile
from paperhawk.profiles.engine import probe
from paperhawk.web.access import require_superadmin
from paperhawk.web.security import DB

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/profiles", tags=["Profile"])

TEMPLATE = """# Eigenes Profil – Beispiel für ein Modellprofil.
# OIDs nie raten: mit "paperhawk walk <IP>" aufzeichnen und hier mit Kommentar belegen
# (Modell, Firmware, Datum).
id: mein-profil
name: Mein Profil
extends: generic-printer-mib     # oder ein Herstellerprofil, z. B. hp, brother, ricoh, epson, kyocera
priority: 60                     # höher = gewinnt bei mehreren Treffern

detect:                          # Treffer, wenn EINE Bedingung zutrifft
  sysObjectID_prefix: []
  sysDescr_contains: []
  oid_present: []                # Gerät hat Werte unter dieser OID (z. B. Herstellerzweig)

metrics: {}
#  firmware:
#    label: Firmware
#    oid: 1.3.6.1.4.1.xxxx.y.z.0
#    method: get                  # get | walk
#    type: string                 # string | int | float | bool | hex | mac | bitmask | oid

web_ui:
  url: "http://{ip}/"
"""


# ---------------------------------------------------------------- Modelle
class ProfileListItem(BaseModel):
    id: str
    name: str
    description: str | None
    extends: str | None
    priority: int
    enabled: bool
    origin: str  # builtin | custom
    overrides_builtin: bool
    detect: list[str]
    fallback: bool
    metrics: int
    tables: list[str]
    plugins: list[str]
    printers: int


class ProfileErrorItem(BaseModel):
    source: str
    message: str
    profile_id: str | None


class ProfileList(BaseModel):
    profiles: list[ProfileListItem]
    errors: list[ProfileErrorItem]
    custom_dir: str


class ProfileDetail(BaseModel):
    id: str
    origin: str
    editable: bool
    overrides_builtin: bool
    yaml: str
    builtin_yaml: str | None
    resolved: dict[str, Any]


class DraftIn(BaseModel):
    yaml: str = Field(max_length=200_000)
    original_id: str | None = None  # beim Bearbeiten: bisherige id


class MatchItem(BaseModel):
    id: int
    display_name: str
    host: str
    model: str | None
    current_profile: str | None


class CheckResult(BaseModel):
    ok: bool
    errors: list[str]
    id: str | None = None
    name: str | None = None
    chain: list[str] = []
    matches: list[MatchItem] = []  # Drucker, die mit dem Entwurf dieses Profil bekämen
    loses: list[MatchItem] = []  # Drucker, die dieses Profil bisher hatten und verlieren würden


class TestIn(DraftIn):
    printer_id: int


# ---------------------------------------------------------------- Hilfen
def _dirs(request: Request) -> tuple[Path, Path]:
    settings = request.app.state.settings
    return Path(settings.builtin_profiles_dir), Path(settings.profiles.custom_dir)


def _files_by_id(directory: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    if not directory.is_dir():
        return found
    for path in sorted(directory.rglob("*")):
        if path.suffix not in (".yaml", ".yml") or not path.is_file():
            continue
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(data, dict) and isinstance(data.get("id"), str):
            found.setdefault(data["id"], path)
    return found


def reload_registry(request: Request) -> ProfileRegistry:
    builtin, custom = _dirs(request)
    registry = ProfileRegistry.load(builtin, custom, known_plugins=available_plugins().keys())
    request.app.state.registry = registry  # atomar ersetzen
    for error in registry.errors:
        log.warning("Profil übersprungen: %s", error)
    request.app.state.cluster.reload_registry()  # die übrigen Server-Prozesse ebenfalls
    return registry


def _all_specs(request: Request) -> dict[str, tuple[ProfileSpec, str]]:
    """Alle gültigen Profil-Dateien (eigene überschreiben mitgelieferte)."""
    builtin, custom = _dirs(request)
    specs: dict[str, tuple[ProfileSpec, str]] = {}
    for directory, origin in ((builtin, "builtin"), (custom, "custom")):
        for pid, path in _files_by_id(directory).items():
            try:
                specs[pid] = (parse_profile(path.read_text(encoding="utf-8"), str(path)), origin)
            except (OSError, ValueError):
                continue
    return specs


def _draft_registry(request: Request, body: DraftIn) -> tuple[ProfileRegistry, ProfileSpec]:
    try:
        spec = parse_profile(body.yaml)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    specs = {pid: s for pid, (s, _) in _all_specs(request).items()}
    if body.original_id and body.original_id != spec.id:
        specs.pop(body.original_id, None)
    specs[spec.id] = spec
    return ProfileRegistry.from_specs(specs.values(), known_plugins=available_plugins().keys()), spec


def _identity(printer: Printer) -> tuple[str | None, str | None, set[str]]:
    result = printer.last_result or {}
    return result.get("sys_object_id"), result.get("sys_descr"), set(result.get("present") or [])


def _match_item(printer: Printer) -> MatchItem:
    return MatchItem(
        id=printer.id,
        display_name=printer.name or printer.sys_name or printer.model or printer.host,
        host=printer.host,
        model=printer.model,
        current_profile=printer.profile_id,
    )


def _check(request: Request, body: DraftIn, db: Session) -> CheckResult:
    try:
        registry, spec = _draft_registry(request, body)
    except HTTPException as exc:
        return CheckResult(ok=False, errors=[str(exc.detail)])
    errors = [e.message for e in registry.errors if e.profile_id == spec.id]
    if spec.id not in registry.profiles and not errors:
        errors = ["Profil konnte nicht aufgelöst werden."]
    if errors:
        return CheckResult(ok=False, errors=errors, id=spec.id, name=spec.name)
    matches, loses = [], []
    own_ids = {pid for pid in (spec.id, body.original_id) if pid}
    for printer in db.scalars(select(Printer)):
        if printer.profile_override:
            new_id = printer.profile_override if printer.profile_override in registry.profiles else None
        else:
            detected = registry.detect(*_identity(printer))
            new_id = detected.id if detected else None
        if new_id == spec.id:
            matches.append(_match_item(printer))
        elif printer.profile_id in own_ids:
            loses.append(_match_item(printer))
    return CheckResult(
        ok=True,
        errors=[],
        id=spec.id,
        name=spec.name,
        chain=registry.profiles[spec.id].chain,
        matches=matches,
        loses=loses,
    )


def _printer_counts(db: Session) -> dict[str, int]:
    counts: dict[str, int] = {}
    for profile_id in db.scalars(select(Printer.profile_id)):
        if profile_id:
            counts[profile_id] = counts.get(profile_id, 0) + 1
    return counts


# ---------------------------------------------------------------- Endpunkte
@router.get("", response_model=ProfileList)
def list_profiles(request: Request, _: User = Depends(require_superadmin), db: Session = DB):
    registry = request.app.state.registry
    builtin, custom = _dirs(request)
    builtin_ids = set(_files_by_id(builtin))
    counts = _printer_counts(db)
    items = []
    for profile in registry.profiles.values():
        det = profile.detect
        items.append(
            ProfileListItem(
                id=profile.id,
                name=profile.name,
                description=profile.description,
                extends=profile.chain[1] if len(profile.chain) > 1 else None,
                priority=profile.priority,
                enabled=profile.enabled,
                origin=profile.origin,
                overrides_builtin=profile.origin == "custom" and profile.id in builtin_ids,
                detect=(
                    list(det.sysObjectID_prefix)
                    + [f"„{w}“" for w in det.sysDescr_contains]
                    + [f"{o} vorhanden" for o in det.oid_present]
                )
                if det
                else [],
                fallback=bool(det and det.fallback),
                metrics=len(profile.metrics),
                tables=list(profile.tables),
                plugins=profile.plugins,
                printers=counts.get(profile.id, 0),
            )
        )
    items.sort(key=lambda p: (len(registry.profiles[p.id].chain), p.name.lower()))
    return ProfileList(
        profiles=items,
        errors=[
            ProfileErrorItem(source=e.source, message=e.message, profile_id=e.profile_id)
            for e in registry.errors
        ],
        custom_dir=str(custom),
    )


@router.get("/template")
def template(_: User = Depends(require_superadmin)) -> dict[str, str]:
    return {"yaml": TEMPLATE}


@router.post("/reload", response_model=ProfileList)
def reload(request: Request, admin: User = Depends(require_superadmin), db: Session = DB):
    reload_registry(request)
    return list_profiles(request, admin, db)


@router.post("/check", response_model=CheckResult)
def check(body: DraftIn, request: Request, _: User = Depends(require_superadmin), db: Session = DB):
    return _check(request, body, db)


@router.post("/test")
async def test_draft(body: TestIn, request: Request, _: User = Depends(require_superadmin)) -> dict[str, Any]:
    """Fragt einen Drucker mit dem (ungespeicherten) Entwurf ab – nur lesend."""
    registry, spec = _draft_registry(request, body)
    if spec.id not in registry.profiles:
        errors = [e.message for e in registry.errors if e.profile_id == spec.id]
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "; ".join(errors) or "Profil ungültig.")
    with request.app.state.db.session() as session:
        printer = session.get(Printer, body.printer_id)
        if printer is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Drucker nicht gefunden.")
        host = printer.host
    with request.app.state.db.session() as session:
        printer = session.get(Printer, body.printer_id)
        credentials = (
            request.app.state.poller.credentials(session, printer)[0]
            if request.app.state.poller.credentials
            else None
        )
    factory = request.app.state.poller.source_factory
    source = (
        factory(host, credentials, port=printer.snmp_port)
        if printer.snmp_port
        else factory(host, credentials)
    )
    try:
        result: ProbeResult = await probe(source, registry, host, profile_id=spec.id)
    finally:
        await source.close()
    return result.model_dump(mode="json")


@router.get("/{profile_id}", response_model=ProfileDetail)
def get_profile(profile_id: str, request: Request, _: User = Depends(require_superadmin)):
    builtin, custom = _dirs(request)
    custom_files, builtin_files = _files_by_id(custom), _files_by_id(builtin)
    path = custom_files.get(profile_id) or builtin_files.get(profile_id)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Profil nicht gefunden.")
    profile = request.app.state.registry.get(profile_id)
    origin = "custom" if profile_id in custom_files else "builtin"
    return ProfileDetail(
        id=profile_id,
        origin=origin,
        editable=origin == "custom",
        overrides_builtin=origin == "custom" and profile_id in builtin_files,
        yaml=path.read_text(encoding="utf-8"),
        builtin_yaml=builtin_files[profile_id].read_text(encoding="utf-8")
        if profile_id in builtin_files
        else None,
        resolved=profile.model_dump(mode="json", exclude={"source"}) if profile else {},
    )


def _write(request: Request, body: DraftIn, db: Session, original_id: str | None) -> CheckResult:
    result = _check(request, body, db)
    if not result.ok or result.id is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "; ".join(result.errors))
    _, custom = _dirs(request)
    custom.mkdir(parents=True, exist_ok=True)
    existing = _files_by_id(custom)
    if original_id is None and result.id in existing:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Es gibt bereits ein eigenes Profil '{result.id}'.")
    target = existing.get(original_id or result.id) or custom / f"{result.id}.yaml"
    if original_id and original_id != result.id:
        if result.id in existing:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"Es gibt bereits ein eigenes Profil '{result.id}'."
            )
        target.unlink(missing_ok=True)
        target = custom / f"{result.id}.yaml"
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*\.ya?ml", target.name):
        target = custom / f"{result.id}.yaml"
    temp = target.with_suffix(".tmp")
    temp.write_text(body.yaml if body.yaml.endswith("\n") else body.yaml + "\n", encoding="utf-8")
    temp.replace(target)
    reload_registry(request)
    return result


@router.post("", response_model=CheckResult, status_code=status.HTTP_201_CREATED)
def create_profile(body: DraftIn, request: Request, _: User = Depends(require_superadmin), db: Session = DB):
    return _write(request, body, db, None)


@router.put("/{profile_id}", response_model=CheckResult)
def save_profile(
    profile_id: str,
    body: DraftIn,
    request: Request,
    _: User = Depends(require_superadmin),
    db: Session = DB,
):
    """Eigenes Profil speichern. Für ein mitgeliefertes Profil entsteht eine eigene Kopie (Überschreibung)."""
    _, custom = _dirs(request)
    original = profile_id if profile_id in _files_by_id(custom) else None
    body.original_id = original
    return _write(request, body, db, original)


@router.delete("/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_profile(profile_id: str, request: Request, _: User = Depends(require_superadmin)) -> Response:
    _, custom = _dirs(request)
    path = _files_by_id(custom).get(profile_id)
    if path is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nur eigene Profile können gelöscht werden.")
    path.unlink()
    reload_registry(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
