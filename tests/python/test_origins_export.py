"""The guard's export-path outcomes as pure functions (Spec 26 section 4.7, Spec 38 section 5)."""

from __future__ import annotations

import itertools

import pytest

from vector_trading.services.origins import (
    EXPORT_PREFIX,
    CallerRules,
    Defer,
    ReadRequest,
    Refusal,
    is_export_path,
    judge,
)

DEV = frozenset({"http://127.0.0.1:5173", "http://localhost:5173"})
LOCAL = CallerRules(
    check_names=True,
    names=frozenset({"localhost", "mypc.lan"}),
    origins=DEV | {"https://dash.example"},
    check_reads=True,
)
REMOTE = CallerRules(check_names=False, names=frozenset(), origins=frozenset(), check_reads=False)
HOST = ["127.0.0.1:8000"]
PROBE = "/api/v1/export/probe"
FOREIGN = "https://app.example"

NEAR_MISSES = [
    "/api/v1/export",
    "/api/v1/exportx",
    "/api/v1/exportx/probe",
    "/API/v1/export/probe",
    "/api/v1/Export/probe",
    "/api/V1/export/probe",
    "/api/v1/export%2Fprobe",
    "/api/v1//export/probe",
    "//api/v1/export/probe",
    "api/v1/export/probe",
    " /api/v1/export/probe",
    "/api/v2/export/probe",
    "/export/probe",
    "/api/v1/cli",
    "/healthz",
    "/",
    "",
]


@pytest.mark.parametrize(
    "path",
    [
        EXPORT_PREFIX,
        PROBE,
        "/api/v1/export/events",
        "/api/v1/export/mcp",
        "/api/v1/export/probe/",
        "/api/v1/export/../cli",
        "/api/v1/export//x",
    ],
)
def test_export_paths(path: str) -> None:
    assert is_export_path(path)


@pytest.mark.parametrize("path", NEAR_MISSES)
def test_near_misses_are_not_export_paths(path: str) -> None:
    assert not is_export_path(path)


@pytest.mark.parametrize("rules", [LOCAL, REMOTE])
@pytest.mark.parametrize(
    ("origin", "expected"),
    [
        (FOREIGN, FOREIGN),
        ("HTTPS://App.Example:443", FOREIGN),
        ("http://app.example:8080", "http://app.example:8080"),
        ("http://[::1]:3000", "http://[::1]:3000"),
        ("https://app.example.", FOREIGN),
    ],
)
def test_a_foreign_origin_on_an_export_path_is_deferred(
    rules: CallerRules, origin: str, expected: str
) -> None:
    assert judge(rules, HOST, [origin], None, path=PROBE) == Defer(expected)
    read = ReadRequest(fetch_sites=["cross-site"], marked=False)
    assert judge(rules, HOST, [origin], read, path=PROBE) == Defer(expected)


@pytest.mark.parametrize("rules", [LOCAL, REMOTE])
def test_the_same_origin_elsewhere_is_refused(rules: CallerRules) -> None:
    for path in NEAR_MISSES:
        outcome = judge(rules, HOST, [FOREIGN], None, path=path)
        assert outcome == Refusal(403, "ORIGIN_NOT_ALLOWED", "origin_not_listed", FOREIGN), path


@pytest.mark.parametrize("rules", [LOCAL, REMOTE])
def test_a_websocket_handshake_is_never_deferred(rules: CallerRules) -> None:
    read = ReadRequest(fetch_sites=[], marked=False)
    outcome = judge(rules, HOST, [FOREIGN], read, path=None)
    assert isinstance(outcome, Refusal)
    assert outcome.reason == "origin_not_listed"


@pytest.mark.parametrize("rules", [LOCAL, REMOTE])
@pytest.mark.parametrize(
    ("origins", "reason"),
    [
        (["null"], "origin_null"),
        (["NULL"], "origin_null"),
        ([FOREIGN, FOREIGN], "origin_repeated"),
        ([FOREIGN, "https://dash.example"], "origin_repeated"),
        (["ftp://app.example"], "origin_malformed"),
        (["https://app.example/path"], "origin_malformed"),
        (["https://user@app.example"], "origin_malformed"),
        (["https://app.example?x=1"], "origin_malformed"),
        (["app.example"], "origin_malformed"),
        (["https://app.ex\xe4mple"], "origin_malformed"),
        (["https://[::1%eth0]"], "origin_malformed"),
        ([""], "origin_malformed"),
    ],
)
def test_bad_origins_are_still_refused_on_export_paths(
    rules: CallerRules, origins: list[str], reason: str
) -> None:
    outcome = judge(rules, HOST, origins, None, path=PROBE)
    assert isinstance(outcome, Refusal)
    assert (outcome.status, outcome.kind, outcome.reason) == (403, "ORIGIN_NOT_ALLOWED", reason)


@pytest.mark.parametrize("origin", ["http://127.0.0.1:8000", "http://localhost:5173"])
def test_own_and_dev_origins_pass_on_export_paths(origin: str) -> None:
    assert judge(LOCAL, HOST, [origin], None, path=PROBE) is None


@pytest.mark.parametrize(
    ("hosts", "reason"),
    [
        ([], "host_missing"),
        (["127.0.0.1", "127.0.0.1"], "host_repeated"),
        (["evil.example"], "host_not_listed"),
        (["bad host"], "host_malformed"),
    ],
)
def test_the_host_rule_comes_first_on_export_paths(hosts: list[str], reason: str) -> None:
    outcome = judge(LOCAL, hosts, [FOREIGN], None, path=PROBE)
    assert isinstance(outcome, Refusal)
    assert (outcome.status, outcome.reason) == (400, reason)


def test_a_cross_site_read_without_origin_is_still_refused_on_export_paths() -> None:
    read = ReadRequest(fetch_sites=["cross-site"], marked=False)
    outcome = judge(LOCAL, ["mypc.lan"], [], read, path=PROBE)
    assert outcome == Refusal(403, "CROSS_SITE_REQUEST", "fetch_site_cross_site", "cross-site")


# ---------------------------------------------------------------- before and after


_HOSTS = [[], ["127.0.0.1:8000"], ["mypc.lan"], ["evil.example"], ["a", "b"], ["bad host"]]
_ORIGINS = [
    [],
    [FOREIGN],
    ["https://dash.example"],
    ["http://127.0.0.1:8000"],
    ["http://localhost:5173"],
    ["null"],
    [FOREIGN, FOREIGN],
    ["ftp://x"],
]
_READS = [
    None,
    ReadRequest(fetch_sites=[], marked=False),
    ReadRequest(fetch_sites=["cross-site"], marked=False),
    ReadRequest(fetch_sites=["same-origin"], marked=False),
    ReadRequest(fetch_sites=["none"], marked=True),
    ReadRequest(fetch_sites=["a", "b"], marked=False),
]


@pytest.mark.parametrize("rules", [LOCAL, REMOTE])
def test_outside_the_prefix_every_decision_is_the_one_without_a_path(rules: CallerRules) -> None:
    """``path=None`` is the call the guard made before export paths existed."""
    count = 0
    for hosts, origins, read, path in itertools.product(_HOSTS, _ORIGINS, _READS, NEAR_MISSES):
        assert judge(rules, hosts, origins, read, path=path) == judge(rules, hosts, origins, read)
        count += 1
    assert count == len(_HOSTS) * len(_ORIGINS) * len(_READS) * len(NEAR_MISSES)


@pytest.mark.parametrize("rules", [LOCAL, REMOTE])
def test_on_the_prefix_only_a_foreign_origin_changes(rules: CallerRules) -> None:
    for hosts, origins, read in itertools.product(_HOSTS, _ORIGINS, _READS):
        before = judge(rules, hosts, origins, read)
        after = judge(rules, hosts, origins, read, path=PROBE)
        if isinstance(after, Defer):
            assert isinstance(before, Refusal)
            assert before.reason == "origin_not_listed"
            assert len(origins) == 1
        else:
            assert after == before, (hosts, origins, read)
