"""Sammler: Client-Zertifikate (mTLS), Sperrung/Sperrliste, Ratenbegrenzung, Long Polling."""

import asyncio
import threading
import time
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID
from fastapi.testclient import TestClient

from paperhawk.collector.agent import Agent
from paperhawk.collector.client import (
    CLIENT_CERT,
    CLIENT_KEY,
    CollectorError,
    Revoked,
    ServerClient,
    client_cert_files,
    enroll,
)
from paperhawk.collector.server import CollectorSignals
from tests.test_collectors import _collector
from tests.test_printers import H, _Offline, env  # noqa: F401  (Fixture)


def _via_tls(app, der: bytes | None):
    """Wie der PaperHawk-HTTPS-Listener: markiert die Anfrage und reicht das Client-Zertifikat weiter."""

    async def wrapped(scope, receive, send):
        if scope["type"] == "http":
            scope.setdefault("extensions", {})["paperhawk_tls"] = {"client_cert_der": der}
        await app(scope, receive, send)

    return wrapped


def _der(path: Path) -> bytes:
    from cryptography.hazmat.primitives.serialization import Encoding

    return x509.load_pem_x509_certificate(path.read_bytes()).public_bytes(Encoding.DER)


def _enrolled(client, tmp_path, name="Pi"):
    col = _collector(client, 1, 1, name)
    http = TestClient(client.app)
    state = enroll(http, col["code"], None, "https://paperhawk.lan:8443", tmp_path)
    return col, state


def test_enrollment_issues_client_certificate(env, tmp_path):  # noqa: F811
    client, _, _ = env
    col, state = _enrolled(client, tmp_path)
    assert client_cert_files(tmp_path) is not None
    assert oct((tmp_path / CLIENT_KEY).stat().st_mode & 0o777) == "0o600"
    cert = x509.load_pem_x509_certificate((tmp_path / CLIENT_CERT).read_bytes())
    eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert list(eku) == [ExtendedKeyUsageOID.CLIENT_AUTH]  # nur Client, kein Server
    assert cert.subject.rfc4514_string() == f"CN=paperhawk-sammler-{col['collector']['id']}"
    ca = x509.load_pem_x509_certificate(client.get("/api/pki/ca.pem").content)
    cert.verify_directly_issued_by(ca)
    # Verwaltung zeigt Ablauf, Zertifikatsliste den Sammler
    rows = client.get("/api/collectors", headers=H).json()
    assert rows[0]["cert_expires_at"]
    assert any(c["kind"] == "collector" for c in client.get("/api/pki").json()["certificates"])


def test_mtls_checks_and_require_setting(env, tmp_path):  # noqa: F811
    client, _, _ = env
    _, state = _enrolled(client, tmp_path)
    der = _der(tmp_path / CLIENT_CERT)
    good = ServerClient(TestClient(_via_tls(client.app, der)), state.token)
    assert good.config()["client_cert_due"] is False

    # über das PaperHawk-HTTPS ohne Zertifikat -> abgewiesen (Sammler hat eins)
    with pytest.raises(Revoked, match="Client-Zertifikat fehlt"):
        ServerClient(TestClient(_via_tls(client.app, None)), state.token).config()
    # fremdes Zertifikat (anderer Sammler) mit diesem Schlüssel -> abgewiesen
    other = tmp_path / "other"
    _enrolled(client, other, "Pi 2")
    with pytest.raises(Revoked, match="gehört nicht"):
        ServerClient(TestClient(_via_tls(client.app, _der(other / CLIENT_CERT))), state.token).config()

    # ohne HTTPS-Markierung (z. B. Reverse-Proxy) geht es, bis mTLS verlangt wird
    plain = ServerClient(TestClient(client.app), state.token)
    plain.config()
    r = client.put(
        "/api/collectors/settings", json={"server_url": None, "require_mtls": True}, headers=H
    ).json()
    assert r["require_mtls"] is True and r["with_cert"] == 2
    with pytest.raises(Revoked, match="Nur mit Client-Zertifikat"):
        plain.config()
    good.config()  # mit Zertifikat weiterhin


def test_revoke_certificate_and_crl(env, tmp_path):  # noqa: F811
    client, _, _ = env
    col, state = _enrolled(client, tmp_path)
    cert = x509.load_pem_x509_certificate((tmp_path / CLIENT_CERT).read_bytes())
    row = next(c for c in client.get("/api/pki").json()["certificates"] if c["kind"] == "collector")
    assert client.post(f"/api/pki/certificates/{row['id']}/revoke", headers=H).status_code == 200

    # Sammler ist gesperrt – auch mit dem (gesperrten) Zertifikat
    with pytest.raises(Revoked):
        ServerClient(TestClient(_via_tls(client.app, _der(tmp_path / CLIENT_CERT))), state.token).config()
    assert client.get("/api/collectors", headers=H).json()[0]["status"] == "revoked"

    crl = x509.load_pem_x509_crl(TestClient(client.app).get("/api/pki/crl.pem").content)  # öffentlich
    assert crl.get_revoked_certificate_by_serial_number(cert.serial_number) is not None
    ca = x509.load_pem_x509_certificate(client.get("/api/pki/ca.pem").content)
    assert crl.is_signature_valid(ca.public_key())


def test_agent_renews_certificate_with_overlap(env, tmp_path):  # noqa: F811
    from paperhawk.db.models import Certificate, Collector, utcnow

    client, _, _ = env
    col, state = _enrolled(client, tmp_path)
    old_der = _der(tmp_path / CLIENT_CERT)
    with client.app.state.db.transaction() as s:  # läuft bald ab
        c = s.get(Collector, col["collector"]["id"])
        row = s.query(Certificate).filter_by(fingerprint=c.cert_fingerprint).one()
        row.not_after = utcnow()
    tls = TestClient(_via_tls(client.app, old_der))
    agent = Agent(
        ServerClient(tls, state.token), tmp_path, source_factory=lambda *a, **k: _Offline(), manage_cert=True
    )
    asyncio.run(agent.run_once())
    assert agent.reconnect is True
    new_der = _der(tmp_path / CLIENT_CERT)
    assert new_der != old_der
    # Übergang: das alte Zertifikat gilt noch, bis das neue einmal benutzt wurde
    ServerClient(TestClient(_via_tls(client.app, old_der)), state.token).config()
    ServerClient(TestClient(_via_tls(client.app, new_der)), state.token).config()
    with pytest.raises(Revoked):
        ServerClient(TestClient(_via_tls(client.app, old_der)), state.token).config()


def test_rate_limits(env, tmp_path):  # noqa: F811
    client, _, _ = env
    _, state = _enrolled(client, tmp_path)
    # falsche Schlüssel: nach vielen Fehlversuchen je IP gesperrt
    bad = ServerClient(TestClient(client.app), "phc_falsch")
    for _ in range(5):
        with pytest.raises(Revoked):
            bad.config()
    with pytest.raises(CollectorError, match="Zu viele"):
        bad.config()
    client.app.state.login_throttle.reset()
    # zu viele Anfragen eines Sammlers
    client.app.state.collector_rate.limit = 3
    good = ServerClient(TestClient(client.app), state.token)
    for _ in range(3):
        good.config()
    with pytest.raises(CollectorError, match="Zu viele Anfragen"):
        good.config()


def test_long_poll_wakes_immediately(env, tmp_path):  # noqa: F811
    client, _, _ = env
    col, state = _enrolled(client, tmp_path)
    pid = client.post(
        "/api/printers",
        json={"site_id": 1, "host": "192.168.178.20", "collector_id": col["collector"]["id"]},
        headers=H,
    ).json()["id"]
    sc = ServerClient(TestClient(client.app), state.token)
    assert sc.config()["long_poll"] is True

    started = time.monotonic()
    assert sc.config(wait=1)["poll_now"] == []  # nichts los -> nach der Wartezeit leer
    assert 0.9 <= time.monotonic() - started < 5

    result: dict = {}

    def waiting():
        t = time.monotonic()
        result["cfg"] = sc.config(wait=20)
        result["seconds"] = time.monotonic() - t

    thread = threading.Thread(target=waiting)
    thread.start()
    time.sleep(0.5)
    client.post(f"/api/printers/{pid}/poll", headers=H)  # „Jetzt abfragen“
    thread.join(10)
    assert result["cfg"]["poll_now"] == [pid] and result["seconds"] < 5  # sofort, nicht nach 20 s


def test_signals_limits():
    async def run():
        signals = CollectorSignals(max_waiters=1)
        first = asyncio.create_task(signals.wait(1, 5))
        await asyncio.sleep(0.05)
        assert await signals.wait(2, 5) is False  # Obergrenze erreicht -> sofort zurück
        second = asyncio.create_task(signals.wait(1, 5))  # gleiche id: ältere Anfrage endet
        await asyncio.sleep(0.05)
        assert first.done()
        signals.notify(1)
        assert await second is True

    asyncio.run(run())
