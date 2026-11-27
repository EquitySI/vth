"""Tests for pairing link vtpair:// format, parsing and QR rendering (Spec 30 §5.7, §5.8)."""

from __future__ import annotations

import pytest

from vector_trading.services.remote import qr
from vector_trading.services.remote.link import build_link, parse_link


def test_build_link_ipv4_and_ipv6() -> None:
    # IPv4 with name
    link_v4 = build_link("100.101.102.103", 8765, "ABCD-EFGH", "workstation")
    assert link_v4 == "vtpair://100.101.102.103:8765?code=ABCDEFGH&name=workstation"

    # IPv6 with brackets
    link_v6 = build_link("fd7a:115c:a1e0::1", 8765, "1234-5678", "my-server")
    assert link_v6 == "vtpair://[fd7a:115c:a1e0::1]:8765?code=12345678&name=my-server"

    # Already bracketed IPv6
    link_v6_br = build_link("[fd7a:115c:a1e0::1]", 8765, "12345678", "my-server")
    assert link_v6_br == "vtpair://[fd7a:115c:a1e0::1]:8765?code=12345678&name=my-server"


def test_build_link_name_percent_encoding_and_default() -> None:
    # Special characters and spaces in name
    link_enc = build_link("192.168.1.10", 8765, "ABCD-EFGH", "Alex's Workstation / Office")
    parsed = parse_link(link_enc)
    assert parsed["name"] == "Alex's Workstation / Office"
    assert "name=Alex%27s%20Workstation%20%2F%20Office" in link_enc

    # Default name when None is the host
    link_def = build_link("192.168.1.10", 8765, "ABCD-EFGH", None)
    assert link_def == "vtpair://192.168.1.10:8765?code=ABCDEFGH&name=192.168.1.10"


def test_build_link_validation_errors() -> None:
    # Invalid code
    with pytest.raises(ValueError, match="invalid pairing code"):
        build_link("127.0.0.1", 8765, "short", "server")

    # Invalid port
    with pytest.raises(ValueError, match="invalid port"):
        build_link("127.0.0.1", 70000, "ABCD-EFGH", "server")

    # Control character in name
    with pytest.raises(ValueError, match="control characters"):
        build_link("127.0.0.1", 8765, "ABCD-EFGH", "bad\nname")

    # Name too long
    with pytest.raises(ValueError, match="exceeds 64"):
        build_link("127.0.0.1", 8765, "ABCD-EFGH", "a" * 65)


def test_build_link_includes_the_certificate_fingerprint() -> None:
    fp = "0123456789abcdef" * 4
    link = build_link("192.168.1.10", 8765, "ABCD-EFGH", "workstation", fp=fp)
    assert link == ("vtpair://192.168.1.10:8765?code=ABCDEFGH&name=workstation&fp=" + fp)
    parsed = parse_link(link)
    assert parsed["fp"] == fp


def test_build_link_rejects_a_bad_fingerprint() -> None:
    with pytest.raises(ValueError, match="fp must be 64 lowercase hex characters"):
        build_link("127.0.0.1", 8765, "ABCD-EFGH", "server", fp="not-hex")
    with pytest.raises(ValueError, match="fp must be 64 lowercase hex characters"):
        build_link("127.0.0.1", 8765, "ABCD-EFGH", "server", fp="A" * 64)


def test_parse_link_valid_with_fp() -> None:
    link = "vtpair://100.101.102.103:8765?code=ABCDEFGH&name=workstation&fp=" + "a" * 64
    parsed = parse_link(link)
    assert parsed["scheme"] == "vtpair"
    assert parsed["host"] == "100.101.102.103"
    assert parsed["port"] == "8765"
    assert parsed["code"] == "ABCDEFGH"
    assert parsed["name"] == "workstation"
    assert parsed["fp"] == "a" * 64


def test_parse_link_invalid_cases() -> None:
    # Wrong scheme
    with pytest.raises(ValueError, match="must be vtpair"):
        parse_link("http://127.0.0.1:8765?code=ABCDEFGH")

    # Userinfo
    with pytest.raises(ValueError, match="userinfo is not allowed"):
        parse_link("vtpair://user:pass@127.0.0.1:8765?code=ABCDEFGH")

    # Non-empty path
    with pytest.raises(ValueError, match="path must be empty or /"):
        parse_link("vtpair://127.0.0.1:8765/foo?code=ABCDEFGH")

    # Fragment
    with pytest.raises(ValueError, match="fragment is not allowed"):
        parse_link("vtpair://127.0.0.1:8765?code=ABCDEFGH#section")

    # Missing port
    with pytest.raises(ValueError, match="missing host or port"):
        parse_link("vtpair://127.0.0.1?code=ABCDEFGH")

    # Duplicate query parameters
    with pytest.raises(ValueError, match="duplicate query parameters"):
        parse_link("vtpair://127.0.0.1:8765?code=ABCDEFGH&code=12345678")

    # Missing code
    with pytest.raises(ValueError, match="missing required code parameter"):
        parse_link("vtpair://127.0.0.1:8765?name=workstation")

    # Bad fp
    with pytest.raises(ValueError, match="fp must be 64 lowercase hex characters"):
        parse_link("vtpair://127.0.0.1:8765?code=ABCDEFGH&fp=not-hex")


def test_qr_render_golden_output() -> None:
    link = "vtpair://100.101.102.103:8765?code=ABCDEFGH&name=workstation"
    output = qr.render(link)
    lines = output.splitlines()

    # Total lines for version 4 (37x37 matrix with quiet zone 2, paired rows => 19 lines)
    assert len(lines) == 19
    # Width of characters in line
    assert len(lines[0]) == 37

    # Quiet zone on top line must be all full blocks
    assert lines[0] == "█" * 37
    # Quiet zone on bottom line must be all full blocks
    assert lines[-1] == "█" * 37

    # Top-left quiet zone columns
    for line in lines:
        assert line.startswith("██")
        assert line.endswith("██")

    # Golden check: render must be 100% deterministic
    output2 = qr.render(link)
    assert output == output2
