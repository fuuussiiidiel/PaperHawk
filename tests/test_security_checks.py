import asyncio
import datetime as dt
import socket
import ssl

import pytest

from paperhawk.security.checks import (
    REGISTRY,
    CheckContext,
    CommunityParams,
    HttpParams,
    PortParams,
    TlsParams,
)
from paperhawk.security.scanner import normalize_rules


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _serve(handler, ssl_ctx=None):
    server = await asyncio.start_server(handler, "127.0.0.1", 0, ssl=ssl_ctx)
    return server, server.sockets[0].getsockname()[1]


def _http_handler(response: bytes):
    async def handle(reader, writer):
        await reader.read(1024)
        writer.write(response)
        await writer.drain()
        writer.close()

    return handle


CTX = CheckContext(host="127.0.0.1", timeout=1.0)


async def test_port_open_and_closed():
    server, port = await _serve(_http_handler(b""))
    closed = _free_port()
    async with server:
        assert (await REGISTRY["port_open"].run(CTX, PortParams(port=port, service="HTTPS"))).status == "pass"
        r = await REGISTRY["port_closed"].run(CTX, PortParams(port=port, service="FTP"))
        assert r.status == "fail" and "FTP" in r.detail
        assert (await REGISTRY["port_closed"].run(CTX, PortParams(port=closed))).status == "pass"
        r = await REGISTRY["port_open"].run(CTX, PortParams(port=closed))
        assert r.status == "fail" and "abgelehnt" in r.detail  # Grund steht dabei


async def test_port_without_answer_is_told_apart(monkeypatch):
    """Keine Antwort (Firewall) ist etwas anderes als „abgelehnt“ (Dienst aus)."""
    import paperhawk.security.checks as checks

    async def hang(*_args, **_kwargs):
        await asyncio.sleep(10)

    monkeypatch.setattr(checks.asyncio, "open_connection", hang)
    ctx = CheckContext(host="127.0.0.1", timeout=0.2)
    r = await REGISTRY["port_open"].run(ctx, PortParams(port=443, service="HTTPS"))
    assert r.status == "fail" and "keine Antwort in 0.2 s" in r.detail


async def test_http_redirect_check():
    redirect, p1 = await _serve(_http_handler(b"HTTP/1.1 301 Moved\r\nLocation: https://printer/\r\n\r\n"))
    plain, p2 = await _serve(_http_handler(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n<html>"))
    async with redirect, plain:
        r = await REGISTRY["http_to_https"].run(CTX, HttpParams(port=p1))
        assert r.status == "pass" and "301" in r.detail
        r = await REGISTRY["http_to_https"].run(CTX, HttpParams(port=p2))
        assert r.status == "fail" and "200" in r.detail
    assert (
        await REGISTRY["http_to_https"].run(CTX, HttpParams(port=_free_port()))
    ).status == "pass"  # HTTP aus


async def test_http_redirect_like_a_browser():
    """HP Jetdirect: HTTP/1.0 -> 505; Umleitung über Zwischenschritt bzw. per Seiteninhalt."""
    seen = []

    async def handler(reader, writer):
        request = (await reader.readuntil(b"\r\n\r\n")).decode()
        line = request.split("\r\n")[0]
        seen.append(line)
        if not line.endswith("HTTP/1.1"):
            writer.write(b"HTTP/1.1 505 HTTP Version Not Supported\r\n\r\n")
        elif line.startswith("GET / "):
            writer.write(b"HTTP/1.1 302 Found\r\nLocation: /hp/device/start\r\n\r\n")
        else:
            writer.write(b"HTTP/1.1 301 Moved\r\nLocation: https://printer/hp/device/start\r\n\r\n")
        await writer.drain()
        writer.close()

    meta = b'HTTP/1.1 200 OK\r\n\r\n<html><meta http-equiv="refresh" content="0; URL=https://printer/">'
    js = b"HTTP/1.1 200 OK\r\n\r\n<script>window.location.href = 'https://printer/';</script>"
    chain, p1 = await _serve(handler)
    m, p2 = await _serve(_http_handler(meta))
    j, p3 = await _serve(_http_handler(js))
    async with chain, m, j:
        r = await REGISTRY["http_to_https"].run(CTX, HttpParams(port=p1))
        assert r.status == "pass", r.detail
        assert seen == ["GET / HTTP/1.1", "GET /hp/device/start HTTP/1.1"]
        assert (await REGISTRY["http_to_https"].run(CTX, HttpParams(port=p2))).status == "pass"
        assert (await REGISTRY["http_to_https"].run(CTX, HttpParams(port=p3))).status == "pass"


def _self_signed(tmp_path):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "printer")])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now)
        .not_valid_after(now + dt.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    cert_file, key_file = tmp_path / "c.pem", tmp_path / "k.pem"
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    return cert_file, key_file


async def test_tls_legacy_rejected_by_modern_server(tmp_path):
    cert, key = _self_signed(tmp_path)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(cert, key)
    server, port = await _serve(_http_handler(b"HTTP/1.1 200 OK\r\n\r\n"), ssl_ctx=ctx)
    async with server:
        r = await REGISTRY["tls_legacy_disabled"].run(CTX, TlsParams(port=port))
        assert r.status in ("pass", "unknown")  # unknown, falls OpenSSL hier kein TLS 1.0 mehr kann
    r = await REGISTRY["tls_legacy_disabled"].run(CTX, TlsParams(port=_free_port()))
    assert r.status == "unknown" and "nicht erreichbar" in r.detail


async def test_snmp_community_no_answer():
    ctx = CheckContext(host="127.0.0.1", timeout=0.5, snmp_port=_free_port())
    r = await REGISTRY["snmp_community_rejected"].run(ctx, CommunityParams(community="public"))
    assert r.status == "pass"


async def test_context_based_checks():
    params = REGISTRY["firmware_current"].params_model()
    ctx = CheckContext(host="h", firmware="20210408", firmware_target="20230115", firmware_status="outdated")
    assert (await REGISTRY["firmware_current"].run(ctx, params)).status == "fail"
    ctx.firmware_status = "current"
    assert (await REGISTRY["firmware_current"].run(ctx, params)).status == "pass"
    ctx.firmware_status = "no_reference"
    assert (await REGISTRY["firmware_current"].run(ctx, params)).status == "unknown"
    ctx.snmp_summary = "SNMPv3 · snmp · authPriv"
    assert (await REGISTRY["snmp_v3"].run(ctx, params)).status == "pass"
    ctx.snmp_summary = "SNMPv2c"
    assert (await REGISTRY["snmp_v3"].run(ctx, params)).status == "fail"


def test_normalize_rules():
    rules = normalize_rules(
        [{"check": "port_closed", "params": {"port": 21, "service": "FTP"}, "severity": "high"}]
    )
    assert rules[0]["title"] == "FTP (Port 21) aus" and len(rules[0]["id"]) == 12
    assert normalize_rules(rules)[0]["id"] == rules[0]["id"]  # id bleibt stabil
    with pytest.raises(ValueError, match="unbekannte Prüfart"):
        normalize_rules([{"check": "gibtsnicht"}])
    with pytest.raises(ValueError, match="port"):
        normalize_rules([{"check": "port_closed", "params": {"port": 70000}}])


async def test_tls_legacy_detected(tmp_path):
    """Server, der noch TLS 1.0/1.1 annimmt -> Verstoß (übersprungen, wenn OpenSSL es nicht mehr kann)."""
    import warnings

    cert, key = _self_signed(tmp_path)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            ctx.minimum_version = ssl.TLSVersion.TLSv1
        ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
    except (ValueError, ssl.SSLError):
        pytest.skip("OpenSSL ohne TLS 1.0")
    ctx.load_cert_chain(cert, key)
    server, port = await _serve(_http_handler(b"HTTP/1.1 200 OK\r\n\r\n"), ssl_ctx=ctx)
    async with server:
        r = await REGISTRY["tls_legacy_disabled"].run(CTX, TlsParams(port=port))
    if r.status == "pass":
        pytest.skip("OpenSSL dieser Umgebung lehnt TLS 1.0/1.1 auch serverseitig ab")
    assert r.status == "fail" and "TLSv1" in r.detail


async def test_scanner_manual_trigger_runs_even_when_disabled():
    """„Alle prüfen“ wirkt sofort – auch während der Startpause und bei Intervall 0 (nur manuell)."""
    import asyncio
    from types import SimpleNamespace

    from paperhawk.security.scanner import SecurityScanner

    scanner = SecurityScanner(SimpleNamespace(runtime=SimpleNamespace(security_scan_hours=0)))
    runs = []

    async def fake_scan_all():
        runs.append(1)
        return 0

    scanner.scan_all = fake_scan_all
    scanner.start()
    try:
        await asyncio.sleep(0.05)
        assert runs == []  # kein automatischer Lauf
        scanner.trigger()
        await asyncio.sleep(0.05)
        assert runs == [1]
        scanner.trigger()
        await asyncio.sleep(0.05)
        assert runs == [1, 1]
    finally:
        await scanner.stop()


async def test_snmp_community_readonly_outcomes(monkeypatch):
    import paperhawk.security.checks as checks

    ctx = CheckContext(host="127.0.0.1", timeout=0.5)
    params = CommunityParams(community="public")
    for writable, status, text in (
        (True, "fail", "darf per SNMPv2c schreiben"),
        (False, "pass", "darf nur lesen"),
        (None, "pass", "keine Antwort"),
    ):

        async def fake(*_args, result=writable):
            return result

        monkeypatch.setattr(checks, "snmp_write_test", fake)
        r = await REGISTRY["snmp_community_readonly"].run(ctx, params)
        assert r.status == status and text in r.detail, r
