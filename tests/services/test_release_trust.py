"""The release signature and the dependency lock that ``vth update install`` trusts (UPD-09a).

Test keys are derived at run time from fixed seeds and pinned only by monkeypatching
``release_keys.RELEASE_KEYS``; no key file is written. The public vector is the minisign format's
known-answer data for the message ``b"test"``.
"""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from vector_trading.services import release_keys
from vector_trading.services.release_trust import (
    MAX_LOCK_BYTES,
    MAX_SIGNATURE_BYTES,
    PIP_INSTALL_FLAGS,
    Pin,
    UntrustedRelease,
    key_id_text,
    listed_digests,
    parse_lock,
    parse_public_key,
    pip_install_command,
    render_requirements,
    verify_checksums,
    verify_minisign,
)

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "vth-requirements.txt"

VECTOR_KEY = "RWQf6LRCGA9i53mlYecO4IzT51TGPpvWucNSCh1CBM0QTaLn73Y7GFO3"
VECTOR_KEY_ID = "E7620F1842B4E81F"
VECTOR_PREHASHED = (
    b"untrusted comment: signature from minisign secret key\n"
    b"RUQf6LRCGA9i559r3g7V1qNyJDApGip8MfqcadIgT9CuhV3EMhHoN1mGTkUidF/z7SrlQgXdy8ofjb7bNJJylDOocrCo8KLzZwo=\n"
    b"trusted comment: timestamp:1556193335\tfile:test\n"
    b"y/rUw2y8/hOUYjZU71eHp/Wo1KZ40fGy2VJEDl34XMJM+TX48Ss/17u3IvIfbVR1FkZZSNCisQbuQY+bHwhEBg==\n"
)
VECTOR_LEGACY = (
    b"untrusted comment: signature from minisign secret key\n"
    b"RWQf6LRCGA9i59SLOFxz6NxvASXDJeRtuZykwQepbDEGt87ig1BNpWaVWuNrm73YiIiJbq71Wi+dP9eKL8OC351vwIasSSbXxwA=\n"
    b"trusted comment: timestamp:1555779966\tfile:test\n"
    b"QtKMXWyYcwdpZAlPF7tE2ENJkRd1ujvKjlj1m9RtHTBnZPa5WKU5uWRs5GoP5M/VqE81QFuMKI5k/SfNQUaOAA==\n"
)
HASH = "a" * 64


# -- helpers shared with the updater and pipeline tests ---------------------------------------------


def fixed_key(number: int = 1) -> Ed25519PrivateKey:
    """A test key from a fixed seed: deterministic, never a real release key."""
    seed = hashlib.sha256(f"vth test key {number}".encode()).digest()
    return Ed25519PrivateKey.from_private_bytes(seed)


def fixed_key_id(number: int = 1) -> bytes:
    return hashlib.sha256(f"vth test key id {number}".encode()).digest()[:8]


def public_line(number: int = 1, *, key_id: bytes | None = None) -> str:
    """The second line of the ``.pub`` file of test key ``number``."""
    raw = fixed_key(number).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(b"Ed" + (key_id or fixed_key_id(number)) + raw).decode()


def public_file(number: int = 1) -> str:
    """A whole minisign ``.pub`` file of test key ``number``."""
    shown = key_id_text(fixed_key_id(number))
    return f"untrusted comment: minisign public key {shown}\n{public_line(number)}\n"


def sign(
    message: bytes,
    comment: str,
    *,
    number: int = 1,
    key_id: bytes | None = None,
    prehashed: bool = True,
) -> bytes:
    """A minisign signature file of ``message`` by test key ``number``."""
    private = fixed_key(number)
    data = hashlib.blake2b(message, digest_size=64).digest() if prehashed else message
    signature = private.sign(data)
    global_signature = private.sign(signature + comment.encode())
    line = b"ED" if prehashed else b"Ed"
    line += (key_id or fixed_key_id(number)) + signature
    return (
        "untrusted comment: signature from minisign secret key\n"
        f"{base64.b64encode(line).decode()}\n"
        f"trusted comment: {comment}\n"
        f"{base64.b64encode(global_signature).decode()}\n"
    ).encode()


def sign_sums(sums: bytes, version: str = "9.0.0", number: int = 1) -> bytes:
    return sign(sums, f"vth {version} SHA256SUMS.txt", number=number)


# -- signatures ------------------------------------------------------------------------------------


def test_the_public_vector_verifies() -> None:
    key_id, raw = parse_public_key(VECTOR_KEY)
    assert key_id_text(key_id) == VECTOR_KEY_ID
    assert len(raw) == 32
    assert verify_minisign(b"test", VECTOR_PREHASHED, [VECTOR_KEY]) == (
        VECTOR_KEY_ID,
        "timestamp:1556193335\tfile:test",
    )


def test_the_legacy_unhashed_form_is_refused() -> None:
    with pytest.raises(UntrustedRelease, match="legacy unhashed"):
        verify_minisign(b"test", VECTOR_LEGACY, [VECTOR_KEY])


def test_crlf_line_endings_and_no_final_newline_are_accepted() -> None:
    text = VECTOR_PREHASHED.decode().rstrip("\n").replace("\n", "\r\n")
    assert verify_minisign(b"test", text.encode(), [VECTOR_KEY])[0] == VECTOR_KEY_ID


def flip(data: bytes, index: int) -> bytes:
    return data[:index] + bytes([data[index] ^ 1]) + data[index + 1 :]


def test_a_changed_message_is_refused() -> None:
    with pytest.raises(UntrustedRelease, match="does not verify"):
        verify_minisign(b"tesT", VECTOR_PREHASHED, [VECTOR_KEY])


@pytest.mark.parametrize("line", [1, 3])
def test_a_changed_signature_byte_is_refused(line: int) -> None:
    lines = VECTOR_PREHASHED.decode().splitlines()
    raw = bytearray(base64.b64decode(lines[line]))
    raw[-1] ^= 1
    lines[line] = base64.b64encode(bytes(raw)).decode()
    with pytest.raises(UntrustedRelease, match="does not verify"):
        verify_minisign(b"test", "\n".join(lines).encode(), [VECTOR_KEY])


def test_a_changed_trusted_comment_is_refused() -> None:
    changed = VECTOR_PREHASHED.replace(b"file:test", b"file:tesT")
    with pytest.raises(UntrustedRelease, match="does not verify"):
        verify_minisign(b"test", changed, [VECTOR_KEY])


def test_a_test_key_signature_binds_the_version() -> None:
    sums = b"0" * 64 + b"  a.whl\n"
    signature = sign_sums(sums, "9.0.0")
    assert verify_checksums(sums, signature, "9.0.0", [public_line()]) == key_id_text(
        fixed_key_id()
    )
    with pytest.raises(UntrustedRelease, match=r"not 'vth 9\.1\.0 SHA256SUMS\.txt'"):
        verify_checksums(sums, signature, "9.1.0", [public_line()])


def test_an_unpinned_key_is_refused() -> None:
    sums = b"x"
    with pytest.raises(UntrustedRelease, match="not a release key"):
        verify_checksums(sums, sign_sums(sums, number=2), "9.0.0", [public_line(1)])


def test_another_key_with_the_same_key_id_is_refused() -> None:
    sums = b"x"
    forged = sign(sums, "vth 9.0.0 SHA256SUMS.txt", number=2, key_id=fixed_key_id(1))
    with pytest.raises(UntrustedRelease, match="does not verify"):
        verify_checksums(sums, forged, "9.0.0", [public_line(1)])


def test_no_pinned_key_refuses() -> None:
    with pytest.raises(UntrustedRelease, match="no release signing key"):
        verify_checksums(b"x", sign_sums(b"x"), "9.0.0", [])


def test_a_second_pinned_key_is_accepted() -> None:
    sums = b"x"
    assert verify_checksums(
        sums, sign_sums(sums, number=2), "9.0.0", [public_line(1), public_line(2)]
    )


def malformed() -> dict[str, bytes]:
    good = sign_sums(b"x").decode().splitlines()
    return {
        "three-lines": "\n".join(good[:3]).encode(),
        "five-lines": "\n".join([*good, "extra"]).encode(),
        "bad-base64": "\n".join([good[0], "not base64!", good[2], good[3]]).encode(),
        "wrong-length": "\n".join(
            [good[0], base64.b64encode(b"ED" + b"x" * 68).decode(), good[2], good[3]]
        ).encode(),
        "short-global": "\n".join([*good[:3], base64.b64encode(b"x" * 10).decode()]).encode(),
        "no-comment-prefix": "\n".join([good[0], good[1], "comment: x", good[3]]).encode(),
        "not-utf8": b"\xff\xfe" + "\n".join(good).encode(),
        "oversized": b"#" * (MAX_SIGNATURE_BYTES + 1),
    }


@pytest.mark.parametrize("name", sorted(malformed()))
def test_a_malformed_signature_file_is_refused(name: str) -> None:
    with pytest.raises(UntrustedRelease):
        verify_checksums(b"x", malformed()[name], "9.0.0", [public_line()])


@pytest.mark.parametrize(
    "key", ["", "not base64!", base64.b64encode(b"Ed" + b"x" * 30).decode(), "Zm9v" * 14]
)
def test_a_malformed_public_key_is_refused(key: str) -> None:
    with pytest.raises(UntrustedRelease):
        parse_public_key(key)


def test_a_message_echoes_at_most_80_printable_characters() -> None:
    with pytest.raises(UntrustedRelease) as caught:
        verify_minisign(b"x", b"\x1b[31m" + b"A" * 500 + b"\n", [public_line()])
    assert "\x1b" not in str(caught.value)
    assert "A" * 81 not in str(caught.value)


# -- the sums listing ------------------------------------------------------------------------------


def test_listed_digests_reads_sha256sum_lines() -> None:
    text = f"{'A' * 64}  a.whl\n{'b' * 64} *./b.txt\nnot a line\n{'c' * 64}  a.whl\n"
    assert listed_digests(text) == {"a.whl": {"a" * 64, "c" * 64}, "b.txt": {"b" * 64}}


# -- the lock --------------------------------------------------------------------------------------


def test_the_committed_lock_parses() -> None:
    pins = parse_lock(LOCK.read_text(encoding="utf-8"))
    assert len(pins) >= 11
    assert all(pin.hashes for pin in pins)
    assert any(pin.marker for pin in pins)


def test_continuations_comments_and_markers() -> None:
    text = (
        "# header\n"
        "Foo_Bar.baz==1.0.post1 ; sys_platform == 'win32' \\\n"
        f"    --hash=sha256:{HASH.upper()} \\\n"
        f"    --hash=sha256:{'b' * 64}\n"
        "    # via\n"
        "    #   app\n"
        "\n"
        f"qux==2!3.0+local --hash=sha256:{HASH}\n"
    )
    assert parse_lock(text) == (
        Pin("Foo_Bar.baz", "1.0.post1", "sys_platform == 'win32'", (HASH, "b" * 64)),
        Pin("qux", "2!3.0+local", None, (HASH,)),
    )


@pytest.mark.parametrize(
    "line",
    [
        f"-r other.txt --hash=sha256:{HASH}",
        "-c constraints.txt",
        "-e .",
        "--index-url https://evil.example/simple",
        "--extra-index-url https://evil.example/simple",
        "-f https://evil.example/files",
        "--no-binary :all:",
        f"foo @ https://evil.example/foo.whl --hash=sha256:{HASH}",
        f"foo @ file:///tmp/foo.whl --hash=sha256:{HASH}",
        f"./foo.whl --hash=sha256:{HASH}",
        f"foo[extra]==1.0 --hash=sha256:{HASH}",
        f"foo>=1.0 --hash=sha256:{HASH}",
        f"foo~=1.0 --hash=sha256:{HASH}",
        f"foo===1.0 --hash=sha256:{HASH}",
        f"foo==1.0 --hash=md5:{'a' * 32}",
        f"foo==1.0 --hash=sha512:{'a' * 128}",
        f"foo==1.0 --hash=sha256:{'a' * 63}",
        "foo==1.0",
        f"foo==1.0 ; python_version > '3' --no-binary foo --hash=sha256:{HASH}",
        f"vector-trading==9.0.0 --hash=sha256:{HASH}",
        f"Vector_Trading==9.0.0 --hash=sha256:{HASH}",
        # forms pip's requirements parser reads differently
        "# note \\\n--no-binary=:all:",
        f"foo==1.0 ; os_name == 'posix' -r other.txt --hash=sha256:{HASH}",
        f"foo==1.0 ; os_name == 'posix' -e. --hash=sha256:{HASH}",
        f"foo==1.0\t--hash=sha256:{HASH}",
        f"foo==1.0 \\ \n    --hash=sha256:{HASH}",
        f"foo==1.0 --hash=sha256:{HASH} \\ ",
    ],
)
def test_a_forbidden_lock_line_is_refused(line: str) -> None:
    with pytest.raises(UntrustedRelease):
        parse_lock(f"ok==1.0 --hash=sha256:{HASH}\n{line}\n")


def test_a_comment_never_continues_and_ends_a_continuation() -> None:
    pins = parse_lock(f"ok==1.0 --hash=sha256:{HASH}\n# note \\\nevil==6.6 --hash=sha256:{HASH}\n")
    assert [pin.name for pin in pins] == ["ok", "evil"]  # as pip reads it
    with pytest.raises(UntrustedRelease):
        parse_lock(f"ok==1.0 --hash=sha256:{HASH} \\\n# note\n")


def test_a_continuation_joins_without_a_space() -> None:
    (pin,) = parse_lock(f"ok==1.0 ; sys_platform != 'win\\\n32' --hash=sha256:{HASH}\n")
    assert pin.marker == "sys_platform != 'win32'"  # as pip reads it


@pytest.mark.parametrize(
    "header",
    [
        "# coding: utf-7\n",
        "# -*- coding: unicode_escape -*-\n",
        "#\n# vim: set fileencoding=utf-7 :\n",
        "# a\r# coding: utf-7\r",
        "# caf\u00e9\n",
        "\ufeff# header\n",
        "# a\u2028b\n",
    ],
)
def test_a_lock_pip_could_decode_differently_is_refused(header: str) -> None:
    with pytest.raises(UntrustedRelease):
        parse_lock(f"{header}ok==1.0 --hash=sha256:{HASH}\n")


@pytest.mark.parametrize(
    "ending",
    [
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
        ".TAR.GZ",
    ],
)
def test_a_version_pip_reads_as_an_archive_file_is_refused(ending: str) -> None:
    with pytest.raises(UntrustedRelease, match="URL or a path"):
        parse_lock(f"ok==1{ending} --hash=sha256:{HASH}\n")


def test_a_refused_lock_echoes_at_most_80_characters_of_a_name() -> None:
    name = "a" * 5000
    with pytest.raises(UntrustedRelease, match="twice") as caught:
        parse_lock(f"{name}==1.0 --hash=sha256:{HASH}\n{name}==2.0 --hash=sha256:{HASH}\n")
    assert "a" * 80 in str(caught.value)
    assert "a" * 81 not in str(caught.value)


def test_one_name_twice_needs_a_marker_on_each() -> None:
    marked = (
        f"foo==1.0 ; python_version < '3.12' --hash=sha256:{HASH}\n"
        f"foo==2.0 ; python_version >= '3.12' --hash=sha256:{HASH}\n"
    )
    assert len(parse_lock(marked)) == 2
    with pytest.raises(UntrustedRelease, match="twice"):
        parse_lock(
            f"foo==1.0 --hash=sha256:{HASH}\nFOO==2.0 ; os_name == 'nt' --hash=sha256:{HASH}"
        )


def test_too_many_entries_or_bytes_are_refused() -> None:
    many = "".join(f"p{i}==1.0 --hash=sha256:{HASH}\n" for i in range(501))
    with pytest.raises(UntrustedRelease, match="more than 500"):
        parse_lock(many)
    with pytest.raises(UntrustedRelease, match="larger than"):
        parse_lock("#" * (MAX_LOCK_BYTES + 1))


# -- rendering -------------------------------------------------------------------------------------


def test_render_writes_one_line_per_pin_and_the_app_line(tmp_path: Path) -> None:
    pins = parse_lock(
        f"a==1.0 \\\n  --hash=sha256:{HASH} \\\n  --hash=sha256:{'b' * 64}\n"
        f"c==2.0 ; sys_platform == 'win32' --hash=sha256:{'c' * 64}\n"
    )
    folder = tmp_path / "with space"
    folder.mkdir()
    wheel = folder / "vector_trading-9.0.0-cp311-abi3-any.whl"
    text = render_requirements(pins, wheel, "d" * 64, "vector-trading")
    lines = text.splitlines()
    assert text.endswith("\n")
    assert lines[:2] == [
        f"a==1.0 --hash=sha256:{HASH} --hash=sha256:{'b' * 64}",
        f"c==2.0 ; sys_platform == 'win32' --hash=sha256:{'c' * 64}",
    ]
    assert lines[2] == f"vector-trading @ {wheel.resolve().as_uri()} --hash=sha256:{'d' * 64}"
    assert "with%20space" in lines[2]
    assert len(lines) == 3
    assert not any(line.startswith("-") for line in lines)


def test_the_pip_command_uses_the_fixed_flags() -> None:
    plain = pip_install_command("py", Path("r.txt"), reinstall=False)
    assert plain == ["py", "-m", "pip", "install", *PIP_INSTALL_FLAGS, "-r", "r.txt"]
    again = pip_install_command("py", Path("r.txt"), reinstall=True)
    assert again == [
        "py",
        "-m",
        "pip",
        "install",
        *PIP_INSTALL_FLAGS,
        "--force-reinstall",
        "-r",
        "r.txt",
    ]
    for flag in ("--no-deps", "--upgrade", "-U", "--isolated"):
        assert flag not in again


# -- shipped keys ----------------------------------------------------------------------------------


def test_no_test_key_ships_and_every_pinned_key_parses() -> None:
    shipped = release_keys.RELEASE_KEYS
    assert VECTOR_KEY not in shipped
    for number in range(1, 4):
        assert public_line(number) not in shipped
    for key in shipped:
        parse_public_key(key)
