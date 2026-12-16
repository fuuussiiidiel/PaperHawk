"""HTTPS direkt aus PaperHawk: zweiter Listener (Port 8443) mit dem Zertifikat der eigenen CA.

Läuft in derselben Ereignisschleife wie die normale Weboberfläche; ein neues Zertifikat wird
ohne Neustart übernommen (neue Verbindungen nutzen es sofort).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import ssl

import uvicorn
from uvicorn.protocols.http.h11_impl import H11Protocol

from paperhawk.pki.service import ca_bundle, ensure_ca, ensure_server_cert, load_tls, write_tls_files

log = logging.getLogger(__name__)

CHECK_SECONDS = 6 * 3600  # Laufzeit des Zertifikats regelmäßig prüfen


class ClientCertH11Protocol(H11Protocol):
    """Reicht das Client-Zertifikat der TLS-Verbindung an die Anwendung weiter
    (`scope["extensions"]["paperhawk_tls"]`). Die Markierung zeigt außerdem: Die Anfrage kam direkt
    über das PaperHawk-HTTPS (nicht über einen Reverse-Proxy)."""

    def connection_made(self, transport) -> None:  # type: ignore[override]
        super().connection_made(transport)
        ssl_object = transport.get_extra_info("ssl_object")
        der = ssl_object.getpeercert(binary_form=True) if ssl_object is not None else None
        inner = self.app

        async def app(scope, receive, send):
            if scope.get("type") == "http":
                scope.setdefault("extensions", {})["paperhawk_tls"] = {"client_cert_der": der}
            await inner(scope, receive, send)

        self.app = app


class _EmbeddedServer(uvicorn.Server):
    """Ohne eigene Signalbehandlung – die übernimmt der Haupt-Server."""

    def install_signal_handlers(self) -> None:  # ältere uvicorn-Versionen
        pass

    @contextlib.contextmanager
    def capture_signals(self):
        yield


def _shared_socket(host: str, port: int) -> socket.socket:
    """Port, den sich alle Server-Prozesse teilen (SO_REUSEPORT: der Kernel verteilt die
    Verbindungen auf die Prozesse)."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    sock.bind((host, port))
    sock.listen(2048)
    sock.setblocking(False)
    return sock


class HttpsListener:
    """Ein HTTPS-Port. `client_certs`: Client-Zertifikat erbitten (Sammler-Port, mTLS). Am
    Browser-Port nicht – sonst bieten Browser bei jedem Aufruf an, sich mit einem Zertifikat
    anzumelden (Python schickt dabei keine CA-Liste mit, der Browser zeigt also alle seine
    Zertifikate zur Auswahl)."""

    def __init__(self, app, host: str, port: int, client_certs: bool = True) -> None:
        self.app, self.host, self.port = app, host, port
        self.client_certs = client_certs
        self.server: _EmbeddedServer | None = None
        self._task: asyncio.Task | None = None
        self._watch: asyncio.Task | None = None
        self.error: str | None = None

    @property
    def running(self) -> bool:
        return self.server is not None and self.server.started and not self.server.should_exit

    def _prepare(self):
        from paperhawk.web.cluster import exclusive

        state = self.app.state
        # mehrere Server-Prozesse: nur einer stellt ein (neues) Zertifikat aus und schreibt die Dateien
        with exclusive(state.db.engine, "tls"), state.db.transaction() as session:
            tls = load_tls(session)
            if not tls.enabled or not tls.hostnames:
                return None
            ca_row = ensure_ca(session, state.secrets)
            row = ensure_server_cert(session, state.secrets, tls.hostnames)
            # Client-Zertifikate (Sammler, mTLS): alle vertrauten CAs – auch während eines CA-Wechsels
            return write_tls_files(state.settings.data_dir, row, ca_row, state.secrets, ca_bundle(session))

    async def apply(self) -> None:
        """Einstellungen übernehmen: starten, neues Zertifikat laden oder stoppen."""
        try:
            files = await asyncio.to_thread(self._prepare)
        except Exception as exc:
            self.error = str(exc)
            log.exception("HTTPS konnte nicht vorbereitet werden")
            return
        if files is None:
            await self.stop()
            return
        if self.running:
            # Zertifikat im laufenden Betrieb tauschen – gilt für neue Verbindungen
            self.server.config.ssl.load_cert_chain(str(files.cert), str(files.key))
            if self.client_certs:
                self.server.config.ssl.load_verify_locations(str(files.client_ca))  # neue CA ergänzen
            self.error = None
            return
        config = uvicorn.Config(
            self.app,
            host=self.host,
            port=self.port,
            ssl_certfile=str(files.cert),
            ssl_keyfile=str(files.key),
            # Client-Zertifikat erbeten, nicht verlangt: Browser kommen ohne, Sammler zeigen ihres.
            # Ein vorgelegtes Zertifikat muss von der eigenen CA stammen, sonst scheitert der Handshake.
            ssl_cert_reqs=ssl.CERT_OPTIONAL if self.client_certs else ssl.CERT_NONE,
            ssl_ca_certs=str(files.client_ca) if self.client_certs else None,
            http=ClientCertH11Protocol,
            lifespan="off",  # Start/Stopp der Anwendung macht der Haupt-Server
            proxy_headers=True,
            log_level="info",
        )
        self.server = _EmbeddedServer(config)
        try:
            sock = _shared_socket(self.host, self.port)
        except OSError as exc:
            self.error = f"HTTPS-Port {self.port} konnte nicht geöffnet werden: {exc}"
            log.error(self.error)
            self.server = None
            return
        self._task = asyncio.create_task(
            self.server.serve(sockets=[sock]), name=f"paperhawk-https-{self.port}"
        )
        for _ in range(50):
            await asyncio.sleep(0.1)
            if self.server.started or self._task.done():
                break
        if self._task.done() and self._task.exception():
            self.error = f"HTTPS-Port {self.port} konnte nicht geöffnet werden: {self._task.exception()}"
            log.error(self.error)
            self.server = None
        else:
            self.error = None
            log.info("HTTPS aktiv auf Port %d", self.port)
        if self._watch is None:
            self._watch = asyncio.create_task(self._renew_loop(), name=f"paperhawk-https-renew-{self.port}")

    async def _renew_loop(self) -> None:
        while True:
            await asyncio.sleep(CHECK_SECONDS)
            if self.running:
                await self.apply()  # stellt nur bei Bedarf neu aus

    async def stop(self) -> None:
        if self.server is not None:
            self.server.should_exit = True
            if self._task:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(self._task, 10)
        self.server, self._task = None, None

    async def close(self) -> None:
        if self._watch:
            self._watch.cancel()
        await self.stop()


class HttpsPorts:
    """Sammler-Port (mit Client-Zertifikat) und Browser-Port (ohne) – gemeinsam eingestellt."""

    def __init__(self, app, host: str, collector_port: int, browser_port: int) -> None:
        self.collector = HttpsListener(app, host, collector_port, client_certs=True)
        self.browser = (
            HttpsListener(app, host, browser_port, client_certs=False)
            if browser_port != collector_port
            else None
        )

    @property
    def listeners(self) -> list[HttpsListener]:
        return [x for x in (self.collector, self.browser) if x is not None]

    @property
    def running(self) -> bool:
        return self.collector.running

    @property
    def browser_running(self) -> bool:
        """Läuft der Port, auf den HTTP umgeleitet wird?"""
        return (self.browser or self.collector).running

    @property
    def error(self) -> str | None:
        return next((x.error for x in self.listeners if x.error), None)

    async def apply(self) -> None:
        for listener in self.listeners:
            await listener.apply()

    async def close(self) -> None:
        for listener in self.listeners:
            await listener.close()
