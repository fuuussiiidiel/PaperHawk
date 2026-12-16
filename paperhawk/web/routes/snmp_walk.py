"""SNMP-Rohwerte eines Druckers (nur Oberadmin): Zweig auslesen, ansehen, als Aufzeichnung laden."""

from __future__ import annotations

import asyncio
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from paperhawk import __version__
from paperhawk.collector.server import signals
from paperhawk.db.models import Printer, User
from paperhawk.snmp.anonymize import anonymize
from paperhawk.web.access import require_superadmin
from paperhawk.web.security import DB
from paperhawk.web.snmp_browser import check_root

router = APIRouter(prefix="/api", tags=["SNMP-Rohwerte"])

COMMON_ROOTS = [
    ("1.3.6.1.2.1.1", "System (Name, Beschreibung, sysObjectID)"),
    ("1.3.6.1.2.1.43", "Printer-MIB (Verbrauchsmaterial, Zähler, Status)"),
    ("1.3.6.1.2.1.25", "Host-Resources (Gerät, Fehlerzustand)"),
]


class WalkIn(BaseModel):
    root: str = Field(min_length=1, max_length=255)


def _printer(db: Session, printer_id: int) -> Printer:
    printer = db.get(Printer, printer_id)
    if printer is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Drucker nicht gefunden.")
    return printer


@router.get("/printers/{printer_id}/snmp-roots")
def suggested_roots(
    printer_id: int, request: Request, _: User = Depends(require_superadmin), db: Session = DB
) -> list[dict]:
    """Vorschläge: Standardzweige, Herstellerzweig (aus sysObjectID bzw. Erkennung) und „alles“."""
    printer = _printer(db, printer_id)
    last = printer.last_result or {}
    roots = [{"root": r, "label": label} for r, label in COMMON_ROOTS]
    vendor = set()
    sys_oid = str(last.get("sys_object_id") or "")
    parts = sys_oid.split(".")
    if sys_oid.startswith("1.3.6.1.4.1.") and len(parts) > 6:
        vendor.add(".".join(parts[:7]))
    for present in last.get("present") or []:
        vendor.add(".".join(present.split(".")[:7]))
    profile = request.app.state.registry.get(printer.profile_id or "")
    for prefix in profile.detect.sysObjectID_prefix if profile and profile.detect else []:
        vendor.add(".".join(prefix.split(".")[:7]))
    for root in sorted(vendor):
        roots.append(
            {"root": root, "label": f"Herstellerzweig ({profile.name if profile else 'Hersteller'})"}
        )
    roots.append({"root": "1.3.6.1", "label": "Alles (kann einige Minuten dauern)"})
    return roots


@router.post("/printers/{printer_id}/snmp-walk", status_code=status.HTTP_202_ACCEPTED)
async def start_walk(
    printer_id: int, body: WalkIn, request: Request, user: User = Depends(require_superadmin)
) -> dict:
    try:
        root = check_root(body.root)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    state = request.app.state
    poller = state.poller

    def prepare():
        with state.db.session() as session:
            printer = _printer(session, printer_id)
            primary = poller.credentials(session, printer)[0] if poller.credentials else None
            return printer.host, printer.snmp_port, printer.collector_id, primary

    host, port, collector_id, credentials = await asyncio.to_thread(prepare)
    job = state.walks.create(printer_id, host, root, user.username, collector_id)
    if collector_id is None:

        def make_source():
            factory = poller.source_factory
            return factory(host, credentials, port=port) if port else factory(host, credentials)

        state.walks.run_direct(job, make_source)
    else:
        signals.notify(collector_id)  # Sammler holt den Auftrag sofort ab (Long Polling)
    return job.out(with_values=False)


def _job(request: Request, job_id: str):
    job = request.app.state.walks.get(job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Auftrag nicht gefunden (abgelaufen?).")
    return job


@router.get("/snmp-walks/{job_id}")
def get_walk(job_id: str, request: Request, _: User = Depends(require_superadmin)) -> dict:
    job = _job(request, job_id)
    return job.out(with_values=job.status in ("done", "error"))


@router.get("/snmp-walks/{job_id}/download", response_class=PlainTextResponse)
def download_walk(
    job_id: str, request: Request, anonymized: bool = True, _: User = Depends(require_superadmin)
) -> PlainTextResponse:
    """Als snmprec-Aufzeichnung – passt zu „paperhawk probe --from-file“ und den Test-Fixtures."""
    from paperhawk.snmp.oid import oid_key
    from paperhawk.snmp.snmprec import format_line

    job = _job(request, job_id)
    data = anonymize(job.data, host=job.host) if anonymized else job.data
    header = [
        f"# PaperHawk {__version__} – SNMP-Rohwerte vom {datetime.now():%Y-%m-%d %H:%M}",
        f"# Zweig: {job.root}",
        f"# anonymisiert: {'ja – trotzdem vor dem Einchecken prüfen!' if anonymized else 'NEIN'}",
    ]
    lines = header + [format_line(oid, data[oid]) for oid in sorted(data, key=oid_key)]
    name = f"snmp-{job.root.replace('.', '-')}{'-anonym' if anonymized else ''}.snmprec"
    return PlainTextResponse(
        "\n".join(lines) + "\n",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
