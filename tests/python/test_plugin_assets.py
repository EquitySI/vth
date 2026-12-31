"""The images and the entry text of the plugin catalog (Spec 41 section 15):
``GET /api/v1/plugins/assets/<source>/<revision>/<path>``, ``GET /api/v1/plugins/entry?id=`` and
``GET /api/v1/plugins/catalog``.

An image is served only when the cached catalog lists its path, at the revision of that catalog, and
its size, SHA-256 and magic bytes are what the catalog says; the four headers are exactly those of
the plan. The repository is a real git repository in a throwaway ``HOME`` that a fake raw host
serves (no network); the image is read by the same transport as the catalog.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from test_plugin_manager import _git, _repo, git_home  # noqa: F401
from test_plugin_sources import (
    FRESH_SECONDS,
    OWNER,
    REPO,
    STAMP,
    Clock,
    FakeRaw,
    _folder,
    _line,
)

from vector_trading.extensions import manifest
from vector_trading.server.routes import plugins_catalog, plugins_js
from vector_trading.services import js_plugins
from vector_trading.services.plugin_sources import registry
from vector_trading.services.plugin_sources.raw_source import RawSource

PNG = b"\x89PNG\r\n\x1a\n" + b"png body " * 20
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"webp body " * 20
JPEG = b"\xff\xd8\xff\xe0" + b"jpeg body " * 20
BASE = "plugins/demo"
COVER = f"{BASE}/assets/cover.png"
SHOT = f"{BASE}/assets/shot-1.webp"
SHOT2 = f"{BASE}/assets/shot-2.webp"
ALT2 = "The order book depth view"
DESCRIPTION = "Demo shows candles.\n<script>alert(1)</script> & <b>not bold</b>\n"
CHANGELOG = "## 1.0.0\nFirst release.\n"
HEADERS = {
    "x-content-type-options": "nosniff",
    "content-security-policy": "default-src 'none'",
    "cross-origin-resource-policy": "same-origin",
    "cache-control": "immutable",
}


def _asset(path: str, data: bytes, **over: Any) -> dict[str, Any]:
    return {"path": path, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), **over}


def _index(cover: dict[str, Any], shots: list[dict[str, Any]], revision: int = 1) -> str:
    line = _line("demo", {"1.0.0": False}, "1.0.0")
    line.update(
        summary="Candles for the symbols you chart.", tags=["chart", "demo"], license="MIT",
        support_url="https://example.com/support", cover=cover, screenshots=shots,
    )  # fmt: skip
    return json.dumps(
        {"schema": "vth.plugin.catalog.v1", "revision": revision, "generated_at": STAMP,
         "plugins": [line]}
    )  # fmt: skip


def _files(
    cover: dict[str, Any] | None = None, shot: dict[str, Any] | None = None
) -> dict[str, str | bytes]:
    return {
        **_folder("demo", "1.0.0"),
        f"{BASE}/DESCRIPTION.txt": DESCRIPTION,
        f"{BASE}/CHANGELOG.md": CHANGELOG,
        COVER: PNG,
        SHOT: WEBP,
        SHOT2: WEBP,
        f"{BASE}/assets/unlisted.png": PNG,
        "index.json": _index(
            cover or _asset(COVER, PNG),
            [
                shot or _asset(SHOT, WEBP, alt="A candle chart of VN30"),
                _asset(SHOT2, WEBP, alt=ALT2),
            ],
        ),
    }


def _make(root: Path, files: dict[str, str | bytes]) -> Path:
    repo = _repo(root, {k: v for k, v in files.items() if isinstance(v, str)})
    for name, data in files.items():
        if isinstance(data, bytes):
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_bytes(data)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "assets")
    _git(repo, "config", "uploadpack.allowFilter", "true")
    _git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    return repo


class World:
    def __init__(
        self, repo: Path, source: RawSource, raw: FakeRaw, client: TestClient, clock: Clock
    ) -> None:
        self.repo, self.source, self.raw, self.client, self.clock = repo, source, raw, client, clock

    @property
    def revision(self) -> str:
        return self.source.catalog().revision

    def url(self, path: str, revision: str | None = None) -> str:
        return f"/api/v1/plugins/assets/github/{revision or self.revision}/{path}"


def _world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: dict[str, str | bytes]) -> World:
    repo = _make(tmp_path / "community", files)
    clock = Clock()
    raw = FakeRaw(repo)
    source = RawSource(
        "github", REPO, cache=tmp_path / "cache", clock=clock, http=raw, stage_url=repo.as_uri()
    )
    monkeypatch.setattr(registry, "sources", lambda: (source,))
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(tmp_path / "store"))
    app = FastAPI()
    v1 = APIRouter(prefix="/api/v1")
    v1.include_router(plugins_js.catalog)
    v1.include_router(plugins_catalog.router)
    app.include_router(v1)
    return World(repo, source, raw, TestClient(app), clock)


@pytest.fixture(autouse=True)
def _throwaway_home(git_home: Path) -> None:  # noqa: F811
    """A throwaway HOME and git configuration that reads ``file://`` repositories."""


@pytest.fixture
def world(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> World:
    return _world(tmp_path, monkeypatch, _files())


# ------------------------------------------------------------------------------ the images


def test_a_listed_image_is_served_with_exactly_the_four_headers(world: World) -> None:
    for path, data, media in ((COVER, PNG, "image/png"), (SHOT, WEBP, "image/webp")):
        reply = world.client.get(world.url(path))
        assert reply.status_code == 200
        assert reply.content == data
        assert reply.headers["content-type"] == media
        assert {k: v for k, v in reply.headers.items() if k in HEADERS} == HEADERS
        assert set(reply.headers) == {*HEADERS, "content-type", "content-length"}


def test_a_jpeg_is_served_as_image_jpeg(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = f"{BASE}/assets/cover.jpg"
    files = _files(cover=_asset(path, JPEG)) | {path: JPEG}
    world = _world(tmp_path, monkeypatch, files)
    reply = world.client.get(world.url(path))
    assert (reply.status_code, reply.headers["content-type"]) == (200, "image/jpeg")


def test_a_path_the_catalog_does_not_list_is_not_found(world: World) -> None:
    for path in (
        f"{BASE}/assets/unlisted.png",
        "index.json",
        f"{BASE}/DESCRIPTION.txt",
        "nope.png",
    ):
        reply = world.client.get(world.url(path))
        assert reply.status_code == 404, path
        assert reply.content != PNG


@pytest.mark.parametrize(
    "path",
    [
        f"{BASE}/assets/%2e%2e/assets/cover.png",
        f"{BASE}/assets/..%2f..%2findex.json",
        "../index.json",
        f"{BASE}//assets/cover.png",
        f"{BASE}/assets/cover.png/",
    ],
)
def test_a_path_with_dots_or_empty_parts_is_not_found(world: World, path: str) -> None:
    reply = world.client.get(world.url(path))
    assert reply.status_code == 404
    assert b"png body" not in reply.content and b"schema" not in reply.content


def test_a_revision_the_catalog_is_not_at_and_an_unknown_source_are_not_found(
    world: World,
) -> None:
    assert world.client.get(world.url(COVER, "0" * 40)).status_code == 404
    assert world.client.get(world.url(COVER, "main")).status_code == 404
    other = f"/api/v1/plugins/assets/elsewhere/{world.revision}/{COVER}"
    assert world.client.get(other).status_code == 404


def test_a_blob_whose_sha256_differs_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    liar = _asset(COVER, PNG, sha256=hashlib.sha256(b"another file").hexdigest())
    world = _world(tmp_path, monkeypatch, _files(cover=liar))
    reply = world.client.get(world.url(COVER))
    assert reply.status_code == 422
    assert b"sha256" in reply.content and b"png body" not in reply.content
    assert "content-security-policy" not in reply.headers  # an error is no image
    assert world.client.get(world.url(SHOT)).status_code == 200  # the others still are


def test_a_blob_of_another_size_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for size in (len(PNG) - 1, len(PNG) + 1):
        world = _world(
            tmp_path / str(size), monkeypatch, _files(cover=_asset(COVER, PNG, bytes=size))
        )
        assert world.client.get(world.url(COVER)).status_code == 422


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("cover.png", b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'),
        ("cover.png", b"<!doctype html><script>alert(1)</script>"),
        ("cover.png", WEBP),  # an image, but not of its extension
        ("cover.webp", PNG),
        ("cover.jpg", PNG),
    ],
)
def test_bytes_that_are_not_an_image_of_their_extension_are_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    data: bytes,
) -> None:
    path = f"{BASE}/assets/{name}"
    world = _world(tmp_path, monkeypatch, _files(cover=_asset(path, data)) | {path: data})
    reply = world.client.get(world.url(path))
    assert reply.status_code == 422
    assert b"script" not in reply.content


@pytest.mark.parametrize("name", ["cover.svg", "cover.gif", "cover.html", "cover"])
def test_a_catalog_that_lists_another_type_is_refused_whole(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    path = f"{BASE}/assets/{name}"
    world = _world(tmp_path, monkeypatch, _files(cover=_asset(path, PNG)) | {path: PNG})
    assert world.client.get(world.url(path, "0" * 16)).status_code == 503
    assert world.client.get("/api/v1/plugins/catalog").status_code == 503


def test_a_path_outside_the_assets_folder_of_the_item_is_refused_whole(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world(tmp_path, monkeypatch, _files(cover=_asset("scripts/x.png", PNG)))
    assert world.client.get("/api/v1/plugins/catalog").status_code == 503


def test_an_image_that_cannot_be_read_is_unavailable_not_empty(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world(tmp_path, monkeypatch, _files())
    assert world.client.get("/api/v1/plugins/catalog").status_code == 200
    url = world.url(COVER)
    world.raw.down = True
    reply = world.client.get(url)
    assert reply.status_code == 503
    assert b"png body" not in reply.content


# ---------------------------------------------------------------------------------- the entry


def test_the_entry_gives_plain_text_and_the_urls_of_its_images(world: World) -> None:
    reply = world.client.get("/api/v1/plugins/entry", params={"id": "equitysi/demo"})
    assert reply.status_code == 200
    entry = reply.json()
    assert entry["id"] == f"{OWNER}/demo" and entry["revision"] == world.revision
    assert entry["description"] == DESCRIPTION  # tags stay text; nothing is rendered or removed
    assert entry["changelog"] == CHANGELOG
    assert entry["cover"]["url"] == world.url(COVER)
    assert entry["screenshots"] == [
        {"url": world.url(SHOT), "alt": "A candle chart of VN30"},
        {"url": world.url(SHOT2), "alt": ALT2},
    ]
    assert (entry["offline"], entry["kind"], entry["source"]) == (False, "js", "github")
    # an entry of a version 1 catalog has two text files and no README
    assert (entry["version"], entry["commit"], entry["readme"]) == ("1.0.0", None, None)
    assert set(entry) == {
        "schema", "id", "source", "revision", "kind", "title", "display_name", "offline", "as_of",
        "description", "changelog", "cover", "screenshots", "version", "commit", "readme",
        "changes", "needs", "recipe", "execution_profile",
    }  # fmt: skip
    assert world.client.get(entry["cover"]["url"]).content == PNG
    same = world.client.get("/api/v1/plugins/entry", params={"id": f"{OWNER}/demo"}).json()
    assert same == entry


def test_an_entry_without_text_has_none(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    files = _files()
    del files[f"{BASE}/DESCRIPTION.txt"], files[f"{BASE}/CHANGELOG.md"]
    world = _world(tmp_path, monkeypatch, files)
    entry = world.client.get("/api/v1/plugins/entry", params={"id": "equitysi/demo"}).json()
    assert (entry["description"], entry["changelog"]) == (None, None)


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("DESCRIPTION.txt", "x" * 8001),
        ("CHANGELOG.md", "y" * 20001),
        ("DESCRIPTION.txt", "bell\x07 here"),
    ],
)
def test_an_entry_text_over_its_cap_or_with_control_characters_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    text: str,
) -> None:
    world = _world(tmp_path, monkeypatch, _files() | {f"{BASE}/{name}": text})
    reply = world.client.get("/api/v1/plugins/entry", params={"id": "equitysi/demo"})
    assert reply.status_code == 422


def test_the_text_at_its_cap_is_served(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    files = _files() | {f"{BASE}/DESCRIPTION.txt": "d" * 8000, f"{BASE}/CHANGELOG.md": "c" * 20000}
    world = _world(tmp_path, monkeypatch, files)
    entry = world.client.get("/api/v1/plugins/entry", params={"id": "equitysi/demo"}).json()
    assert (len(entry["description"]), len(entry["changelog"])) == (8000, 20000)


def test_a_version_the_catalog_does_not_list_is_not_found(world: World) -> None:
    url, item = "/api/v1/plugins/entry", "equitysi/demo"
    latest = world.client.get(url, params={"id": item}).json()
    assert world.client.get(url, params={"id": item, "version": "1.0.0"}).json() == latest
    assert world.client.get(url, params={"id": item, "version": "1.0.1"}).status_code == 404


def test_an_entry_the_catalog_does_not_hold_is_not_found(world: World) -> None:
    for item in ("ghost", "vth/ghost", "a/b/c", "../x", "Demo"):
        assert world.client.get("/api/v1/plugins/entry", params={"id": item}).status_code == 404
    assert world.client.get("/api/v1/plugins/entry").status_code == 422


# ---------------------------------------------------------------------------------- the list


def test_the_catalog_route_follows_the_published_schema(world: World) -> None:
    reply = world.client.get("/api/v1/plugins/catalog")
    assert reply.status_code == 200
    schema = manifest.load_plugin_schema()
    jsonschema.Draft202012Validator(
        {"$ref": "#/$defs/catalogListing", "$defs": schema["$defs"]}
    ).validate(reply.json())
    document = reply.json()
    assert document["revision"] == world.revision and document["kind"] == "js"
    [entry] = document["entries"]
    assert entry["name"] == "demo" and entry["tier"] == "official"
    assert entry["cover"] == {"url": world.url(COVER), "alt": entry["cover"]["alt"]}
    assert (entry["summary"], entry["tags"], entry["license"]) == (
        "Candles for the symbols you chart.",
        ["chart", "demo"],
        "MIT",
    )
    assert (
        world.client.get("/api/v1/plugins/catalog", params={"kind": "python"}).json()["entries"]
        == []
    )
    assert world.client.get("/api/v1/plugins/catalog", params={"kind": "ruby"}).status_code == 422


def test_the_catalog_route_is_unavailable_when_nothing_was_ever_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world(tmp_path, monkeypatch, _files())
    world.raw.down = True
    reply = world.client.get("/api/v1/plugins/catalog")
    assert reply.status_code == 503 and "catalog unavailable" in reply.text


def test_the_catalog_route_serves_the_copy_when_the_remote_is_gone(world: World) -> None:
    assert world.client.get("/api/v1/plugins/catalog").status_code == 200
    world.raw.down = True
    world.clock.after(FRESH_SECONDS + 1)
    reply = world.client.get("/api/v1/plugins/catalog")
    assert reply.status_code == 200
    assert reply.json()["reason"] == f"as of {STAMP}, offline"


# ------------------------------------------------------------- the cache and the late host


def test_an_image_that_matches_the_catalog_is_asked_for_once(world: World) -> None:
    url = world.url(COVER)
    for _ in range(3):
        assert world.client.get(url).content == PNG
    assert [path for path, _etag in world.raw.requests].count(f"/test/community/main/{COVER}") == 1


def test_a_stale_image_is_a_try_again_and_is_never_kept(world: World) -> None:
    """``raw`` serves ``main`` a few minutes late: the old file does not match the new catalog."""
    stale = (world.repo / COVER).read_bytes()
    (world.repo / COVER).write_bytes(PNG + b" newer")
    new = _asset(COVER, PNG + b" newer")
    index = json.loads((world.repo / "index.json").read_text())
    index["plugins"][0]["cover"] = new
    index["revision"] = 2
    (world.repo / "index.json").write_text(json.dumps(index))
    (world.repo / COVER).write_bytes(stale)  # the host still serves the old image
    world.clock.after(FRESH_SECONDS + 1)
    url = world.url(COVER)
    first = world.client.get(url)
    assert (first.status_code, b"try again" in first.content) == (422, True)
    (world.repo / COVER).write_bytes(PNG + b" newer")  # the host caught up
    assert world.client.get(url).content == PNG + b" newer"


def test_an_entry_text_is_asked_for_once_in_ten_minutes_then_with_its_etag(world: World) -> None:
    path = f"/test/community/main/{BASE}/DESCRIPTION.txt"
    for _ in range(2):
        world.client.get("/api/v1/plugins/entry", params={"id": "equitysi/demo"})
    assert [p for p, _etag in world.raw.requests].count(path) == 1
    world.clock.after(FRESH_SECONDS + 1)
    world.client.get("/api/v1/plugins/entry", params={"id": "equitysi/demo"})
    asked = [etag for p, etag in world.raw.requests if p == path]
    assert len(asked) == 2 and asked[0] is None and asked[1] is not None
