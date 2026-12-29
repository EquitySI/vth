"""Source discovery by entry point (Spec 41 section 4): installed packages add sources through the
group ``vector_trading.sources``; a broken package is reported by name and never breaks the list.

Each fixture package is a real module and a real ``.dist-info`` in a temporary directory on
``sys.path``, so ``importlib.metadata`` reads it as it reads an installed package."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import textwrap
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
from fake_vendor import in_core

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions.contracts import SOURCE_GROUP
from vector_trading.services import sources
from vector_trading.services.sources import (
    ENTRY_POINT_GROUP,
    SOURCES,
    Http,
    discover_sources,
    get_source,
    register_source,
    source_problems,
)
from vector_trading.services.sources.base import Source

#: Ids with a plugin; ``in_core`` gives the core a class for them, as it had one.
FOUR = ("binance", "dnse", "tradingview", "yahoo")

GOOD = """
from vector_trading.extensions.contracts import Bar, Chunk, DownloadRequest, Market, Source


class {cls}(Source):
    id = "{sid}"
    name = "Fixture {sid}"
    description = "A fixture source."
    notes = ("A test fixture.",)
    markets = (Market("all", "All", "any", "USD", "UTC", ("1d",)),)

    def plan(self, request):
        return [Chunk(s, request.start, request.end) for s in request.symbols]

    def fetch(self, chunk, request):
        return []
"""


@pytest.fixture
def install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., None]]:
    """``install(dist, module_source, "entry = module:attr")`` makes a package that registers one
    entry point of the sources group."""
    added: list[str] = []

    def make(dist: str, code: str, *entries: str) -> None:
        module = dist.replace("-", "_")
        (tmp_path / f"{module}.py").write_text(textwrap.dedent(code), encoding="utf-8")
        info = tmp_path / f"{module}-1.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {dist}\nVersion: 1.0\n", encoding="utf-8"
        )
        lines = "\n".join(entries)
        (info / "entry_points.txt").write_text(
            f"[{ENTRY_POINT_GROUP}]\n{lines}\n", encoding="utf-8"
        )
        added.append(module)

    monkeypatch.syspath_prepend(str(tmp_path))
    yield make
    discover_sources(refresh=True)
    for module in added:
        sys.modules.pop(module, None)


def good(cls: str = "FixtureSource", sid: str = "fixture-feed") -> str:
    return GOOD.format(cls=cls, sid=sid)


def test_the_group_name_is_the_one_of_the_contracts() -> None:
    assert ENTRY_POINT_GROUP == SOURCE_GROUP == "vector_trading.sources"


def test_the_core_has_synthetic_alone() -> None:
    assert "synthetic" in SOURCES
    assert set(sources._CORE) == {"synthetic"}


def test_a_fixture_package_appears_in_the_list(install: Callable[..., None]) -> None:
    install("vth-data-fixture", good(), "fixture = vth_data_fixture:FixtureSource")
    found = discover_sources(refresh=True)
    assert found.problems == ()
    assert set(found.sources) == {"fixture-feed"}
    assert found.sources["fixture-feed"].__name__ == "FixtureSource"
    listed = sources._Sources(sources._CORE)
    assert "fixture-feed" not in sources._CORE
    assert "fixture-feed" in listed
    assert set(listed) >= {"synthetic"}
    assert listed["fixture-feed"].name == "Fixture fixture-feed"
    assert "fixture-feed" in [s for s in listed]


def test_the_package_source_is_a_source_get_source_can_build(
    install: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    install("vth-data-fixture", good(), "fixture = vth_data_fixture:FixtureSource")
    listed = sources._Sources(sources._CORE)
    discover_sources(refresh=True)
    monkeypatch.setattr(sources, "SOURCES", listed)
    assert isinstance(get_source("fixture-feed"), Source)
    assert {d["id"] for d in sources.describe_sources()} >= {"synthetic", "fixture-feed"}


def test_a_package_source_that_names_its_hosts_reaches_only_them(
    install: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    named = good().replace('    notes = ("A test fixture.",)', '    hosts = ("API.Feed.example",)')
    install("vth-data-fixture", named, "fixture = vth_data_fixture:FixtureSource")
    install(
        "vth-data-plain", good("PlainSource", "plain-feed"), "plain = vth_data_plain:PlainSource"
    )
    discover_sources(refresh=True)
    monkeypatch.setattr(sources, "SOURCES", sources._Sources(sources._CORE))
    sent: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(str(request.url))
        return httpx.Response(200, json={})

    shared = Http(httpx.MockTransport(answer), sleep=lambda s: None)
    checked = get_source("fixture-feed", shared)
    assert checked.http.hosts == frozenset({"api.feed.example"})
    checked.http.get_json("https://api.feed.example/bars")
    with pytest.raises(DataError, match=r"source 'fixture-feed' asked for other\.example"):
        checked.http.get_json("https://other.example/bars")
    # a class that names no hosts reaches none (Spec 41 section 5.2)
    plain = get_source("plain-feed", shared)
    assert plain.http.hosts == frozenset()
    with pytest.raises(DataError, match=r"source 'plain-feed' asked for other\.example.*no host"):
        plain.http.get_json("https://other.example/bars")
    assert sent == ["https://api.feed.example/bars"]


def test_a_package_source_follows_a_redirect_only_between_its_hosts_over_https(
    install: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    named = good().replace(
        '    notes = ("A test fixture.",)', '    hosts = ("api.feed.example", "cdn.feed.example")'
    )
    install("vth-data-fixture", named, "fixture = vth_data_fixture:FixtureSource")
    discover_sources(refresh=True)
    monkeypatch.setattr(sources, "SOURCES", sources._Sources(sources._CORE))
    moves = {
        "/move": "https://cdn.feed.example/bars",
        "/plain": "http://cdn.feed.example/bars",
        "/away": "https://other.example/bars",
    }
    sent: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(str(request.url))
        if request.url.path in moves:
            return httpx.Response(302, headers={"Location": moves[request.url.path]})
        return httpx.Response(200, json={"ok": True})

    source = get_source("fixture-feed", Http(httpx.MockTransport(answer), sleep=lambda s: None))
    assert source.http.get_json("https://api.feed.example/move") == {"ok": True}
    with pytest.raises(DataError, match="left https"):
        source.http.get_json("https://api.feed.example/plain")
    with pytest.raises(DataError, match=r"asked for other\.example"):
        source.http.get_json("https://api.feed.example/away")
    assert sent == [
        "https://api.feed.example/move",
        "https://cdn.feed.example/bars",
        "https://api.feed.example/plain",
        "https://api.feed.example/away",
    ]


def test_an_entry_point_may_name_a_class_a_tuple_a_list_or_a_callable(
    install: Callable[..., None],
) -> None:
    code = good("A", "feed-a") + good("B", "feed-b") + good("C", "feed-c") + good("D", "feed-d")
    code += "\nMANY = (A, B)\nLISTED = [C]\n\ndef make():\n    return (D, A)\n"
    install(
        "vth-data-shapes",
        code,
        "one = vth_data_shapes:A",
        "many = vth_data_shapes:MANY",
        "lst = vth_data_shapes:LISTED",
        "call = vth_data_shapes:make",
    )
    found = discover_sources(refresh=True)
    assert set(found.sources) == {"feed-a", "feed-b", "feed-c", "feed-d"}
    assert found.problems == ()  # the same class named twice is not a clash


def test_a_package_that_does_not_import_is_reported_by_name(
    install: Callable[..., None], caplog: pytest.LogCaptureFixture
) -> None:
    install("vth-data-good", good(), "good = vth_data_good:FixtureSource")
    install("vth-data-broken", "import no_such_module_anywhere\n", "bad = vth_data_broken:X")
    with caplog.at_level(logging.WARNING, logger="vector_trading.services.sources"):
        found = discover_sources(refresh=True)
    assert set(found.sources) == {"fixture-feed"}
    [problem] = found.problems
    assert (problem.package, problem.entry_point) == ("vth-data-broken", "bad")
    assert "ModuleNotFoundError" in problem.error and "no_such_module_anywhere" in problem.error
    assert "vth-data-broken" in str(problem)
    assert [r.getMessage() for r in caplog.records if "vth-data-broken" in r.getMessage()]
    assert source_problems() == found.problems


def test_a_package_that_names_a_missing_attribute_is_reported(install: Callable[..., None]) -> None:
    install("vth-data-typo", good(), "typo = vth_data_typo:NoSuchSource")
    [problem] = discover_sources(refresh=True).problems
    assert problem.package == "vth-data-typo"
    assert "NoSuchSource" in problem.error or "AttributeError" in problem.error


def test_a_failing_callable_is_reported(install: Callable[..., None]) -> None:
    code = "def make():\n    raise RuntimeError('cannot start')\n"
    install("vth-data-boom", code, "boom = vth_data_boom:make")
    [problem] = discover_sources(refresh=True).problems
    assert problem.package == "vth-data-boom"
    assert "RuntimeError: cannot start" in problem.error


@pytest.mark.parametrize(
    "value",
    ["'a string'", "42", "object", "dict", "int", "lambda: None", "lambda: 7", "(1, 2)"],
)
def test_a_value_that_is_not_a_source_is_reported(install: Callable[..., None], value: str) -> None:
    install("vth-data-wrong", f"VALUE = {value}\n", "wrong = vth_data_wrong:VALUE")
    found = discover_sources(refresh=True)
    [problem] = found.problems
    assert problem.package == "vth-data-wrong"
    assert not found.sources


def test_a_source_outside_the_contract_range_is_reported(install: Callable[..., None]) -> None:
    install(
        "vth-data-newer",
        good() + "\nFixtureSource.contract_revision = 2\n",
        "newer = vth_data_newer:FixtureSource",
    )
    [problem] = discover_sources(refresh=True).problems
    assert problem.package == "vth-data-newer"
    assert "contract_revision" in problem.error
    assert "fixture-feed" not in discover_sources().sources


def test_a_source_that_breaks_the_contract_is_reported_with_every_problem(
    install: Callable[..., None],
) -> None:
    code = good().replace('id = "fixture-feed"', 'id = "Bad Id"').replace("notes = (", "notes = [")
    code = code.replace('A test fixture.",)', 'A test fixture."]')
    install("vth-data-bad", code, "bad = vth_data_bad:FixtureSource")
    [problem] = discover_sources(refresh=True).problems
    assert "lower-case" in problem.error and "notes" in problem.error


@pytest.mark.parametrize("core_id", [*FOUR, "synthetic"])
def test_a_source_with_the_id_of_a_core_source_is_refused_and_core_keeps_its_own(
    install: Callable[..., None], monkeypatch: pytest.MonkeyPatch, core_id: str
) -> None:
    if core_id in FOUR:
        in_core(monkeypatch, core_id)
    install("vth-data-clash", good(sid=core_id), "clash = vth_data_clash:FixtureSource")
    found = discover_sources(refresh=True)
    [problem] = found.problems
    assert problem.package == "vth-data-clash"
    assert core_id in problem.error and sources.CORE in problem.error
    assert core_id not in found.sources
    listed = sources._Sources(sources._CORE)
    assert listed[core_id] is sources._CORE[core_id]


def test_two_packages_with_one_id_keep_the_first_by_name_and_name_both(
    install: Callable[..., None],
) -> None:
    install("vth-data-b", good("B", "shared-id"), "b = vth_data_b:B")
    install("vth-data-a", good("A", "shared-id"), "a = vth_data_a:A")
    found = discover_sources(refresh=True)
    assert found.sources["shared-id"].__name__ == "A"
    [problem] = found.problems
    assert problem.package == "vth-data-b"
    assert "shared-id" in problem.error and "vth-data-a" in problem.error


def test_one_broken_package_does_not_hide_the_others_nor_the_core(
    install: Callable[..., None],
) -> None:
    install("vth-data-one", good("One", "feed-one"), "one = vth_data_one:One")
    install("vth-data-bad", "raise ImportError('nope')\n", "bad = vth_data_bad:X")
    install("vth-data-two", good("Two", "feed-two"), "two = vth_data_two:Two")
    install("vth-data-clash", good("Clash", "synthetic"), "clash = vth_data_clash:Clash")
    found = discover_sources(refresh=True)
    assert set(found.sources) == {"feed-one", "feed-two"}
    assert {p.package for p in found.problems} == {"vth-data-bad", "vth-data-clash"}
    listed = sources._Sources(sources._CORE)
    assert {"synthetic", "feed-one", "feed-two"} <= set(listed)


def test_discovery_reads_the_group_once_per_process(
    install: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    first = discover_sources(refresh=True)
    install("vth-data-late", good(), "late = vth_data_late:FixtureSource")
    assert discover_sources() is first
    assert "fixture-feed" not in discover_sources().sources
    assert "fixture-feed" in discover_sources(refresh=True).sources


def test_importing_the_sources_never_imports_a_package_but_the_first_read_does(
    install: Callable[..., None], tmp_path: Path
) -> None:
    install("vth-data-lazy", good(sid="lazy-feed"), "lazy = vth_data_lazy:FixtureSource")
    script = (
        "import sys\n"
        "import vector_trading.services.sources as s\n"
        "assert 'vth_data_lazy' not in sys.modules, 'imported with the package'\n"
        "assert 'lazy-feed' in s.SOURCES\n"
        "assert 'vth_data_lazy' in sys.modules\n"
        "print(sorted(s.SOURCES))\n"
    )
    env = {**os.environ, "PYTHONPATH": str(tmp_path)}
    done = subprocess.run(
        [sys.executable, "-c", script], env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    assert "lazy-feed" in done.stdout and "synthetic" in done.stdout


def test_a_package_that_returns_nothing_adds_no_source(install: Callable[..., None]) -> None:
    install("vth-data-empty", "def make():\n    return ()\n", "e = vth_data_empty:make")
    found = discover_sources(refresh=True)
    assert found.sources == {} and found.problems == ()


def test_register_source_still_adds_and_replaces() -> None:
    class Mine(Source):
        id = "register-test"

    try:
        register_source(Mine)
        assert SOURCES["register-test"] is Mine
    finally:
        dict.pop(SOURCES, "register-test", None)
    with pytest.raises(ConfigError, match="needs an 'id'"):
        register_source(Source)


def test_the_sources_mapping_reads_like_a_dict() -> None:
    listed = sources._Sources(sources._CORE)
    assert len(listed) == len(list(listed)) == len(listed.keys()) == len(list(listed.values()))
    assert dict(listed.items())["synthetic"] is sources._CORE["synthetic"]
    assert listed.get("synthetic") is sources._CORE["synthetic"]
    assert listed.get("nope") is None
    assert "nope" not in listed
    with pytest.raises(KeyError):
        listed["nope"]
    with pytest.raises(ConfigError, match="unknown data source"):
        get_source("nope")
