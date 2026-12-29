"""The check of a source package and the loader ask one rule who may take a source id (FINAL-5533).

``plugin_check`` judges a package at its build (``plugin_stage.check_stage``) and at its install;
``sources.discover_sources`` judges it when a program loads it. Each package here is on disk as
``pip`` leaves it, and the check child is the real one. The last test builds a wheel and installs it
with the real git and pip from a server of the test, which stands in for the official repository.
No vendor is asked anything: a source here answers from its own code.
"""

# ruff: noqa: F811

from __future__ import annotations

import base64
import hashlib
import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from order_double import COMMIT, REPOSITORY
from test_plugin_manager import _git, _Real, _repo, real  # noqa: F401
from test_plugin_manager_folder import _child

from vector_trading.connectors import install_proof
from vector_trading.extensions import contracts, ids
from vector_trading.services import plugin_manager as pm
from vector_trading.services import plugin_packages, sources
from vector_trading.services.plugin_stage import check_stage

#: The rows this test speaks of, written out: source id -> the slug of its official package.
ROWS = {
    "binance": "binance-market-data",
    "dnse": "dnse-market-data",
    "yahoo": "yahoo-market-data",
    "tradingview": "tradingview-market-data",
}
CODE = """\
from vector_trading.services.sources.base import Chunk, DownloadRequest, Market, Source


class Packaged(Source):
    id = "{source_id}"
    name = "Packaged feed"
    description = "A source for the tests of the check."
    markets = (Market("spot", "Spot", "crypto", "USD", "UTC", ("1d",)),)

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        self.check(request)
        return [Chunk(s, request.start, request.end) for s in request.symbols]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list:
        return []
"""


def _module(name: str) -> str:
    """The import path of the package ``name``: the namespaced one of an id, else its name."""
    owner, dot, slug = name.partition(".")
    return ids.import_path(owner, slug) if dot else name.replace("-", "_")


def _put(site: Path, name: str, source_id: str) -> None:
    """Install ``name`` into ``site`` as ``pip`` does from a commit the catalog lists: its class
    for ``source_id``, the hash of each file in ``RECORD``, and ``direct_url.json``."""
    module = _module(name)
    info = f"{name.replace('-', '_').replace('.', '_')}-1.0.0.dist-info"
    files = {
        f"{module.replace('.', '/')}/__init__.py": CODE.format(source_id=source_id),
        f"{info}/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0.0\n",
        f"{info}/entry_points.txt": f"[{contracts.SOURCE_GROUP}]\nfeed = {module}:Packaged\n",
        f"{info}/direct_url.json": json.dumps(
            {"url": REPOSITORY, "vcs_info": {"vcs": "git", "commit_id": COMMIT}}
        ),
    }
    record = [f"{info}/RECORD,,"]
    for path, text in files.items():
        (site / path).parent.mkdir(parents=True, exist_ok=True)
        (site / path).write_text(text, encoding="utf-8")
        digest = base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest())
        record.append(f"{path},sha256={digest.rstrip(b'=').decode()},{len(text.encode())}")
    (site / info / "RECORD").write_text("\n".join(record) + "\n", encoding="utf-8")


def _forget() -> None:
    """Drop the namespace of the packages, so the next test imports its own."""
    for name in [m for m in sys.modules if m == "vth" or m.startswith("vth.")]:
        del sys.modules[name]


def _listed(name: str, commit: str, folder: str | None = None) -> Any:
    versions = [SimpleNamespace(commit=commit, folder=folder)]
    return SimpleNamespace(name=name, folder=folder, versions=versions)


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A folder of installed packages; the catalog copy lists ``COMMIT`` for each of them."""
    folder = tmp_path / "site"
    folder.mkdir()
    _forget()
    monkeypatch.setattr(plugin_packages, "cached_entry", lambda name: _listed(name, COMMIT))
    yield folder
    monkeypatch.undo()
    _forget()
    sources.discover_sources(refresh=True)


def _checked(site: Path, tmp_path: Path, name: str) -> dict[str, Any]:
    """What the check child says of the package ``name`` of ``site``, asked as an install asks."""
    return _child(site, tmp_path, "--only", name, "--group", contracts.SOURCE_GROUP)[0]


def _loaded(site: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, str], dict[str, str]]:
    """What a program makes of ``site``: source id -> the module that serves it, and package ->
    why it was refused."""
    monkeypatch.syspath_prepend(str(site))
    found = sources.discover_sources(refresh=True)
    served = {source_id: cls.__module__ for source_id, cls in found.sources.items()}
    return served, {problem.package: problem.error for problem in found.problems}


# ------------------------------------------------------------------------------- one rule for both


@pytest.mark.parametrize("source_id", sorted(ROWS))
def test_the_official_package_of_a_row_may_take_its_id(
    source_id: str, site: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = f"equitysi.{ROWS[source_id]}"
    _put(site, name, source_id)
    item = _checked(site, tmp_path, name)
    assert (item["status"], item["provides"], item["error"]) == ("ok", [source_id], None)
    assert _loaded(site, monkeypatch) == ({source_id: _module(name)}, {})


@pytest.mark.parametrize(
    "form",
    ["kimnt93.{slug}", "equitysi.{slug}-two", "{slug}"],
    ids=["another-owner", "the-owner-under-another-name", "no-owner"],
)
@pytest.mark.parametrize("source_id", sorted(ROWS))
def test_every_other_package_that_claims_the_id_is_refused_by_the_check_and_the_loader(
    source_id: str, form: str, site: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = form.format(slug=ROWS[source_id])
    _put(site, name, source_id)
    item = _checked(site, tmp_path, name)
    assert (item["status"], item["provides"]) == ("broken", [])
    said = f"ValueError: source id '{source_id}' is already served by a built-in source"
    assert item["error"] == said
    served, refused = _loaded(site, monkeypatch)
    assert served == {}
    assert f"belongs to the plugin equitysi/{ROWS[source_id]}" in refused[name]


@pytest.mark.parametrize("name", ["equitysi.synthetic", "equitysi.yahoo-market-data"])
def test_no_package_may_claim_a_core_id_without_a_row(
    name: str, site: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _put(site, name, "synthetic")
    said = "ValueError: source id 'synthetic' is already served by a built-in source"
    assert _checked(site, tmp_path, name)["error"] == said
    served, refused = _loaded(site, monkeypatch)
    assert served == {} and "already served by vector-trading (core)" in refused[name]


# ------------------------------------------------------------------------ build, install and serve

OFFICIAL = "equitysi.yahoo-market-data"
FOLDER = "dataset/equitysi/yahoo-market-data"
PYPROJECT = f"""\
[build-system]
requires = ["setuptools>=77"]
build-backend = "setuptools.build_meta"

[project]
name = "{OFFICIAL}"
version = "1.0.0"

[project.entry-points."{contracts.SOURCE_GROUP}"]
yahoo = "{_module(OFFICIAL)}:Packaged"

[tool.setuptools]
package-dir = {{"" = "src"}}
packages = ["{_module(OFFICIAL)}"]

[tool.vth]
kind = "dataset"
contract_revision = 1
hosts = ["feed.example.test"]
sends = "The symbol list, to feed.example.test."
credentials = []
"""


def _pip(*args: str) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "pip", *args, "--no-deps", "--no-input"],
        capture_output=True, text=True, timeout=300, check=False, stdin=subprocess.DEVNULL,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr


def test_a_built_wheel_of_the_official_package_passes_the_check_installs_and_serves_the_claimed_id(
    real: _Real, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    request.addfinalizer(lambda: sources.discover_sources(refresh=True))
    request.addfinalizer(_forget)
    _forget()
    work, code = real.tmp / "work", f"src/{_module(OFFICIAL).replace('.', '/')}/__init__.py"
    source = CODE.format(source_id="yahoo")
    _repo(work, {f"{FOLDER}/pyproject.toml": PYPROJECT, f"{FOLDER}/{code}": source})
    commit = _git(work, "rev-parse", "HEAD").stdout.strip()

    # what a build does: the wheel, then the check of a stage
    _pip("wheel", str(work / FOLDER), "--wheel-dir", str(real.tmp / "dist"))
    (wheel,) = (real.tmp / "dist").glob("*.whl")
    stage = real.tmp / "stage"
    _pip("install", str(wheel), "--target", str(stage))
    report = check_stage(OFFICIAL, stage, kind="dataset")
    assert (report.version, report.package, report.error) == ("1.0.0", _module(OFFICIAL), None)

    # what an install does: the repository is the server of this test, the official one below
    url = real.publish(work)
    result = pm.install(
        OFFICIAL, url=url, commit=commit, path=None, folder=FOLDER,
        notice=lambda _line: None, progress=lambda *_a, **_k: None,
    )  # fmt: skip
    assert (result["status"], result["error"]) == ("changed", None)
    item = next(i for i in pm.list_plugins()["items"] if i["name"] == OFFICIAL)
    assert (item["status"], item["provides"]) == ("ok", ["yahoo"])

    # what a program does: the id stays the core's until the catalog copy lists the commit
    monkeypatch.setattr(install_proof, "official_repositories", lambda: frozenset({url}))
    monkeypatch.setattr(plugin_packages, "cached_entry", lambda name: None)
    found = sources.discover_sources(refresh=True)
    assert found.sources == {}
    assert "does not list the installed commit" in found.problems[0].error
    monkeypatch.setattr(plugin_packages, "cached_entry", lambda name: _listed(name, commit, FOLDER))
    assert sources.discover_sources(refresh=True).problems == ()
    listed = sources._Sources(sources.CORE_SOURCES)
    monkeypatch.setattr(sources, "SOURCES", listed)
    assert listed["yahoo"].__module__ == _module(OFFICIAL)
    assert sources.get_source("yahoo").name == "Packaged feed"
    assert sources.package_of("yahoo") == OFFICIAL
