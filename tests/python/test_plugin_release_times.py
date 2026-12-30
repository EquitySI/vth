"""When a version of a plugin was released (Spec 41 section 15.5, CCR-41-32): the parser of
``releases.json`` and the one read of it beside the catalog.

The raw host is served from memory and records every request, so nothing opens a socket.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from vector_trading.errors import ConfigError, DataError
from vector_trading.services.js_plugins import PLUGINS_DIR_ENV
from vector_trading.services.plugin_change_items import fingerprint
from vector_trading.services.plugin_sources import views
from vector_trading.services.plugin_sources.base import FileTooLarge
from vector_trading.services.plugin_sources.raw_http import Reply
from vector_trading.services.plugin_sources.raw_source import (
    FRESH_SECONDS,
    RETRY_SECONDS,
    RawSource,
)
from vector_trading.services.plugin_sources.release_times import (
    RELEASES_BYTES,
    RELEASES_PATH,
    RELEASES_SCHEMA,
    release_times,
)

REPO = "https://github.com/test/community"
INDEX = "/test/community/main/index.json"
RELEASES = "/test/community/main/releases.json"
OLD, NEW = "2026-12-24T16:08:26Z", "2026-12-28T08:08:08Z"


def _index(revision: int = 1) -> dict[str, Any]:
    return {
        "schema": "vth.plugin.catalog.v3", "revision": revision,
        "generated_at": "2026-12-29T00:00:00Z",
        "entries": [
            {
                "kind": "page", "owner": "kimnt93", "name": "demo", "title": "Demo",
                "latest": "1.1.0",
                "versions": [
                    {"version": "1.0.0", "commit": "a" * 40},
                    {"version": "1.1.0", "commit": "b" * 40},
                ],
            },
            {
                "kind": "connector", "owner": "kimnt93", "name": "broker",
                "package": "kimnt93.broker", "title": "Broker", "latest": "0.1.0",
                "versions": [{"version": "0.1.0", "commit": "c" * 40}],
            },
            {
                "kind": "profile", "owner": "equitysi", "name": "binance-spot",
                "title": "Binance spot", "latest": "1.0.0",
                "versions": [{"version": "1.0.0", "built_in": "binance_spot"}],
            },
        ],
    }  # fmt: skip


def _releases(released: Any = None, schema: Any = RELEASES_SCHEMA) -> dict[str, Any]:
    times = {"kimnt93/demo": {"1.0.0": OLD, "1.1.0": NEW}, "kimnt93.broker": {"0.1.0": OLD}}
    return {"schema": schema, "released": times if released is None else released}


class Raw:
    """The raw host. A file is a document, bytes, or an exception that the read raises."""

    def __init__(self) -> None:
        self.files: dict[str, Any] = {INDEX: _index(), RELEASES: _releases()}
        self.asked: list[tuple[str, str | None]] = []

    def get(self, path: str, *, etag: str | None, limit: int, timeout: float = 10.0) -> Reply:
        self.asked.append((path, etag))
        held = self.files.get(path)
        if held is None:
            return Reply(404, None, b"")
        if isinstance(held, Exception):
            raise held
        body = held if isinstance(held, bytes) else json.dumps(held).encode()
        if len(body) > limit:
            raise FileTooLarge(f"larger than {limit} bytes")
        tag = f'"{hashlib.sha256(body).hexdigest()[:16]}"'
        return Reply(304, tag, b"") if etag == tag else Reply(200, tag, body)

    def reads(self, path: str) -> list[str | None]:
        return [etag for asked, etag in self.asked if asked == path]


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def raw() -> Raw:
    return Raw()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def source(raw: Raw, clock: Clock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> RawSource:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv(PLUGINS_DIR_ENV, str(tmp_path / "plugins-js"))
    return RawSource("github", REPO, cache=tmp_path / "cache", clock=clock, http=raw)


def _dates(source: RawSource) -> dict[str, dict[str, str | None]]:
    listing = views.catalog_listing("all", sources=[source])
    return {
        row["id"]: {v["version"]: v["released_at"] for v in row["versions"]}
        for row in listing["entries"]
    }


NONE = {
    "kimnt93/demo": {"1.0.0": None, "1.1.0": None},
    "kimnt93.broker": {"0.1.0": None},
    "equitysi/binance-spot": {"1.0.0": None},
}

# ------------------------------------------------------------------------------- the parser


def test_a_good_file_is_read() -> None:
    assert RELEASES_PATH == "releases.json"
    assert release_times(json.dumps(_releases())) == {
        "kimnt93/demo": {"1.0.0": OLD, "1.1.0": NEW},
        "kimnt93.broker": {"0.1.0": OLD},
    }


@pytest.mark.parametrize(
    "bad",
    [
        "2026-12-24", "2026-12-24 16:08:26", "2026-12-24T16:08:26+00:00", "2026-12-24T16:08:26",
        "2026-02-30T00:00:00Z", "2026-12-24T25:00:00Z", "2026-12-24T16:08:26Z\n",
        "٢٠٢٦-12-24T16:08:26Z", "", None, 1_800_000_000, ["2026-12-24T16:08:26Z"],
    ],
)  # fmt: skip
def test_one_bad_time_is_left_out_and_the_others_stay(bad: Any) -> None:
    released = {"kimnt93/demo": {"1.0.0": bad, "1.1.0": NEW}, "kimnt93.broker": {"0.1.0": OLD}}
    assert release_times(json.dumps(_releases(released))) == {
        "kimnt93/demo": {"1.1.0": NEW},
        "kimnt93.broker": {"0.1.0": OLD},
    }


@pytest.mark.parametrize(
    "text",
    [
        "", "not json", "[]", "null", "[" * 200_000,
        json.dumps(_releases(schema="vth.plugin.releases.v2")), json.dumps(_releases(schema=None)),
        json.dumps({"released": {"kimnt93/demo": {"1.0.0": OLD}}}),
        json.dumps({"schema": RELEASES_SCHEMA}), json.dumps(_releases(["kimnt93/demo"])),
        json.dumps(_releases({"kimnt93/demo": OLD})),
    ],
    ids=["empty", "text", "list", "null", "deep", "schema", "no-schema", "no-schema-key",
         "no-times", "times-a-list", "versions-a-text"],
)  # fmt: skip
def test_what_is_not_a_releases_file_gives_no_dates(text: str) -> None:
    assert release_times(text) == {}


# ------------------------------------------------------------------------- beside the catalog


def test_the_listing_has_the_time_of_every_version(source: RawSource) -> None:
    assert _dates(source) == {
        "kimnt93/demo": {"1.0.0": OLD, "1.1.0": NEW},
        "kimnt93.broker": {"0.1.0": OLD},
        "equitysi/binance-spot": {"1.0.0": None},
    }


@pytest.mark.parametrize(
    "held",
    [
        None, _releases(schema="vth.plugin.releases.v2"), b"\xff\xfe", b"{", b" " * 1_000_001,
        ConfigError("raw.githubusercontent.com answered 302 (a redirect)"),
        DataError("cannot read raw.githubusercontent.com: OSError"),
    ],
    ids=["404", "schema", "not-utf-8", "not-json", "too-large", "redirect", "unreachable"],
)  # fmt: skip
def test_no_readable_file_gives_no_dates_and_the_catalog_loads(
    source: RawSource, raw: Raw, held: Any
) -> None:
    raw.files[RELEASES] = held
    assert _dates(source) == NONE
    catalog = source.catalog()
    assert (catalog.offline, catalog.error, len(catalog.entries)) == (False, None, 3)
    listing = views.catalog_listing("all", sources=[source])
    assert listing["reason"] is None


def test_a_file_of_the_limit_is_read(source: RawSource, raw: Raw) -> None:
    text = json.dumps(_releases()).encode()
    raw.files[RELEASES] = text + b" " * (RELEASES_BYTES - len(text))
    assert _dates(source)["kimnt93/demo"]["1.1.0"] == NEW


def test_one_get_of_the_file_per_catalog_read(source: RawSource, raw: Raw, clock: Clock) -> None:
    source.catalog()
    assert raw.asked == [(INDEX, None), (RELEASES, None)]
    clock.now += FRESH_SECONDS - 1
    source.catalog()
    source.cached()
    assert len(raw.asked) == 2, "a fresh copy asks nobody"
    clock.now += 2
    assert _dates(source)["kimnt93/demo"]["1.1.0"] == NEW
    assert [path for path, _etag in raw.asked[2:]] == [INDEX, RELEASES]
    assert all(etag is not None for _path, etag in raw.asked[2:]), "both ask with their ETag"
    clock.now += RETRY_SECONDS + 1
    source.catalog(refresh=True)
    assert len(raw.reads(INDEX)) == len(raw.reads(RELEASES)) == 3


def test_a_catalog_that_cannot_be_read_asks_for_no_dates_and_keeps_the_ones_it_has(
    source: RawSource, raw: Raw, clock: Clock
) -> None:
    source.catalog()
    raw.files[INDEX] = DataError("cannot read raw.githubusercontent.com: OSError")
    clock.now += FRESH_SECONDS + 1
    assert _dates(source)["kimnt93/demo"]["1.1.0"] == NEW
    assert source.catalog().offline is True
    assert len(raw.reads(RELEASES)) == 1
    kept = source.cached()
    assert kept is not None and kept.released["kimnt93/demo"]["1.0.0"] == OLD


def test_a_new_file_replaces_the_dates_and_a_failed_read_of_it_keeps_them(
    source: RawSource, raw: Raw, clock: Clock
) -> None:
    source.catalog()
    raw.files[RELEASES] = DataError("cannot read raw.githubusercontent.com: OSError")
    clock.now += FRESH_SECONDS + 1
    assert _dates(source)["kimnt93/demo"]["1.1.0"] == NEW
    raw.files[RELEASES] = _releases({"kimnt93/demo": {"1.1.0": OLD}})
    clock.now += FRESH_SECONDS + 1
    assert _dates(source)["kimnt93/demo"] == {"1.0.0": None, "1.1.0": OLD}
    raw.files[RELEASES] = None
    clock.now += FRESH_SECONDS + 1
    assert _dates(source) == NONE


def test_the_fingerprint_of_a_line_is_the_same_with_and_without_the_times(
    raw: Raw, clock: Clock, tmp_path: Path
) -> None:
    def digest(name: str) -> str:
        catalog = RawSource("github", REPO, cache=tmp_path / name, clock=clock, http=raw).catalog()
        listing = catalog.find("kimnt93/demo")
        item: Any = SimpleNamespace(id=listing.id, entry=listing.entry)
        return fingerprint(item, "1.1.0")

    dated = digest("dated")
    raw.files[RELEASES] = None
    assert digest("undated") == dated


def test_the_source_names_the_read_in_what_it_sends(source: RawSource) -> None:
    assert INDEX in source.sends and RELEASES in source.sends
    assert "no credential, cookie or identifier" in source.sends
    assert "redirects are not followed" in source.sends
