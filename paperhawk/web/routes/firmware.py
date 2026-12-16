"""Firmware-Katalog: Referenzversion je Modell, optional mit abgelegter Datei."""

from __future__ import annotations

import hashlib
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from paperhawk.db.models import FirmwareTarget, Printer, User, utcnow
from paperhawk.firmware import FirmwareStatus, firmware_status
from paperhawk.web.access import Access, get_access, require_superadmin
from paperhawk.web.schemas import FirmwareModelOut, FirmwareTargetIn, FirmwareTargetOut, InstalledVersion
from paperhawk.web.security import DB, require_admin

router = APIRouter(prefix="/api/firmware", tags=["Firmware"])

MAX_FILE_BYTES = 2 * 1024**3  # 2 GB
CHUNK = 1024 * 1024


def firmware_dir(request: Request, target_id: int) -> Path:
    return Path(request.app.state.settings.data_dir) / "firmware" / str(target_id)


def _safe_name(name: str) -> str:
    name = Path(name or "firmware.bin").name
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .") or "firmware.bin"
    return name[:200]


def _vendor_of(printer: Printer, request: Request) -> str:
    profile = request.app.state.registry.get(printer.profile_id) if printer.profile_id else None
    if profile is None:
        return ""
    # Herstellerprofil = das Profil direkt unter dem Basisprofil
    chain = profile.chain
    vendor_id = chain[-2] if len(chain) >= 2 else chain[0]
    vendor = request.app.state.registry.get(vendor_id)
    return vendor.name if vendor else profile.name


def _get_target(db: Session, target_id: int) -> FirmwareTarget:
    target = db.get(FirmwareTarget, target_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firmware-Eintrag nicht gefunden.")
    return target


@router.get("", response_model=list[FirmwareModelOut])
def list_models(request: Request, access: Access = Depends(get_access), db: Session = DB):
    """Alle Modelle aus dem (sichtbaren) Bestand plus – für Oberadmins – alle hinterlegten Referenzen."""
    targets = {t.model: t for t in db.scalars(select(FirmwareTarget))}
    printers = db.scalars(
        select(Printer).where(Printer.model.is_not(None), access.filter(Printer.customer_id))
    ).all()
    by_model: dict[str, list[Printer]] = defaultdict(list)
    for printer in printers:
        by_model[printer.model].append(printer)

    rows = []
    models = set(by_model) | (set(targets) if access.is_superadmin and access.selected is None else set())
    for model in sorted(models, key=str.lower):
        target = targets.get(model)
        group = by_model.get(model, [])
        versions = Counter(p.firmware for p in group)
        installed = [
            InstalledVersion(
                version=version,
                count=count,
                status=firmware_status(
                    version, target.version if target else None, target.compare if target else "natural"
                ),
            )
            for version, count in sorted(versions.items(), key=lambda kv: (kv[0] is None, kv[0] or ""))
        ]
        counts: Counter[str] = Counter()
        for item in installed:
            counts[item.status] += item.count
        rows.append(
            FirmwareModelOut(
                model=model,
                vendor=(
                    target.vendor
                    if target and target.vendor
                    else (_vendor_of(group[0], request) if group else "")
                ),
                printers=len(group),
                installed=installed,
                target=FirmwareTargetOut.model_validate(target) if target else None,
                counts=dict(counts),
            )
        )
    return rows


@router.put("/targets", response_model=FirmwareTargetOut)
def save_target(body: FirmwareTargetIn, admin: User = Depends(require_superadmin), db: Session = DB):
    """Referenz für ein Modell anlegen oder ändern (Schlüssel: Modellname)."""
    target = db.scalar(select(FirmwareTarget).where(FirmwareTarget.model == body.model))
    if target is None:
        target = FirmwareTarget(model=body.model)
        db.add(target)
    target.vendor = body.vendor
    target.version = body.version
    target.released_on = body.released_on
    target.compare = body.compare
    target.notes = body.notes
    target.updated_by = admin.username
    target.updated_at = utcnow()
    db.flush()
    return target


@router.delete("/targets/{target_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_target(
    target_id: int, request: Request, _: User = Depends(require_superadmin), db: Session = DB
) -> Response:
    target = _get_target(db, target_id)
    shutil.rmtree(firmware_dir(request, target.id), ignore_errors=True)
    db.delete(target)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/targets/{target_id}/file", response_model=FirmwareTargetOut)
async def upload_file(
    target_id: int, file: UploadFile, request: Request, admin: User = Depends(require_superadmin)
):
    """Firmware-Datei ablegen (ersetzt eine vorhandene). Wird gestreamt, max. 2 GB."""
    db = request.app.state.db
    with db.session() as session:
        _get_target(session, target_id)
    directory = firmware_dir(request, target_id)
    directory.mkdir(parents=True, exist_ok=True)
    name = _safe_name(file.filename or "")
    partial = directory / ".upload.part"
    digest = hashlib.sha256()
    size = 0
    try:
        with partial.open("wb") as out:
            while chunk := await file.read(CHUNK):
                size += len(chunk)
                if size > MAX_FILE_BYTES:
                    raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Die Datei ist größer als 2 GB.")
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Die Datei ist leer.")
        for old in directory.iterdir():
            if old != partial:
                old.unlink()
        partial.rename(directory / name)
    finally:
        partial.unlink(missing_ok=True)
    with db.transaction() as session:
        target = _get_target(session, target_id)
        target.file_name = name
        target.file_size = size
        target.file_sha256 = digest.hexdigest()
        target.updated_by = admin.username
        target.updated_at = utcnow()
        session.flush()
        return FirmwareTargetOut.model_validate(target)


@router.get("/targets/{target_id}/file")
def download_file(
    target_id: int, request: Request, _: User = Depends(require_admin), db: Session = DB
) -> FileResponse:
    target = _get_target(db, target_id)
    path = firmware_dir(request, target.id) / (target.file_name or "")
    if not target.file_name or not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Keine Datei hinterlegt.")
    return FileResponse(path, filename=target.file_name, media_type="application/octet-stream")


@router.delete("/targets/{target_id}/file", response_model=FirmwareTargetOut)
def delete_file(target_id: int, request: Request, _: User = Depends(require_superadmin), db: Session = DB):
    target = _get_target(db, target_id)
    shutil.rmtree(firmware_dir(request, target.id), ignore_errors=True)
    target.file_name = target.file_size = target.file_sha256 = None
    db.flush()
    return target


def target_map(db: Session) -> dict[str, FirmwareTarget]:
    return {t.model: t for t in db.scalars(select(FirmwareTarget))}


def printer_firmware(printer: Printer, targets: dict[str, FirmwareTarget]) -> tuple[str | None, str]:
    target = targets.get(printer.model or "")
    if target is None:
        return None, FirmwareStatus.NO_REFERENCE
    return target.version, firmware_status(printer.firmware, target.version, target.compare)
