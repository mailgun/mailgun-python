"""Shared fixtures and ECDSA P-384 certificate helpers for integration tests."""

from __future__ import annotations

import datetime as dt
import ipaddress
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest


if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True, slots=True)
class P384CertBundle:
    """Paths to ephemeral ECDSA P-384 CA, leaf server, and mismatching CA PEM files."""

    ca_pem: Path
    server_pem: Path
    server_key_pem: Path
    wrong_ca_pem: Path


def has_live_credentials() -> bool:
    """Return True when live Mailgun API credentials are configured in the environment."""
    return bool(os.environ.get("APIKEY") and os.environ.get("DOMAIN"))


def _generate_ca(common_name: str) -> tuple[Any, Any]:
    """Generate a self-signed ECDSA P-384 (SECP384R1 + SHA-384) root CA."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP384R1())
    now = dt.datetime.now(dt.UTC)
    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Mailgun SDK Test"),
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        ],
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=False,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
            critical=False,
        )
        .sign(private_key=key, algorithm=hashes.SHA384())
    )
    return key, cert


def _generate_leaf(
    ca_key: Any,
    ca_cert: Any,
) -> tuple[Any, Any]:
    """Generate an ECDSA P-384 leaf certificate for 127.0.0.1 and localhost."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    key = ec.generate_private_key(ec.SECP384R1())
    now = dt.datetime.now(dt.UTC)
    subject = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Mailgun SDK Test"),
            x509.NameAttribute(NameOID.COMMON_NAME, "localhost"),
        ],
    )
    san = x509.SubjectAlternativeName(
        [
            x509.DNSName("localhost"),
            x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
        ],
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(san, critical=False)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=False,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=True,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(private_key=ca_key, algorithm=hashes.SHA384())
    )
    return key, cert


def generate_p384_ca_and_leaf(cert_dir: Path) -> P384CertBundle:
    """Create ephemeral ECDSA P-384 CA, localhost/127.0.0.1 leaf, and wrong CA PEM files."""
    from cryptography.hazmat.primitives import serialization

    cert_dir.mkdir(parents=True, exist_ok=True)
    ca_key, ca_cert = _generate_ca("Mailgun Loopback P-384 Root CA")
    leaf_key, leaf_cert = _generate_leaf(ca_key, ca_cert)
    _, wrong_ca_cert = _generate_ca("Mailgun Untrusted P-384 Root CA")

    ca_pem = cert_dir / "ca.pem"
    server_pem = cert_dir / "server.pem"
    server_key_pem = cert_dir / "server.key.pem"
    wrong_ca_pem = cert_dir / "wrong_ca.pem"

    ca_pem.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    server_pem.write_bytes(leaf_cert.public_bytes(serialization.Encoding.PEM))
    server_key_pem.write_bytes(
        leaf_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ),
    )
    wrong_ca_pem.write_bytes(wrong_ca_cert.public_bytes(serialization.Encoding.PEM))

    return P384CertBundle(
        ca_pem=ca_pem,
        server_pem=server_pem,
        server_key_pem=server_key_pem,
        wrong_ca_pem=wrong_ca_pem,
    )


@pytest.fixture(scope="session")
def p384_certs(tmp_path_factory: pytest.TempPathFactory) -> P384CertBundle:
    """Provide session-scoped ephemeral ECDSA P-384 certificates for loopback HTTPS."""
    pytest.importorskip("cryptography")
    cert_dir = tmp_path_factory.mktemp("p384_certs")
    return generate_p384_ca_and_leaf(cert_dir)
