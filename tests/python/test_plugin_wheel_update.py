"""PLG-43: ``vth plugins update`` of a package installed from a catalog wheel (Spec 37 sections 3
and 6.1, ``services/plugin_wheel_record.py``).

A fixture catalog (``index.json`` and the wheels of ``kimnt93.demo`` 1.0.0 and 1.1.0) is served
by a fake raw host. pip is real: it stages each wheel (``--target``) and installs it into a
throwaway site folder, so the ``direct_url.json`` the source is read from is pip's own. The
check child is real and sees that folder. ``HOME`` is a throwaway folder. No network.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import shutil
import subprocess
import zipfile
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any

import pytest
from test_plugin_manager import ALGO
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.extensions.contracts import EXECUTION_GROUP
from vector_trading.services import plugin_manager as pm
from vector_trading.services import plugin_packages, plugin_wheel, plugin_wheel_record
from vector_trading.services.plugin_sources import registry
from vector_trading.services.plugin_sources.base import FileTooLarge
from vector_trading.services.plugin_sources.raw_http import Reply
from vector_trading.services.plugin_sources.raw_source import FRESH_SECONDS, RawSource
from vector_trading.services.plugin_wheel import Machine

NAME = "kimnt93.demo"
REPO = "https://github.com/kimnt93/community"
TREE = "vth/community_kimnt93/demo/"
STAMP = "2026-12-15T09:30:00Z"


def _record_line(name: str, data: bytes) -> str:
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    return f"{name},sha256={digest},{len(data)}"


def make_wheel(version: str) -> bytes:
    """A pure wheel of ``kimnt93.demo`` ``version`` whose module is a real execution algorithm."""
    info = f"kimnt93_demo-{version}.dist-info/"
    code = ALGO.format(revision="EXEC_CONTRACT_REVISION").replace("pkgfix-halves", "kimnt93-halves")
    files: dict[str, bytes] = {
        f"{TREE}__init__.py": f'{code}\nVERSION = "{version}"\n'.encode(),
        f"{info}METADATA": f"Metadata-Version: 2.1\nName: {NAME}\nVersion: {version}\n".encode(),
        f"{info}WHEEL": b"Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{info}entry_points.txt": (
            f"[{EXECUTION_GROUP}]\nkimnt93-halves = vth.community_kimnt93.demo:Halves\n"
        ).encode(),
    }
    record = [_record_line(name, data) for name, data in sorted(files.items())]
    files[f"{info}RECORD"] = ("\n".join([*record, f"{info}RECORD,,"]) + "\n").encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in files.items():
            archive.writestr(zipfile.ZipInfo(name, (2026, 12, 15, 0, 0, 0)), data)
    return out.getvalue()


def _file(version: str) -> str:
    return f"wheels/{NAME}/{version}/kimnt93_demo-{version}-py3-none-any.whl"


class FakeRaw:
    """The raw host of the fixture repository: ``index.json`` and the wheels."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.wheels: list[str] = []

    def get(self, path: str, *, etag: str | None, limit: int, timeout: float = 10.0) -> Reply:
        body = self.files.get(path.removeprefix("/kimnt93/community/main/"))
        if body is None:
            return Reply(404, None, b"")
        if path.endswith(".whl"):
            self.wheels.append(path)
        if len(body) > limit:
            raise FileTooLarge(f"larger than {limit} bytes")
        return Reply(200, None, body)

    def release(self, *versions: str) -> None:
        """Publish ``versions`` (the last is ``latest``): each a wheel and a catalog line."""
        wheels = []
        for version in versions:
            data = make_wheel(version)
            self.files[_file(version)] = data
            sha = hashlib.sha256(data).hexdigest()
            wheels.append({"file": _file(version), "platform": "any", "sha256": sha,
                           "bytes": len(data)})  # fmt: skip
        line = {
            "name": NAME, "title": "Demo", "kind": "execution", "folder": f"execution/{NAME}",
            "owner": "kimnt93", "slug": "demo", "latest": versions[-1],
            "versions": [{"version": v, "commit": str(n) * 40, "yanked": False}
                         for n, v in enumerate(versions, 1)],
            "wheels": wheels,
        }  # fmt: skip
        index = {"schema": "vth.plugin.catalog.v1", "revision": len(versions),
                 "generated_at": STAMP, "plugins": [line]}  # fmt: skip
        self.files["index.json"] = json.dumps(index).encode()


@dataclass
class World:
    raw: FakeRaw
    source: RawSource
    site: Path
    home: Path
    installs: list[list[str]]
    clock: list[float]

    def publish(self, *versions: str) -> None:
        """Release ``versions``; ten minutes later vth reads the catalog again (``list`` reads
        only that copy)."""
        self.raw.release(*versions)
        self.clock[0] += FRESH_SECONDS + 1
        self.source.catalog()

    def installed(self) -> metadata.Distribution | None:
        found = list(metadata.distributions(path=[str(self.site)], name=NAME))
        return found[0] if found else None


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    site = tmp_path / "site"
    site.mkdir()
    raw = FakeRaw()
    clock = [1_000_000.0]
    source = RawSource("github", REPO, cache=tmp_path / "cache", http=raw, clock=lambda: clock[0])
    state = World(raw, source, site, home, [], clock)
    real = pm._run

    def run(
        argv: list[str], *, timeout: float, cwd: Path | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:  # fmt: skip
        env = dict(extra_env or {})
        if argv[1] == "-P":  # the real check child, which sees the site folder
            inherited = env.get("PYTHONPATH") or os.environ.get("PYTHONPATH")
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [inherited, str(site)]))
        elif argv[1:4] == ["-m", "pip", "install"] and "--target" not in argv:
            state.installs.append(argv)
            for entry in [site / "vth", *site.glob("kimnt93_demo-*.dist-info")]:
                shutil.rmtree(entry, ignore_errors=True)
            argv = [a for a in argv if a != "--force-reinstall"]
            argv = [*argv[:-1], "--target", str(site), argv[-1]]
        return real(argv, timeout=timeout, cwd=cwd, extra_env=env)

    monkeypatch.setattr(pm, "_run", run)
    monkeypatch.setattr(pm, "_install_mode", lambda: "pip_wheel")
    monkeypatch.setattr(
        pm, "_distribution", lambda name: state.installed() if name == NAME else None
    )
    monkeypatch.setattr(
        pm, "_distributions", lambda: list(metadata.distributions(path=[str(site)]))
    )
    monkeypatch.setattr(registry, "sources", lambda: (source,))
    monkeypatch.setattr(plugin_wheel, "this_machine", lambda: Machine("linux", "x86_64", (2, 35)))
    return state


def _say(_line: str) -> None:
    return None


def _progress(*_args: Any, **_kwargs: Any) -> None:
    return None


def _item() -> dict[str, Any]:
    return next(i for i in pm.list_plugins()["items"] if i["name"] == NAME)


def _records(world: World) -> list[dict[str, Any]]:
    text = plugin_wheel_record.record_path().read_text()
    return [json.loads(line) for line in text.splitlines()]


def _install(version: str) -> dict[str, Any]:
    return plugin_packages.install_from_catalog(NAME, version, notice=_say, progress=_progress)


def _update(**kw: Any) -> dict[str, Any]:
    return plugin_packages.update_package(
        NAME, version=kw.pop("version", None), commit=kw.pop("commit", None), notice=_say,
        progress=_progress,
    )  # fmt: skip


def test_update_replaces_a_wheel_install_and_keeps_the_old_audit_line(world: World) -> None:
    world.publish("1.0.0")
    done = _install("1.0.0")
    assert done["status"] == "changed", done["error"]
    assert done["after"] == {"version": "1.0.0", "commit": None}
    direct = json.loads(world.installed().read_text("direct_url.json"))  # type: ignore[union-attr]
    assert direct["url"].startswith("file://") and "archive_info" in direct  # pip's own record
    item = _item()
    assert (item["version"], item["status"]) == ("1.0.0", "ok")
    first = make_wheel("1.0.0")
    assert item["source"] == {
        "kind": "wheel", "id": NAME, "name": NAME, "version": "1.0.0", "source": "github",
        "repo": REPO, "file": _file("1.0.0"), "sha256": hashlib.sha256(first).hexdigest(),
    }  # fmt: skip
    assert item["update_available"] is False

    world.publish("1.0.0", "1.1.0")
    assert _item()["update_available"] is True
    updated = _update()
    assert updated["status"] == "changed", updated
    assert (updated["before"]["version"], updated["after"]["version"]) == ("1.0.0", "1.1.0")
    assert world.raw.wheels[-1].endswith(_file("1.1.0"))
    assert len(world.installs) == 2
    item = _item()
    assert (item["version"], item["source"]["version"], item["source"]["file"]) == (
        "1.1.0", "1.1.0", _file("1.1.0"),
    )  # fmt: skip
    assert item["update_available"] is False
    lines = _records(world)
    assert [(line["version"], line["file"]) for line in lines] == [
        ("1.0.0", _file("1.0.0")), ("1.1.0", _file("1.1.0")),
    ]  # fmt: skip
    assert lines[0]["sha256"] == hashlib.sha256(first).hexdigest()
    assert {line["env"] for line in lines} == {plugin_wheel_record._env()}

    again = _update()
    assert again["status"] == "unchanged" and len(world.installs) == 2


def test_an_update_of_a_wheel_still_checks_size_and_sha256(world: World) -> None:
    world.publish("1.0.0")
    _install("1.0.0")
    world.publish("1.0.0", "1.1.0")
    good = make_wheel("1.1.0")
    world.raw.files[_file("1.1.0")] = good + b"\0"
    with pytest.raises(FileTooLarge):
        _update()
    world.raw.files[_file("1.1.0")] = good[:-1] + bytes([good[-1] ^ 1])
    with pytest.raises(ConfigError, match=r"differs from the catalog \(sha256\)"):
        _update()
    assert world.installed().version == "1.0.0"  # type: ignore[union-attr]
    assert [line["version"] for line in _records(world)] == ["1.0.0"]


def test_a_wheel_install_without_a_record_line_still_lists_as_other(world: World) -> None:
    world.publish("1.0.0")
    _install("1.0.0")
    plugin_wheel_record.record_path().unlink()  # as installed before the record existed
    item = _item()
    assert item["installed"] and item["status"] == "ok" and item["version"] == "1.0.0"
    assert item["source"]["kind"] == "other"
    assert item["source"]["url"].startswith("file://")
    assert item["update_available"] is False
    with pytest.raises(ConfigError, match="installed by hand or from a package index"):
        _update()


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "git"},
        {"env": "0" * 16},
        {"sha256": "f" * 64},
        {"repo": "http://github.com/kimnt93/community"},
        {"file": "wheels/kimnt93.demo/1.0.0/../x.whl"},
        {"version": None},
    ],
)
def test_a_record_line_that_does_not_match_or_breaks_a_rule_is_ignored(
    world: World, change: dict[str, Any]
) -> None:
    world.publish("1.0.0")
    _install("1.0.0")
    path = plugin_wheel_record.record_path()
    (line,) = _records(world)
    path.write_text("not json\n" + json.dumps({**line, **change}) + "\n")
    assert _item()["source"]["kind"] == "other"


def test_a_rotated_record_is_still_read(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.publish("1.0.0")
    _install("1.0.0")
    monkeypatch.setattr(plugin_wheel_record, "MAX_BYTES", 1)
    plugin_wheel_record.write_record({**_records(world)[0], "id": "kimnt93.other"})
    path = plugin_wheel_record.record_path()
    assert path.with_name(path.name + ".1").is_file()
    assert _item()["source"]["kind"] == "wheel"


def test_a_wheel_source_refuses_commit_and_an_unknown_repository(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.publish("1.0.0")
    _install("1.0.0")
    with pytest.raises(ConfigError, match="a wheel has no commit"):
        _update(commit="a" * 40)
    other = RawSource("other", "https://github.com/x/y", cache=world.home / "c", http=world.raw)
    monkeypatch.setattr(registry, "sources", lambda: (other,))
    with pytest.raises(ConfigError, match="no shipped source reads it now"):
        _update()


def test_make_record_refuses_a_bad_field_before_pip_runs() -> None:
    with pytest.raises(ConfigError, match="cannot record the wheel install"):
        plugin_wheel_record.make_record(
            package_id=NAME, version="1.0.0", source="github", repo=REPO,
            file="wheels/kimnt93.other/1.0.0/x.whl", sha256="a" * 64,
        )  # fmt: skip


def test_the_cli_list_shows_the_wheel_source(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.publish("1.0.0")
    monkeypatch.setattr(runner, "_typed_local", lambda _names: True)
    done = CliRunner().invoke(app, ["plugins", "install", NAME, "--version", "1.0.0"])
    assert done.exit_code == 0, done.output
    text = CliRunner().invoke(app, ["plugins", "list"]).output
    assert f"wheel {REPO} kimnt93_demo-1.0.0-py3-none-any.whl" in text
