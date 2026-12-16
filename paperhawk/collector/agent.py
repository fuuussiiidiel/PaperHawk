"""Ablauf auf dem Sammler: Auftrag holen → Drucker abfragen / Netze durchsuchen → Ergebnisse liefern.

Der Sammler hält keine Datenbank. SNMP-Zugänge kommen bei jedem Abruf vom Server und liegen nur
im Arbeitsspeicher. Profile (inkl. eigener) liefert ebenfalls der Server.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import shutil
import socket
import time
from pathlib import Path
from typing import Any

from paperhawk.buildinfo import collector_version
from paperhawk.collector.client import (
    LONG_POLL,
    CollectorError,
    Revoked,
    ServerClient,
    client_cert_files,
    file_hash,
    install_client_cert,
    new_client_key,
)
from paperhawk.credentials import SnmpSecret
from paperhawk.discovery.service import check_host
from paperhawk.plugins import available_plugins
from paperhawk.poller import wake
from paperhawk.profiles import ProbeResult, ProfileRegistry
from paperhawk.profiles.engine import probe
from paperhawk.security.checks import CheckContext, run_rules
from paperhawk.snmp.client import PysnmpClient, timeout_note, walk_partial
from paperhawk.snmp.credentials import SnmpOptions
from paperhawk.snmp.oid import oid_key
from paperhawk.snmp.snmprec import format_line

log = logging.getLogger(__name__)

POLL_CONCURRENCY = 8
SCAN_CONCURRENCY = 32
CONFIG_INTERVAL = 60
SECURITY_CONCURRENCY = 5  # Portprüfungen bewusst gedrosselt (wie auf dem Server)
CTX_FIELDS = set(CheckContext.__dataclass_fields__)
WALK_TIMEOUT = 180.0  # SNMP-Rohwerte: ein Zweig, höchstens so lange
WALK_MAX = 20_000
MOVE_RETRY = 3600  # neue Server-Adresse höchstens stündlich erneut versuchen
CERT_RETRY = 300  # fehlgeschlagene Zertifikatsanforderung nach 5 Minuten erneut (z. B. Server-Update)
BATCH = 100


def pysnmp_factory(options: dict[str, Any], quick: bool = False):
    base = SnmpOptions.model_validate(options)
    if quick:
        base = base.model_copy(update={"timeout": 1.0, "retries": 0})

    def factory(host: str, credentials=None, port: int | None = None):
        opts = base.model_copy(update={"port": port}) if port else base
        return PysnmpClient(host, credentials, opts)

    return factory


class Reconnect(Exception):
    """Neue CA-Liste gespeichert – Verbindung mit der neuen Liste neu aufbauen."""


class Agent:
    def __init__(
        self,
        client: ServerClient,
        data_dir: Path,
        source_factory=None,
        ca_file: Path | None = None,
        server: str | None = None,
        server_check=None,
        long_poll: bool = False,
        manage_cert: bool = False,
    ) -> None:
        self.client = client
        self.data_dir = Path(data_dir)
        # nur eine vom Sammler selbst verwaltete CA-Datei (beim Koppeln per Fingerabdruck geholt)
        # wird bei einem CA-Wechsel automatisch aktualisiert – eine eigene --ca-file bleibt unangetastet
        managed = self.data_dir / "ca.pem"
        self.ca_file = Path(ca_file) if ca_file and Path(ca_file).resolve() == managed.resolve() else None
        self.reconnect = False
        # Long Polling: Server hält den Abruf offen (nur im Dauerbetrieb, nicht in Tests)
        self.use_long_poll = long_poll
        self.long_poll = False  # erst nach der ersten Antwort bekannt, ob der Server es kann
        # Client-Zertifikat (mTLS) selbst beschaffen und rechtzeitig erneuern
        self.manage_cert = manage_cert
        self._cert_tried = -1e9
        # Server-Adresse: aktuelle Adresse und Prüfung einer neuen (Adresse -> erreichbar?)
        self.server = server
        self.server_check = server_check
        self.moved_to: str | None = None
        self._move_tried: dict[str, float] = {}
        client.set_ca_hash(file_hash(self.ca_file))
        self.source_factory = source_factory  # Tests: feste Quelle statt echter SNMP-Abfragen
        self.registry: ProfileRegistry | None = None
        self._profiles_hash: str | None = None
        self._last_poll: dict[int, float] = {}
        self.wake_delay = wake.WAKE_DELAY
        self.knocker = wake.knock
        self.last_error = ""

    # ------------------------------------------------------------ CA-Wechsel
    def _update_ca(self, cfg: dict) -> None:
        """CA-Liste vom Server übernehmen (bei einem CA-Wechsel alte + neue CA)."""
        bundle, expected = cfg.get("ca_bundle"), cfg.get("ca_bundle_hash")
        if self.ca_file is None or not bundle or not expected:
            return
        if hashlib.sha256(bundle.encode()).hexdigest() != expected:
            log.warning("CA-Liste vom Server unvollständig – nicht übernommen")
            return
        if self.ca_file.is_file() and self.ca_file.read_text() == bundle:
            return
        tmp = self.ca_file.with_suffix(".tmp")
        tmp.write_text(bundle)
        tmp.replace(self.ca_file)
        self.client.set_ca_hash(expected)
        self.reconnect = True  # neue Verbindung mit der neuen Liste aufbauen
        log.info("Neue CA-Liste vom Server übernommen (%d Zertifikat(e))", bundle.count("BEGIN CERTIFICATE"))

    # ------------------------------------------------------------ Server-Adresse
    async def _check_server(self, cfg: dict) -> None:
        """Neue Server-Adresse aus PaperHawk übernehmen – aber nur, wenn sie geprüft funktioniert."""
        target = (cfg.get("server_url") or "").rstrip("/")
        if not target or not self.server or self.server_check is None or target == self.server.rstrip("/"):
            return
        now = time.monotonic()
        if now - self._move_tried.get(target, -1e9) < MOVE_RETRY:
            return
        self._move_tried[target] = now
        if await asyncio.to_thread(self.server_check, target):
            self.moved_to = target
            self.reconnect = True
            log.info("Neue Server-Adresse %s geprüft – wechsle", target)
        else:
            self.last_error = f"Neue Server-Adresse {target} nicht erreichbar – bleibe bei {self.server}."
            log.warning("%s", self.last_error)

    # ------------------------------------------------------------ Profile
    def _apply_profiles(self, bundle: dict[str, dict[str, str]]) -> None:
        digest = hashlib.sha256(json.dumps(bundle, sort_keys=True).encode()).hexdigest()
        if digest == self._profiles_hash and self.registry is not None:
            return
        root = self.data_dir / "profiles"
        shutil.rmtree(root, ignore_errors=True)
        for kind in ("builtin", "custom"):
            for rel, text in (bundle.get(kind) or {}).items():
                path = (root / kind / rel).resolve()
                if root.resolve() not in path.parents:  # keine Pfade außerhalb des Profilordners
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
        (root / "builtin").mkdir(parents=True, exist_ok=True)
        (root / "custom").mkdir(parents=True, exist_ok=True)
        self.registry = ProfileRegistry.load(
            root / "builtin", root / "custom", known_plugins=available_plugins().keys()
        )
        self._profiles_hash = digest
        for error in self.registry.errors:
            log.warning("Profil übersprungen: %s", error)

    # ------------------------------------------------------------ Abfragen
    async def _poll(self, printer: dict, cfg: dict, factory, manual: bool) -> dict:
        host = printer["host"]
        result = await self._probe_once(printer, cfg, factory)
        if cfg.get("wake"):
            result = await wake.wake_and_retry(
                host, result, lambda: self._probe_once(printer, cfg, factory), self.wake_delay, self.knocker
            )
        self._last_poll[printer["id"]] = time.monotonic()
        return {"printer_id": printer["id"], "result": result.model_dump(mode="json"), "manual": manual}

    async def _probe_once(self, printer: dict, cfg: dict, factory) -> ProbeResult:
        host = printer["host"]
        snmp = printer.get("snmp")
        credentials = SnmpSecret.model_validate(snmp).credentials() if snmp else None
        source = (
            factory(host, credentials, port=printer.get("port"))
            if printer.get("port")
            else factory(host, credentials)
        )
        try:
            result = await probe(
                source,
                self.registry,
                host,
                profile_id=printer.get("profile_override"),
                options={**(cfg.get("probe_options") or {}), **(printer.get("probe_options") or {})},
            )
        except Exception as exc:  # ein Drucker darf den Lauf nicht stoppen
            log.warning("Abfrage von %s fehlgeschlagen: %s", host, exc)
            result = ProbeResult(host=host, reachable=False, errors=[f"Fehler im Sammler: {exc}"])
        finally:
            try:
                await source.close()
            except Exception:  # pragma: no cover
                pass
        return result

    async def _walk(self, job: dict, cfg: dict, factory) -> dict:
        """SNMP-Rohwerte: einen Zweig einmalig auslesen (Oberadmin, Arbeit an Profilen)."""
        printer = next((p for p in cfg.get("printers") or [] if p["id"] == job.get("printer_id")), None)
        if printer is None:
            return {"id": job.get("id"), "lines": "", "error": "Drucker beim Sammler nicht bekannt."}
        snmp = printer.get("snmp")
        credentials = SnmpSecret.model_validate(snmp).credentials() if snmp else None
        host = printer["host"]
        source = (
            factory(host, credentials, port=printer.get("port"))
            if printer.get("port")
            else factory(host, credentials)
        )
        started = time.monotonic()
        try:
            data, complete = await walk_partial(source, job["root"], WALK_TIMEOUT)
            lines = "\n".join(format_line(oid, data[oid]) for oid in sorted(data, key=oid_key)[:WALK_MAX])
            error = None if complete else timeout_note(len(data), WALK_TIMEOUT)
        except Exception as exc:
            lines, error = "", str(exc)[:1000]
        finally:
            try:
                await source.close()
            except Exception:  # pragma: no cover
                pass
        duration = int((time.monotonic() - started) * 1000)
        log.info("SNMP-Rohwerte %s %s: %s", host, job["root"], error or f"{lines.count(chr(10)) + 1} Werte")
        return {"id": job["id"], "lines": lines, "error": error, "duration_ms": duration}

    async def _security(self, jobs: list[dict]) -> list[dict]:
        """Sicherheitsprüfung vor Ort (Ports, HTTPS, TLS, „public“) – dieselben Prüfungen wie der Server."""
        if not jobs:
            return []
        semaphore = asyncio.Semaphore(SECURITY_CONCURRENCY)

        async def one(job: dict) -> dict:
            async with semaphore:
                ctx = CheckContext(**{k: v for k, v in (job.get("context") or {}).items() if k in CTX_FIELDS})
                outcome = await run_rules(ctx, job.get("rules") or [])
            return {
                "printer_id": job["printer_id"],
                "policy_id": job.get("policy_id"),
                "results": [
                    {"rule_id": rule.get("id", ""), "status": res.status, "detail": res.detail[:500]}
                    for rule, res in outcome
                ],
            }

        done = await asyncio.gather(*(one(j) for j in jobs))
        log.info("Sicherheitsprüfung: %d Drucker", len(done))
        return list(done)

    async def _scan(self, scan: dict, cfg: dict, quick, full) -> dict:
        started = time.monotonic()
        candidates = []
        for data in scan.get("candidates") or []:
            secret = SnmpSecret.model_validate(data)
            candidates.append((secret.credentials(), secret.summary()))
        semaphore = asyncio.Semaphore(SCAN_CONCURRENCY)
        found: list[dict] = []

        class _Progress:
            responded = 0

        progress = _Progress()

        async def one(host: str) -> None:
            async with semaphore:
                item = await check_host(
                    host, candidates, quick, full, self.registry, cfg.get("probe_options") or {}, progress
                )
                if item:
                    found.append(item)

        try:
            await asyncio.gather(*(one(h) for h in scan["hosts"]))
        except Exception as exc:  # pragma: no cover
            return {"range_id": scan["range_id"], "error": f"Suche im Sammler fehlgeschlagen: {exc}"}
        return {
            "range_id": scan["range_id"],
            "found": found,
            "scanned": len(scan["hosts"]),
            "responded": progress.responded,
            "duration_s": round(time.monotonic() - started, 1),
        }

    # ------------------------------------------------------------ ein Durchlauf
    async def _client_cert(self, due: bool) -> None:
        """Client-Zertifikat holen, wenn keins da ist oder der Server eine Erneuerung meldet
        (bald abgelaufen, gesperrt, CA-Wechsel). Der Schlüssel entsteht hier und bleibt hier."""
        if not self.manage_cert:
            return
        missing = client_cert_files(self.data_dir) is None
        now = time.monotonic()
        if not (missing or due) or now - self._cert_tried < CERT_RETRY:
            return
        self._cert_tried = now
        try:
            csr = await asyncio.to_thread(new_client_key, self.data_dir, socket.gethostname())
            pem = await asyncio.to_thread(self.client.request_cert, csr)
            await asyncio.to_thread(install_client_cert, self.data_dir, pem)
        except Revoked:
            raise
        except Exception as exc:
            self.last_error = f"Client-Zertifikat nicht erhalten: {exc}"[:500]
            log.warning("%s", self.last_error)
            return
        self.reconnect = True  # neue Verbindung mit dem neuen Zertifikat
        log.info("Client-Zertifikat %s", "erhalten" if missing else "erneuert")

    # ------------------------------------------------------------ Aktualisierung
    def _report_version(self) -> dict:
        """Code-Stand und Update-Dienst (vom Dienst in version.json geschrieben) an den Server melden."""
        info = collector_version(self.data_dir)
        headers = self.client.auth
        for key in ("X-PaperHawk-Collector-Commit", "X-PaperHawk-Updater", "X-PaperHawk-Update-Result"):
            headers.pop(key, None)
        if isinstance(info.get("commit"), str):
            headers["X-PaperHawk-Collector-Commit"] = info["commit"][:40]
        if info.get("updater"):
            headers["X-PaperHawk-Updater"] = "1"
        if isinstance(info.get("result"), dict):
            headers["X-PaperHawk-Update-Result"] = json.dumps(info["result"], ensure_ascii=True)[:600]
        return info

    def _request_update(self, cfg: dict, info: dict) -> None:
        """Server bittet um Aktualisierung: nur eine Anforderungsdatei ablegen – aktualisieren darf
        allein der Update-Dienst auf dem Gerät (prüft den Stand gegen das offizielle Repository)."""
        target = (cfg.get("update") or {}).get("commit")
        if not target or not info.get("updater") or info.get("commit") == target:
            return
        if not re.fullmatch(r"[0-9a-f]{40}", str(target)):
            return
        path = self.data_dir / "update-request"
        if path.is_file() and path.read_text().strip() == target:
            return  # schon angefordert
        tmp = path.with_suffix(".tmp")
        tmp.write_text(target + "\n")
        tmp.replace(path)
        log.info("Aktualisierung auf %s angefordert – der Update-Dienst übernimmt", target[:12])

    async def run_once(self) -> dict[str, int]:
        info = self._report_version()
        if self.manage_cert and client_cert_files(self.data_dir) is None:
            await self._client_cert(due=True)  # vor allem anderen (Server kann mTLS verlangen)
            if self.reconnect:
                return {"printers": 0, "polled": 0, "scans": 0, "security": 0}
        wait = LONG_POLL if self.use_long_poll and self.long_poll else 0
        cfg = await asyncio.to_thread(self.client.config, wait)
        self.long_poll = bool(cfg.get("long_poll"))
        self._request_update(cfg, info)
        self._update_ca(cfg)
        await self._check_server(cfg)
        self._apply_profiles(cfg.get("profiles") or {})
        full = self.source_factory or pysnmp_factory(cfg.get("snmp") or {})
        quick = self.source_factory or pysnmp_factory(cfg.get("snmp") or {}, quick=True)
        interval = max(60, int(cfg.get("poll_interval_seconds") or 600))
        poll_now = set(cfg.get("poll_now") or [])
        now = time.monotonic()
        due = [
            p
            for p in cfg.get("printers") or []
            if p["id"] in poll_now or now - self._last_poll.get(p["id"], -1e9) >= interval
        ]
        semaphore = asyncio.Semaphore(POLL_CONCURRENCY)

        async def limited(p: dict) -> dict:
            async with semaphore:
                return await self._poll(p, cfg, full, p["id"] in poll_now)

        polls = await asyncio.gather(*(limited(p) for p in due))
        scans = [await self._scan(s, cfg, quick, full) for s in cfg.get("scans") or []]
        security = await self._security(cfg.get("security") or [])
        walks = [await self._walk(w, cfg, full) for w in cfg.get("walks") or []]
        # in Paketen liefern; Suchergebnisse mit dem letzten Paket
        chunks = [polls[i : i + BATCH] for i in range(0, len(polls), BATCH)] or [[]]
        if polls or scans or security or walks or self.last_error:
            for index, chunk in enumerate(chunks):
                last = index == len(chunks) - 1
                await asyncio.to_thread(
                    self.client.send,
                    chunk,
                    scans if last else [],
                    self.last_error,
                    security if last else [],
                    walks if last else [],
                )
        self.last_error = ""
        await self._client_cert(bool(cfg.get("client_cert_due")))  # zuletzt: danach neue Verbindung
        return {
            "printers": len(cfg.get("printers") or []),
            "polled": len(polls),
            "scans": len(scans),
            "security": len(security),
        }

    async def run_forever(self) -> None:
        failures = 0
        while True:
            try:
                summary = await self.run_once()
                if summary["polled"] or summary["scans"]:
                    log.info("%d Drucker abgefragt, %d Suche(n)", summary["polled"], summary["scans"])
                failures = 0
                if self.reconnect:
                    raise Reconnect()
                # mit Long Polling wartet der Server – sonst minütlich nachfragen
                await asyncio.sleep(1 if self.use_long_poll and self.long_poll else CONFIG_INTERVAL)
            except (Revoked, Reconnect):
                raise
            except (CollectorError, OSError, Exception) as exc:  # Netz weg, Server neu gestartet …
                failures += 1
                self.last_error = str(exc)[:500]
                wait = min(300, 15 * 2 ** min(failures, 5))
                log.warning("Verbindung zum Server fehlgeschlagen (%s) – neuer Versuch in %d s", exc, wait)
                await asyncio.sleep(wait)
