"""Zwei HTTPS-Ports: Sammler-Port erbittet ein Client-Zertifikat (mTLS), Browser-Port nicht."""

import datetime
import socket
import ssl
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient

from paperhawk.config import load_settings
from paperhawk.web.app import create_app
from tests.conftest import new_database
from tests.test_printers import H, env  # noqa: F401  (Fixture)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _foreign_client_cert(tmp_path):
    """Selbst signiertes Client-Zertifikat, das nicht von der PaperHawk-CA stammt."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "fremd")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    cert_file, key_file = tmp_path / "fremd.crt", tmp_path / "fremd.key"
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    return cert_file, key_file


def _get(port: int, cert) -> int:
    """GET /api/health mit vorgelegtem Client-Zertifikat; HTTP-Status oder 0 bei TLS-Abbruch."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.load_cert_chain(*map(str, cert))
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
            with context.wrap_socket(raw) as tls:
                tls.sendall(b"GET /api/health HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
                head = tls.recv(64)
        return int(head.split()[1])
    except (ssl.SSLError, ConnectionError, IndexError):
        return 0


def test_browser_port_does_not_ask_for_client_certificate(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    settings = load_settings(env={"PAPERHAWK_DATA_DIR": str(tmp_path / "data")})
    settings.poller.enabled = False
    settings.web.host = "127.0.0.1"
    settings.web.https_port, settings.web.browser_https_port = _free_port(), _free_port()
    app = create_app(settings, new_database(), serve_tls=True)
    with TestClient(app) as client:
        client.post("/api/setup", json={"username": "admin", "password": "admin-kennwort"}, headers=H)
        state = client.put(
            "/api/pki/tls", json={"enabled": True, "hostnames": ["127.0.0.1"]}, headers=H
        ).json()
        assert state["tls"]["running"] and state["tls"]["browser_port"] == settings.web.browser_https_port
        foreign = _foreign_client_cert(tmp_path)
        # Sammler-Port erbittet ein Zertifikat und prüft es -> fremdes Zertifikat wird abgelehnt
        assert _get(settings.web.https_port, foreign) == 0
        # Browser-Port fragt gar nicht erst -> das Zertifikat wird nie geschickt, Anfrage klappt
        assert _get(settings.web.browser_https_port, foreign) == 200


def _tls(client, headers=H, **values):
    body = {"enabled": True, "hostnames": ["testserver", "paperhawk.lan"], **values}
    r = client.put("/api/pki/tls", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["tls"]


def test_http_redirects_to_browser_port_when_switched_on(env):  # noqa: F811
    client, _, _ = env
    port = client.app.state.settings.web.browser_https_port
    assert client.get("/dashboard?x=1", follow_redirects=False).status_code != 308  # aus: keine Umleitung
    tls = _tls(client, redirect_http=True)
    assert tls["redirect_http"] and not tls["hsts"]
    r = client.get("/dashboard?x=1", follow_redirects=False)
    assert r.status_code == 308 and r.headers["location"] == f"https://testserver:{port}/dashboard?x=1"
    # unbekannter Hostname -> erster Name des Zertifikats
    r = client.get("/", headers={"host": "10.0.0.5:8089"}, follow_redirects=False)
    assert r.headers["location"] == f"https://testserver:{port}/"
    # ändernde Aufrufe werden nicht umgeleitet, sondern abgelehnt
    assert client.post("/api/auth/logout", headers=H, follow_redirects=False).status_code == 403
    # Ausnahmen: Gesundheitsprüfung, Sammler, CA-Zertifikat
    for path in ("/api/health", "/api/collector/ca", "/api/pki/ca.pem"):
        assert client.get(path, follow_redirects=False).status_code == 200, path
    # schon verschlüsselt (direkt oder über einen Reverse-Proxy): keine Umleitung, kein HSTS (aus)
    https = TestClient(client.app, base_url="https://testserver")
    r = https.get("/api/health", follow_redirects=False)
    assert r.status_code == 200 and "strict-transport-security" not in r.headers
    proxied = client.get("/dashboard", headers={"X-Forwarded-Proto": "https"}, follow_redirects=False)
    assert proxied.status_code != 308
    # HTTPS aus (geht nur noch verschlüsselt) -> Umleitung ebenfalls aus
    proxy = {**H, "X-Forwarded-Proto": "https"}
    assert not _tls(client, headers=proxy, enabled=False, redirect_http=True)["redirect_http"]
    assert client.get("/dashboard", follow_redirects=False).status_code != 308


def test_hsts_only_over_https(env):  # noqa: F811
    client, _, _ = env
    _tls(client, redirect_http=True, hsts=True)
    https = TestClient(client.app, base_url="https://testserver")
    assert https.get("/api/health").headers["strict-transport-security"] == "max-age=31536000"
    assert "strict-transport-security" not in client.get("/api/health").headers  # über HTTP sinnlos


def test_emergency_command_switches_redirect_off(env, monkeypatch):  # noqa: F811
    from typer.testing import CliRunner

    from paperhawk.cli import app as cli

    client, _, _ = env
    _tls(client, redirect_http=True, hsts=True)
    assert client.get("/dashboard", follow_redirects=False).status_code == 308
    monkeypatch.setenv("PAPERHAWK_DATABASE_URL", client.app.state.db.url)
    result = CliRunner().invoke(cli, ["http-allow"])
    assert result.exit_code == 0, result.output
    # der laufende Server übernimmt es über die Nachricht an alle Prozesse
    end = time.monotonic() + 8
    while client.get("/dashboard", follow_redirects=False).status_code == 308 and time.monotonic() < end:
        time.sleep(0.1)
    assert client.get("/dashboard", follow_redirects=False).status_code != 308
    assert not client.app.state.tls_policy.hsts
