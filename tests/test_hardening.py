"""Härtung: Sicherheits-Header, API-Beschreibung nur angemeldet, Cookie über HTTPS."""

from fastapi.testclient import TestClient

from tests.test_printers import H, env  # noqa: F401  (Fixture)


def test_security_headers_and_docs(env):  # noqa: F811
    client, _, _ = env
    r = client.get("/api/system")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
    assert "camera=()" in r.headers["permissions-policy"]

    anonymous = TestClient(client.app)
    assert anonymous.get("/api/openapi.json").status_code == 401
    assert anonymous.get("/api/docs").status_code == 401
    assert client.get("/api/openapi.json").json()["info"]["title"]
    assert client.get("/api/docs").status_code == 200


def test_session_cookie_secure_over_https(env):  # noqa: F811
    client, _, _ = env
    https = TestClient(client.app, base_url="https://paperhawk.lan")
    r = https.post("/api/auth/login", json={"username": "admin", "password": "admin-kennwort"}, headers=H)
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "secure" in cookie and "httponly" in cookie and "samesite=lax" in cookie
