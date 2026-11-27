"""Self-signed TLS certificates for remote mode (Spec 30 §5.9).

The certificate is an ECDSA P-256 leaf valid for 365 days. Its subject alternative
names cover every address the remote server advertises, so a phone can verify the
server by IP literal. The SHA-256 fingerprint of the DER certificate is the pin that
travels in the pairing link and ``server.json``.
"""

from __future__ import annotations

import contextlib
import ipaddress
import os
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ec import EllipticCurvePrivateKey
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from vector_trading.services.remote import remote_dir

CERT_FILE = "cert.pem"
KEY_FILE = "key.pem"
TLS_DIR = "tls"
VALID_DAYS = 365

_CLOCK_SKEW = timedelta(minutes=5)
_COMMON_NAME = "VectorTrading Remote"  # kept name (Spec 36)


@dataclass(frozen=True)
class TlsCertificate:
    """The certificate and key paths plus the DER SHA-256 pin."""

    cert_path: Path
    key_path: Path
    fingerprint: str
    san: tuple[str, ...]
    not_after: datetime


def tls_dir(home: Path) -> Path:
    """Return ``<home>/remote/tls``, creating it as needed (mode 0700)."""
    path = remote_dir(home) / TLS_DIR
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        with contextlib.suppress(OSError):
            path.chmod(0o700)
    return path


def normalize_address(address: str) -> str:
    """Return a canonical IP literal or a lower-case DNS name.

    Raises ``ValueError`` for an empty address or a control character.
    """
    cleaned = address.strip().strip("[]")
    if not cleaned:
        raise ValueError("an address is required for the certificate")
    if any(ord(char) < 32 or ord(char) == 127 for char in cleaned):
        raise ValueError("an address must not contain control characters")
    try:
        return str(ipaddress.ip_address(cleaned))
    except ValueError:
        return cleaned.lower()


def _alt_name(address: str) -> x509.GeneralName:
    try:
        return x509.IPAddress(ipaddress.ip_address(address))
    except ValueError:
        return x509.DNSName(address)


def _san_names(addresses: Sequence[str]) -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for raw in addresses:
        seen.setdefault(normalize_address(raw), None)
    return tuple(seen)


def _subject_alt_name_names(cert: x509.Certificate) -> set[str]:
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return set()
    names = {str(value) for value in san.get_values_for_type(x509.IPAddress)}
    names.update(value.lower() for value in san.get_values_for_type(x509.DNSName))
    return names


def _certificate_covers(cert: x509.Certificate, addresses: Sequence[str]) -> bool:
    present = _subject_alt_name_names(cert)
    return all(address in present for address in addresses)


def _public_key_matches(cert: x509.Certificate, key: EllipticCurvePrivateKey) -> bool:
    cert_bytes = cert.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    key_bytes = key.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return cert_bytes == key_bytes


def _load_existing(
    cert_path: Path, key_path: Path, addresses: Sequence[str], now: datetime
) -> TlsCertificate | None:
    if not cert_path.is_file() or not key_path.is_file():
        return None
    try:
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        loaded = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    except (OSError, TypeError, ValueError):
        return None
    if not isinstance(loaded, EllipticCurvePrivateKey):
        return None
    if loaded.curve.name != "secp256r1":
        return None
    if not _public_key_matches(cert, loaded):
        return None
    if not (cert.not_valid_before_utc <= now <= cert.not_valid_after_utc):
        return None
    if not _certificate_covers(cert, addresses):
        return None
    return TlsCertificate(
        cert_path=cert_path,
        key_path=key_path,
        fingerprint=cert.fingerprint(hashes.SHA256()).hex(),
        san=_san_names(addresses),
        not_after=cert.not_valid_after_utc,
    )


def _write_private(path: Path, data: bytes) -> None:
    """Write ``data`` atomically with mode 0600 on POSIX."""
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        mode = 0o600
        fd = os.open(tmp_path, flags, mode)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            with contextlib.suppress(OSError):
                os.close(fd)
            raise
        tmp_path.replace(path)
    finally:
        with contextlib.suppress(OSError):
            tmp_path.unlink()


def _write_public(path: Path, data: bytes) -> None:
    """Write ``data`` atomically with mode 0644."""
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    try:
        tmp_path.write_bytes(data)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                tmp_path.chmod(0o644)
        tmp_path.replace(path)
    finally:
        with contextlib.suppress(OSError):
            tmp_path.unlink()


def _new_certificate(
    key: EllipticCurvePrivateKey, addresses: Sequence[str], now: datetime, days: int
) -> x509.Certificate:
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, _COMMON_NAME)])
    san = x509.SubjectAlternativeName([_alt_name(address) for address in addresses])
    return (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - _CLOCK_SKEW)
        .not_valid_after(now + timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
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
        .add_extension(san, critical=True)
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
            critical=False,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )


def ensure_tls(
    home: Path,
    addresses: Sequence[str],
    *,
    days: int = VALID_DAYS,
    now: datetime | None = None,
) -> TlsCertificate:
    """Return a valid certificate for ``addresses``, generating one when needed.

    An existing certificate is reused when its key matches, it has not expired and
    its SAN covers every requested address. Otherwise a fresh ECDSA P-256
    certificate is written with the key in mode 0600.
    """
    if days < 1:
        raise ValueError("certificate validity must be at least one day")
    san = _san_names(addresses)
    if not san:
        raise ValueError("at least one advertised address is required")

    current = now or datetime.now(UTC)
    directory = tls_dir(home)
    cert_path = directory / CERT_FILE
    key_path = directory / KEY_FILE

    existing = _load_existing(cert_path, key_path, san, current)
    if existing is not None:
        if os.name == "posix":
            with contextlib.suppress(OSError):
                key_path.chmod(0o600)
        return existing

    key = ec.generate_private_key(ec.SECP256R1())
    cert = _new_certificate(key, san, current, days)
    key_bytes = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    cert_bytes = cert.public_bytes(serialization.Encoding.PEM)

    _write_public(cert_path, cert_bytes)
    _write_private(key_path, key_bytes)

    return TlsCertificate(
        cert_path=cert_path,
        key_path=key_path,
        fingerprint=cert.fingerprint(hashes.SHA256()).hex(),
        san=san,
        not_after=cert.not_valid_after_utc,
    )


__all__ = [
    "CERT_FILE",
    "KEY_FILE",
    "TLS_DIR",
    "VALID_DAYS",
    "TlsCertificate",
    "ensure_tls",
    "normalize_address",
    "tls_dir",
]
