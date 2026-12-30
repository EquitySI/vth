"""The ``README.md`` of a catalog entry and its pictures (Spec 41 sections 15.6 and 17.2):
``GET /api/v1/plugins/entry?id=&version=`` and
``GET /api/v1/plugins/assets/<source>/<commit>/<path>``.

A README is untrusted text, so most cases here are hostile ones. A fake raw host serves the files
that a test puts at ``main`` or at a commit, and records each request with the ETag it carried; one
test reads a server on this machine with the real transport. No network.
"""

from __future__ import annotations

import hashlib
import http.server
import json
import struct
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from test_plugin_sources import Clock

from vector_trading.errors import ConfigError, DataError
from vector_trading.server.routes import plugins_catalog
from vector_trading.services.plugin_sources import files, readme, registry
from vector_trading.services.plugin_sources.base import FileTooLarge
from vector_trading.services.plugin_sources.raw_http import RawHttp, Reply
from vector_trading.services.plugin_sources.raw_source import FRESH_SECONDS, RawSource

REPO = "https://github.com/test/community"
STAMP = "2026-12-24T00:00:00Z"
OLD, NEW, OTHER = "a" * 40, "b" * 40, "c" * 40
DEMO, FEED = "page/equitysi/demo", "dataset/kimnt93/feed"
HEADERS = {
    "x-content-type-options": "nosniff",
    "content-security-policy": "default-src 'none'",
    "cross-origin-resource-policy": "same-origin",
    "cache-control": "immutable",
}


# ------------------------------------------------------------------------------- the pictures


def _chunk(name: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + name + body + b"\0\0\0\0"


def png(width: int = 800, height: int = 300, *before: bytes, more: int = 0) -> bytes:
    size = struct.pack(">II", width, height) + b"\x08\x06\0\0\0"
    head = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", size)
    return head + b"".join(before) + _chunk(b"IDAT", b"x" * more) + _chunk(b"IEND", b"")


def jpeg(width: int = 800, height: int = 300) -> bytes:
    frame = b"\x08" + struct.pack(">HH", height, width) + b"\x03" + b"\0" * 9
    return b"\xff\xd8\xff\xc0" + struct.pack(">H", len(frame) + 2) + frame + b"\xff\xd9"


def webp(width: int = 800, height: int = 300, *, animated: bool = False) -> bytes:
    size = (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    body = b"VP8X" + struct.pack("<I", 10) + bytes([2 if animated else 0, 0, 0, 0]) + size
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + body


# ------------------------------------------------------------------------------- the machine


def _readme(body: str, changelog: str = '  "1.0.0": First release.\n') -> str:
    return f"---\nkind: page\ntitle: Demo\nchangelog:\n{changelog}---\n{body}"


class Host:
    """The raw host: ``files`` by ``<ref>/<path>``."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.asked: list[tuple[str, str | None]] = []
        self.down = False

    def get(self, path: str, *, etag: str | None, limit: int, timeout: float = 10.0) -> Reply:
        if self.down:
            raise DataError("cannot read raw.githubusercontent.com: OSError")
        self.asked.append((path, etag))
        body = self.files.get(path.removeprefix("/test/community/"))
        if body is None:
            return Reply(404, None, b"")
        if len(body) > limit:
            raise FileTooLarge(f"{path.rsplit('/', 1)[-1]} is larger than {limit} bytes")
        tag = f'"{hashlib.sha256(body).hexdigest()[:16]}"'
        return Reply(304, tag, b"") if etag == tag else Reply(200, tag, body)


def _line(entry: str, *versions: dict[str, Any], **more: Any) -> dict[str, Any]:
    kind, owner, name = entry.split("/")
    line = {"kind": kind, "owner": owner, "name": name, "title": "Demo", **more}
    return line | {"latest": versions[-1]["version"], "versions": list(versions)}


#: What the page of the latest release reads: its README and its manifest.
READ_ONCE = [
    f"/test/community/{NEW}/{DEMO}/{file}" for file in ("README.md", "src/vth-plugin.json")
]
V3 = _line(DEMO, {"version": "1.0.0", "commit": OLD}, {"version": "1.0.1", "commit": NEW})


class Machine:
    """One source over the fake host, and the two routes over it."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.host, self.clock = Host(), Clock()
        self.source = RawSource(
            "github", REPO, cache=tmp_path / "cache", clock=self.clock, http=self.host
        )
        monkeypatch.setattr(registry, "sources", lambda: (self.source,))
        app = FastAPI()
        v1 = APIRouter(prefix="/api/v1")
        v1.include_router(plugins_catalog.router)
        app.include_router(v1)
        self.client = TestClient(app)
        self.publish(V3)

    def publish(self, *lines: dict[str, Any], schema: str = "v3") -> None:
        document = {
            "schema": f"vth.plugin.catalog.{schema}", "revision": 1, "generated_at": STAMP,
            "entries": list(lines),
        }  # fmt: skip
        self.put("main", "index.json", json.dumps(document))
        self.clock.after(FRESH_SECONDS + 1)
        self.source.catalog()
        self.host.asked.clear()

    def put(self, ref: str, path: str, data: str | bytes) -> None:
        self.host.files[f"{ref}/{path}"] = data if isinstance(data, bytes) else data.encode()

    def ask(self, plugin_id: str = "equitysi/demo", **more: str) -> Any:
        return self.client.get("/api/v1/plugins/entry", params={"id": plugin_id, **more})

    def entry(self, plugin_id: str = "equitysi/demo", **more: str) -> dict[str, Any]:
        reply = self.ask(plugin_id, **more)
        assert reply.status_code == 200, reply.text
        return dict(reply.json())

    def picture(self, path: str, commit: str = NEW, source: str = "github") -> Any:
        return self.client.get(f"/api/v1/plugins/assets/{source}/{commit}/{path}")

    def files_asked(self) -> list[tuple[str, str | None]]:
        catalog = ("/main/index.json", "/main/releases.json")
        return [(p, etag) for p, etag in self.host.asked if not p.endswith(catalog)]


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Machine:
    return Machine(tmp_path, monkeypatch)


# ------------------------------------------------------------------------ which file, and where


def test_the_readme_of_the_latest_release_is_read_at_its_commit(machine: Machine) -> None:
    body = "# Demo\n\nText. ![Chart](assets/chart.png)\n"
    machine.put(NEW, f"{DEMO}/README.md", _readme(body, "  1.0.1: Faster.\n  1.0.0: First.\n"))
    machine.put("main", f"{DEMO}/README.md", "the head\n")
    entry = machine.entry()
    assert entry["description"] == body
    assert entry["changelog"] == "## 1.0.1\nFaster.\n\n## 1.0.0\nFirst.\n"
    assert (entry["version"], entry["commit"]) == ("1.0.1", NEW)
    assert entry["readme"] == {
        "state": "ready", "from": "release", "version": "1.0.1", "commit": NEW, "cut": False,
        "pictures": [
            {
                "file": "assets/chart.png",
                "url": f"/api/v1/plugins/assets/github/{NEW}/{DEMO}/assets/chart.png",
            }
        ],
    }  # fmt: skip
    assert machine.files_asked() == [(path, None) for path in READ_ONCE]


def test_each_version_has_its_own_readme(machine: Machine) -> None:
    machine.put(OLD, f"{DEMO}/README.md", _readme("old\n"))
    machine.put(NEW, f"{DEMO}/README.md", _readme("new\n"))
    old = machine.entry(version="1.0.0")
    assert (old["description"], old["version"], old["commit"]) == ("old\n", "1.0.0", OLD)
    assert (old["readme"]["version"], old["readme"]["commit"]) == ("1.0.0", OLD)
    assert machine.entry(version="1.0.1")["description"] == "new\n"
    assert machine.entry(version="1.0.1") == machine.entry()
    for unknown in ("1.0.2", "v1.0.0", "main", OLD):
        reply = machine.ask(version=unknown)
        assert (reply.status_code, reply.json()["error"]["kind"]) == (404, "NOT_FOUND"), unknown
    assert machine.ask(version="").status_code == 422


def test_a_version_2_package_is_read_at_its_commit_and_a_page_on_main(machine: Machine) -> None:
    feed = {"version": "1.0.0", "folder": f"{FEED}/1.0.0", "commit": OTHER}
    page = {"version": "1.0.0", "folder": f"{DEMO}/1.0.0"}
    machine.publish(_line(FEED, feed, package="kimnt93.feed"), _line(DEMO, page), schema="v2")
    machine.put(OTHER, f"{FEED}/README.md", _readme("the feed\n"))
    machine.put("main", f"{DEMO}/README.md", _readme("the page\n"))
    entry = machine.entry("kimnt93.feed")
    assert (entry["description"], entry["commit"]) == ("the feed\n", OTHER)
    assert (entry["readme"]["from"], entry["readme"]["version"]) == ("release", "1.0.0")
    entry = machine.entry()
    assert (entry["description"], entry["commit"]) == ("the page\n", None)
    assert (entry["readme"]["from"], entry["readme"]["commit"]) == ("branch", None)
    assert [path for path, _etag in machine.files_asked()] == [
        f"/test/community/{OTHER}/{FEED}/README.md",
        f"/test/community/{OTHER}/{FEED}/1.0.0/pyproject.toml",
        f"/test/community/main/{DEMO}/README.md",
        f"/test/community/main/{DEMO}/1.0.0/vth-plugin.json",
    ]  # fmt: skip


def test_on_main_only_a_picture_the_catalog_lists_is_given(machine: Machine) -> None:
    shot = png(1280, 720)
    image = {
        "path": f"{DEMO}/assets/shot-1.png", "sha256": hashlib.sha256(shot).hexdigest(),
        "bytes": len(shot), "alt": "A chart of a symbol",
    }  # fmt: skip
    line = _line(
        DEMO, {"version": "1.0.0", "folder": f"{DEMO}/1.0.0"}, summary="A chart.", tags=["chart"],
        license="MIT", support_url="https://example.com/support", screenshots=[image],
    )  # fmt: skip
    machine.publish(line, schema="v2")
    body = "![a](assets/free.png) ![b](assets/shot-1.png)"
    machine.put("main", f"{DEMO}/README.md", _readme(body))
    machine.put("main", f"{DEMO}/assets/shot-1.png", shot)
    entry = machine.entry()
    url = entry["screenshots"][0]["url"]
    assert entry["readme"]["pictures"] == [{"file": "assets/shot-1.png", "url": url}]
    assert f"/{entry['revision']}/" in url and machine.client.get(url).content == shot


def test_a_source_without_a_commit_argument_still_works(machine: Machine) -> None:
    """``commit=`` is passed only when there is one: a source of before knows no such argument."""

    class Before:
        id, url, hosts, sends = "github", REPO, ("example.com",), "nothing"

        def catalog(self, *, refresh: bool = False) -> Any:
            return machine.source.catalog()

        def stage(self, *_args: Any) -> Any:
            raise AssertionError("nothing is staged")

        def read_file(self, path: str, *, limit: int, sha256: str | None = None) -> bytes:
            return _readme(f"{path} up to {limit}\n").encode()

    machine.publish(_line(DEMO, {"version": "1.0.0", "folder": f"{DEMO}/1.0.0"}), schema="v2")
    entry = files.read_entry("equitysi/demo", sources=[Before()])
    assert entry["description"] == f"{DEMO}/README.md up to 128000\n"


# ------------------------------------------------------------------ what is asked, and how often


def test_a_readme_at_a_commit_is_asked_for_once_for_good(machine: Machine) -> None:
    machine.put(NEW, f"{DEMO}/README.md", _readme("text\n"))
    first = machine.entry()
    machine.clock.after(400 * 86_400)
    machine.host.files.pop(f"{NEW}/{DEMO}/README.md")
    assert machine.entry()["readme"] == first["readme"]
    readme, manifest = READ_ONCE
    # this release has no manifest, which is asked for again like any file that is not there
    assert machine.files_asked() == [(readme, None), (manifest, None), (manifest, None)]


def test_a_readme_on_main_is_asked_again_with_its_etag(machine: Machine) -> None:
    machine.publish(_line(DEMO, {"version": "1.0.0", "folder": f"{DEMO}/1.0.0"}), schema="v2")
    machine.put("main", f"{DEMO}/README.md", "one\n")
    machine.entry()
    machine.entry()
    assert len(machine.files_asked()) == 2, "the README and the manifest"
    machine.clock.after(FRESH_SECONDS + 1)
    machine.put("main", f"{DEMO}/README.md", "two\n")
    assert machine.entry()["description"] == "two\n"
    [first, second] = [e for path, e in machine.files_asked() if path.endswith("README.md")]
    assert first is None and second is not None


@pytest.mark.parametrize("ref", [NEW, "main"], ids=["commit", "main"])
def test_a_missing_readme_is_asked_for_again_after_ten_minutes(machine: Machine, ref: str) -> None:
    if ref == "main":
        machine.publish(_line(DEMO, {"version": "1.0.0", "folder": f"{DEMO}/1.0.0"}), schema="v2")
    manifest = "src/vth-plugin.json" if ref == NEW else "1.0.0/vth-plugin.json"
    asked = [(f"/test/community/{ref}/{DEMO}/{file}", None) for file in ("README.md", manifest)]
    nothing = {
        "state": "missing", "from": None, "version": None, "commit": None, "cut": False,
        "pictures": [],
    }  # fmt: skip
    entry = machine.entry()
    assert (entry["description"], entry["changelog"], entry["readme"]) == (None, None, nothing)
    machine.put(ref, f"{DEMO}/README.md", "here now\n")
    machine.clock.after(FRESH_SECONDS - 1)
    assert machine.entry()["readme"]["state"] == "missing"
    assert machine.files_asked() == asked
    machine.clock.after(2)
    assert machine.entry()["description"] == "here now\n"
    assert machine.files_asked() == asked * 2


def test_a_readme_that_left_main_is_missing_and_its_copy_is_not_shown(machine: Machine) -> None:
    machine.publish(_line(DEMO, {"version": "1.0.0", "folder": f"{DEMO}/1.0.0"}), schema="v2")
    machine.put("main", f"{DEMO}/README.md", "text\n")
    assert machine.entry()["readme"]["state"] == "ready"
    del machine.host.files[f"main/{DEMO}/README.md"]
    machine.clock.after(FRESH_SECONDS + 1)
    assert machine.entry()["readme"]["state"] == "missing"
    machine.clock.after(FRESH_SECONDS + 1)
    machine.host.down = True
    assert machine.entry()["readme"]["state"] == "offline"


@pytest.mark.parametrize("schema", ["v3", "v2"])
def test_a_host_that_cannot_be_read(machine: Machine, schema: str) -> None:
    if schema == "v2":
        machine.publish(_line(DEMO, {"version": "1.0.0", "folder": f"{DEMO}/1.0.0"}), schema="v2")
    ref = NEW if schema == "v3" else "main"
    machine.put(ref, f"{DEMO}/README.md", _readme("text\n"))
    machine.host.down = True
    entry = machine.entry()
    assert (entry["description"], entry["changelog"]) == (None, None)
    assert entry["readme"] == {
        "state": "offline", "from": None, "version": None, "commit": None, "cut": False,
        "pictures": [],
    }  # fmt: skip
    machine.host.down = False
    ready = machine.entry()
    machine.host.down = True
    machine.clock.after(FRESH_SECONDS + 1)
    entry = machine.entry()
    assert (entry["description"], entry["readme"]) == ("text\n", ready["readme"])
    assert entry["offline"] is True, "the catalog itself is a copy too"


class _Local(http.server.BaseHTTPRequestHandler):
    """The raw host on this machine; ``server.seen`` holds each request line and its headers."""

    def do_GET(self) -> None:
        self.server.seen.append((self.path, dict(self.headers)))  # type: ignore[attr-defined]
        body = self.server.files.get(self.path)  # type: ignore[attr-defined]
        if isinstance(body, str):
            self.send_response(302)
            self.send_header("Location", body)
        else:
            self.send_response(200 if body is not None else 404)
            self.send_header("ETag", '"x"')
        self.send_header("Content-Length", str(len(body) if isinstance(body, bytes) else 0))
        self.end_headers()
        if isinstance(body, bytes):
            self.wfile.write(body)

    def log_message(self, *_args: Any) -> None:
        return None


def test_the_real_transport_sends_the_path_and_the_fixed_headers(machine: Machine) -> None:
    server: Any = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Local)
    path, shot = f"/test/community/{NEW}/{DEMO}", png()
    server.seen, server.files = [], {
        f"{path}/README.md": _readme("![a](assets/a.png) ![b](assets/b.png)").encode(),
        f"{path}/assets/a.png": shot,
        f"{path}/assets/b.png": "https://example.com/b.png",
    }  # fmt: skip
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        machine.source._http = RawHttp(host="127.0.0.1", port=server.server_port, secure=False)
        [first, second] = machine.entry()["readme"]["pictures"]
        assert machine.client.get(first["url"]).content == shot
        redirected = machine.client.get(second["url"])
        assert redirected.status_code == 422 and "redirect" in redirected.text
    finally:
        server.shutdown()
        server.server_close()
    assert [seen for seen, _headers in server.seen] == [
        f"{path}/README.md", f"{path}/src/vth-plugin.json", f"{path}/assets/a.png",
        f"{path}/assets/b.png",
    ]  # fmt: skip
    for _path, headers in server.seen:
        assert headers == {
            "Host": f"127.0.0.1:{server.server_port}", "User-Agent": "vth-plugins",
            "Accept-Encoding": "identity",
        }  # fmt: skip


def test_a_redirect_of_the_manifest_is_refused_and_the_readme_stays(machine: Machine) -> None:
    server: Any = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Local)
    path = f"/test/community/{NEW}/{DEMO}"
    server.seen, server.files = [], {
        f"{path}/README.md": _readme("text").encode(),
        f"{path}/src/vth-plugin.json": f"http://127.0.0.1:{server.server_port}/elsewhere",
    }  # fmt: skip
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        machine.source._http = RawHttp(host="127.0.0.1", port=server.server_port, secure=False)
        entry = machine.entry()
    finally:
        server.shutdown()
        server.server_close()
    assert (entry["readme"]["state"], entry["needs"]) == ("ready", None)
    asked = [seen for seen, _headers in server.seen]
    assert asked == [f"{path}/README.md", f"{path}/src/vth-plugin.json"]


# ------------------------------------------------------------------------- the text of a README


@pytest.mark.parametrize(
    ("raw", "said"),
    [
        (b"caf\xe9\n", "not UTF-8"),
        (b"\xff\xfet\0e\0", "not UTF-8"),
        (b"a\0b\n", "control character"),
        (b"\x1b[31mred\n", "control character"),
        (b"one\rtwo\n", "control character"),
        (b"\x7f", "control character"),
        ("a\u009b31m".encode(), "control character"),
        (b"x" * 128_001, "larger than 128000 bytes"),
    ],
    ids=["latin", "utf16", "nul", "escape", "return", "delete", "c1", "size"],
)
def test_a_readme_that_is_no_plain_text_is_refused(machine: Machine, raw: bytes, said: str) -> None:
    machine.put(NEW, f"{DEMO}/README.md", raw)
    reply = machine.ask()
    assert (reply.status_code, reply.json()["error"]["kind"]) == (422, "REFUSED")
    assert said in reply.json()["error"]["message"]


@pytest.mark.parametrize(
    ("raw", "body"),
    [
        ("\ufeff---\r\nkind: page\r\n---\r\none\r\ntwo\r\n".encode(), "one\ntwo\n"),
        ("open \u202egnp.exe\u202c now \u2066x\u2069\n".encode(), "open gnp.exe now x\n"),
        (b"\ttab\n<script>alert(1)</script> & <b>b</b>\n", None),
        (b"no front matter\n\n---\n\nmore\n", None),
        (b"---\nkind: page\n\nnever closed\n", None),
        (b"---\n---\n", ""),
        (b"---\n---\nempty\n\n---\n\nrule\n", "empty\n\n---\n\nrule\n"),
        (b"---\nkind: page\n---", ""),
        (b"---\n: : [broken\n---\nbroken\n", "broken\n"),
        (b"---\nkind: page\n----\nnot closed\n---\nclosed\n", "closed\n"),
        (b"", ""),
    ],
    ids=[
        "windows", "direction", "tags", "rule", "open", "nothing", "empty", "end", "broken",
        "dashes", "void",
    ],
)  # fmt: skip
def test_the_body_is_the_text_after_the_front_matter(
    machine: Machine, raw: bytes, body: str | None
) -> None:
    """``None``: exactly what the author wrote."""
    machine.put(NEW, f"{DEMO}/README.md", raw)
    entry = machine.entry()
    assert entry["description"] == (raw.decode() if body is None else body)
    assert (entry["readme"]["state"], entry["readme"]["cut"]) == ("ready", False)


def test_a_long_body_is_cut_and_says_so(machine: Machine) -> None:
    machine.put(NEW, f"{DEMO}/README.md", _readme("é" * 8000))
    machine.put(OLD, f"{DEMO}/README.md", _readme("é" * 8001 + "![a](assets/a.png)"))
    whole, cut = machine.entry(), machine.entry(version="1.0.0")
    assert (len(whole["description"]), whole["readme"]["cut"]) == (8000, False)
    assert (cut["description"], cut["readme"]["cut"]) == (whole["description"], True)
    assert cut["readme"]["pictures"] == [], "what is not shown names no picture"


# --------------------------------------------------------------------------- the change log


def _log(front: str) -> str | None:
    return readme.changelog(front)


def test_the_change_log_is_newest_first_and_leaves_out_what_is_no_note() -> None:
    front = (
        "title: Demo\nchangelog:\n"
        "  1.0.2: |\n    Two lines,\n    of one note.\n"
        "  '1.0.10': Ten.\n  1.0.10-rc.1: Before ten.\n  0.9.0: ''\n"
        "  1.0: no version\n  2026-12-24: a day\n  latest: no version\n  v1.0.0: no version\n"
        "  1.0.3: 5\n  1.0.4: [a, list]\n  1.0.5: null\n  1.0.6: 2026-12-24\n"
        '  1.0.7: "\\e[31mred"\n  1.0.8: "half \\ud800"\n  1.0.9: "a \\u202eb"\n'
    )
    assert _log(front) == (
        "## 1.0.10\nTen.\n\n## 1.0.10-rc.1\nBefore ten.\n\n## 1.0.9\na b\n\n"
        "## 1.0.2\nTwo lines,\nof one note.\n"
    )


def test_the_change_log_has_at_most_200_versions_and_20000_characters() -> None:
    many = "changelog:\n" + "".join(f"  0.0.{n}: note {n}\n" for n in range(250))
    log = _log(many) or ""
    assert log.count("## ") == 200 and log.startswith("## 0.0.249\n") and "0.0.49\n" not in log
    long = "changelog:\n" + "".join(f"  0.0.{n}: {'x' * 900}\n" for n in range(30))
    log = _log(long) or ""
    assert 19_990 < len(log) <= 20_000 and log.startswith("## 0.0.29\n")
    log = _log(f"changelog:\n  1.0.0: {'y' * 30_000}\n") or ""
    assert 19_990 < len(log) <= 20_000 and log.startswith("## 1.0.0\nyyy")


BOMB = "a0: &a0 [x, x]\n" + "".join(
    f"a{n}: &a{n} [{', '.join([f'*a{n - 1}'] * 9)}]\n" for n in range(1, 40)
)
MERGES = "m0: &m0 {k: v}\n" + "".join(
    f"m{n}: &m{n} {{<<: [{', '.join([f'*m{n - 1}'] * 9)}]}}\n" for n in range(1, 40)
)


@pytest.mark.parametrize(
    "front",
    [
        "",
        "# nothing\n",
        "just text\n",
        "- a list\n",
        "changelog\n",
        "changelog: text\n",
        "changelog: [1.0.0]\n",
        "changelog:\n  1.0.0: [open\n",
        "changelog: {1.0.0: First}\n...\nmore: x\n",
        "changelog:\n  1.0.0: *nobody\n",
        'changelog:\n  1.0.0: "\\U00ffffff"\n',
        "changelog:\n  1.0.0: !!python/object/apply:os.system [x]\n",
        f"changelog:\n  1.0.0: {'9' * 20_000}\n",
        "changelog: " + "[" * 5000 + "\n",
        "changelog: " + "{a: " * 5000 + "\n",
        f"{BOMB}changelog: *a39\n",
        f"{MERGES}changelog: *m39\n",
        "changelog: &me\n  1.0.0: *me\n",
        "? " * 3000 + "\n",
    ],
    ids=[
        "empty", "comment", "text", "list", "word", "scalar", "sequence", "broken", "documents",
        "alias", "escape", "object", "number", "deep", "deeper", "bomb", "merges", "itself", "keys",
    ],
)  # fmt: skip
def test_hostile_front_matter_gives_no_change_log_and_the_readme(
    machine: Machine, front: str
) -> None:
    machine.put(NEW, f"{DEMO}/README.md", f"---\n{front}---\nthe text\n")
    # The limit is for the work of the parser, so it counts the processor time of all threads, not
    # the wait for a processor: ``deep`` works 1 s, and took 6.5 s on a busy runner.
    began = time.process_time()
    entry = machine.entry()
    assert time.process_time() - began < 5
    assert (entry["changelog"], entry["description"]) == (None, "the text\n")
    assert entry["readme"]["state"] == "ready"


def test_a_bomb_beside_the_change_log_does_not_hide_it() -> None:
    log = "changelog: {1.0.0: First.}\n"
    for bomb in (BOMB, MERGES, f"n: {'9' * 20_000}\n", "d: 2026-99-99\n"):
        assert _log(bomb + log) == "## 1.0.0\nFirst.\n"


def _padded(length: int) -> str:
    """A front matter of ``length`` characters up to its last line end, with one note."""
    log = "changelog:\n  1.0.0: First.\n# "
    return log + "x" * (length - len(log)) + "\n"


def _nested(levels: int) -> str:
    """A front matter of ``levels`` mappings and lists inside one another, with one note."""
    return f"changelog: {{1.0.0: First.}}\nmore: {'[' * (levels - 1)}{']' * (levels - 1)}\n"


@pytest.mark.parametrize(
    ("make", "limit"),
    [(_padded, readme.FRONT_CHARS), (_nested, readme.FRONT_LEVELS)],
    ids=["size", "nesting"],
)
@pytest.mark.parametrize("line_end", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_a_front_matter_has_a_maximum_size_and_nesting(
    machine: Machine, make: Callable[[int], str], limit: int, line_end: str
) -> None:
    for over, log in ((0, "## 1.0.0\nFirst.\n"), (1, None)):
        text = f"---\n{make(limit + over)}---\nthe text\n".replace("\n", line_end)
        machine.put((OLD, NEW)[over], f"{DEMO}/README.md", text)
        entry = machine.entry(version=("1.0.0", "1.0.1")[over])
        assert (entry["changelog"], entry["description"]) == (log, "the text\n")
        assert entry["readme"]["state"] == "ready"


@pytest.mark.parametrize(
    "front", [_padded(readme.FRONT_CHARS + 1), _nested(readme.FRONT_LEVELS + 1)],
    ids=["size", "nesting"],
)  # fmt: skip
def test_the_limits_are_checked_before_the_document_is_composed(
    monkeypatch: pytest.MonkeyPatch, front: str
) -> None:
    composed: list[int] = []
    monkeypatch.setattr(readme.yaml, "compose", lambda text, **_more: composed.append(len(text)))
    assert (_log(front), composed) == (None, [])
    assert (_log("title: Demo\n"), len(composed)) == (None, 1)


# ---------------------------------------------------------------------- the pictures it names


@pytest.mark.parametrize(
    ("body", "found"),
    [
        ("![Chart](assets/chart.png)", ["chart.png"]),
        ("![Chart](./assets/chart.png)", ["chart.png"]),
        ('![Chart](assets/chart.webp "A title") and <x>', ["chart.webp"]),
        ("![Chart](<assets/chart.jpeg>)", ["chart.jpeg"]),
        ("![Chart][c]\n\n[c]: assets/chart.jpg\n", ["chart.jpg"]),
        ("[c]: <./assets/1_a-b.c.png> 'title'\n", ["1_a-b.c.png"]),
        ("[![Chart](assets/chart.png)](https://example.com)", ["chart.png"]),
        ("![b](assets/b.png) ![a](assets/a.png) ![b](./assets/b.png)", ["b.png", "a.png"]),
        ("`![c](assets/code.png)`", ["code.png"]),
        ("![t](https://evil.example/assets/p.png) ![t](//evil.example/assets/p.png)", []),
        ("![t](/assets/p.png) ![t](../assets/p.png) ![t](x/assets/p.png)", []),
        ("![t](assets/../../x.png) ![t](assets/a/b.png) ![t](assets/%2e%2e/x.png)", []),
        ("![t](assets/_x.png) ![t](assets/.x.png) ![t](assets/-x.png)", []),
        ("![t](assets/x.svg) ![t](assets/x.gif) ![t](assets/x) ![t](assets/x.png?x=1)", []),
        ("![t](assets/Chart.PNG) ![t](Assets/chart.png) ![t](assets/x.png.html)", []),
        ("assets/chart.png and (assets/chart.png)", []),
        ('<img src="assets/chart.png">', []),
        (f"![t](/api/v1/plugins/assets/github/{NEW}/{DEMO}/assets/a.png)", []),
    ],
)
def test_the_files_a_body_names(body: str, found: list[str]) -> None:
    assert list(readme.pictures(body)) == [f"assets/{name}" for name in found]


def test_the_first_twelve_pictures_are_given_and_served(machine: Machine) -> None:
    body = " ".join(f"![{n}](assets/{n}.png) ![{n}](./assets/{n}.png)" for n in range(13))
    machine.put(NEW, f"{DEMO}/README.md", _readme(body))
    for n in range(13):
        machine.put(NEW, f"{DEMO}/assets/{n}.png", png(100 + n))
    shown = machine.entry()["readme"]["pictures"]
    assert [picture["file"] for picture in shown] == [f"assets/{n}.png" for n in range(12)]
    assert [machine.client.get(p["url"]).status_code for p in shown] == [200] * 12
    assert machine.picture(f"{DEMO}/assets/12.png").status_code == 404
    assert (f"/test/community/{NEW}/{DEMO}/assets/12.png", None) not in machine.files_asked()


@pytest.mark.parametrize(
    "pattern",
    ["](" * 60_000, "](" + " " * 120_000, "](assets/" * 14_000, "](assets/" + "a" * 118_000,
     "](assets/" + "a.png" * 24_000, "[x]:" * 30_000, "---\n" * 30_000, "---\n" + "-- \n" * 30_000],
    ids=range(8),
)  # fmt: skip
def test_the_searches_are_quick_on_any_text(pattern: str) -> None:
    began = time.perf_counter()
    text = readme.split(pattern.encode())
    readme.pictures(pattern)
    readme.pictures(text.body)
    assert time.perf_counter() - began < 2


# --------------------------------------------------------------------------- the asset route


@pytest.mark.parametrize(
    ("name", "data", "media"),
    [
        ("a.png", png(), "image/png"),
        ("a.jpg", jpeg(), "image/jpeg"),
        ("a.jpeg", jpeg(), "image/jpeg"),
        ("a.webp", webp(), "image/webp"),
        ("a.png", png(4096, 2197), "image/png"),
        ("a.png", png(3000, 3000), "image/png"),
        ("a.png", png(more=400_000 - len(png())), "image/png"),
    ],
    ids=["png", "jpg", "jpeg", "webp", "side", "pixels", "bytes"],
)
def test_a_picture_of_a_release_is_served_from_one_request(
    machine: Machine, name: str, data: bytes, media: str
) -> None:
    machine.put(NEW, f"{DEMO}/README.md", _readme(f"![a](assets/{name})"))
    machine.put(NEW, f"{DEMO}/assets/{name}", data)
    [picture] = machine.entry()["readme"]["pictures"]
    for _ in range(3):
        reply = machine.client.get(picture["url"])
        assert (reply.status_code, reply.content) == (200, data)
        assert reply.headers["content-type"] == media
        assert {k: v for k, v in reply.headers.items() if k in HEADERS} == HEADERS
        assert set(reply.headers) == {*HEADERS, "content-type", "content-length"}
        machine.clock.after(86_400)
        machine.host.down = True
    asked = [*READ_ONCE, f"/test/community/{NEW}/{DEMO}/assets/{name}"]
    assert machine.files_asked() == [(path, None) for path in asked]


@pytest.mark.parametrize(
    ("name", "data", "said"),
    [
        ("a.png", b"GIF89a" + b"x" * 40, "not a WebP, PNG or JPEG"),
        ("a.png", b"<!doctype html><script>alert(1)</script>", "not a WebP, PNG or JPEG"),
        ("a.png", b'<svg xmlns="http://www.w3.org/2000/svg"/>', "not a WebP, PNG or JPEG"),
        ("a.png", webp(), "not a WebP, PNG or JPEG image of its extension"),
        ("a.webp", png(), "not a WebP, PNG or JPEG image of its extension"),
        ("a.jpg", png(), "not a WebP, PNG or JPEG image of its extension"),
        ("a.png", b"", "not a WebP, PNG or JPEG"),
        ("a.png", b"\x89PNG\r\n\x1a\n", "no header chunk"),
        ("a.jpg", b"\xff\xd8\xff", "no readable size"),
        ("a.webp", b"RIFF\x04\0\0\0WEBP", "no readable size"),
        ("a.png", png(800, 300, _chunk(b"acTL", b"\0" * 8)), "animated"),
        ("a.webp", webp(animated=True), "animated"),
        ("a.png", png(4097, 10), "4097x10 is over the limit"),
        ("a.jpg", jpeg(10, 5000), "10x5000 is over the limit"),
        ("a.webp", webp(4000, 4000), "4000x4000 is over the limit"),
        ("a.png", png(more=400_001 - len(png())), "larger than 400000 bytes"),
        ("a.png", None, "named by the README but the release has no such file"),
    ],
    ids=[
        "gif", "html", "svg", "webp-as-png", "png-as-webp", "png-as-jpg", "empty", "short-png",
        "short-jpg", "short-webp", "apng", "moving-webp", "wide", "high", "pixels", "bytes", "none",
    ],
)  # fmt: skip
def test_a_picture_that_breaks_a_rule_is_refused(
    machine: Machine, name: str, data: bytes | None, said: str
) -> None:
    machine.put(NEW, f"{DEMO}/README.md", _readme(f"![a](assets/{name})"))
    if data is not None:
        machine.put(NEW, f"{DEMO}/assets/{name}", data)
    for _ in range(2):  # the second time from the copy, or from the memory of a 404
        reply = machine.picture(f"{DEMO}/assets/{name}")
        assert (reply.status_code, reply.json()["error"]["kind"]) == (422, "REFUSED")
        assert said in reply.json()["error"]["message"]
        assert "content-security-policy" not in reply.headers
    if "larger than" not in said:
        assert len(machine.files_asked()) == 2


FEED_LINE = _line(FEED, {"version": "1.0.0", "commit": OTHER}, package="kimnt93.feed")


def _named_everywhere(machine: Machine) -> None:
    """Every README names ``a.png``, and every ref has the file and some others."""
    machine.publish(V3, FEED_LINE)
    for ref in (OLD, NEW, OTHER, "main", "d" * 40):
        for entry in (DEMO, FEED):
            machine.put(ref, f"{entry}/README.md", _readme("![a](assets/a.png)"))
            for file in ("assets/a.png", "assets/free.png", "assets/x/a.png", "docs/a.png"):
                machine.put(ref, f"{entry}/{file}", png())


@pytest.mark.parametrize(
    ("commit", "path", "source", "asked"),
    [
        (NEW, f"{DEMO}/assets/free.png", "github", 1),  # the README does not name it
        (NEW, f"{DEMO}/assets/x/a.png", "github", 0),
        (NEW, f"{DEMO}/docs/a.png", "github", 0),
        (NEW, f"{DEMO}/README.md", "github", 0),
        (NEW, f"{DEMO}/assets/%2e%2e/assets/a.png", "github", 0),
        (NEW, f"{DEMO}/assets/..%2fa.png", "github", 0),
        (NEW, f"x/{DEMO}/assets/a.png", "github", 0),
        (NEW, "assets/a.png", "github", 0),
        (NEW, f"{DEMO}//assets/a.png", "github", 0),
        (NEW, f"{DEMO}/assets/a.PNG", "github", 0),
        (NEW, f"{DEMO}/assets/a.png%0a", "github", 0),
        (NEW, "page/equitysi/nobody/assets/a.png", "github", 0),
        (OTHER, f"{DEMO}/assets/a.png", "github", 0),  # the commit of another entry
        ("d" * 40, f"{DEMO}/assets/a.png", "github", 0),  # a commit the catalog does not name
        (NEW.upper(), f"{DEMO}/assets/a.png", "github", 0),
        (NEW[:39], f"{DEMO}/assets/a.png", "github", 0),
        ("main", f"{DEMO}/assets/a.png", "github", 0),
        (NEW, f"{DEMO}/assets/a.png", "elsewhere", 0),
    ],
)
def test_a_picture_no_readme_of_the_catalog_names_is_not_found(
    machine: Machine, commit: str, path: str, source: str, asked: int
) -> None:
    _named_everywhere(machine)
    reply = machine.picture(path, commit, source)
    assert reply.status_code == 404 and b"PNG" not in reply.content
    assert len(machine.files_asked()) == asked
    assert machine.picture(f"{DEMO}/assets/a.png").status_code == 200


def test_a_picture_is_looked_for_in_the_copy_of_the_catalog(machine: Machine) -> None:
    """The route never reads the catalog of the host, and without a copy it knows no picture."""
    _named_everywhere(machine)
    machine.clock.after(FRESH_SECONDS + 1)
    assert machine.picture(f"{DEMO}/assets/a.png").status_code == 200
    assert not any(path.endswith("index.json") for path, _etag in machine.host.asked)
    machine.source._state_file.unlink()
    assert machine.picture(f"{DEMO}/assets/a.png").status_code == 404


def test_a_picture_that_cannot_be_read_now_is_unavailable(machine: Machine) -> None:
    _named_everywhere(machine)
    machine.host.down = True
    assert machine.picture(f"{DEMO}/assets/a.png").status_code == 503, "nor its README"
    machine.host.down = False
    machine.entry()
    machine.host.down = True
    assert machine.picture(f"{DEMO}/assets/a.png").status_code == 503


def test_a_release_without_a_readme_has_no_picture(machine: Machine) -> None:
    machine.put(NEW, f"{DEMO}/assets/a.png", png())
    assert machine.picture(f"{DEMO}/assets/a.png").status_code == 404
    machine.put(OLD, f"{DEMO}/README.md", b"\0![a](assets/a.png)")
    assert machine.picture(f"{DEMO}/assets/a.png", OLD).status_code == 422


def test_an_entry_of_version_1_has_two_text_files_and_no_readme(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine = Machine(tmp_path, monkeypatch)
    folder = "plugins/demo/1.0.0"
    line = {
        "name": "demo", "title": "Demo", "kind": "js", "latest": "1.0.0",
        "versions": [{"version": "1.0.0", "folder": folder}],
    }  # fmt: skip
    document = {"schema": "vth.plugin.catalog.v1", "revision": 2, "generated_at": STAMP}
    machine.put("main", "index.json", json.dumps({**document, "plugins": [line]}))
    machine.clock.after(FRESH_SECONDS + 1)
    [listing] = machine.source.catalog().entries
    assert listing.readme is False
    machine.host.asked.clear()
    entry = machine.entry()
    assert (entry["version"], entry["commit"], entry["readme"]) == ("1.0.0", None, None)
    asked = [path.rsplit("/", 1)[-1] for path, _etag in machine.files_asked()]
    assert asked == ["DESCRIPTION.txt", "CHANGELOG.md", "vth-plugin.json"]
    path = f"{listing.entry_dir}/assets/a.png"
    assert machine.picture(path, OTHER).status_code == 404


# ------------------------------------------------------------------------------- the pure parts


def test_release_of_names_the_place_of_a_version(machine: Machine) -> None:
    machine.publish(V3, _line("profile/equitysi/spot", {"version": "1.0.0", "built_in": "spot"}))
    listing, spot = machine.source.catalog().entries
    assert listing.readme and spot.readme
    assert readme.release_of(listing, None) == readme.Release("1.0.1", NEW, DEMO)
    assert readme.release_of(listing, "1.0.0").at == {"commit": OLD}
    at_main = readme.release_of(spot, None)
    assert (at_main.commit, at_main.at, at_main.folder) == (None, {}, "profile/equitysi/spot")
    with pytest.raises(ConfigError):
        readme.release_of(listing, "2.0.0")


def test_two_threads_never_share_a_scratch_file(machine: Machine, tmp_path: Path) -> None:
    """A copy read at a commit is kept for good, so half of a body must never take its place."""
    from vector_trading.services.plugin_sources import raw_source

    target, wrong = tmp_path / "x.body", []
    bodies = [bytes([65 + n]) * 200_000 for n in range(4)]

    def each(work: Callable[[bytes], None]) -> None:
        threads = [threading.Thread(target=work, args=(body,)) for body in bodies]
        [thread.start() for thread in threads]
        [thread.join() for thread in threads]

    def write(body: bytes) -> None:
        for _ in range(50):
            try:
                raw_source._write(target, body)
                if target.read_bytes() not in bodies:
                    wrong.append("half a body")
            except OSError as exc:
                wrong.append(type(exc).__name__)

    each(write)
    assert wrong == [] and [path.name for path in tmp_path.glob("*x.body*")] == ["x.body"]


@pytest.mark.parametrize(("over", "cut"), [(0, 0), (1, 1)], ids=["at the limit", "one more"])
def test_a_change_log_of_the_longest_text_is_whole_and_a_longer_one_is_cut(
    over: int, cut: int
) -> None:
    head = "## 1.1.0\nnew\n\n## 1.0.0\n"
    note = "x" * (readme.CHANGELOG_CHARS - len(head) - 1 + over)
    front = f'changelog:\n  "1.1.0": new\n  "1.0.0": {note}\n'
    kept = note[: len(note) - cut]
    assert readme.changes(front) == [
        {"version": "1.1.0", "text": "new"},
        {"version": "1.0.0", "text": kept},
    ]
    shown = readme.changelog(front) or ""
    assert shown == f"{head}{kept}\n"
    assert len(shown) == readme.CHANGELOG_CHARS
