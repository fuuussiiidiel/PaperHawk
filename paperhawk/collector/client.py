"""Verbindung des Sammlers zum PaperHawk-Server – nur ausgehend, HTTPS mit Zertifikatsprüfung."""

from __future__ import annotations

import json
import os
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from paperhawk import __version__
from paperhawk.legacy import collector_dir, env_with_fallback

DEFAULT_DIR = Path(
    env_with_fallback(dict(os.environ)).get("PAPERHAWK_COLLECTOR_DIR")
    or collector_dir(Path("/var/lib/paperhawk-collector"))
)
STATE_FILE = "collector.json"
CLIENT_KEY = "client.key"  # privater Schlüssel des Client-Zertifikats (verlässt den Sammler nie)
CLIENT_CERT = "client.crt"
LONG_POLL = 25  # Sekunden: Server hält den Auftragsabruf offen (unter üblichen Proxy-Zeitlimits)
HEADERS = {"X-PaperHawk-Request": "1", "X-PaperHawk-Collector-Version": __version__}


class CollectorError(Exception):
    pass


class NotEnrolled(CollectorError):
    pass


class Revoked(CollectorError):
    """Server lehnt den Schlüssel ab (gesperrt oder neu gekoppelt)."""


@dataclass
class CollectorState:
    server: str
    token: str
    collector_id: int
    name: str
    customer: str
    ca_file: str | None = None

    @classmethod
    def load(cls, directory: Path = DEFAULT_DIR) -> CollectorState:
        path = directory / STATE_FILE
        if not path.is_file():
            raise NotEnrolled(f"Noch nicht gekoppelt ({path} fehlt) – erst „paperhawk collector enroll“.")
        return cls(**json.loads(path.read_text()))

    def save(self, directory: Path = DEFAULT_DIR) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / STATE_FILE
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # nur der Besitzer darf lesen
        with os.fdopen(fd, "w") as handle:
            json.dump(self.__dict__, handle, indent=2)
        os.replace(tmp, path)
        return path


def check_server_url(server: str, allow_http: bool = False) -> str:
    server = server.rstrip("/")
    if server.startswith("https://"):
        return server
    if server.startswith("http://") and allow_http:
        return server
    raise CollectorError(
        "Die Server-Adresse muss mit https:// beginnen (unverschlüsselt nur mit --allow-http)."
    )


def client_cert_files(directory: Path) -> tuple[str, str] | None:
    """(Zertifikat, Schlüssel), wenn der Sammler ein Client-Zertifikat hat."""
    cert, key = Path(directory) / CLIENT_CERT, Path(directory) / CLIENT_KEY
    return (str(cert), str(key)) if cert.is_file() and key.is_file() else None


def make_http(
    server: str, ca_file: str | None = None, timeout: float = 30, cert: tuple[str, str] | None = None
) -> httpx.Client:
    verify: Any = True
    if ca_file or cert:
        import ssl

        context = ssl.create_default_context(cafile=ca_file) if ca_file else ssl.create_default_context()
        if cert:
            context.load_cert_chain(cert[0], cert[1])  # Client-Zertifikat (mTLS)
        verify = context
    return httpx.Client(
        base_url=server, verify=verify, timeout=timeout, headers=HEADERS, follow_redirects=False
    )


def write_private(path: Path, content: str) -> None:
    """Atomar und nur für den Besitzer lesbar schreiben."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(content)
    os.replace(tmp, path)


def new_client_key(directory: Path, name: str) -> str:
    """Neuen Schlüssel erzeugen (als .new, bis das Zertifikat da ist) und den CSR liefern."""
    from paperhawk.pki.ca import new_client_key_and_csr

    key_pem, csr_pem = new_client_key_and_csr(name)
    write_private(Path(directory) / (CLIENT_KEY + ".new"), key_pem)
    return csr_pem


def install_client_cert(directory: Path, cert_pem: str) -> None:
    """Zertifikat zum neuen Schlüssel übernehmen (erst jetzt ersetzt er den alten)."""
    directory = Path(directory)
    pending = directory / (CLIENT_KEY + ".new")
    write_private(directory / CLIENT_CERT, cert_pem)
    if pending.is_file():
        os.replace(pending, directory / CLIENT_KEY)


def _detail(response: httpx.Response) -> str:
    try:
        return str(response.json().get("detail"))
    except Exception:
        return f"HTTP {response.status_code}"


def fetch_pinned_ca(server: str, expected: str, directory: Path) -> str:
    """CA-Zertifikat vom Server holen und NUR bei passendem Fingerabdruck speichern.

    Der Abruf erfolgt einmalig ohne Zertifikatsprüfung – die Sicherheit kommt aus dem Vergleich
    mit dem Fingerabdruck, den der Oberadmin in PaperHawk sieht (Trust on first use mit Pinning).
    """
    from paperhawk.pki.ca import fingerprint, load_cert, normalize_fingerprint

    with httpx.Client(base_url=server, verify=False, timeout=30, headers=HEADERS) as http:  # noqa: S501
        response = http.get("/api/collector/ca")
    if response.status_code != 200:
        raise CollectorError(f"CA-Zertifikat nicht abrufbar: {_detail(response)}")
    pem = response.text
    try:
        actual = fingerprint(load_cert(pem))
    except ValueError as exc:
        raise CollectorError("Antwort ist kein gültiges Zertifikat.") from exc
    if actual != normalize_fingerprint(expected):
        raise CollectorError(
            "Fingerabdruck der CA passt NICHT – Verbindung abgebrochen (falscher Server oder Angriff?). "
            f"Erwartet {normalize_fingerprint(expected)}, erhalten {actual}."
        )
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "ca.pem"
    path.write_text(pem)
    return str(path)


def enroll(
    http, code: str, ca_file: str | None, server: str, directory: Path | None = None
) -> CollectorState:
    """Koppeln. Mit `directory` erzeugt der Sammler dabei seinen Schlüssel und erhält sein
    Client-Zertifikat (mTLS)."""
    csr = new_client_key(directory, socket.gethostname()) if directory is not None else None
    response = http.post(
        "/api/collector/enroll",
        json={"code": code, "hostname": socket.gethostname(), "version": __version__, "csr": csr},
        headers=HEADERS,
    )
    if response.status_code != 200:
        raise CollectorError(f"Kopplung fehlgeschlagen: {_detail(response)}")
    data = response.json()
    if directory is not None and data.get("client_cert"):
        install_client_cert(directory, data["client_cert"])
    info = data["collector"]
    return CollectorState(
        server=server,
        token=data["token"],
        collector_id=info["id"],
        name=info["name"],
        customer=info["customer"],
        ca_file=ca_file,
    )


class ServerClient:
    """Aufrufe mit dem Schlüssel des Sammlers. `http`: httpx.Client (Tests: TestClient)."""

    def __init__(self, http, token: str, ca_hash: str | None = None, server_url: str | None = None) -> None:
        self.http = http
        self.auth = {**HEADERS, "Authorization": f"Bearer {token}"}
        if server_url:
            self.auth["X-PaperHawk-Server-Url"] = server_url  # zeigt PaperHawk, welche Adresse gilt
        self.set_ca_hash(ca_hash)

    def set_ca_hash(self, value: str | None) -> None:
        """Meldet dem Server, welcher CA-Liste der Sammler vertraut ("" = keine eigene CA-Datei)."""
        self.auth["X-PaperHawk-CA-Hash"] = value or ""

    def _check(self, response) -> dict:
        if response.status_code == 401:
            raise Revoked(_detail(response))
        if response.status_code >= 400:
            raise CollectorError(f"Server: {_detail(response)}")
        return response.json()

    def config(self, wait: int = 0) -> dict:
        """Auftrag holen; mit `wait` hält der Server die Anfrage offen, bis etwas anliegt."""
        if not wait:
            return self._check(self.http.get("/api/collector/config", headers=self.auth))
        return self._check(
            self.http.get(
                "/api/collector/config", headers=self.auth, params={"wait": wait}, timeout=wait + 20
            )
        )

    def request_cert(self, csr: str) -> str:
        return self._check(
            self.http.post("/api/collector/certificate", json={"csr": csr}, headers=self.auth)
        )["client_cert"]

    def send(
        self,
        polls: list[dict],
        scans: list[dict],
        error: str = "",
        security: list[dict] | None = None,
        walks: list[dict] | None = None,
    ) -> dict:
        body = {
            "polls": polls,
            "scans": scans,
            "security": security or [],
            "walks": walks or [],
            "error": error[:2000],
        }
        return self._check(self.http.post("/api/collector/results", json=body, headers=self.auth))


def file_hash(path: str | Path | None) -> str | None:
    import hashlib

    if not path or not Path(path).is_file():
        return None
    return hashlib.sha256(Path(path).read_text().encode()).hexdigest()


def try_server(state: CollectorState, url: str, directory: Path | None = None) -> bool:
    """Neue Server-Adresse prüfen: nur HTTPS, gültiges Zertifikat (gleiche CA-Liste) und derselbe
    Sammler. Erst dann wird gewechselt – eine falsche Adresse kann den Sammler nicht abhängen."""
    try:
        url = check_server_url(url)
        cert = client_cert_files(directory) if directory is not None else None
        with make_http(url, state.ca_file, timeout=15, cert=cert) as http:
            cfg = ServerClient(http, state.token, server_url=url).config()
    except Exception:
        return False
    return (cfg.get("collector") or {}).get("id") == state.collector_id
