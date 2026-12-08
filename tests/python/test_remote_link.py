"""Tests for the short link and the vtpair:// app link (Spec 30 §5.7, §12.3)."""

from __future__ import annotations

import pytest

from vector_trading.services.remote.link import build_link, build_short_link, parse_link

FP = "0123456789abcdef" * 4


@pytest.mark.parametrize(
    ("scheme", "host", "expected"),
    [
        ("http", "100.101.102.103", "http://100.101.102.103:8765/pair"),
        ("http", "fd7a:115c:a1e0::1", "http://[fd7a:115c:a1e0::1]:8765/pair"),
        ("http", "[fd7a:115c:a1e0::1]", "http://[fd7a:115c:a1e0::1]:8765/pair"),
        ("http", "workstation.local", "http://workstation.local:8765/pair"),
        ("https", "192.168.1.20", "https://192.168.1.20:8765/pair"),
    ],
)
def test_short_link(scheme: str, host: str, expected: str) -> None:
    assert build_short_link(scheme, host, 8765) == expected


@pytest.mark.parametrize(
    ("host", "fp", "expected"),
    [
        ("100.101.102.103", None, "vtpair://100.101.102.103:8765?name=pc"),
        ("fd7a:115c:a1e0::1", None, "vtpair://[fd7a:115c:a1e0::1]:8765?name=pc"),
        ("[fd7a:115c:a1e0::1]", None, "vtpair://[fd7a:115c:a1e0::1]:8765?name=pc"),
        ("workstation.local", None, "vtpair://workstation.local:8765?name=pc"),
        ("192.168.1.20", FP, f"vtpair://192.168.1.20:8765?name=pc&fp={FP}"),
    ],
)
def test_app_link_carries_no_code(host: str, fp: str | None, expected: str) -> None:
    assert build_link(host, 8765, "pc", fp=fp) == expected


def test_app_link_name_percent_encoding_and_default() -> None:
    link = build_link("192.168.1.10", 8765, "Alex's Workstation / Office")
    assert "name=Alex%27s%20Workstation%20%2F%20Office" in link
    assert parse_link(link)["name"] == "Alex's Workstation / Office"
    assert build_link("192.168.1.10", 8765) == "vtpair://192.168.1.10:8765?name=192.168.1.10"


@pytest.mark.parametrize("port", [0, 70000])
def test_links_refuse_a_bad_port(port: int) -> None:
    with pytest.raises(ValueError, match="invalid port"):
        build_link("127.0.0.1", port, "server")
    with pytest.raises(ValueError, match="invalid port"):
        build_short_link("http", "127.0.0.1", port)


@pytest.mark.parametrize(
    "host",
    ["", "evil.example/pair", "a b", "h?x=1", "h#f", "user@h", "h\n", "<script>", "h%41"],
)
def test_links_refuse_a_host_that_is_not_a_host(host: str) -> None:
    with pytest.raises(ValueError, match="invalid host"):
        build_link(host, 8765, "server")
    with pytest.raises(ValueError, match="invalid host"):
        build_short_link("http", host, 8765)


def test_short_link_refuses_another_scheme() -> None:
    with pytest.raises(ValueError, match="invalid scheme"):
        build_short_link("javascript", "127.0.0.1", 8765)


def test_app_link_refuses_a_bad_name() -> None:
    with pytest.raises(ValueError, match="control characters"):
        build_link("127.0.0.1", 8765, "bad\nname")
    with pytest.raises(ValueError, match="exceeds 64"):
        build_link("127.0.0.1", 8765, "a" * 65)


@pytest.mark.parametrize("fp", ["not-hex", "A" * 64])
def test_app_link_refuses_a_bad_fingerprint(fp: str) -> None:
    with pytest.raises(ValueError, match="fp must be 64 lowercase hex characters"):
        build_link("127.0.0.1", 8765, "server", fp=fp)


def test_parse_link_with_fp() -> None:
    parsed = parse_link(f"vtpair://100.101.102.103:8765?name=workstation&fp={FP}")
    assert parsed == {
        "scheme": "vtpair",
        "host": "100.101.102.103",
        "port": "8765",
        "name": "workstation",
        "fp": FP,
    }


@pytest.mark.parametrize("code", ["ABCDEFGH", "abcd-efgh", "not a code", ""])
def test_parse_link_drops_the_code_of_an_older_pc(code: str) -> None:
    parsed = parse_link(f"vtpair://127.0.0.1:8765?code={code}&name=pc")
    assert "code" not in parsed
    assert parsed["name"] == "pc"


def test_parse_link_needs_no_query() -> None:
    assert parse_link("vtpair://127.0.0.1:8765")["name"] == "127.0.0.1"


@pytest.mark.parametrize(
    ("link", "message"),
    [
        ("http://127.0.0.1:8765", "must be vtpair"),
        ("vtpair://user:pass@127.0.0.1:8765", "userinfo is not allowed"),
        ("vtpair://127.0.0.1:8765/pair", "path must be empty or /"),
        ("vtpair://127.0.0.1:8765?name=a#section", "fragment is not allowed"),
        ("vtpair://127.0.0.1?name=a", "missing host or port"),
        ("vtpair://127.0.0.1:8765?code=ABCDEFGH&code=12345678", "duplicate query parameters"),
        ("vtpair://127.0.0.1:8765?fp=not-hex", "fp must be 64 lowercase hex characters"),
        ("vtpair://127.0.0.1:8765?name=bad%0Aname", "control characters"),
        ("vtpair://127.0.0.1:8765?name=" + "a" * 65, "exceeds 64"),
        ("vtpair://127.0.0.1:8765?x=" + "a" * 500, "exceeds 512"),
    ],
)
def test_parse_link_invalid_cases(link: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_link(link)
