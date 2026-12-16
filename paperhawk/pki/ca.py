"""Zertifikate erzeugen und prüfen (cryptography). Keine Datenbank, keine Dateien."""

from __future__ import annotations

import ipaddress
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

CA_DAYS = 3650  # 10 Jahre
SERVER_DAYS = 397  # gängige Obergrenze für Serverzertifikate
MAX_DAYS = 825


@dataclass
class Issued:
    cert: x509.Certificate
    key: rsa.RSAPrivateKey


def _key(bits: int) -> rsa.RSAPrivateKey:
    # RSA statt EC: wird auch von älteren Geräten/Programmen sicher verstanden
    return rsa.generate_private_key(public_exponent=65537, key_size=bits)


def _now() -> datetime:
    return datetime.now(UTC)


def create_ca(installation: str, days: int = CA_DAYS) -> Issued:
    key = _key(3072)
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, f"PaperHawk Root CA {installation}"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "PaperHawk"),
        ]
    )
    ski = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(_now() - timedelta(minutes=5))
        .not_valid_after(_now() + timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_cert_sign=True,
                crl_sign=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(ski, critical=False)
        .sign(key, hashes.SHA256())
    )
    return Issued(cert, key)


def parse_names(values: list[str]) -> list[x509.GeneralName]:
    """Hostnamen und IP-Adressen für subjectAltName. Wirft ValueError bei ungültigen Angaben."""
    out: list[x509.GeneralName] = []
    for raw in values:
        value = raw.strip().lower()
        if not value:
            continue
        try:
            out.append(x509.IPAddress(ipaddress.ip_address(value)))
            continue
        except ValueError:
            pass
        label = value[2:] if value.startswith("*.") else value
        if (
            not label
            or len(value) > 253
            or any(
                not part
                or len(part) > 63
                or not all(c.isalnum() or c == "-" for c in part)
                or part.startswith("-")
                for part in label.split(".")
            )
        ):
            raise ValueError(f"„{raw}“ ist kein gültiger Hostname bzw. keine IP-Adresse.")
        out.append(x509.DNSName(value))
    if not out:
        raise ValueError("Bitte mindestens einen Hostnamen oder eine IP-Adresse angeben.")
    return out


def issue(
    ca: Issued,
    common_name: str,
    names: list[str],
    days: int = SERVER_DAYS,
    client_auth: bool = False,
) -> Issued:
    """Zertifikat für einen Server (und optional Client) – signiert von der eigenen CA."""
    if not 1 <= days <= MAX_DAYS:
        raise ValueError(f"Gültigkeit 1 bis {MAX_DAYS} Tage.")
    sans = parse_names(names)
    key = _key(2048)
    usages = [ExtendedKeyUsageOID.SERVER_AUTH] + ([ExtendedKeyUsageOID.CLIENT_AUTH] if client_auth else [])
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name[:64])]))
        .issuer_name(ca.cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(_now() - timedelta(minutes=5))
        .not_valid_after(min(_now() + timedelta(days=days), ca.cert.not_valid_after_utc))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=True,
                key_cert_sign=False,
                crl_sign=False,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage(usages), critical=False)
        .add_extension(x509.SubjectAlternativeName(sans), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca.key.public_key()), critical=False
        )
        .sign(ca.key, hashes.SHA256())
    )
    return Issued(cert, key)


# ---------------------------------------------------------------- Client-Zertifikate (mTLS)
CLIENT_DAYS = 397


def load_csr(pem: str) -> x509.CertificateSigningRequest:
    """Zertifikatsanforderung prüfen: Signatur gültig, Schlüssel stark genug. Wirft ValueError."""
    try:
        csr = x509.load_pem_x509_csr(pem.encode())
    except ValueError as exc:
        raise ValueError("Zertifikatsanforderung (CSR) nicht lesbar.") from exc
    if not csr.is_signature_valid:
        raise ValueError("Signatur der Zertifikatsanforderung ungültig.")
    key = csr.public_key()
    if isinstance(key, rsa.RSAPublicKey):
        if key.key_size < 2048:
            raise ValueError("RSA-Schlüssel zu kurz (mindestens 2048 Bit).")
    elif isinstance(key, ec.EllipticCurvePublicKey):
        if key.curve.name not in ("secp256r1", "secp384r1"):
            raise ValueError("Nur die Kurven P-256 und P-384 sind erlaubt.")
    else:
        raise ValueError("Nur RSA- oder EC-Schlüssel sind erlaubt.")
    return csr


def issue_client(ca: Issued, csr: x509.CertificateSigningRequest, common_name: str, days: int = CLIENT_DAYS):
    """Client-Zertifikat (nur clientAuth) für den Schlüssel aus dem CSR. Name und Erweiterungen legt
    der Server fest – Angaben im CSR werden bewusst ignoriert."""
    public_key = csr.public_key()
    return (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name[:64])]))
        .issuer_name(ca.cert.subject)
        .public_key(public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(_now() - timedelta(minutes=5))
        .not_valid_after(min(_now() + timedelta(days=days), ca.cert.not_valid_after_utc))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=isinstance(public_key, rsa.RSAPublicKey),
                key_cert_sign=False,
                crl_sign=False,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=isinstance(public_key, ec.EllipticCurvePublicKey),
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca.key.public_key()), critical=False
        )
        .sign(ca.key, hashes.SHA256())
    )


def new_client_key_and_csr(common_name: str) -> tuple[str, str]:
    """Für den Sammler: Schlüssel (EC P-256, schnell auf dem Pi) und CSR als PEM."""
    key = ec.generate_private_key(ec.SECP256R1())
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name[:64])]))
        .sign(key, hashes.SHA256())
    )
    return key_pem(key), csr.public_bytes(serialization.Encoding.PEM).decode()


def issued_by(cert: x509.Certificate, ca_cert: x509.Certificate) -> bool:
    try:
        cert.verify_directly_issued_by(ca_cert)
    except (ValueError, TypeError, InvalidSignature):
        return False
    return True


# ---------------------------------------------------------------- Sperrliste
CRL_DAYS = 7


def build_crl(
    ca: Issued, revoked: list[tuple[int, datetime]], days: int = CRL_DAYS
) -> x509.CertificateRevocationList:
    builder = (
        x509.CertificateRevocationListBuilder()
        .issuer_name(ca.cert.subject)
        .last_update(_now() - timedelta(minutes=5))
        .next_update(_now() + timedelta(days=days))
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca.key.public_key()), critical=False
        )
    )
    for serial, when in revoked:
        builder = builder.add_revoked_certificate(
            x509.RevokedCertificateBuilder().serial_number(serial).revocation_date(when).build()
        )
    return builder.sign(ca.key, hashes.SHA256())


def crl_pem(crl: x509.CertificateRevocationList) -> str:
    return crl.public_bytes(serialization.Encoding.PEM).decode()


# ---------------------------------------------------------------- Hilfen
def cert_pem(cert: x509.Certificate) -> str:
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def key_pem(key) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()


def load_cert(pem: str) -> x509.Certificate:
    return x509.load_pem_x509_certificate(pem.encode())


def load_key(pem: str) -> rsa.RSAPrivateKey:
    return serialization.load_pem_private_key(pem.encode(), password=None)  # type: ignore[return-value]


def fingerprint(cert: x509.Certificate) -> str:
    """SHA-256-Fingerabdruck wie in Browsern: AB:CD:…"""
    return ":".join(f"{b:02X}" for b in cert.fingerprint(hashes.SHA256()))


def normalize_fingerprint(value: str) -> str:
    hexchars = "".join(c for c in value.upper() if c in "0123456789ABCDEF")
    return ":".join(hexchars[i : i + 2] for i in range(0, len(hexchars), 2))


def san_values(cert: x509.Certificate) -> list[str]:
    try:
        ext = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return []
    return [str(v.value) for v in ext]


def installation_id() -> str:
    return secrets.token_hex(3).upper()
