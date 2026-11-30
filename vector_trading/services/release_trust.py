"""Who published a release, and which dependency files the update may install.

A release is trusted when ``SHA256SUMS.txt.minisig`` is a prehashed minisign signature over its
``SHA256SUMS.txt`` by a pinned key, with the trusted comment ``vth <version> SHA256SUMS.txt``.
``vth-requirements.txt`` is the release's lock: every runtime dependency pinned with ``==`` and the
SHA256 of each file. The updater installs the wheel and the lock in one pip run with
:data:`PIP_INSTALL_FLAGS` and a file written by :func:`render_requirements`.

This module imports only the standard library, and ``cryptography`` inside :func:`verify_minisign`,
so the release scripts load it by file path on a bare Python. It imports nothing from
``vector_trading``.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "CHECKSUMS_NAME",
    "INSTALLED_VERSION_CODE",
    "LOCK_NAME",
    "MAX_LOCK_BYTES",
    "MAX_SIGNATURE_BYTES",
    "PIP_INSTALL_FLAGS",
    "SIGNATURE_NAME",
    "Pin",
    "UntrustedRelease",
    "key_id_text",
    "listed_digests",
    "parse_lock",
    "parse_public_key",
    "pip_install_command",
    "render_requirements",
    "verify_checksums",
    "verify_minisign",
]

CHECKSUMS_NAME = "SHA256SUMS.txt"
SIGNATURE_NAME = "SHA256SUMS.txt.minisig"
LOCK_NAME = "vth-requirements.txt"
MAX_SIGNATURE_BYTES = 4096
MAX_LOCK_BYTES = 1024 * 1024
MAX_PINS = 500
#: Every pip run of the update: only files named by hash, only wheels, no prompt, no version check.
PIP_INSTALL_FLAGS = (
    "--disable-pip-version-check",
    "--no-input",
    "--require-hashes",
    "--only-binary=:all:",
)
#: Run by the Python the update installed into, to print the installed version of the app.
INSTALLED_VERSION_CODE = "import importlib.metadata as m; print(m.version('vector-trading'))"

_PUBLIC_KEY_BYTES = 42
_SIGNATURE_BYTES = 74
_GLOBAL_SIGNATURE_BYTES = 64
_UNTRUSTED_PREFIX = "untrusted comment: "
_TRUSTED_PREFIX = "trusted comment: "
_SHOWN = 80

_PIN = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)==(?P<version>[A-Za-z0-9.!+_-]+)"
    r"(?: *; *(?P<marker>[A-Za-z0-9_ .<>=!~'\"()-]+?))?"
    r"(?P<hashes>(?: +--hash=sha256:[0-9a-fA-F]{64})+)$"
)
# pip takes the codec of a requirements file from such a declaration.
_CODING = re.compile(r"coding[:=]\s*[-\w.]")
# A ``name==version`` with one of these endings is to pip a local file, which it installs.
_ARCHIVE_ENDINGS = (
    ".zip",
    ".whl",
    ".tar",
    ".tar.gz",
    ".tgz",
    ".tar.bz2",
    ".tbz",
    ".tar.xz",
    ".txz",
    ".tlz",
    ".tar.lz",
    ".tar.lzma",
)
_HASH = re.compile(r"--hash=sha256:([0-9a-fA-F]{64})")
_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")


class UntrustedRelease(ValueError):
    """A release file failed a check; the message says which, and why."""


@dataclass(frozen=True)
class Pin:
    """One locked dependency: ``name==version``, an optional environment marker, its hashes."""

    name: str
    version: str
    marker: str | None
    hashes: tuple[str, ...]


def _shown(text: str) -> str:
    """At most 80 printable characters of ``text``, for a message."""
    return "".join(c if c.isprintable() else "?" for c in text[:_SHOWN])


def _b64(text: str, size: int, what: str) -> bytes:
    try:
        raw = base64.b64decode(text.strip(), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise UntrustedRelease(f"{what} is not valid base64: '{_shown(text)}'.") from exc
    if len(raw) != size:
        raise UntrustedRelease(f"{what} has {len(raw)} bytes instead of {size}.")
    return raw


# -- keys and signatures --------------------------------------------------------------------------


def key_id_text(key_id: bytes) -> str:
    """A key id as minisign prints it: the 8 bytes reversed, in upper-case hex."""
    return key_id[::-1].hex().upper()


def parse_public_key(text: str) -> tuple[bytes, bytes]:
    """``(key_id, raw Ed25519 key)`` of the second line of a minisign ``.pub`` file."""
    raw = _b64(text, _PUBLIC_KEY_BYTES, "the public key")
    if raw[:2] != b"Ed":
        raise UntrustedRelease("the public key is not a minisign Ed25519 key.")
    return raw[2:10], raw[10:]


def _signature_lines(signature: bytes) -> list[str]:
    if len(signature) > MAX_SIGNATURE_BYTES:
        raise UntrustedRelease(f"the release signature is larger than {MAX_SIGNATURE_BYTES} bytes.")
    try:
        text = signature.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UntrustedRelease("the release signature is not UTF-8 text.") from exc
    text = text.removesuffix("\n")
    lines = [line.removesuffix("\r") for line in text.split("\n")]
    if len(lines) != 4:
        raise UntrustedRelease(
            f"the release signature has {len(lines)} lines instead of 4: '{_shown(text)}'."
        )
    if not lines[0].startswith(_UNTRUSTED_PREFIX) or not lines[2].startswith(_TRUSTED_PREFIX):
        raise UntrustedRelease(
            f"the release signature is not a minisign signature: '{_shown(lines[0])}'."
        )
    return lines


def verify_minisign(message: bytes, signature: bytes, keys: Iterable[str]) -> tuple[str, str]:
    """Check a prehashed minisign ``signature`` of ``message`` by one of ``keys``.

    Returns ``(key id as minisign prints it, trusted comment)``.

    Raises:
        UntrustedRelease: a malformed file, the legacy unhashed form, an unknown key, no pinned
            key, or a signature that does not verify.
    """
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    lines = _signature_lines(signature)
    raw = _b64(lines[1], _SIGNATURE_BYTES, "the release signature")
    algorithm, key_id, sig = raw[:2], raw[2:10], raw[10:]
    if algorithm == b"Ed":
        raise UntrustedRelease(
            "the release signature uses the legacy unhashed minisign form; only prehashed "
            "signatures are accepted."
        )
    if algorithm != b"ED":
        raise UntrustedRelease("the release signature is not a minisign Ed25519 signature.")
    comment = lines[2].removeprefix(_TRUSTED_PREFIX)
    global_sig = _b64(lines[3], _GLOBAL_SIGNATURE_BYTES, "the global signature")
    pinned = [parse_public_key(key) for key in keys]
    if not pinned:
        raise UntrustedRelease("no release signing key is pinned in this build of vth.")
    candidates = [public for pinned_id, public in pinned if pinned_id == key_id]
    if not candidates:
        raise UntrustedRelease(
            f"the release was signed by key {key_id_text(key_id)}, which is not a release key "
            "of vth."
        )
    digest = hashlib.blake2b(message, digest_size=64).digest()
    for public in candidates:
        key = Ed25519PublicKey.from_public_bytes(public)
        try:
            key.verify(sig, digest)
            key.verify(global_sig, sig + comment.encode("utf-8"))
        except InvalidSignature:
            continue
        return key_id_text(key_id), comment
    raise UntrustedRelease(
        f"the release signature does not verify with key {key_id_text(key_id)}: the signed "
        "file or the signature was changed."
    )


def verify_checksums(sums: bytes, signature: bytes, version: str, keys: Iterable[str]) -> str:
    """Check the signature of ``SHA256SUMS.txt`` for release ``version``; returns the key id."""
    key_id, comment = verify_minisign(sums, signature, keys)
    expected = f"vth {version} {CHECKSUMS_NAME}"
    if comment != expected:
        raise UntrustedRelease(
            f"the release signature is for '{_shown(comment)}', not '{expected}'."
        )
    return key_id


def listed_digests(text: str) -> dict[str, set[str]]:
    """Every file a ``sha256sum`` listing names, with the lower-case digests it gives for it.

    A line that is not ``<64 hex> [*]name`` is skipped; ``*`` and ``./`` before a name are dropped.
    """
    found: dict[str, set[str]] = {}
    for line in text.splitlines():
        parts = line.split(maxsplit=1)
        if len(parts) == 2 and _SHA256.match(parts[0]):
            name = parts[1].strip().removeprefix("*").removeprefix("./")
            found.setdefault(name, set()).add(parts[0].lower())
    return found


# -- the lock -------------------------------------------------------------------------------------


def _canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _logical_lines(text: str) -> list[str]:
    """Lines joined as pip joins them, without blank and comment lines.

    A line ending in ``\\`` continues unless it is a comment; a comment line ends a continuation.
    """
    joined: list[str] = []
    current = ""
    for line in text.splitlines():
        comment = line.lstrip().startswith("#")
        if line.endswith("\\") and not comment:
            current += line.strip("\\")
            continue
        current += f" {line}" if comment else line
        if current.strip() and not current.lstrip().startswith("#"):
            joined.append(current.strip())
        current = ""
    if current.strip():
        joined.append(current.strip())
    return joined


def _pin(line: str) -> Pin:
    shown = _shown(line)
    if line.startswith("-"):
        raise UntrustedRelease(f"{LOCK_NAME} may not hold an option line: '{shown}'.")
    if "@" in line or "://" in line or "/" in line or "\\" in line:
        raise UntrustedRelease(f"{LOCK_NAME} may not name a URL or a path: '{shown}'.")
    found = _PIN.match(line)
    if found is None:
        raise UntrustedRelease(
            f"{LOCK_NAME} has a line that is not 'name==version [; marker] "
            f"--hash=sha256:<hex>': '{shown}'."
        )
    if f"{found['name']}=={found['version']}".lower().endswith(_ARCHIVE_ENDINGS):
        raise UntrustedRelease(f"{LOCK_NAME} may not name a URL or a path: '{shown}'.")
    marker = found["marker"]
    # pip ends the requirement at the first word that starts with "-": the rest are options.
    if marker is not None and ("--" in marker or any(w.startswith("-") for w in marker.split(" "))):
        raise UntrustedRelease(f"{LOCK_NAME} has an option inside a marker: '{shown}'.")
    hashes = tuple(h.lower() for h in _HASH.findall(found["hashes"]))
    return Pin(found["name"], found["version"], marker.strip() if marker else None, hashes)


def parse_lock(text: str) -> tuple[Pin, ...]:
    """The pins of a ``vth-requirements.txt``; anything outside its grammar is refused.

    Raises:
        UntrustedRelease: an option line, a URL or path, an extra, another operator, a missing or
            non-SHA256 hash, the app itself, a name twice without markers, too many entries,
            text that is not ASCII, or a coding declaration.
    """
    if len(text.encode("utf-8")) > MAX_LOCK_BYTES:
        raise UntrustedRelease(f"{LOCK_NAME} is larger than {MAX_LOCK_BYTES} bytes.")
    pins = tuple(_pin(line) for line in _logical_lines(text))
    if not text.isascii() or _CODING.search(text):  # else pip may decode other text than this
        raise UntrustedRelease(f"{LOCK_NAME} may hold only ASCII, and no coding declaration.")
    if len(pins) > MAX_PINS:
        raise UntrustedRelease(f"{LOCK_NAME} has more than {MAX_PINS} entries.")
    seen: dict[str, list[Pin]] = {}
    for pin in pins:
        if _canonical(pin.name) == "vector-trading":
            raise UntrustedRelease(f"{LOCK_NAME} may not pin vector-trading itself.")
        seen.setdefault(_canonical(pin.name), []).append(pin)
    for name, copies in seen.items():
        if len(copies) > 1 and any(pin.marker is None for pin in copies):
            raise UntrustedRelease(
                f"{LOCK_NAME} pins {_shown(name)} twice without a marker on each."
            )
    return pins


def render_requirements(
    pins: Iterable[Pin], wheel: Path, wheel_sha256: str, distribution: str
) -> str:
    """The requirements file of one pip run, written from parsed values only."""
    lines = []
    for pin in pins:
        marker = f" ; {pin.marker}" if pin.marker else ""
        hashes = " ".join(f"--hash=sha256:{digest}" for digest in pin.hashes)
        lines.append(f"{pin.name}=={pin.version}{marker} {hashes}")
    lines.append(f"{distribution} @ {wheel.resolve().as_uri()} --hash=sha256:{wheel_sha256}")
    return "\n".join(lines) + "\n"


def pip_install_command(python: str, requirements: Path, *, reinstall: bool) -> list[str]:
    """The one pip run of an update: :data:`PIP_INSTALL_FLAGS` and ``-r requirements``.

    No ``--upgrade``, ``--no-deps`` or ``--isolated``: the hashes decide which files are accepted,
    and ``reinstall`` (the same version again) also reinstalls the pinned dependencies.
    """
    command = [python, "-m", "pip", "install", *PIP_INSTALL_FLAGS]
    if reinstall:  # pip skips files whose version is already installed
        command.append("--force-reinstall")
    return [*command, "-r", str(requirements)]
