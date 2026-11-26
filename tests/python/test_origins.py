"""The Host, Origin and read rules of the server guard (Spec 26 section 4.7), as pure functions."""

from __future__ import annotations

import ipaddress

import pytest

from vector_trading.errors import ConfigError
from vector_trading.services.origins import (
    CallerRules,
    HostHeader,
    ReadRequest,
    Refusal,
    host_authority,
    is_loopback_literal,
    judge,
    parse_host_header,
    parse_host_list,
    parse_origin,
    parse_origin_list,
)

# Its spelling differs between Python versions; the parser keeps whatever ``ipaddress`` gives.
MAPPED = str(ipaddress.IPv6Address("::ffff:127.0.0.1"))
DEV = frozenset({"http://127.0.0.1:5173", "http://localhost:5173"})
LOCAL = CallerRules(
    check_names=True,
    names=frozenset({"localhost", "mypc.lan"}),
    origins=DEV | {"https://dash.example"},
    check_reads=True,
)
REMOTE = CallerRules(check_names=False, names=frozenset(), origins=frozenset(), check_reads=False)


# ---------------------------------------------------------------- parse_host_header


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("127.0.0.1", HostHeader("127.0.0.1", None, True)),
        ("127.0.0.1:8000", HostHeader("127.0.0.1", 8000, True)),
        ("127.0.0.1.:8000", HostHeader("127.0.0.1", 8000, True)),
        ("[::1]", HostHeader("::1", None, True)),
        ("[::1]:8000", HostHeader("::1", 8000, True)),
        ("[::FFFF:127.0.0.1]:8000", HostHeader(MAPPED, 8000, True)),
        ("localhost", HostHeader("localhost", None, False)),
        ("LOCALHOST.:8000", HostHeader("localhost", 8000, False)),
        ("MyPC.Lan", HostHeader("mypc.lan", None, False)),
        ("my_pc-1.lan:1", HostHeader("my_pc-1.lan", 1, False)),
        ("x:65535", HostHeader("x", 65535, False)),
        ("a" * 63, HostHeader("a" * 63, None, False)),
    ],
)
def test_host_header_parses(value: str, expected: HostHeader) -> None:
    assert parse_host_header(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        ":8000",
        "a b",
        "a;b",
        "$(x)",
        "a\tb",
        "a\x00b",
        "a\x7fb",
        "caf\xe9.lan",
        "user@host",
        "user:pw@host:80",
        "[::1",
        "::1]",
        "::1",
        "[::1]x",
        "[::1]:",
        "[127.0.0.1]",
        "[fe80::1%eth0]",
        "[]",
        "host:",
        "host:0",
        "host:65536",
        "host:99999999",
        "host:-1",
        "host:+80",
        "host:8a",
        "host:80:81",
        "*.lan",
        ".lan",
        "a..b",
        "..",
        ".",
        "a" * 64,
        ".".join(["a" * 63] * 4) + ".abc",
        "http://x",
        "x/y",
        "x?y",
        "x#y",
    ],
)
def test_host_header_refused(value: str) -> None:
    assert parse_host_header(value) is None


def test_host_header_length_limit() -> None:
    name = ".".join(["a" * 63] * 3 + ["a" * 61])
    assert len(name) == 253
    assert parse_host_header(name) == HostHeader(name, None, False)
    assert parse_host_header(name + "a") is None


def test_host_authority() -> None:
    assert host_authority(HostHeader("::1", 8000, True)) == "[::1]:8000"
    assert host_authority(HostHeader("::1", None, True)) == "[::1]"
    assert host_authority(HostHeader("127.0.0.1", 80, True)) == "127.0.0.1:80"
    assert host_authority(HostHeader("mypc.lan", None, False)) == "mypc.lan"


# ---------------------------------------------------------------- is_loopback_literal


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("127.0.0.1", True),
        ("127.9.9.9", True),
        ("[::1]", True),
        ("localhost", False),
        ("[::ffff:7f00:1]", False),
        ("[::ffff:127.0.0.1]", False),
        ("0.0.0.0", False),  # noqa: S104  (a parsed value, nothing binds it)
        ("[::]", False),
        ("192.168.1.5", False),
        ("mypc.lan", False),
        ("128.0.0.1", False),
    ],
)
def test_is_loopback_literal(value: str, expected: bool) -> None:
    host = parse_host_header(value)
    assert host is not None
    assert is_loopback_literal(host) is expected


def test_is_loopback_literal_needs_an_ip() -> None:
    # A name spelled like an address is still a name.
    assert is_loopback_literal(HostHeader("127.0.0.1", None, False)) is False


# ---------------------------------------------------------------- parse_origin


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("http://127.0.0.1:8000", "http://127.0.0.1:8000"),
        ("HTTP://LocalHost:5173", "http://localhost:5173"),
        ("http://x.lan:80", "http://x.lan"),
        ("https://x.lan:443", "https://x.lan"),
        ("https://x.lan:80", "https://x.lan:80"),
        ("http://x.lan.", "http://x.lan"),
        ("http://[::1]:8000", "http://[::1]:8000"),
        ("http://[::1]", "http://[::1]"),
    ],
)
def test_origin_parses(value: str, expected: str) -> None:
    assert parse_origin(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        "null",
        "NULL",
        "file://",
        "ftp://x.lan",
        "chrome-extension://abc",
        "http://",
        "http//x.lan",
        "x.lan",
        "http://x.lan/",
        "http://x.lan/path",
        "http://x.lan?q",
        "http://x.lan#f",
        "http://user@x.lan",
        "http://*.lan",
        "http://x.lan:0",
        "http://x.lan:65536",
        "http://a b",
        "http://caf\xe9.lan",
        "http://[::1",
    ],
)
def test_origin_refused(value: str) -> None:
    assert parse_origin(value) is None


# ---------------------------------------------------------------- lists


def test_host_list() -> None:
    assert parse_host_list("") == frozenset()
    assert parse_host_list(" , ,") == frozenset()
    assert parse_host_list("MyPC.lan, b.example.,") == frozenset({"mypc.lan", "b.example"})
    # An IP literal or localhost is accepted and changes nothing.
    assert parse_host_list("127.0.0.1,::1,[::1],localhost,x.lan") == frozenset({"x.lan"})


@pytest.mark.parametrize(
    "item",
    [
        "*.lan",
        ".lan",
        "http://x",
        "x:8000",
        "x/y",
        "a;b",
        "$(x)",
        "a b",
        "caf\xe9",
        # Almost an IP literal: a stray bracket, a bracketed IPv4, a zone ID.
        "[::1",
        "::1]",
        "[127.0.0.1",
        "127.0.0.1]",
        "[127.0.0.1]",
        "::1%eth0",
        "::1%$(x)",
        "[::1%lo]:8000",
    ],
)
def test_host_list_refuses(item: str) -> None:
    with pytest.raises(ConfigError, match="allowed host"):
        parse_host_list(f"ok.lan,{item}")


def test_origin_list() -> None:
    assert parse_origin_list("") == frozenset()
    assert parse_origin_list("https://Dash.example:443, http://x.lan:8080,") == frozenset(
        {"https://dash.example", "http://x.lan:8080"}
    )


@pytest.mark.parametrize(
    "item", ["null", "x.lan", "http://x/", "http://x/path", "ftp://x", "http://*.lan"]
)
def test_origin_list_refuses(item: str) -> None:
    with pytest.raises(ConfigError, match="allowed origin"):
        parse_origin_list(f"http://ok.lan,{item}")


# ---------------------------------------------------------------- judge: Host


def _reason(refusal: Refusal | None) -> str | None:
    return None if refusal is None else refusal.reason


def test_host_missing_repeated_malformed() -> None:
    assert judge(LOCAL, [], []) == Refusal(400, "HOST_NOT_ALLOWED", "host_missing", "")
    assert judge(LOCAL, ["a.example", "b.example"], []) == Refusal(
        400, "HOST_NOT_ALLOWED", "host_repeated", "a.example, b.example"
    )
    assert judge(LOCAL, ["a b"], []) == Refusal(400, "HOST_NOT_ALLOWED", "host_malformed", "a b")
    for name in ("a;b", "$(x)", "a" * 64):
        assert _reason(judge(LOCAL, [name], [])) == "host_malformed"
    # Remote mode checks the count and the syntax too.
    assert _reason(judge(REMOTE, [], [])) == "host_missing"
    assert _reason(judge(REMOTE, ["x", "x"], [])) == "host_repeated"
    assert _reason(judge(REMOTE, ["[::1"], [])) == "host_malformed"


def test_host_names() -> None:
    for host in (
        "127.0.0.1:8000",
        "0.0.0.0:8000",
        "192.168.1.5:8000",
        "[::1]:8000",
        "localhost:8000",
        "LOCALHOST.:8000",
        "mypc.lan:8000",
        "MYPC.LAN",
    ):
        assert judge(LOCAL, [host], []) is None, host
    assert judge(LOCAL, ["rebind.example:8000"], []) == Refusal(
        400, "HOST_NOT_ALLOWED", "host_not_listed", "rebind.example:8000"
    )
    assert _reason(judge(LOCAL, ["testserver"], [])) == "host_not_listed"
    # Remote mode does not check names.
    assert judge(REMOTE, ["mypc.local:8765"], []) is None


def test_values_are_cut_to_255() -> None:
    long = "a" * 300
    refusal = judge(LOCAL, [long, long], [])
    assert refusal is not None
    assert refusal.value == (long + ", " + long)[:255]


# ---------------------------------------------------------------- judge: Origin


def test_origin_rule() -> None:
    host = ["127.0.0.1:8000"]
    assert judge(LOCAL, host, ["http://127.0.0.1:8000"]) is None
    assert judge(LOCAL, host, ["http://localhost:5173"]) is None
    assert judge(LOCAL, host, ["http://127.0.0.1:5173"]) is None
    assert judge(LOCAL, host, ["https://dash.example"]) is None
    assert judge(LOCAL, host, ["https://DASH.example:443"]) is None
    assert judge(LOCAL, ["[::1]:8000"], ["http://[::1]:8000"]) is None
    assert judge(LOCAL, ["mypc.lan"], ["http://mypc.lan"]) is None
    assert judge(LOCAL, ["mypc.lan"], ["https://mypc.lan"]) is None
    assert judge(LOCAL, ["mypc.lan:443"], ["https://mypc.lan"]) is None
    assert judge(LOCAL, ["Mypc.Lan.:8000"], ["http://mypc.lan:8000"]) is None

    assert judge(LOCAL, host, ["null"]) == Refusal(403, "ORIGIN_NOT_ALLOWED", "origin_null", "null")
    assert judge(LOCAL, host, ["http://evil.example"]) == Refusal(
        403, "ORIGIN_NOT_ALLOWED", "origin_not_listed", "http://evil.example"
    )
    assert judge(LOCAL, host, ["a", "b"]) == Refusal(
        403, "ORIGIN_NOT_ALLOWED", "origin_repeated", "a, b"
    )
    assert _reason(judge(LOCAL, host, ["http://127.0.0.1:3000"])) == "origin_not_listed"
    assert _reason(judge(LOCAL, host, ["http://127.0.0.1"])) == "origin_not_listed"
    assert _reason(judge(LOCAL, ["mypc.lan:80"], ["https://mypc.lan"])) == "origin_not_listed"
    assert _reason(judge(LOCAL, host, ["http://x/"])) == "origin_malformed"
    assert _reason(judge(LOCAL, host, ["ftp://x"])) == "origin_malformed"
    assert _reason(judge(LOCAL, host, [""])) == "origin_malformed"


def test_origin_rule_remote() -> None:
    host = ["mypc.local:8765"]
    assert judge(REMOTE, host, []) is None
    assert judge(REMOTE, host, ["http://mypc.local:8765"]) is None
    assert _reason(judge(REMOTE, host, ["http://evil.example"])) == "origin_not_listed"
    assert _reason(judge(REMOTE, host, ["http://localhost:5173"])) == "origin_not_listed"
    assert _reason(judge(REMOTE, host, ["null"])) == "origin_null"


def test_check_order() -> None:
    # Host count, Host syntax, Host name, Origin, then the read rule.
    cross = ReadRequest(fetch_sites=["cross-site"], marked=False)
    assert _reason(judge(LOCAL, [], ["null"], cross)) == "host_missing"
    assert _reason(judge(LOCAL, ["a b"], ["null"], cross)) == "host_malformed"
    assert _reason(judge(LOCAL, ["evil.example"], ["null"], cross)) == "host_not_listed"
    assert _reason(judge(LOCAL, ["127.0.0.1"], ["null"], cross)) == "origin_null"
    assert _reason(judge(LOCAL, ["127.0.0.1"], [], cross)) == "fetch_site_cross_site"


# ---------------------------------------------------------------- judge: read rule


def _read(host: str, sites: list[str], marked: bool = False, origins: list[str] | None = None):
    return judge(LOCAL, [host], origins or [], ReadRequest(fetch_sites=sites, marked=marked))


def test_read_rule_passes() -> None:
    # 1. an allowed Origin
    assert _read("127.0.0.1:8000", ["same-site"], origins=["http://localhost:5173"]) is None
    assert _read("192.168.1.5:8000", ["cross-site"], origins=["http://192.168.1.5:8000"]) is None
    # 2. X-Requested-By
    assert _read("192.168.1.5:8000", [], marked=True) is None
    assert _read("localhost:8000", ["cross-site"], marked=True) is None
    # 3. exactly one Sec-Fetch-Site: same-origin
    for host in ("127.0.0.1:8000", "localhost:8000", "192.168.1.5:8000", "mypc.lan"):
        assert _read(host, ["same-origin"]) is None, host
    # 4. no Fetch Metadata on a loopback IP literal
    for host in ("127.0.0.1:8000", "127.0.0.2:8000", "[::1]:8000", "127.255.255.255"):
        assert _read(host, []) is None, host


@pytest.mark.parametrize(
    ("host", "sites", "reason", "value"),
    [
        ("127.0.0.1:8000", ["cross-site"], "fetch_site_cross_site", "cross-site"),
        ("127.0.0.1:8000", ["same-site"], "fetch_site_same_site", "same-site"),
        ("127.0.0.1:8000", ["none"], "fetch_site_none", "none"),
        ("127.0.0.1:8000", ["bogus"], "fetch_site_invalid", "bogus"),
        ("127.0.0.1:8000", ["Same-Origin"], "fetch_site_invalid", "Same-Origin"),
        ("127.0.0.1:8000", [""], "fetch_site_invalid", ""),
        (
            "127.0.0.1:8000",
            ["same-origin", "same-origin"],
            "fetch_site_invalid",
            "same-origin, same-origin",
        ),
        ("127.0.0.1:8000", ["cross-site", "none"], "fetch_site_invalid", "cross-site, none"),
        ("localhost:8000", [], "no_fetch_metadata", ""),
        ("192.168.1.5:8000", [], "no_fetch_metadata", ""),
        ("0.0.0.0:8000", [], "no_fetch_metadata", ""),
        ("[::]:8000", [], "no_fetch_metadata", ""),
        ("[::ffff:7f00:1]:8000", [], "no_fetch_metadata", ""),
        ("[::ffff:127.0.0.1]:8000", [], "no_fetch_metadata", ""),
        ("mypc.lan", [], "no_fetch_metadata", ""),
    ],
)
def test_read_rule_refuses(host: str, sites: list[str], reason: str, value: str) -> None:
    assert _read(host, sites) == Refusal(403, "CROSS_SITE_REQUEST", reason, value)


def test_read_rule_only_when_asked() -> None:
    cross = ReadRequest(fetch_sites=["cross-site"], marked=False)
    assert judge(LOCAL, ["127.0.0.1"], []) is None
    assert judge(REMOTE, ["127.0.0.1"], [], cross) is None
