"""Tests for the remote-mode self-signed certificate (Spec 30 §5.9)."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from vector_trading.services.remote.tls import ensure_tls


def _certificate(path: Path) -> x509.Certificate:
    return x509.load_pem_x509_certificate(path.read_bytes())


def _san(cert: x509.Certificate) -> tuple[set[str], set[str]]:
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    ips = {str(value) for value in san.get_values_for_type(x509.IPAddress)}
    names = set(san.get_values_for_type(x509.DNSName))
    return ips, names


def test_certificate_is_ecdsa_p256_with_addresses_and_a_private_key(tmp_path: Path) -> None:
    material = ensure_tls(
        tmp_path,
        ["127.0.0.1", "192.168.1.20", "fd7a:115c:a1e0::1"],
        now=datetime(2026, 11, 22, 4, 30, tzinfo=UTC),
    )

    cert = _certificate(material.cert_path)
    key = serialization.load_pem_private_key(material.key_path.read_bytes(), password=None)
    assert isinstance(key, ec.EllipticCurvePrivateKey)
    assert key.curve.name == "secp256r1"
    assert cert.public_key().public_numbers() == key.public_key().public_numbers()

    ips, names = _san(cert)
    assert ips == {"127.0.0.1", "192.168.1.20", "fd7a:115c:a1e0::1"}
    assert names == set()

    # 365 days plus the small clock-skew allowance on both sides.
    lifetime = cert.not_valid_after_utc - cert.not_valid_before_utc
    assert timedelta(days=365) <= lifetime <= timedelta(days=365, minutes=11)

    assert material.fingerprint == cert.fingerprint(hashes.SHA256()).hex()
    assert len(material.fingerprint) == 64
    assert material.fingerprint == material.fingerprint.lower()

    if os.name == "posix":
        assert oct(material.key_path.stat().st_mode & 0o777) == "0o600"
        assert oct(material.cert_path.stat().st_mode & 0o777) == "0o644"


def test_certificate_supports_dns_names(tmp_path: Path) -> None:
    material = ensure_tls(tmp_path, ["127.0.0.1", "Trading-PC.local"])
    cert = _certificate(material.cert_path)
    ips, names = _san(cert)
    assert ips == {"127.0.0.1"}
    assert names == {"trading-pc.local"}


def test_valid_certificate_is_reused(tmp_path: Path) -> None:
    first = ensure_tls(tmp_path, ["127.0.0.1", "10.0.0.5"])
    if os.name == "posix":
        first.key_path.chmod(0o644)
        assert oct(first.key_path.stat().st_mode & 0o777) == "0o644"
    second = ensure_tls(tmp_path, ["10.0.0.5", "127.0.0.1"])
    assert second.fingerprint == first.fingerprint
    assert second.cert_path == first.cert_path
    if os.name == "posix":
        assert oct(first.key_path.stat().st_mode & 0o777) == "0o600"


def test_changed_addresses_regenerate_the_certificate(tmp_path: Path) -> None:
    first = ensure_tls(tmp_path, ["127.0.0.1"])
    second = ensure_tls(tmp_path, ["127.0.0.1", "192.168.1.20"])
    assert second.fingerprint != first.fingerprint
    ips, _ = _san(_certificate(second.cert_path))
    assert ips == {"127.0.0.1", "192.168.1.20"}


def test_expired_certificate_is_regenerated(tmp_path: Path) -> None:
    past = datetime(2025, 1, 1, tzinfo=UTC)
    first = ensure_tls(tmp_path, ["127.0.0.1"], now=past)
    second = ensure_tls(tmp_path, ["127.0.0.1"], now=past + timedelta(days=366))
    assert second.fingerprint != first.fingerprint


def test_certificate_with_wrong_key_is_replaced(tmp_path: Path) -> None:
    material = ensure_tls(tmp_path, ["127.0.0.1"])
    other_key = ec.generate_private_key(ec.SECP256R1())
    material.key_path.write_bytes(
        other_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    replaced = ensure_tls(tmp_path, ["127.0.0.1"])
    assert replaced.fingerprint != material.fingerprint
    cert = _certificate(replaced.cert_path)
    loaded = serialization.load_pem_private_key(replaced.key_path.read_bytes(), password=None)
    assert isinstance(loaded, ec.EllipticCurvePrivateKey)
    assert cert.public_key().public_numbers() == loaded.public_key().public_numbers()


def test_invalid_addresses_and_validity_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="at least one advertised address"):
        ensure_tls(tmp_path, [])
    with pytest.raises(ValueError, match="control characters"):
        ensure_tls(tmp_path, ["bad\naddress"])
    with pytest.raises(ValueError, match="at least one day"):
        ensure_tls(tmp_path, ["127.0.0.1"], days=0)
