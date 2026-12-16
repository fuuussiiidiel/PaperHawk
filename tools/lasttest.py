"""Lasttest: echter PaperHawk-Server (uvicorn) mit simulierten Druckern, Sammlern und Benutzern.

Nicht Teil der automatischen Tests – läuft einige Minuten und braucht mehrere GB Platz.
Braucht PostgreSQL mit Rechten zum Anlegen von Datenbanken (wie die Tests):

    export PAPERHAWK_TEST_DATABASE_URL=postgresql+psycopg://postgres:test@localhost:5432/postgres
    python tools/lasttest.py --printers 1000 --history-days 365 --prepare-only   # Vorlage
    python tools/lasttest.py --template --printers 1000 --collectors 30 --per-collector 34 \
        --users 20 --minutes 5

Simuliert:
  * Drucker am Server: SNMP-Antworten aus den Test-Aufzeichnungen, je Anfrage `--latency` ms
    Verzögerung (LAN mit SNMPv3 ≈ 10–20 ms); `--offline` Prozent antworten nicht (Timeout).
  * Sammler: echte Agent-Klasse über HTTP mit Long Polling, je Sammler eigene Drucker.
  * Benutzer: rufen in Schleife Dashboard, Drucker, Detail, Verlauf, Verbrauchsmaterial,
    Berichte und Sicherheit ab.
  * Verlauf: vorab `--history-days` Tage stündlicher Einträge je Drucker (wie im Betrieb).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import random
import resource
import statistics
import sys
import tempfile
import threading
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import uvicorn

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from paperhawk.collector.agent import Agent  # noqa: E402
from paperhawk.collector.client import ServerClient, enroll  # noqa: E402
from paperhawk.config import load_settings  # noqa: E402
from paperhawk.db import Database  # noqa: E402
from paperhawk.db.models import Customer, Printer, Site  # noqa: E402
from paperhawk.snmp import snmprec  # noqa: E402
from paperhawk.snmp.source import SnmpTimeout, SnmpValue  # noqa: E402
from paperhawk.web.app import create_app  # noqa: E402

H = {"X-PaperHawk-Request": "1"}
FIXTURES = sorted((ROOT / "tests" / "fixtures").glob("*.snmprec"))
SERIAL = "1.3.6.1.2.1.43.5.1.1.17.1"
PAGES = "1.3.6.1.2.1.43.10.2.1.4.1.1"
START = time.time()


class Stats:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.times: dict[str, list[float]] = defaultdict(list)
        self.errors: dict[str, int] = defaultdict(int)
        self.snmp_requests = 0

    def add(self, key: str, seconds: float) -> None:
        with self.lock:
            self.times[key].append(seconds)

    def error(self, key: str) -> None:
        with self.lock:
            self.errors[key] += 1


STATS = Stats()
NO_REPORTS = False


class LockLog(logging.Handler):
    """Zählt Fehlermeldungen im Server-Protokoll (z. B. „database is locked“)."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.messages: dict[str, int] = defaultdict(int)

    def emit(self, record: logging.LogRecord) -> None:
        text = record.getMessage().splitlines()[0][:120]
        if record.exc_info and record.exc_info[1] is not None:
            text += f" | {type(record.exc_info[1]).__name__}: {str(record.exc_info[1])[:80]}"
        self.messages[text] += 1


# ------------------------------------------------------------------ Sperren messen
LOCKS: list[tuple[float, str]] = []


def trace_locks(engine) -> None:
    """Misst, wie lange eine Verbindung die Schreibsperre hält (erste Änderung bis Commit)."""
    import traceback

    from sqlalchemy import event

    @event.listens_for(engine, "before_cursor_execute")
    def before(conn, cursor, statement, params, context, executemany):
        if "lt_write" not in conn.info and statement.lstrip().split(" ", 1)[0].upper() in (
            "INSERT",
            "UPDATE",
            "DELETE",
        ):
            frames = [
                f"{Path(f.filename).name}:{f.lineno} {f.name}"
                for f in traceback.extract_stack()
                if "/paperhawk/" in f.filename and "/db/" not in f.filename
            ]
            conn.info["lt_write"] = (time.perf_counter(), " < ".join(reversed(frames[-4:])))

    def done(conn):
        info = conn.info.pop("lt_write", None)
        if info:
            LOCKS.append((time.perf_counter() - info[0], info[1]))

    event.listen(engine, "commit", done)
    event.listen(engine, "rollback", done)


# ------------------------------------------------------------------ simulierte Drucker
_BASE = {f.name: snmprec.load(f) for f in FIXTURES}


class FakePrinter:
    """Aufzeichnung + Verzögerung je Anfrage; eigene Seriennummer, wachsender Zähler."""

    def __init__(self, host: str, latency: float, offline: bool) -> None:
        self.host = host
        self.latency = latency
        self.offline = offline
        index = int(host.split(".")[-1]) + 256 * int(host.split(".")[-2])
        name = list(_BASE)[index % len(_BASE)]
        self.data = dict(_BASE[name])
        self.data[SERIAL] = SnmpValue(4, f"LT{index:06d}".encode())
        pages = self.data.get(PAGES)
        if pages is not None and isinstance(pages.value, int):
            grown = pages.value + int((time.time() - START) / 60 * random.randint(0, 5))
            self.data[PAGES] = SnmpValue(pages.tag, grown)
        self.source = snmprec.RecordedSource(self.data)

    async def _wait(self) -> None:
        STATS.snmp_requests += 1
        if self.offline:
            await asyncio.sleep(2.0)  # Timeout wie im Betrieb (gekürzt)
            raise SnmpTimeout("keine Antwort")
        await asyncio.sleep(self.latency * random.uniform(0.5, 1.5))

    async def get(self, oids):
        await self._wait()
        return await self.source.get(oids)

    async def walk(self, root):
        await self._wait()
        return await self.source.walk(root)

    async def close(self):
        return None


def make_factory(latency: float, offline_percent: float):
    def factory(host, credentials=None, port=None):
        offline = (hash(host) % 1000) / 10 < offline_percent
        return FakePrinter(host, latency, offline)

    return factory


async def nobody_home(host: str) -> bool:
    return False


# ------------------------------------------------------------------ Aufbau
def host_for(n: int, net: int) -> str:
    return f"10.{net}.{n // 250}.{n % 250 + 1}"


def setup_data(db: Database, customers: int, printers: int) -> list[tuple[int, int]]:
    """Kunden, Standorte und Drucker am Server direkt in die Datenbank (schnell)."""
    sites: list[tuple[int, int]] = []
    with db.transaction() as s:
        for c in range(customers):
            customer = Customer(name=f"Lastkunde {c + 1}")
            s.add(customer)
            s.flush()
            site = Site(customer_id=customer.id, city=f"Ort {c + 1}", building="Rathaus")
            s.add(site)
            s.flush()
            sites.append((customer.id, site.id))
        for n in range(printers):
            cid, sid = sites[n % len(sites)]
            s.add(Printer(customer_id=cid, site_id=sid, host=host_for(n, 1), name=f"Server-{n + 1}"))
    return sites


def prefill_history(db: Database, days: int) -> tuple[int, float]:
    """Stündliche Verlaufseinträge für alle Drucker – per COPY, wie sie der Poller schreibt."""
    from sqlalchemy import text

    supplies = json.dumps(
        [
            {"description": "Black Toner", "color": "black", "percent": 55, "kind": "toner"},
            {"description": "Cyan Toner", "color": "cyan", "percent": 40, "kind": "toner"},
            {"description": "Magenta Toner", "color": "magenta", "percent": 61, "kind": "toner"},
            {"description": "Yellow Toner", "color": "yellow", "percent": 33, "kind": "toner"},
        ]
    )
    with db.engine.connect() as conn:
        ids = [r[0] for r in conn.execute(text("SELECT id FROM printers ORDER BY id"))]
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    started = time.time()
    rows = 0
    raw = db.engine.raw_connection()
    try:
        cur = raw.cursor()
        columns = "printer_id, taken_at, state, page_count, page_count_mono, page_count_color, supplies"
        with cur.copy(f"COPY printer_snapshots ({columns}) FROM STDIN") as copy:
            for pid in ids:
                pages = random.randint(10_000, 500_000)
                for h in range(days * 24, 0, -1):
                    pages += random.randint(0, 12)
                    copy.write_row(
                        (pid, now - timedelta(hours=h), "ok", pages, pages // 3, pages - pages // 3, supplies)
                    )
                rows += days * 24
                if pid % 200 == 0:
                    print(f"  Verlauf: {rows:,} Einträge …", flush=True)
        raw.commit()
    finally:
        raw.close()
    return rows, time.time() - started


def database_url(admin_url: str, name: str) -> str:
    from sqlalchemy.engine import make_url

    return make_url(admin_url).set(database=name).render_as_string(hide_password=False)


def recreate_database(admin_url: str, name: str, template: str | None = None) -> None:
    from sqlalchemy import create_engine

    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        suffix = f' TEMPLATE "{template}"' if template else ""
        conn.exec_driver_sql(f'CREATE DATABASE "{name}"{suffix}')
    admin.dispose()


def database_size(url: str) -> int:
    from sqlalchemy import text

    db = Database(url)
    try:
        with db.engine.connect() as conn:
            return int(conn.execute(text("SELECT pg_database_size(current_database())")).scalar() or 0)
    finally:
        db.engine.dispose()


# ------------------------------------------------------------------ Server
# ------------------------------------------------------------------ Sammler
def run_collector(base: str, code: str, data_dir: Path, factory, stop: threading.Event) -> None:
    http = httpx.Client(base_url=base, timeout=60)
    state = enroll(http, code, None, base)
    client = ServerClient(http, state.token)
    original = client.send

    def timed_send(*args, **kwargs):
        t = time.perf_counter()
        try:
            return original(*args, **kwargs)
        except Exception:
            STATS.error("Sammler: Ergebnisse liefern")
            raise
        finally:
            STATS.add("Sammler: Ergebnisse liefern", time.perf_counter() - t)

    client.send = timed_send
    agent = Agent(client, data_dir, source_factory=factory, long_poll=True)
    agent.knocker = nobody_home

    async def loop() -> None:
        while not stop.is_set():
            try:
                await agent.run_once()
            except Exception as exc:
                STATS.error(f"Sammler: {type(exc).__name__}")
                await asyncio.sleep(2)
            await asyncio.sleep(1)

    asyncio.run(loop())


# ------------------------------------------------------------------ Benutzer
def run_user(base: str, password: str, printer_ids: list[int], stop: threading.Event) -> None:
    http = httpx.Client(base_url=base, timeout=120, headers=H)
    http.post("/api/auth/login", json={"username": "admin", "password": password})
    now = datetime.now(UTC)
    year = (now - timedelta(days=365)).isoformat()
    month_start = now.replace(day=1).isoformat()
    pages = [
        ("Dashboard/Druckerliste", "/api/printers", {}),
        ("Drucker-Detail", None, {}),
        ("Verlauf 30 Tage", None, {}),
        ("Verlauf 1 Jahr", None, {"start": year}),
        ("Verbrauchsmaterial", "/api/supplies", {}),
        ("Bericht dieser Monat", "/api/reports/pages", {"start": month_start}),
        ("Sicherheit Übersicht", "/api/security/overview", {}),
    ]
    weights = [30, 25, 15, 3, 10, 0 if NO_REPORTS else 3, 5]
    while not stop.is_set():
        label, path, params = random.choices(pages, weights)[0]
        pid = random.choice(printer_ids)
        if label == "Drucker-Detail":
            path = f"/api/printers/{pid}"
        elif label.startswith("Verlauf"):
            path = f"/api/printers/{pid}/history"
        t = time.perf_counter()
        try:
            r = http.get(path, params=params)
            if r.status_code != 200:
                STATS.error(f"{label}: HTTP {r.status_code}")
        except Exception as exc:
            STATS.error(f"{label}: {type(exc).__name__}")
        STATS.add(label, time.perf_counter() - t)
        time.sleep(random.uniform(0.5, 2.0))  # „Denkpause“ eines Menschen


def timed_once(http: httpx.Client, label: str, path: str, params: dict) -> None:
    t = time.perf_counter()
    r = http.get(path, params=params)
    STATS.add(label, time.perf_counter() - t)
    if r.status_code != 200:
        STATS.error(f"{label}: HTTP {r.status_code}")


# ------------------------------------------------------------------ Ablauf
def pct(values: list[float], p: float) -> float:
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * p))] if values else 0.0


def print_times(title: str) -> None:
    print(f"\n{title} – Antwortzeiten (Anzahl, Median, 95 %, Max) in Sekunden:")
    for key in sorted(STATS.times):
        v = STATS.times[key]
        print(f"  {key:32s} {len(v):6d}  {statistics.median(v):6.3f}  {pct(v, 0.95):6.3f}  {max(v):7.3f}")
    if STATS.errors:
        print("  Fehler:")
        for key, n in sorted(STATS.errors.items()):
            print(f"    {key}: {n}")


def lasttest_app():
    """Ein Server-Prozess des Lasttests (uvicorn --workers ruft das je Prozess auf)."""
    from paperhawk.logsetup import configure_server_logging
    from paperhawk.poller import wake

    cfg = json.loads(os.environ["PAPERHAWK_LASTTEST"])
    configure_server_logging()
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    wake.knock = nobody_home  # kein echtes Anklopfen an erfundene Adressen
    wake.WAKE_DELAY = 1
    settings = load_settings(env={"PAPERHAWK_DATA_DIR": cfg["data"]})
    settings.poller.enabled = True
    settings.poller.interval_seconds = cfg["interval"]
    settings.database_url = cfg["url"]
    return create_app(
        settings, Database(cfg["url"]), source_factory=make_factory(cfg["latency"], cfg["offline"])
    )


def serve(args) -> None:
    """Prozess 1: der PaperHawk-Server mit `--workers` Prozessen (wie im Betrieb)."""
    os.environ["PAPERHAWK_LASTTEST"] = json.dumps(
        {
            "data": str(args.dir / "data"),
            "interval": args.interval,
            "url": args.run_url,
            "latency": args.latency / 1000,
            "offline": args.offline,
        }
    )
    uvicorn.run(
        "lasttest:lasttest_app",
        factory=True,
        app_dir=str(Path(__file__).parent),
        workers=args.workers,
        host="127.0.0.1",
        port=args.port,
        log_level="warning",
    )
    usage = [resource.getrusage(who) for who in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)]
    cpu = sum(u.ru_utime + u.ru_stime for u in usage)
    rss = max(u.ru_maxrss for u in usage) / 1024
    print("\n=== Server-Prozess ===")
    print(f"Server-Prozesse: {args.workers}, CPU gesamt: {cpu:.0f} s, Speicher max. je Prozess {rss:.0f} MB")


def collectors(args) -> None:
    """Prozess 2: alle Sammler (im Betrieb eigene Geräte)."""
    info = json.loads((args.dir / "collectors.json").read_text())
    stop = threading.Event()
    factory = make_factory(args.latency / 1000, args.offline)
    base = f"http://127.0.0.1:{args.port}"
    threads = []
    for n, code in enumerate(info):
        d = args.dir / f"sammler-{n + 1}"
        d.mkdir(exist_ok=True)
        t = threading.Thread(target=run_collector, args=(base, code, d, factory, stop), daemon=True)
        t.start()
        threads.append(t)
    time.sleep(args.minutes * 60 + 20)
    stop.set()
    print_times("Sammler-Prozess")


def main() -> None:
    import subprocess

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--printers", type=int, default=1000, help="Drucker direkt am Server")
    ap.add_argument("--collectors", type=int, default=30)
    ap.add_argument("--per-collector", type=int, default=34, help="Drucker je Sammler")
    ap.add_argument("--customers", type=int, default=30)
    ap.add_argument("--users", type=int, default=20, help="gleichzeitige Benutzer")
    ap.add_argument("--history-days", type=int, default=365)
    ap.add_argument("--minutes", type=float, default=5, help="Dauer der Lastphase")
    ap.add_argument("--interval", type=int, default=300, help="Abfrageintervall in s")
    ap.add_argument("--latency", type=float, default=15, help="ms je SNMP-Anfrage")
    ap.add_argument("--offline", type=float, default=3, help="Prozent Drucker ohne Antwort")
    ap.add_argument("--dir", type=Path, default=None, help="Arbeitsordner (Standard: temporär)")
    ap.add_argument("--port", type=int, default=18089)
    ap.add_argument("--workers", type=int, default=4, help="Server-Prozesse (wie web.workers)")
    ap.add_argument(
        "--database-url",
        default=os.environ.get("PAPERHAWK_TEST_DATABASE_URL", ""),
        help="PostgreSQL mit Rechten zum Anlegen von Datenbanken (Standard: PAPERHAWK_TEST_DATABASE_URL)",
    )
    ap.add_argument("--prepare-only", action="store_true", help="nur Vorlage-Datenbank aufbauen")
    ap.add_argument("--template", action="store_true", help="Lauf auf einer Kopie der Vorlage")
    ap.add_argument("--run-url", default="", help=argparse.SUPPRESS)
    ap.add_argument("--no-reports", action="store_true", help="Benutzer rufen keine Berichte ab")
    ap.add_argument(
        "--role", choices=["main", "server", "collectors"], default="main", help=argparse.SUPPRESS
    )
    args = ap.parse_args()
    if args.no_reports:
        global NO_REPORTS
        NO_REPORTS = True
    if args.role == "server":
        return serve(args)
    if args.role == "collectors":
        return collectors(args)

    if not args.database_url:
        sys.exit("PAPERHAWK_TEST_DATABASE_URL bzw. --database-url fehlt (PostgreSQL).")
    work = args.dir or Path(tempfile.mkdtemp(prefix="paperhawk-lasttest-"))
    work.mkdir(parents=True, exist_ok=True)
    args.dir = work
    print(f"Arbeitsordner: {work}")
    template_name, run_name = "paperhawk_lasttest_vorlage", "paperhawk_lasttest"
    if args.template:
        recreate_database(args.database_url, run_name, template=template_name)
        run_url = database_url(args.database_url, run_name)
        db = Database(run_url)
        db.migrate()
        with db.session() as s:
            sites = [(c.customer_id, c.id) for c in s.query(Site).order_by(Site.id)]
    else:
        name = template_name if args.prepare_only else run_name
        recreate_database(args.database_url, name)
        run_url = database_url(args.database_url, name)
        db = Database(run_url)
        db.migrate()
        print("Aufbau: Kunden, Standorte, Drucker …", flush=True)
        sites = setup_data(db, args.customers, args.printers)
        if args.history_days:
            print(f"Aufbau: Verlauf über {args.history_days} Tage …", flush=True)
            rows, secs = prefill_history(db, args.history_days)
            print(f"  {rows:,} Einträge in {secs:.0f} s")
    if args.prepare_only:
        db.engine.dispose()
        print(f"Vorlage fertig: Datenbank {template_name}")
        return
    size_before = database_size(run_url)
    db.engine.dispose()
    args.run_url = run_url

    common = [
        sys.executable, __file__, "--dir", str(work), "--port", str(args.port),
        "--minutes", str(args.minutes), "--interval", str(args.interval),
        "--latency", str(args.latency), "--offline", str(args.offline),
        "--run-url", run_url, "--workers", str(args.workers),
    ]  # fmt: skip
    server_log = open(work / "server.log", "w")
    server = subprocess.Popen([*common, "--role", "server"], stdout=server_log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{args.port}"
    admin = httpx.Client(base_url=base, timeout=120, headers=H)
    for _ in range(600):
        try:
            if admin.get("/api/health").status_code == 200:
                break
        except httpx.TransportError:
            pass
        time.sleep(0.5)
    password = "lasttest-kennwort"
    admin.post("/api/setup", json={"username": "admin", "password": password})
    admin.post("/api/auth/login", json={"username": "admin", "password": password})

    print(f"Aufbau: {args.collectors} Sammler mit je {args.per_collector} Druckern …", flush=True)
    codes = []
    for c in range(args.collectors):
        cid, sid = sites[c % len(sites)]
        r = admin.post(
            "/api/collectors", json={"customer_id": cid, "site_id": sid, "name": f"Sammler {c + 1}"}
        )
        r.raise_for_status()
        info = r.json()
        codes.append(info["code"])
        with db.transaction() as s:
            for n in range(args.per_collector):
                s.add(
                    Printer(
                        customer_id=cid,
                        site_id=sid,
                        host=host_for(n, 100 + c),
                        name=f"S{c + 1}-{n + 1}",
                        collector_id=info["collector"]["id"],
                    )
                )
    db.engine.dispose()
    (work / "collectors.json").write_text(json.dumps(codes))
    coll_log = open(work / "collectors.log", "w")
    coll = subprocess.Popen([*common, "--role", "collectors"], stdout=coll_log, stderr=subprocess.STDOUT)

    with db.session() as s:
        ids = [p.id for p in s.query(Printer.id)]
    db.engine.dispose()
    print(f"Lastphase: {args.minutes} min, {len(ids)} Drucker, {args.users} Benutzer …", flush=True)
    stop = threading.Event()
    for _ in range(args.users):
        threading.Thread(target=run_user, args=(base, password, ids, stop), daemon=True).start()
    started = time.time()
    while time.time() - started < args.minutes * 60:
        time.sleep(30)
        done = sum(len(v) for v in STATS.times.values())
        print(f"  {time.time() - started:4.0f} s: {done} Messungen", flush=True)
    stop.set()
    time.sleep(3)
    # Einzelmessungen der schweren Abfragen (Benutzer fertig; Poller und Sammler laufen weiter)
    now = datetime.now(UTC)
    for label, path, params in [
        ("einzeln: Bericht 1 Jahr", "/api/reports/pages", {"start": (now - timedelta(days=365)).isoformat()}),
        ("einzeln: Bericht 30 Tage", "/api/reports/pages", {}),
        ("einzeln: Verbrauchsmaterial", "/api/supplies", {}),
        ("einzeln: Druckerliste", "/api/printers", {}),
    ]:
        try:
            timed_once(admin, label, path, params)
        except Exception as exc:
            STATS.error(f"{label}: {type(exc).__name__}")
    coll.wait(timeout=120)
    check = Database(run_url)
    with check.session() as s:
        from sqlalchemy import func, select, text

        cutoff = datetime.now(UTC) - timedelta(seconds=args.interval * 2 + 60)
        behind = select(func.count()).select_from(Printer).where(Printer.collector_id.is_not(None))
        total_behind = s.scalar(behind)
        fresh_behind = s.scalar(behind.where(Printer.last_poll_at >= cutoff))
        direct_fresh = s.scalar(
            select(func.count())
            .select_from(Printer)
            .where(Printer.collector_id.is_(None), Printer.last_poll_at >= cutoff)
        )
        result_size = s.execute(text("SELECT avg(length(last_result::text)) FROM printers")).scalar()
    check.engine.dispose()
    server.terminate()
    try:
        server.wait(timeout=180)
    except subprocess.TimeoutExpired:
        server.kill()
    server_log.close()
    coll_log.close()
    print("\n================ Ergebnis ================")
    print(
        f"Drucker: {args.printers} am Server + {args.collectors}×{args.per_collector} über Sammler,"
        f" {args.users} Benutzer, {args.minutes} min"
    )
    print(f"Intervall {args.interval} s, SNMP-Latenz {args.latency} ms, {args.offline} % offline")
    print(f"Direkt aktuell abgefragt: {direct_fresh}/{args.printers}")
    print(f"Über Sammler aktuell abgefragt: {fresh_behind}/{total_behind}")
    print(f"Ø Größe last_result je Drucker: {int(result_size or 0):,} Byte")
    print(f"Datenbank: {size_before / 1e9:.2f} GB vorher, {database_size(run_url) / 1e9:.2f} GB nachher")
    print_times("Benutzer")
    for name in ("collectors.log", "server.log"):
        text_ = (work / name).read_text()
        marker = "Sammler-Prozess" if name == "collectors.log" else "=== Server-Prozess"
        print(text_[text_.find(marker) - 1 :] if marker in text_ else f"\n({name}: keine Auswertung)")


if __name__ == "__main__":
    main()
