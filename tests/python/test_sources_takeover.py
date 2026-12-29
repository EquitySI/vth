"""An official plugin takes over a source id the core still serves (Spec 27 section 3.1, FINAL-5511).
The fake vendor is the core's class of each such id: the core of today serves ``synthetic`` alone.

Each package is on disk as ``pip`` leaves it: hashed files, ``RECORD`` and ``direct_url.json``. The
catalog copy of the machine is a stand-in, so no test asks anything of a network.
"""

from __future__ import annotations

import base64
import hashlib
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from fake_vendor import FUTURES_HOST, HOST, VIETNAM_HOST, FakeVendor, in_core
from python.order_double import COMMIT, REPOSITORY, InstalledPackage

from vector_trading.errors import ConfigError
from vector_trading.extensions import check
from vector_trading.services import plugin_packages, sources
from vector_trading.services.sources import MOVED, discover_sources

YAHOO = "equitysi.yahoo-market-data"
CORE_IDS = ("binance", "dnse", "yahoo", "tradingview", "synthetic")
#: What a package's class is built on: a base outside the core and the package proves nothing.
BASE = "vector_trading.services.sources.synthetic:SyntheticSource"
TAKEN = {
    "binance": "equitysi.binance-market-data",
    "dnse": "equitysi.dnse-market-data",
    "yahoo": YAHOO,
    "tradingview": "equitysi.tradingview-market-data",
}
FREE = 'sends = "Symbols."\nkind = "dataset"\ncontract_revision = 1\nhosts = ["feed.example"]\n'


class SourcePackage(InstalledPackage):
    """A dataset package as ``pip`` leaves it; ``manifest`` is the ``[tool.vth]`` table of the
    ``pyproject.toml`` it ships, or ``None`` for a package that ships none."""

    def __init__(
        self, site: Path, name: str, source_id: str, base: str = "", manifest: str | None = None
    ) -> None:
        super().__init__(site, name, source_id, base or BASE)
        (self.info / "entry_points.txt").write_text(
            f"[{sources.ENTRY_POINT_GROUP}]\n{source_id} = {self.module}:Packaged\n",
            encoding="utf-8",
        )
        if manifest is not None:
            (self.info / "licenses").mkdir()
            self.pyproject.write_text(f"[tool.vth]\n{manifest}", encoding="utf-8")
        self.record()

    @property
    def pyproject(self) -> Path:
        return self.info / "licenses" / "pyproject.toml"

    def record(self) -> None:
        super().record()
        if self.pyproject.is_file():
            digest = hashlib.sha256(self.pyproject.read_bytes()).digest()
            text = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            with (self.info / "RECORD").open("a", encoding="utf-8") as record:
                record.write(f"{self.pyproject.relative_to(self.site)},sha256={text},1\n")

    @property
    def files(self) -> list[Path]:
        return [path for path in super().files if path.is_file()]


@pytest.fixture(autouse=True)
def core(monkeypatch: pytest.MonkeyPatch) -> dict[str, type[FakeVendor]]:
    return in_core(monkeypatch)


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A folder of installed packages; the catalog copy lists ``COMMIT`` for each of them."""
    folder = tmp_path / "site"
    folder.mkdir()
    monkeypatch.syspath_prepend(str(folder))
    monkeypatch.setattr(
        plugin_packages,
        "cached_entry",
        lambda name: SimpleNamespace(
            name=name, folder=None, versions=[SimpleNamespace(commit=COMMIT, folder=None)]
        ),
    )
    yield folder
    monkeypatch.undo()
    discover_sources(refresh=True)


def served(monkeypatch: pytest.MonkeyPatch) -> sources._Sources:
    """``SOURCES`` as a new process builds it from what is installed now."""
    discover_sources(refresh=True)
    listed = sources._Sources(sources._CORE)
    monkeypatch.setattr(sources, "SOURCES", listed)
    return listed


def from_folder(package: InstalledPackage) -> None:
    package.source({"url": "file:///srv/yahoo-market-data", "dir_info": {}})


def test_the_official_package_serves_yahoo(site: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    package = SourcePackage(site, YAHOO, "yahoo")
    listed = served(monkeypatch)
    assert sources.source_problems() == ()
    assert listed["yahoo"].__module__ == package.module
    assert listed["yahoo"] is not sources.CORE_SOURCES["yahoo"]
    assert type(sources.get_source("yahoo")) is listed["yahoo"]
    assert sum(row["id"] == "yahoo" for row in sources.describe_sources()) == 1


def test_the_same_code_from_another_owner_is_refused_by_name(
    site: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    SourcePackage(site, "kimnt93.yahoo-market-data", "yahoo")
    listed = served(monkeypatch)
    [problem] = sources.source_problems()
    assert problem.package == "kimnt93.yahoo-market-data"
    assert "belongs to the plugin equitysi/yahoo-market-data" in problem.error
    assert listed["yahoo"] is sources.CORE_SOURCES["yahoo"]


def other_commit(package: InstalledPackage) -> None:
    package.source({"url": REPOSITORY, "vcs_info": {"vcs": "git", "commit_id": "0" * 40}})


def changed_file(package: InstalledPackage) -> None:
    (package.folder / "part_3.py").write_text("N = 33\n", encoding="utf-8")


def extra_module(package: InstalledPackage) -> None:
    (package.folder / "extra.py").write_text("", encoding="utf-8")


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (from_folder, "not installed from the official plugin repository"),
        (other_commit, "does not list the installed commit"),
        (changed_file, "part_3.py is not the one that was installed"),
        (extra_module, "extra.py beside its modules is not part of it"),
    ],
)
@pytest.mark.parametrize("source_id", sorted(TAKEN))
def test_the_official_name_without_its_proof_is_refused_and_the_core_answers(
    source_id: str,
    change: Callable[[InstalledPackage], None],
    why: str,
    site: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    change(SourcePackage(site, TAKEN[source_id], source_id))
    listed = served(monkeypatch)
    [problem] = sources.source_problems()
    assert problem.package == TAKEN[source_id]
    assert why in problem.error and sources.CORE in problem.error
    assert listed[source_id] is sources.CORE_SOURCES[source_id]


@pytest.mark.parametrize("name", ["equitysi.synthetic", "equitysi.synthetic-market-data", YAHOO])
def test_synthetic_is_never_taken_over(
    name: str, site: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    SourcePackage(site, name, "synthetic")
    listed = served(monkeypatch)
    assert "synthetic" not in MOVED
    [problem] = sources.source_problems()
    assert problem.package == name and "already served by vector-trading (core)" in problem.error
    assert listed["synthetic"] is sources.CORE_SOURCES["synthetic"]


def test_the_official_package_wins_over_another_that_claims_its_id(
    site: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    SourcePackage(site, "aaa.yahoo-market-data", "yahoo")
    package = SourcePackage(site, YAHOO, "yahoo")
    listed = served(monkeypatch)
    assert listed["yahoo"].__module__ == package.module
    assert [p.package for p in sources.source_problems()] == ["aaa.yahoo-market-data"]


@pytest.mark.parametrize(
    ("source_id", "name"), [("okx", "vth-data-okx"), ("vietnam", "vth-data-vietnam-ssi")]
)
def test_a_source_the_core_does_not_have_needs_no_proof_but_its_own_package(
    source_id: str, name: str, site: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from_folder(SourcePackage(site, name, source_id))
    other = SourcePackage(site, f"kimnt93.{source_id}", source_id)
    listed = served(monkeypatch)
    assert listed[source_id].__module__ != other.module
    [problem] = sources.source_problems()
    assert problem.package == other.name and f"plugin {MOVED[source_id]}" in problem.error


def test_a_local_install_serves_an_id_that_left_the_core(
    site: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delitem(sources._CORE, "yahoo")
    package = SourcePackage(site, YAHOO, "yahoo")
    from_folder(package)
    assert served(monkeypatch)["yahoo"].__module__ == package.module


def test_the_message_for_an_id_that_left_the_core_names_its_plugin(
    site: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delitem(sources._CORE, "yahoo")
    served(monkeypatch)
    with pytest.raises(ConfigError) as caught:
        sources.get_source("yahoo")
    plugin = "equitysi/yahoo-market-data"
    assert str(caught.value).startswith(
        f"The data source 'yahoo' is in the plugin '{plugin}'. Run: vth plugins install {plugin}"
    )


# ------------------------------------------------------------------------ who may need a login


def test_the_cores_own_sources_need_no_login() -> None:
    rows = {row["id"]: row["needs_login"] for row in sources.describe_sources()}
    assert {id_: rows[id_] for id_ in sources.CORE_SOURCES} == dict.fromkeys(CORE_IDS, False)
    assert sources.needs_login("no-such-source") is True


@pytest.mark.parametrize(
    ("manifest", "login"),
    [
        (f"{FREE}credentials = []\n", False),
        (FREE, False),
        (f'{FREE}credentials = ["API_KEY"]\n', True),
        (f"{FREE}no_such_key = 1\n", True),
        ('kind = "execution"\ncontract_revision = 1\n', True),
        ("kind = [broken\n", True),
        (None, True),
    ],
    ids=["none", "not-said", "one", "unknown-key", "other-kind", "not-toml", "not-shipped"],
)
@pytest.mark.parametrize(("source_id", "name"), [("okx", "vth-data-okx"), ("yahoo", YAHOO)])
def test_an_installed_source_needs_no_login_only_when_its_manifest_says_so(
    source_id: str,
    name: str,
    manifest: str | None,
    login: bool,
    site: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package = SourcePackage(site, name, source_id, manifest=manifest)
    listed = served(monkeypatch)
    assert listed[source_id].__module__ == package.module
    assert sources.needs_login(source_id) is login
    assert sources.package_of(source_id) == name


def test_a_manifest_that_changed_after_the_install_says_nothing(
    site: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = SourcePackage(
        site, "vth-data-okx", "okx", manifest=f'{FREE}credentials = ["API_KEY"]\n'
    )
    served(monkeypatch)
    package.pyproject.write_text(f"[tool.vth]\n{FREE}credentials = []\n", encoding="utf-8")
    assert sources.needs_login("okx") is True


# ------------------------------------------------------------------ the hosts of a download


@pytest.mark.parametrize(
    ("source_id", "market", "hosts"),
    [
        ("dnse", "hose", (VIETNAM_HOST,)),
        ("yahoo", "global", (HOST,)),
        ("binance", "spot-usdt", (HOST,)),
        ("binance", "perp-usdt", (FUTURES_HOST,)),
        ("tradingview", "global", (HOST,)),
        ("synthetic", "random-walk", ()),
    ],
)
def test_a_source_names_the_hosts_of_a_download(
    source_id: str, market: str, hosts: tuple[str, ...]
) -> None:
    assert sources.download_hosts(source_id, market) == hosts


def test_a_source_that_downloads_from_a_host_it_does_not_name_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Wider(FakeVendor):
        id = "yahoo"

        def download_hosts(self, market_id: str) -> tuple[str, ...]:
            return ("other.example",)

    len(sources.SOURCES)
    monkeypatch.setitem(sources.SOURCES, "yahoo", Wider)
    with pytest.raises(ConfigError, match=r"downloads from other\.example"):
        sources.download_hosts("yahoo", "global")


# -------------------------------------------------------------- the checker and a takeover


def _entry(tmp_path: Path, form: str, place: str) -> Path:
    entry = tmp_path / place
    shutil.copytree(check.FIXTURES / "_base" / form, entry)
    return entry


def _data_entry(tmp_path: Path, manifest: str = "", project: str = "") -> Path:
    entry = _entry(tmp_path, "data", "dataset/kimnt93/demo")
    pyproject = entry / "pyproject.toml"
    text = pyproject.read_text().replace(
        "[project.entry-points", f"{project}\n[project.entry-points", 1
    )
    pyproject.write_text(text + manifest)
    return entry


def test_a_package_without_credentials_that_ships_no_manifest_gets_a_note(tmp_path: Path) -> None:
    report = check.run("dataset", _data_entry(tmp_path, "credentials = []\n"), static=True)
    assert (report.findings, report.exit_code) == ((), 0), report.text()
    [note] = report.notes
    assert "stay on the main" in note and '["LICENSE", "pyproject.toml"]' in note
    assert f"note: {note}\n" in report.text()


@pytest.mark.parametrize(
    ("manifest", "project"),
    [
        ("credentials = []\n", 'license-files = ["LICENSE", "pyproject.toml"]\n'),
        (
            'credentials = []\n\n[tool.setuptools]\nlicense-files = ["pyproject.toml"]\n',
            "",
        ),
        ('credentials = ["API_KEY"]\n', ""),
    ],
    ids=["shipped", "shipped-by-setuptools", "with-a-login"],
)
def test_a_package_that_needs_no_note_gets_none(
    manifest: str, project: str, tmp_path: Path
) -> None:
    report = check.run("dataset", _data_entry(tmp_path, manifest, project), static=True)
    assert (report.findings, report.notes) == ((), ()), report.text()


@pytest.mark.parametrize(
    ("place", "found"),
    [
        ("dataset/equitysi/yahoo-market-data", False),
        ("dataset/equitysi/dnse-market-data", True),
        ("dataset/kimnt93/yahoo-market-data", True),
    ],
)
def test_only_the_plugin_of_a_core_source_is_not_told_to_use_the_core_one(
    place: str, found: bool, tmp_path: Path
) -> None:
    entry = _entry(tmp_path, "data", place)
    module = next(entry.glob("src/vth/*/demo/__init__.py"))
    module.write_text(module.read_text().replace('id = "kimnt93-demo"', 'id = "yahoo"'))
    report = check.run("dataset", entry, static=True, only="hardcode")
    assert ("W-BUILTIN-SOURCE" in report.rules()) is found, report.text()


def test_an_official_profile_with_a_file_of_its_own_is_not_a_built_in_entry(
    tmp_path: Path,
) -> None:
    entry = _entry(tmp_path, "profile", "profile/equitysi/vn-stock-hose")
    subject = check.Subject("profile", entry, check._read(entry), "equitysi", "vn-stock-hose")
    assert check._built_in(subject) is None
    assert check.run("profile", entry, static=True, only="manifest").findings == ()
    (entry / "src" / "profile.yaml").unlink()
    subject.files = check._read(entry)
    assert check._built_in(subject) == "vn_stock_hose"
