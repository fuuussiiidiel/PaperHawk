"""FastAPI-Anwendung: REST-API unter /api, Weboberfläche (React-Build) unter /."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from paperhawk import __version__
from paperhawk.config import PACKAGE_DIR, Settings, load_settings
from paperhawk.credentials import resolve, seed_global_snmp, snmp_candidates
from paperhawk.db import Database
from paperhawk.db.models import CredentialKind
from paperhawk.discovery.service import DiscoveryService
from paperhawk.legacy import old_header
from paperhawk.notifications.engine import apply as apply_notifications
from paperhawk.notifications.engine import poll_conditions, security_conditions
from paperhawk.notifications.notifier import Notifier
from paperhawk.pki.service import ensure_ca
from paperhawk.plugins import available_plugins
from paperhawk.poller import Poller
from paperhawk.poller.service import SourceFactory
from paperhawk.profiles import ProfileRegistry
from paperhawk.runtime import load as load_runtime
from paperhawk.secrets import SecretBox
from paperhawk.security.scanner import SecurityScanner
from paperhawk.snmp.client import PysnmpClient
from paperhawk.web.routes import (
    auth,
    collector_api,
    collectors,
    credentials,
    customers,
    discovery,
    firmware,
    notifications,
    pki,
    printers,
    profiles,
    reports,
    security,
    setup,
    sites,
    snmp_walk,
    supplies,
    system,
    users,
)
from paperhawk.web.routes import (
    settings as settings_routes,
)
from paperhawk.web.routes.pki import refresh_tls_policy
from paperhawk.web.security import CSRF_HEADER
from paperhawk.web.snmp_browser import WalkJobs
from paperhawk.web.tls import HttpsPorts

log = logging.getLogger(__name__)

# Oberfläche lädt nur eigene Dateien; keine fremden Skripte, keine Einbettung in fremde Seiten
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def frontend_dir() -> Path | None:
    import os

    candidates = [
        os.environ.get("PAPERHAWK_FRONTEND_DIR"),
        PACKAGE_DIR.parent / "frontend" / "dist",
        "/app/frontend/dist",
    ]
    for candidate in candidates:
        if candidate and (Path(candidate) / "index.html").is_file():
            return Path(candidate)
    return None


def default_source_factory(settings: Settings, options=None) -> SourceFactory:
    """`options`: liefert die aktuellen SNMP-Optionen (Timeout, Port …) aus den Laufzeit-Einstellungen."""

    def factory(host: str, credentials=None, port: int | None = None) -> PysnmpClient:
        snmp_options = options() if options else settings.snmp.options()
        if port:
            snmp_options = snmp_options.model_copy(update={"port": port})
        return PysnmpClient(host, credentials or settings.snmp.credentials(), snmp_options)

    return factory


HSTS_SECONDS = 365 * 24 * 3600
# bleiben auch bei eingeschalteter Umleitung über HTTP erreichbar: Gesundheitsprüfung des
# Containers, Sammler (koppeln teils noch über HTTP) und das CA-Zertifikat (wird gebraucht, bevor
# man HTTPS vertraut; der Fingerabdruck sichert es ab)
HTTP_ALLOWED = ("/api/health", "/api/collector/", "/api/pki/ca.pem", "/api/pki/crl.pem")


def _via_https(request: Request) -> bool:
    """Kam die Anfrage verschlüsselt an – direkt oder über einen Reverse-Proxy?
    (X-Forwarded-Proto zu fälschen hilft niemandem: es verhindert nur die eigene Umleitung.)"""
    if request.url.scheme == "https":
        return True
    return request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower() == "https"


def https_redirect(request: Request) -> Response | None:
    """Aufrufe über HTTP auf den HTTPS-Browser-Port umleiten (wenn eingeschaltet)."""
    state = request.app.state
    policy = getattr(state, "tls_policy", None)
    if policy is None or not (policy.enabled and policy.redirect_http) or not policy.hostnames:
        return None
    https = getattr(state, "https", None)
    if https is not None and not https.browser_running:  # HTTPS läuft nicht – nicht ins Leere leiten
        return None
    path = request.url.path
    if _via_https(request) or path.startswith(HTTP_ALLOWED):
        return None
    host = request.url.hostname or ""
    if host not in policy.hostnames:  # nur Namen, für die das Zertifikat gilt
        host = policy.hostnames[0]
    if ":" in host:
        host = f"[{host}]"
    target = f"https://{host}:{state.settings.web.browser_https_port}{path}"
    if request.url.query:
        target += f"?{request.url.query}"
    if request.method in ("GET", "HEAD"):
        return RedirectResponse(target, status_code=308)
    return JSONResponse(
        {"detail": f"PaperHawk ist nur noch über HTTPS erreichbar: {target}"}, status_code=403
    )


def create_app(
    settings: Settings | None = None,
    db: Database | None = None,
    source_factory: SourceFactory | None = None,
    mail_sender=None,  # Tests: Ersatz für den SMTP-Versand
    serve_tls: bool = False,  # HTTPS-Listener mitstarten (nur „paperhawk serve“, nicht in Tests)
) -> FastAPI:
    settings = settings or load_settings()
    db = db or Database.for_settings(settings)
    # SNMP-Optionen kommen zur Laufzeit aus den Einstellungen (app.state.runtime, siehe lifespan)
    runtime_holder: dict = {}

    def current_snmp_options():
        return (
            runtime_holder["runtime"].snmp_options()
            if "runtime" in runtime_holder
            else settings.snmp.options()
        )

    # Druckersuche: kurzer Timeout, keine Wiederholung (viele Adressen antworten gar nicht)
    discovery_factory = source_factory or default_source_factory(
        settings, lambda: current_snmp_options().model_copy(update={"timeout": 1.0, "retries": 0})
    )
    source_factory = source_factory or default_source_factory(settings, current_snmp_options)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        from paperhawk.collector.server import signals
        from paperhawk.web.cluster import Bus, ClusterActions, Leadership, exclusive
        from paperhawk.web.shared import RateLimiter, cleanup

        # mehrere Server-Prozesse starten gleichzeitig: Startaufgaben nacheinander
        with exclusive(db.engine, "start"):
            # vor Schemaänderungen automatisch sichern (z. B. /home/paperhawk/backups)
            db.migrate(backup_dir=Path(settings.data_dir).parent / "backups")
        app.state.registry = ProfileRegistry.load(
            settings.builtin_profiles_dir,
            settings.profiles.custom_dir,
            known_plugins=available_plugins().keys(),
        )
        for error in app.state.registry.errors:
            log.warning("Profil übersprungen: %s", error)
        with exclusive(db.engine, "start"):
            app.state.secrets = SecretBox.for_data_dir(settings.data_dir)
            with db.transaction() as session:
                if seed_global_snmp(session, app.state.secrets, settings):
                    log.info("SNMP-Zugang aus config.yaml als globale Regel übernommen")
                ensure_ca(session, app.state.secrets)  # eigene CA beim ersten Start anlegen

        def snmp_for(session, printer):
            box = app.state.secrets
            resolved = resolve(session, box, printer, CredentialKind.SNMP, app.state.registry, settings)
            primary = resolved.secret.credentials() if resolved.secret else None
            fallbacks = [
                c.credentials() for c in snmp_candidates(session, box, settings, printer.customer_id)
            ]
            return primary, fallbacks

        with db.session() as session:
            runtime = load_runtime(session, settings)
        app.state.runtime = runtime_holder["runtime"] = runtime
        app.state.runtime_holder = runtime_holder
        app.state.poller = Poller(
            db,
            lambda: app.state.registry,
            source_factory,
            runtime.poller_config(settings.poller.enabled),
            credentials=snmp_for,
        )
        app.state.poller.probe_options = runtime.probe_options()
        app.state.security = SecurityScanner(app.state)
        app.state.walks = WalkJobs(db)  # SNMP-Rohwerte
        from paperhawk.buildinfo import RUNNING, server_commit

        RUNNING["commit"] = server_commit(settings)  # Ziel für die Aktualisierung der Sammler
        # Ratenbegrenzung für Sammler: Anfragen je Minute bzw. Zertifikate je Stunde
        app.state.collector_rate = RateLimiter(db, "collector", 240, 60)
        app.state.cert_rate = RateLimiter(db, "cert", 10, 3600)
        app.state.notifier = Notifier(app.state, sender=mail_sender)
        # Nachrichten zwischen den Server-Prozessen
        bus = Bus(db.engine)
        app.state.bus = bus
        app.state.cluster = cluster = ClusterActions(bus)

        def notify_poll(session, printer, result, reachable):
            conditions, prefixes = poll_conditions(session, printer, result, reachable)
            return apply_notifications(session, printer, conditions, prefixes, "poll")

        def notify_security(session, printer, policy_id, results):
            conditions, prefixes = security_conditions(policy_id, results)
            return apply_notifications(session, printer, conditions, prefixes, "security")

        app.state.poller.after_store = notify_poll
        app.state.poller.after_commit = cluster.wake_notifier  # Versand macht der leitende Prozess
        app.state.security.after_store = notify_security
        app.state.security.after_commit = cluster.wake_notifier
        app.state.https = (
            HttpsPorts(app, settings.web.host, settings.web.https_port, settings.web.browser_https_port)
            if serve_tls
            else None
        )
        if app.state.https is not None:
            await app.state.https.apply()
        refresh_tls_policy(app)
        app.state.discovery = DiscoveryService(app.state, discovery_factory)
        # nicht mehr erreichbarer Drucker: in passenden Netzbereichen nach Seriennummer/MAC suchen
        app.state.poller.on_lost = app.state.discovery.search_lost

        # ---- Nachrichten der anderen Prozesse
        def reload_registry(arg: str) -> None:
            if cluster.from_other(arg):
                app.state.registry = ProfileRegistry.load(
                    settings.builtin_profiles_dir,
                    settings.profiles.custom_dir,
                    known_plugins=available_plugins().keys(),
                )

        def reload_settings(arg: str) -> None:
            if cluster.from_other(arg):
                from paperhawk.web.routes.settings import apply_runtime

                with db.session() as session:
                    apply_runtime(app, load_runtime(session, settings))

        async def apply_tls(arg: str) -> None:
            if cluster.from_other(arg):
                if app.state.https is not None:
                    await app.state.https.apply()
                refresh_tls_policy(app)

        bus.on("collector", lambda arg: signals.wake_local(int(arg)))
        bus.on("notifier", lambda _: app.state.notifier.wake())
        bus.on("poller", lambda _: app.state.poller.trigger())
        bus.on("scanner", lambda _: app.state.security.trigger())
        bus.on("registry", reload_registry)
        bus.on("settings", reload_settings)
        bus.on("tls", apply_tls)
        bus.start()
        signals.bus = bus

        # ---- Hintergrunddienste nur beim leitenden Prozess
        housekeeping: list[asyncio.Task] = []

        async def tidy() -> None:
            while True:
                try:
                    await asyncio.to_thread(cleanup, db)
                except Exception:  # pragma: no cover
                    log.exception("Aufräumen fehlgeschlagen")
                await asyncio.sleep(3600)

        def gain() -> None:
            app.state.notifier.start()
            housekeeping.append(asyncio.get_running_loop().create_task(tidy()))
            if settings.poller.enabled:
                app.state.discovery.start()
                app.state.security.start()
                app.state.poller.start()

        async def lose() -> None:
            for task in housekeeping:
                task.cancel()
            housekeeping.clear()
            await app.state.discovery.stop()
            await app.state.notifier.stop()
            await app.state.security.stop()
            await app.state.poller.stop()

        app.state.leadership = Leadership(db.engine, gain, lose)
        await app.state.leadership.start()
        yield
        await app.state.leadership.stop()
        if signals.bus is bus:
            signals.bus = None
        bus.stop()
        if app.state.https is not None:
            await app.state.https.close()
        await app.state.discovery.stop()
        db.engine.dispose()

    app = FastAPI(
        title="PaperHawk",
        version=__version__,
        docs_url=None,  # API-Beschreibung nur für Angemeldete (siehe unten)
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = db
    from paperhawk.web.shared import Challenges as _Challenges
    from paperhawk.web.shared import LoginThrottle as _LoginThrottle

    app.state.login_throttle = _LoginThrottle(db)  # in der Datenbank: gilt für alle Server-Prozesse
    app.state.two_factor = _Challenges(db)  # Zwischenschritt der Anmeldung mit zweitem Faktor

    @app.middleware("http")
    async def protect(request: Request, call_next):
        redirect = https_redirect(request)
        if redirect is not None:
            return redirect
        # CSRF-Schutz: ändernde API-Aufrufe brauchen einen eigenen Header (erzwingt bei fremden
        # Seiten eine CORS-Vorabprüfung, die nie erlaubt wird) und – falls vorhanden – den
        # eigenen Origin.
        if request.method in UNSAFE_METHODS and request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            csrf = request.headers.get(CSRF_HEADER) or request.headers.get(old_header(CSRF_HEADER))
            if csrf != "1" or (origin and urlparse(origin).netloc != request.headers.get("host")):
                return JSONResponse({"detail": "Ungültige Anfrage (CSRF-Schutz)."}, status_code=403)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
        if not request.url.path.startswith("/api/docs"):  # Swagger-Oberfläche lädt von einem CDN
            response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        if request.url.path.startswith("/api/") and not request.url.path.startswith("/api/docs"):
            response.headers.setdefault("Cache-Control", "no-store")
        policy = getattr(request.app.state, "tls_policy", None)
        if policy is not None and policy.enabled and policy.hsts and _via_https(request):
            response.headers.setdefault("Strict-Transport-Security", f"max-age={HSTS_SECONDS}")
        return response

    from fastapi.openapi.docs import get_swagger_ui_html

    from paperhawk.web.security import current_user as _current_user

    @app.get("/api/openapi.json", include_in_schema=False)
    def openapi_schema(_: object = Depends(_current_user)) -> dict:
        return app.openapi()

    @app.get("/api/docs", include_in_schema=False)
    def api_docs(_: object = Depends(_current_user)):
        """REST-API-Beschreibung – nur für angemeldete Benutzer."""
        return get_swagger_ui_html(openapi_url="/api/openapi.json", title="PaperHawk – API")

    @app.get("/api/health", tags=["System"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    for module in (
        setup,
        auth,
        users,
        customers,
        sites,
        credentials,
        printers,
        supplies,
        reports,
        security,
        notifications,
        discovery,
        collectors,
        collector_api,
        pki,
        firmware,
        profiles,
        snmp_walk,
        settings_routes,
        system,
    ):
        app.include_router(module.router)

    @app.api_route(
        "/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False
    )
    def api_not_found(path: str) -> JSONResponse:
        return JSONResponse({"detail": "Nicht gefunden."}, status_code=404)

    dist = frontend_dir()
    if dist:
        if (dist / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            file = (dist / path).resolve()
            if path and file.is_file() and dist.resolve() in file.parents:
                return FileResponse(file)
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})
    else:

        @app.get("/", include_in_schema=False)
        def no_frontend() -> JSONResponse:
            return JSONResponse(
                {"detail": "Weboberfläche nicht gebaut. API-Dokumentation: /api/docs"}, status_code=503
            )

    return app


def server_app() -> FastAPI:
    """Einstieg für jeden Server-Prozess (`paperhawk serve`, uvicorn --workers)."""
    from paperhawk.logsetup import configure_server_logging

    configure_server_logging()
    return create_app(load_settings(), serve_tls=True)
