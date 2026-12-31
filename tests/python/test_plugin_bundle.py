"""The plugins that come with the Docker image and the desktop app (Spec 37 section 16.6).

The catalog and the repository are the local ones of ``test_plugin_release_install``: git and the
check child are real, pip is the fake of ``test_plugin_versions_python``, here with the SHA-256 of
every file in ``RECORD``, as pip writes it. No request leaves this machine.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import runpy
from importlib import metadata
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_plugin_harness_kind as harness
from test_plugin_datasets import vendor  # noqa: F401
from test_plugin_harness_kind import shelf  # noqa: F401
from test_plugin_manager import ALGO, git_home  # noqa: F401
from test_plugin_release_install import SHAPES, Community, _vth, community  # noqa: F401
from test_plugin_versions_python import EXEC, Pip, World, world  # noqa: F401
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.connectors import install_proof
from vector_trading.errors import ConfigError
from vector_trading.services import plugin_bundle, plugin_profiles
from vector_trading.services import plugin_manager as pm
from vector_trading.services.plugin_bundle import Pinned
from vector_trading.services.settings import Settings, load_settings

ROOT = Path(__file__).resolve().parents[2]
PROFILE = "equitysi/simple-spot"


@pytest.fixture(autouse=True)
def _record_of_this_test(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The bundle record is a file of the test: none until a test writes one."""
    monkeypatch.setattr(
        install_proof, "BUNDLE_FILE", tmp_path / "program" / "vector_trading/bundled_plugins.json"
    )


def _hash(into: Path) -> None:
    """Write the SHA-256 of every file below ``into`` to its ``RECORD``."""
    info = next(into.glob("*.dist-info"))
    lines = []
    for path in sorted(into.rglob("*")):
        if path.is_file() and path.name != "RECORD":
            digest = base64.urlsafe_b64encode(hashlib.sha256(path.read_bytes()).digest())
            text = digest.rstrip(b"=").decode()
            lines.append(f"{path.relative_to(into)},sha256={text},{path.stat().st_size}")
    (info / "RECORD").write_text("\n".join([*lines, f"{info.name}/RECORD,,"]) + "\n")


@pytest.fixture
def shop(community: Community, monkeypatch: pytest.MonkeyPatch) -> Community:  # noqa: F811
    """The catalog lists both releases of every kind, and pip hashes the files it installs."""
    built = Pip.build

    def hashed(self: Pip, requirement: str, into: Path) -> None:
        built(self, requirement, into)
        _hash(into)

    monkeypatch.setattr(Pip, "build", hashed)
    community.publish(
        *((shape, community.rows(shape, "1.0.0", "1.0.1")) for shape in SHAPES.values())
    )
    return community


def _row(shop: Community, plugin: str, version: str = "1.0.1") -> Pinned:
    return Pinned(plugin, version, shop.commits[version])


def _files(out: Path) -> dict[str, str]:
    """``{file: SHA-256}`` of every file under ``out``."""
    return {
        path.relative_to(out).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(out.rglob("*"))
        if path.is_file()
    }


def _program(shop: Community, *rows: Pinned) -> Path:
    """Build ``rows`` into the program of this test: where its bundle record is read."""
    out = install_proof.BUNDLE_FILE.parents[1]
    plugin_bundle.build(rows, out)
    return out


def _home(tmp_path: Path, name: str = "new") -> Settings:
    return load_settings({"VT_HOME": str(tmp_path / name)})


# ---- the rows ----------------------------------------------------------------------------------


def test_the_rows_of_the_repository_are_valid_and_the_core_ships_an_empty_record() -> None:
    assert isinstance(plugin_bundle.read_rows(ROOT / "scripts" / "bundled_plugins.json"), tuple)
    assert json.loads((ROOT / plugin_bundle.RECORD).read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(
    "rows",
    [
        "{}",
        "not json",
        '["equitysi/exec"]',
        '[{"id": "equitysi/exec", "version": "1.0.0"}]',
        '[{"id": "equitysi/exec", "version": "1.0.0", "commit": "main"}]',
        '[{"id": "equitysi/exec", "version": "1.0.0", "commit": "%s", "url": "x"}]' % ("a" * 40),
        json.dumps(
            [
                {"id": "a/b", "version": "1.0.0", "commit": "a" * 40},
                {"id": "a.b", "version": "1.0.1", "commit": "b" * 40},
            ]
        ),
    ],
)
def test_a_row_names_one_plugin_one_version_and_one_commit(tmp_path: Path, rows: str) -> None:
    path = tmp_path / "rows.json"
    path.write_text(rows, encoding="utf-8")
    with pytest.raises(ConfigError, match=re.escape("rows.json")):
        plugin_bundle.read_rows(path)


# ---- the build ---------------------------------------------------------------------------------


def test_a_bundle_holds_each_file_of_a_package_and_a_profile_at_their_commits(
    shop: Community, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    rows = [_row(shop, "equitysi/exec"), _row(shop, PROFILE, "1.0.0")]
    lines = plugin_bundle.build(rows, out)
    assert lines == json.loads((out / plugin_bundle.RECORD).read_text(encoding="utf-8"))
    found = {line["package"]: line for line in lines}
    assert set(found) == {EXEC, PROFILE}
    assert (found[EXEC]["version"], found[EXEC]["commit"]) == ("1.0.1", shop.commits["1.0.1"])
    assert (found[PROFILE]["version"], found[PROFILE]["commit"]) == (
        "1.0.0",
        shop.commits["1.0.0"],
    )
    recorded = {file["name"]: file["sha256"] for line in lines for file in line["files"]}
    on_disk = _files(out)
    left = {name for name in on_disk if name not in recorded}
    assert left == {plugin_bundle.RECORD, "vector_trading_exec-1.0.1.dist-info/RECORD"}
    assert all(on_disk[name] == digest for name, digest in recorded.items())
    assert "vector_trading_exec/__init__.py" in recorded


def test_a_harness_is_included_as_any_package(
    shelf: World,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built = shelf.pip.build

    def hashed(requirement: str, into: Path) -> None:
        built(requirement, into)
        _hash(into)

    monkeypatch.setattr(shelf.pip, "build", hashed)
    commit = json.loads(shelf.raw.index)["entries"][0]["versions"][0]["commit"]
    out = tmp_path / "out"
    (line,) = plugin_bundle.build([Pinned(harness.PLUGIN, "1.0.0", commit)], out)
    assert (line["package"], line["version"], line["commit"]) == (harness.PACKAGE, "1.0.0", commit)
    assert {file["name"]: file["sha256"] for file in line["files"]}.items() <= _files(out).items()
    (entry,) = metadata.distribution(harness.PACKAGE).entry_points
    assert (entry.group, entry.name) == ("vector_trading.harnesses", harness.NAME)


def test_the_record_is_what_the_proof_of_an_install_reads(shop: Community) -> None:
    out = _program(shop, _row(shop, "equitysi/exec"))
    (dist,) = metadata.distributions(name=EXEC, path=[str(out)])
    stated = install_proof._stated(dist)
    assert stated is not None
    assert install_proof._bundle_holds(dist, stated)
    assert install_proof._files(dist, stated)[0] is None
    (out / "vector_trading_exec" / "__init__.py").write_text("changed = True\n", encoding="utf-8")
    assert install_proof._files(dist, stated)[0] is not None


@pytest.mark.parametrize("plugin", ["equitysi/exec", PROFILE])
def test_a_commit_the_catalog_does_not_list_stops_the_build_before_any_install(
    shop: Community, tmp_path: Path, plugin: str
) -> None:
    out = tmp_path / "out"
    good = _row(shop, "equitysi/exec" if plugin == PROFILE else PROFILE)
    # a commit of the repository, but not the one the catalog lists for this version
    wrong = Pinned(plugin, "1.0.1", shop.commits["1.0.0"])
    with pytest.raises(ConfigError, match=f"does not list commit {wrong.commit} for {plugin}"):
        plugin_bundle.build([good, wrong], out)
    assert not out.exists()
    assert shop.site.calls == []


def test_a_version_or_a_plugin_the_catalog_does_not_list_stops_the_build(
    shop: Community, tmp_path: Path
) -> None:
    commit = shop.commits["1.0.1"]
    for row in (Pinned("equitysi/exec", "9.9.9", commit), Pinned("equitysi/none", "1.0.1", commit)):
        with pytest.raises(ConfigError):
            plugin_bundle.build([row], tmp_path / "out")
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("plugin", ["equitysi/demo", "equitysi/majors-1d"])
def test_only_packages_and_profiles_are_included(
    shop: Community, tmp_path: Path, plugin: str
) -> None:
    with pytest.raises(ConfigError, match="which no program includes"):
        plugin_bundle.build([_row(shop, plugin)], tmp_path / "out")


def test_a_failed_install_leaves_no_folder(
    shop: Community, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fails(self: Pip, requirement: str, into: Path) -> None:
        into.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(Pip, "build", fails)
    with pytest.raises((ConfigError, StopIteration)):
        plugin_bundle.build([_row(shop, PROFILE), _row(shop, "equitysi/exec")], tmp_path / "out")
    assert not (tmp_path / "out").exists()
    assert list(tmp_path.glob(".bundle-*")) == []


def test_a_folder_that_holds_something_is_not_written_over(shop: Community, tmp_path: Path) -> None:
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "mine.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(ConfigError, match="not an empty folder"):
        plugin_bundle.build([_row(shop, PROFILE)], tmp_path / "out")
    assert _files(tmp_path / "out").keys() == {"mine.txt"}


def test_without_rows_the_record_is_empty_and_no_catalog_is_read(
    shop: Community, tmp_path: Path
) -> None:
    asked = len(shop.raw.asked)
    assert plugin_bundle.build([], tmp_path / "out") == []
    assert (tmp_path / "out" / plugin_bundle.RECORD).read_text(encoding="utf-8") == "[]\n"
    assert len(shop.raw.asked) == asked


def test_the_script_stops_with_an_error_and_says_why(
    shop: Community,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main = runpy.run_path(str(ROOT / "scripts" / "bundle_plugins.py"))["main"]
    rows = tmp_path / "rows.json"
    row = _row(shop, "equitysi/exec")
    rows.write_text(json.dumps([{**vars(row), "commit": "0" * 40}]), encoding="utf-8")
    assert main([str(tmp_path / "out"), str(rows)]) == 1
    assert "does not list commit" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
    rows.write_text(json.dumps([vars(row)]), encoding="utf-8")
    assert main([str(tmp_path / "out"), str(rows)]) == 0
    assert (tmp_path / "out" / plugin_bundle.RECORD).is_file()


#: A made-up ``dnse-sandbox``: ``@LOT@`` is the lot its connector knows, or an error of its own.
MADE_UP = """
import json
from types import SimpleNamespace
from vector_trading.connectors.errors import ConstraintViolation

class DnseSandbox:
    base_urls = {"SANDBOX": "https://venue.example"}

    def __init__(self, config, http, clock):
        self.http = http

    async def connect(self): ...
    async def auth(self, inputs): ...

    async def submit(self, order):
        if order.qty % (@LOT@):
            raise ConstraintViolation("part of a lot", problems=[])
        body = {"symbol": order.symbol, "quantity": int(order.qty), "price": int(order.limit_price)}
        await self.http.post("/orders", json=body)
"""
STAND_IN = """
import httpx, pytest
API_KEY, API_SECRET, OTP_CODE = "key", "secret", "123456"

class DnseMock:
    clock = None

    def __init__(self, as_seen):
        assert as_seen

    def handler(self, request):
        return httpx.Response(200, json={})
"""


@pytest.mark.parametrize(
    ("lot", "said"),
    [
        ("100", None),
        ("open('vn_stock_hose.yaml')", "FileNotFoundError"),
        ("50", "but these were sent: [('ACB', 100, 25000), ('ACB', 150, 25000)]"),
        ("1000", "ConstraintViolation"),
    ],
    ids=["orders", "reads a file the core lost", "sends part of a lot", "refuses a whole lot"],
)
def test_a_bundle_whose_dnse_sandbox_cannot_order_stops_the_build(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    lot: str,
    said: str | None,
) -> None:
    """The check is a process of its own, on the files in ``OUT`` and the stand-in they hold."""
    out, rows = tmp_path / "out", tmp_path / "rows.json"
    rows.write_text("[]", encoding="utf-8")

    def build(_rows: Any, into: Path, **_options: Any) -> list[dict[str, Any]]:
        package = into / "vth" / "community_equitysi" / "dnse_sandbox"
        (package / "_dnse").mkdir(parents=True)
        (package / "__init__.py").write_text(MADE_UP.replace("@LOT@", lot), encoding="utf-8")
        (package / "_dnse" / "testing.py").write_text(STAND_IN, encoding="utf-8")
        return [{}]

    monkeypatch.setattr(plugin_bundle, "build", build)
    main = runpy.run_path(str(ROOT / "scripts" / "bundle_plugins.py"))["main"]
    assert main([str(out), str(rows)]) == (0 if said is None else 1)
    err = capfd.readouterr().err
    if said is None:
        assert err == ""
    else:
        assert said in err
        assert "the bundled equitysi/dnse-sandbox cannot order" in err


# ---- the first start ---------------------------------------------------------------------------


def test_a_bundled_profile_is_copied_into_a_new_home_once(shop: Community, tmp_path: Path) -> None:
    _program(shop, _row(shop, PROFILE))
    home = _home(tmp_path)
    assert plugin_bundle.first_start(home) == [PROFILE]
    text = (home.profiles_dir / "my_spot.yaml").read_text(encoding="utf-8")
    assert "taker_fee_bps: 1.5" in text
    record = plugin_profiles.record_of(PROFILE)
    assert record is not None
    assert (record["version"], record["commit"]) == ("1.0.1", shop.commits["1.0.1"])
    assert plugin_bundle.first_start(home) == [], "it is there"


def test_a_profile_of_a_person_is_not_overwritten(shop: Community, tmp_path: Path) -> None:
    _program(shop, _row(shop, PROFILE))
    home = _home(tmp_path)
    home.profiles_dir.mkdir(parents=True)
    # under another file name: the id decides
    mine = home.profiles_dir / "of_mine.yaml"
    mine.write_text("market_id: my_spot\nkind: spot\n", encoding="utf-8")
    assert plugin_bundle.first_start(home) == []
    assert _files(home.profiles_dir).keys() == {"of_mine.yaml"}
    assert mine.read_text(encoding="utf-8") == "market_id: my_spot\nkind: spot\n"


def test_a_home_that_was_used_gets_nothing(shop: Community, tmp_path: Path) -> None:
    _program(shop, _row(shop, PROFILE))
    home = _home(tmp_path).ensure()
    home.db_path.write_bytes(b"")
    assert plugin_bundle.first_start(home) == []
    assert _files(home.profiles_dir) == {}


def test_a_profile_file_that_is_not_the_one_of_the_record_is_not_copied(
    shop: Community, tmp_path: Path
) -> None:
    out = _program(shop, _row(shop, PROFILE))
    (out / plugin_bundle.PROFILES / f"{PROFILE}.yaml").write_text("market_id: x\n")
    said: list[str] = []
    home = _home(tmp_path)
    assert plugin_bundle.first_start(home, notice=said.append) == []
    assert not home.profiles_dir.exists() or _files(home.profiles_dir) == {}
    assert len(said) == 1 and "not the one of the bundle record" in said[0]


def test_the_start_uses_the_home_the_run_names(
    shop: Community, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _program(shop, _row(shop, PROFILE))
    monkeypatch.setenv("VT_HOME", str(tmp_path / "variable"))
    plugin_bundle.start(["plugins", "list", "--home", str(tmp_path / "option"), "--json"])
    plugin_bundle.start(["serve"])
    plugin_bundle.start(["chat", "send", "--", "--home", str(tmp_path / "text")])
    for name, there in (("option", True), ("variable", True), ("text", False)):
        assert (tmp_path / name / "profiles" / "my_spot.yaml").is_file() is there, name
    monkeypatch.delenv("VT_HOME")
    monkeypatch.chdir(tmp_path)
    plugin_bundle.start(["plugins", "list"])
    assert not (tmp_path / "profiles").exists(), "a run that names no home copies nothing"


def test_the_core_as_it_is_shipped_copies_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(install_proof, "BUNDLE_FILE", ROOT / plugin_bundle.RECORD)
    monkeypatch.setenv("VT_HOME", str(tmp_path / "home"))
    plugin_bundle.start(["serve"])
    assert not (tmp_path / "home").exists()


# ---- the list ----------------------------------------------------------------------------------


def _item(name: str) -> dict[str, Any]:
    (found,) = [item for item in pm.list_plugins()["items"] if item["name"] == name]
    return found


def test_the_desktop_app_lists_its_plugins_as_included_and_installs_no_other(
    shop: Community, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = _program(shop, _row(shop, "equitysi/exec"), _row(shop, PROFILE))
    plugin_bundle.first_start(shop.settings)
    monkeypatch.setattr(pm, "_install_mode", lambda: "frozen_sidecar")
    monkeypatch.setattr(
        pm,
        "_distribution",
        lambda name: next(metadata.distributions(name=name, path=[str(out)]), None),
    )
    code, document, said = _vth("list")
    assert code == 0, said
    listed = document["data"]
    package, profile = (
        next(item for item in listed["items"] if item["name"] == name) for name in (EXEC, PROFILE)
    )
    assert (package["included"], package["installed"], package["status"]) == (True, True, "ok")
    assert (package["version"], package["provides"]) == ("1.0.1", ["pkgfix-halves"])
    assert (profile["included"], profile["version"]) == (True, "1.0.1")
    assert listed["changes"] == "none"
    text = CliRunner().invoke(app, ["plugins", "list"]).stdout
    rows = [line for line in text.splitlines() if "equitysi.exec" in line or PROFILE in line]
    assert len(rows) == 2 and all("  included" in line for line in rows), text
    others = [i for i in listed["items"] if i["name"] not in (EXEC, PROFILE)]
    assert others == [], "a package that no source holds and that is not installed has no row"
    code, _doc, said = _vth("install", "equitysi/exec", "--version", "1.0.0")
    assert code != 0
    assert "the desktop app's bundled build, which cannot install plugin packages" in " ".join(
        said.split()
    )


def test_included_comes_from_the_bundle_record_and_not_from_the_starter_list(
    shop: Community,
) -> None:
    assert _vth("install", "equitysi/exec")[0] == 0
    assert _item(EXEC)["included"] is False, "installed by a person"
    line = {
        "package": EXEC, "version": "1.0.1", "commit": shop.commits["1.0.1"],
        "files": [{"name": "x.py", "sha256": "0" * 64}],
    }  # fmt: skip
    install_proof.BUNDLE_FILE.parent.mkdir(parents=True)
    for changes, expected in (
        ({}, True),
        ({"version": "1.0.0"}, False),
        ({"commit": shop.commits["1.0.0"]}, False),
        ({"package": "equitysi.other"}, False),
    ):
        install_proof.BUNDLE_FILE.write_text(json.dumps([{**line, **changes}]), encoding="utf-8")
        assert _item(EXEC)["included"] is expected, changes


# ---- the image and the program -------------------------------------------------------------------


def test_the_image_builds_the_bundle_and_starts_with_it() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    _before, _, stage = dockerfile.partition(" AS plugins\n")
    stage, _, final = stage.partition("\nFROM ")
    assert "RUN python scripts/bundle_plugins.py /bundle" in stage
    assert "COPY --from=plugins /bundle/ /usr/local/lib/python3.12/site-packages/" in final
    entry = (ROOT / "docker" / "entrypoint.sh").read_text(encoding="utf-8")
    start = entry.index("python -m vector_trading.services.plugin_bundle")
    assert start < entry.index("vth-seed-examples") < entry.index('exec "$@"')


def test_the_image_and_the_desktop_build_read_the_rows_of_the_repository(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both run ``scripts/bundle_plugins.py`` without a list of their own, and without one the
    script reads ``scripts/bundled_plugins.json``."""
    rows = ROOT / "scripts" / "bundled_plugins.json"
    script = runpy.run_path(str(ROOT / "scripts" / "bundle_plugins.py"))
    assert rows == script["ROWS"]
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    copied = "COPY scripts/bundle_plugins.py scripts/bundled_plugins.json ./scripts/"
    assert dockerfile.index(copied) < dockerfile.index(
        "RUN python scripts/bundle_plugins.py /bundle\n"
    )

    class Ran(Exception):
        pass

    def run(command: list[str], **_options: Any) -> None:
        raise Ran(command)

    build = runpy.run_path(str(ROOT / "apps" / "desktop" / "scripts" / "build_sidecar.py"))
    main = build["main"]
    main.__globals__.update(host_triple=lambda: "x86_64-test", install_pyinstaller=lambda: None)
    main.__globals__["shutil"] = SimpleNamespace(rmtree=lambda *_args, **_options: None)
    monkeypatch.setattr(build["subprocess"], "run", run)
    with pytest.raises(Ran) as ran:
        main()
    assert ran.value.args[0][1:] == [
        str(ROOT / "scripts" / "bundle_plugins.py"),
        str(build["BINARIES"] / "plugins"),
    ]


def test_the_desktop_program_gets_the_bundle_as_plain_files(
    shop: Community, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = runpy.run_path(str(ROOT / "apps" / "desktop" / "scripts" / "build_sidecar.py"))
    out = tmp_path / "out"
    plugin_bundle.build([_row(shop, "equitysi/exec"), _row(shop, PROFILE)], out)
    words = script["bundle_arguments"](out)
    added = [words[n + 1] for n, word in enumerate(words) if word == "--add-data"]
    places = {}
    for pair in added:
        source, _, place = pair.rpartition(script["SEPARATOR"])
        name = Path(source).relative_to(out)
        places[name.as_posix()] = place
        assert place == name.parent.as_posix()
    assert places.keys() == _files(out).keys() - {plugin_bundle.RECORD}
    hidden = {words[n + 1] for n, word in enumerate(words) if word == "--hidden-import"}
    assert hidden and all(name in ALGO for name in hidden), "what the package imports"
    assert not any(name.startswith("vector_trading_exec") for name in hidden)


def test_an_empty_bundle_leaves_the_desktop_program_as_it_is(tmp_path: Path) -> None:
    script = runpy.run_path(str(ROOT / "apps" / "desktop" / "scripts" / "build_sidecar.py"))
    plugin_bundle.build([], tmp_path / "out")
    assert script["bundle_arguments"](tmp_path / "out") == []


def test_the_built_record_replaces_the_empty_one_of_the_core(tmp_path: Path) -> None:
    script = runpy.run_path(str(ROOT / "apps" / "desktop" / "scripts" / "build_sidecar.py"))
    record = tmp_path / plugin_bundle.RECORD
    core = ("/site/vector_trading/bundled_plugins.json", "vector_trading")
    spec = f"datas = [{core!r}, ('/site/a.json', 'data')]\n\na = Analysis(datas)\n"
    seen: list[list[tuple[str, str]]] = []
    exec(script["with_record"](spec, record), {"Analysis": seen.append})  # noqa: S102
    assert seen == [[("/site/a.json", "data"), (str(record), "vector_trading")]]
    with pytest.raises(SystemExit):
        script["with_record"]("no analysis here", record)


@pytest.mark.parametrize("included", [True, False])
def test_the_build_of_the_program_ends_with_a_look_at_its_plugins(
    tmp_path: Path, included: bool
) -> None:
    script = runpy.run_path(str(ROOT / "apps" / "desktop" / "scripts" / "build_sidecar.py"))
    item = {"name": PROFILE, "version": "1.0.1", "included": included}
    program = tmp_path / "vth"
    answer = json.dumps({"data": {"items": [item]}})
    program.write_text(f"#!/bin/sh\necho '{answer}'\n", encoding="utf-8")
    program.chmod(0o755)
    lines = [{"package": PROFILE, "version": "1.0.1"}]
    if included:
        script["check_program"](program, lines)
    else:
        with pytest.raises(SystemExit, match=PROFILE):
            script["check_program"](program, lines)
