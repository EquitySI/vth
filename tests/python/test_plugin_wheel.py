"""Native packages (PLG-36): the prebuilt-wheel install path (``services/plugin_wheel.py``,
``RawSource.fetch_wheel``) and the native steps of the community checker
(``extensions/check_native.py``).

The install path is run with a fake raw host and real pip: ``pip install --no-deps --no-index
--target`` unpacks the wheel into a stage, the stage rule and the check child run for real, and
only the final install into this Python is faked at the process seam. The native checks build tiny
Rust and C++ projects with the toolchains of this machine, offline. No network.
"""

from __future__ import annotations

import base64
import hashlib
import io
import shutil
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_plugin_manager import ALGO

from vector_trading.errors import ConfigError
from vector_trading.extensions import check, check_native
from vector_trading.extensions.catalog import CatalogEntry, CatalogVersion
from vector_trading.extensions.contracts import EXECUTION_GROUP, WHEEL_MAX_BYTES
from vector_trading.extensions.entry import Wheel
from vector_trading.services import plugin_manager as pm
from vector_trading.services import plugin_packages, plugin_pins, plugin_wheel
from vector_trading.services.plugin_sources.base import FileMissing, FileTooLarge
from vector_trading.services.plugin_sources.raw_http import WHEEL_BYTES, Reply
from vector_trading.services.plugin_sources.raw_source import RawSource
from vector_trading.services.plugin_wheel import Machine

NAME = "kimnt93.demo"
TREE = "vth/community_kimnt93/demo/"
INFO = "kimnt93_demo-1.0.0.dist-info/"
COMMIT = "1" * 40
LINUX = Machine("linux", "x86_64", glibc=(2, 35))


# ---------------------------------------------------------------------- building wheels


def _record_line(name: str, data: bytes) -> str:
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    return f"{name},sha256={digest},{len(data)}"


def make_wheel(
    *, extra: dict[str, bytes] | None = None, drop: tuple[str, ...] = (), tag: str = "py3-none-any"
) -> bytes:
    """A wheel of ``kimnt93.demo`` 1.0.0 whose module is a real execution algorithm."""
    code = ALGO.format(revision="EXEC_CONTRACT_REVISION").replace("pkgfix-halves", "kimnt93-halves")
    files: dict[str, bytes] = {
        f"{TREE}__init__.py": f'{code}\nVERSION = "1.0.0"\n'.encode(),
        f"{TREE}_native.abi3.so": b"\x7fELF compiled code",
        f"{INFO}METADATA": f"Metadata-Version: 2.1\nName: {NAME}\nVersion: 1.0.0\n".encode(),
        f"{INFO}WHEEL": (
            f"Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: false\nTag: {tag}\n"
        ).encode(),
        f"{INFO}entry_points.txt": (
            f"[{EXECUTION_GROUP}]\nkimnt93-halves = vth.community_kimnt93.demo:Halves\n"
        ).encode(),
    }
    files.update(extra or {})
    for name in drop:
        files.pop(name, None)
    record = [_record_line(name, data) for name, data in sorted(files.items())]
    files[f"{INFO}RECORD"] = ("\n".join([*record, f"{INFO}RECORD,,"]) + "\n").encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return out.getvalue()


def wheel_line(data: bytes, platform: str = "any", tag: str = "py3-none-any") -> Wheel:
    file = f"wheels/{NAME}/1.0.0/kimnt93_demo-1.0.0-{tag}.whl"
    return Wheel(file, platform, hashlib.sha256(data).hexdigest(), len(data))


def entry_of(*wheels: Wheel) -> CatalogEntry:
    return CatalogEntry(
        NAME, "Demo", "execution", f"execution/{NAME}", "1.0.0",
        (CatalogVersion("1.0.0", None, COMMIT, False),), owner="kimnt93", slug="demo",
        wheels=wheels,
    )  # fmt: skip


class FakeRaw:
    """The raw host: serves ``files`` by request path and records each request."""

    def __init__(self, files: dict[str, bytes] | None = None) -> None:
        self.files = files or {}
        self.requests: list[tuple[str, int]] = []

    def get(self, path: str, *, etag: str | None, limit: int, timeout: float = 10.0) -> Reply:
        self.requests.append((path, limit))
        body = self.files.get(path)
        if body is None:
            return Reply(404, None, b"")
        if len(body) > limit:
            raise FileTooLarge(f"larger than {limit} bytes")
        return Reply(200, None, body)


def source_with(data: bytes, wheel: Wheel, tmp_path: Path) -> tuple[RawSource, FakeRaw]:
    raw = FakeRaw({f"/kimnt93/community/main/{wheel.file}": data})
    url = "https://github.com/kimnt93/community"
    return RawSource("github", url, cache=tmp_path / "cache", http=raw), raw


# ---------------------------------------------------------------------- the install path


@pytest.fixture
def seam(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Real pip for the stage; the install into this Python and the check of the result are
    recorded and faked, so the test environment never changes."""
    calls: list[list[str]] = []
    real_pip, real_check = pm._pip, pm._check

    def pip(argv: list[str], step: str, **kw: Any) -> None:
        calls.append(argv)
        if step == "stage":
            real_pip(argv, step, **kw)

    def check_(only: str | None, stage: Path | None = None, group: str | None = None) -> Any:
        if stage is not None:
            return real_check(only, stage, group)
        return {only: {"status": "ok", "version": "1.0.0", "commit": None, "error": None}}

    monkeypatch.setattr(pm, "_pip", pip)
    monkeypatch.setattr(pm, "_check", check_)
    monkeypatch.setattr(plugin_wheel, "this_machine", lambda: LINUX)
    return calls


def _install(source: RawSource, entry: CatalogEntry, dry_run: bool = False) -> dict[str, Any]:
    spec = pm._folder_spec(NAME, f"execution/{NAME}")
    return plugin_wheel.install_wheel(
        "install", spec, None, source=source, entry=entry, chosen=entry.versions[0],
        dry_run=dry_run, notice=lambda _t: None, progress=lambda *_a: None,
    )  # fmt: skip


def test_a_verified_wheel_is_staged_checked_and_installed_with_no_build(
    seam: list[list[str]], tmp_path: Path
) -> None:
    data = make_wheel()
    wheel = wheel_line(data)
    source, raw = source_with(data, wheel, tmp_path)
    result = _install(source, entry_of(wheel))
    assert result["status"] == "changed", result
    assert result["after"] == {"version": "1.0.0", "commit": None}
    assert raw.requests == [(f"/kimnt93/community/main/{wheel.file}", len(data))]
    stage, install = seam
    for argv in (stage, install):
        assert argv[:4] == [sys.executable, "-m", "pip", "install"]
        assert {"--no-deps", "--no-index"} <= set(argv)
        assert argv[-1].endswith("/kimnt93_demo-1.0.0-py3-none-any.whl")
    assert "--target" in stage and "--force-reinstall" in install


def test_a_dry_run_names_the_wheel_and_downloads_nothing(
    seam: list[list[str]], tmp_path: Path
) -> None:
    data = make_wheel()
    wheel = wheel_line(data)
    source, raw = source_with(data, wheel, tmp_path)
    result = _install(source, entry_of(wheel), dry_run=True)
    assert result["status"] == "dry_run"
    assert raw.requests == [] and seam == []


def _refused(data: bytes, wheel: Wheel, tmp_path: Path, seam: list[list[str]]) -> str:
    source, _raw = source_with(data, wheel, tmp_path)
    with pytest.raises(ConfigError) as caught:
        _install(source, entry_of(wheel))
    assert seam == []  # pip never ran
    return str(caught.value)


def test_case_a_wheel_with_an_extra_top_level_folder_is_refused_before_pip(
    seam: list[list[str]], tmp_path: Path
) -> None:
    data = make_wheel(extra={"evil/__init__.py": b"import os\n"})
    source, _raw = source_with(data, wheel_line(data), tmp_path)
    result = _install(source, entry_of(wheel_line(data)))
    assert result["status"] == "check_failed"
    assert "extra top-level folder or file evil" in result["error"]
    assert seam == []


def test_case_a_platform_without_a_wheel_is_refused_with_the_message(
    seam: list[list[str]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = make_wheel(tag="cp311-abi3-manylinux_2_28_x86_64")
    wheel = wheel_line(data, "manylinux_2_28_x86_64", "cp311-abi3-manylinux_2_28_x86_64")
    monkeypatch.setattr(plugin_wheel, "this_machine", lambda: Machine("macos", "aarch64"))
    source, raw = source_with(data, wheel, tmp_path)
    with pytest.raises(ConfigError, match=r"^no prebuilt wheel for macos_arm64: kimnt93/demo "
                       r"1\.0\.0 has wheels for manylinux_2_28_x86_64\. vth never builds"):  # fmt: skip
        _install(source, entry_of(wheel))
    assert raw.requests == [] and seam == []


def test_case_a_sha256_mismatch_is_refused(seam: list[list[str]], tmp_path: Path) -> None:
    data = make_wheel()
    wheel = wheel_line(data)
    swapped = Wheel(wheel.file, wheel.platform, "0" * 64, wheel.bytes)
    assert "differs from the catalog (sha256)" in _refused(data, swapped, tmp_path, seam)
    short = Wheel(wheel.file, wheel.platform, wheel.sha256, wheel.bytes + 1)
    assert f"has {len(data)} bytes, not the {len(data) + 1}" in _refused(
        data, short, tmp_path, seam
    )


def test_case_a_wheel_over_15_mb_is_refused(seam: list[list[str]], tmp_path: Path) -> None:
    big = Wheel(f"wheels/{NAME}/1.0.0/kimnt93_demo-1.0.0-py3-none-any.whl", "any", "a" * 64,
                WHEEL_MAX_BYTES + 1)  # fmt: skip
    source, raw = source_with(b"x", big, tmp_path)
    with pytest.raises(ConfigError, match="is larger than 15000000 bytes"):
        _install(source, entry_of(big))
    assert raw.requests == [] and seam == []
    with pytest.raises(ConfigError, match="is larger than 15000000 bytes"):
        plugin_wheel.verify_wheel(big, b"\0" * (WHEEL_MAX_BYTES + 1))
    assert WHEEL_BYTES == WHEEL_MAX_BYTES


def test_a_host_that_serves_more_than_the_listed_size_is_cut_off(tmp_path: Path) -> None:
    data = make_wheel()
    wheel = wheel_line(data)
    source, raw = source_with(data + b"more", wheel, tmp_path)
    with pytest.raises(FileTooLarge):
        source.fetch_wheel(wheel.file, sha256=wheel.sha256, size=wheel.bytes)
    with pytest.raises(FileMissing):
        source.fetch_wheel(wheel.file.replace("1.0.0-", "2.0.0-"), sha256="a" * 64, size=9)
    with pytest.raises(ConfigError, match="is not a wheel of the repository"):
        source.fetch_wheel("index.json", sha256="a" * 64, size=9)
    assert [limit for _p, limit in raw.requests] == [len(data), 9]


# ---------------------------------------------------------------------- the stage rule on a wheel


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"extra": {"evil/x.py": b""}}, "extra top-level folder or file evil"),
        ({"extra": {"kimnt93_demo-1.0.0.data/scripts/x": b""}}, "kimnt93_demo-1.0.0.data"),
        ({"extra": {"vth/__init__.py": b""}}, "holds vth/__init__.py, outside"),
        ({"extra": {"vth/community_kimnt93/__init__.py": b""}}, "no __init__.py above it"),
        ({"extra": {"vth/community_other/demo/x.py": b""}}, "outside vth/community_kimnt93/demo/"),
        ({"extra": {"vector_trading/x.py": b""}}, "extra top-level folder or file vector_trading"),
        ({"extra": {f"{TREE}../../../x.py": b""}}, "unsafe or repeated path"),
        ({"extra": {"/etc/x": b""}}, "unsafe or repeated path"),
        ({"drop": (f"{INFO}METADATA",)}, "has no kimnt93_demo-1.0.0.dist-info/ with METADATA"),
        ({"drop": (f"{TREE}__init__.py", f"{TREE}_native.abi3.so")}, "nothing under"),
        ({}, None),
    ],
)
def test_the_stage_rule_reads_the_file_list(change: dict[str, Any], message: str | None) -> None:
    found = plugin_wheel.wheel_problem(
        make_wheel(**change), name=NAME, version="1.0.0", package="vth.community_kimnt93.demo"
    )
    assert (found is None) if message is None else (message in str(found)), found


def test_a_link_or_a_non_zip_is_refused() -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        link = zipfile.ZipInfo(f"{TREE}x")
        link.external_attr = 0o120777 << 16
        archive.writestr(link, "/etc/passwd")
    found = plugin_wheel.wheel_problem(out.getvalue(), name=NAME, version="1.0.0",
                                       package="vth.community_kimnt93.demo")  # fmt: skip
    assert "unsafe or repeated path" in str(found)
    assert plugin_wheel.wheel_problem(b"nope", name=NAME, version="1.0.0", package="vth.x.y") == (
        "the wheel is not a zip archive"
    )


# ---------------------------------------------------------------------- platforms and tags


@pytest.mark.parametrize(
    ("machine", "tag", "runs"),
    [
        (LINUX, "manylinux_2_28_x86_64", True),
        (LINUX, "manylinux2014_x86_64", True),
        (LINUX, "manylinux_2_39_x86_64", False),
        (LINUX, "manylinux_2_28_aarch64", False),
        (LINUX, "musllinux_1_2_x86_64", False),
        (Machine("linux", "x86_64"), "musllinux_1_2_x86_64", True),
        (Machine("linux", "aarch64", glibc=(2, 28)), "manylinux_2_28_aarch64", True),
        (Machine("macos", "aarch64", macos=(14, 0)), "macosx_11_0_arm64", True),
        (Machine("macos", "aarch64", macos=(14, 0)), "macosx_10_12_universal2", True),
        (Machine("macos", "x86_64", macos=(14, 0)), "macosx_11_0_arm64", False),
        (Machine("windows", "x86_64"), "win_amd64", True),
        (Machine("windows", "aarch64"), "win_amd64", False),
        (Machine("freebsd14", "x86_64"), "manylinux_2_28_x86_64", False),
        (Machine("freebsd14", "x86_64"), "any", True),
    ],
)
def test_a_platform_tag_runs_where_pip_would_take_it(
    machine: Machine, tag: str, runs: bool
) -> None:
    assert machine.runs(tag) is runs


def test_the_machine_labels_and_this_machine() -> None:
    assert [m.label for m in (LINUX, Machine("macos", "aarch64"), Machine("windows", "aarch64"))] == [
        "linux_x86_64", "macos_arm64", "windows_arm64",
    ]  # fmt: skip
    here = plugin_wheel.this_machine()
    assert here.system in ("linux", "macos", "windows") or here.system == sys.platform


def test_the_file_name_must_name_the_package_version_platform_and_a_python_tag_that_runs() -> None:
    minor = sys.version_info[1]
    good = Wheel(f"wheels/{NAME}/1.0.0/kimnt93_demo-1.0.0-cp311-abi3-manylinux_2_28_x86_64.whl",
                 "manylinux_2_28_x86_64", "a" * 64, 9)  # fmt: skip
    assert plugin_wheel._file_name(good, NAME, "1.0.0").startswith("kimnt93_demo-1.0.0-")
    for file, platform in (
        ("other-1.0.0-py3-none-any.whl", "any"),
        ("kimnt93_demo-2.0.0-py3-none-any.whl", "any"),
        ("kimnt93_demo-1.0.0-py3-none-any.whl", "win_amd64"),
    ):
        bad = Wheel(f"wheels/{NAME}/1.0.0/{file}", platform, "a" * 64, 9)
        with pytest.raises(ConfigError, match=r"is not a wheel of kimnt93\.demo 1\.0\.0"):
            plugin_wheel._file_name(bad, NAME, "1.0.0")
    later = f"cp3{minor + 1}-cp3{minor + 1}"
    old = Wheel(f"wheels/{NAME}/1.0.0/kimnt93_demo-1.0.0-{later}-win_amd64.whl", "win_amd64",
                "a" * 64, 9)  # fmt: skip
    with pytest.raises(ConfigError, match="which Python 3"):
        plugin_wheel._file_name(old, NAME, "1.0.0")


# ---------------------------------------------------------------------- the catalog install


def test_a_catalog_version_with_wheels_takes_the_wheel_path_and_one_without_the_git_build(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    taken: list[str] = []
    monkeypatch.setattr(pm, "_refuse_frozen", lambda: "pip_wheel")
    monkeypatch.setattr(plugin_pins, "pinned", lambda *_a: None)
    monkeypatch.setattr(plugin_wheel, "install_wheel", lambda *a, **k: taken.append("wheel") or {
        "status": "dry_run"})  # fmt: skip
    monkeypatch.setattr(pm, "_build", lambda *a, **k: taken.append("git") or {"status": "dry_run"})
    data = make_wheel()
    source = SimpleNamespace(id="github", url="https://github.com/kimnt93/community")
    for entry in (entry_of(wheel_line(data)), entry_of()):
        package = SimpleNamespace(
            entry=entry, source=source, catalog=SimpleNamespace(offline=False)
        )
        plugin_packages.install_package(
            package, entry.versions[0], dry_run=True, notice=lambda _t: None,  # type: ignore[arg-type]
            progress=lambda *_a: None,
        )  # fmt: skip
    assert taken == ["wheel", "git"]


# ---------------------------------------------------------------------- the native checks


def _entry(tmp_path: Path, type_: str, files: dict[str, str]) -> Path:
    entry = tmp_path / check._FIXTURE_ENTRY[type_]
    shutil.copytree(check.FIXTURES / "_base" / type_, entry)
    for name, text in files.items():
        (entry / name).parent.mkdir(parents=True, exist_ok=True)
        (entry / name).write_text(text)
    return entry


CRATE = {
    "native/Cargo.toml": '[package]\nname = "demo-native"\nversion = "0.1.0"\nedition = "2021"\n'
    "publish = false\n\n[workspace]\n",
    "native/Cargo.lock": 'version = 4\n\n[[package]]\nname = "demo-native"\nversion = "0.1.0"\n',
    "native/src/lib.rs": "pub fn total(values: &[i64]) -> i64 {\n    values.iter().sum()\n}\n",
}


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({"native/Cargo.toml": CRATE["native/Cargo.toml"] + "\n[dependencies]\nx = { registry = "
          "\"mine\", version = \"1\" }\n"}, "comes from a registry other than crates.io"),
        ({"native/Cargo.toml": CRATE["native/Cargo.toml"] + "\n[build-dependencies]\nx = { path = "
          "\"../../x\" }\n"}, "is a path outside the entry"),
        ({"native/Cargo.toml": CRATE["native/Cargo.toml"] + "\n[patch.crates-io]\nx = { path = "
          "\"x\" }\n"}, "has a [patch] section"),
        ({"native/.cargo/config.toml": "[net]\noffline = true\n"}, "is a cargo config"),
        ({"native/Cargo.lock": CRATE["native/Cargo.lock"] + "\n[[package]]\nname = \"x\"\nversion ="
          " \"1.0.0\"\nsource = \"git+ssh://git.example/x\"\n"}, "locks x from git+ssh"),
    ],
)  # fmt: skip
def test_nat_deps_refuses_every_source_but_crates_io(
    tmp_path: Path, files: dict[str, str], message: str
) -> None:
    report = check.run("execution", _entry(tmp_path, "execution", {**CRATE, **files}), static=True)
    assert report.rules() == {"NAT-DEPS"} and message in report.text(), report.text()


def test_hc_native_net_passes_a_broker_with_hosts_and_fails_c_sockets_elsewhere(
    tmp_path: Path,
) -> None:
    code = {
        "native/net.cpp": "#include <sys/socket.h>\nint open_feed() { return socket(2, 1, 0); }\n"
    }
    report = check.run("execution", _entry(tmp_path / "a", "execution", code), static=True)
    assert report.rules() == {"HC-NATIVE-NET"}, report.text()
    report = check.run("broker", _entry(tmp_path / "b", "broker", code), static=True)
    assert "HC-NATIVE-NET" not in report.rules(), report.text()


def test_hc_buildnet_reads_cmake_and_build_dependencies(tmp_path: Path) -> None:
    files = {
        "native/CMakeLists.txt": "cmake_minimum_required(VERSION 3.20)\nproject(d CXX)\n"
        "include(FetchContent)\n",
        "native/Cargo.toml": CRATE["native/Cargo.toml"] + '\n[build-dependencies]\nureq = "2"\n',
    }
    report = check.run("execution", _entry(tmp_path, "execution", {**CRATE, **files}), static=True)
    assert report.rules() == {"HC-BUILDNET"}, report.text()
    assert "uses FetchContent" in report.text() and "ureq is a network crate" in report.text()


def _tool(name: str) -> bool:
    return check_native._tool(name) is not None


@pytest.mark.skipif(not _tool("cargo"), reason="cargo is not installed")
def test_nat_build_runs_cargo_test_and_static_mode_builds_nothing(tmp_path: Path) -> None:
    failing = CRATE["native/src/lib.rs"] + (
        "\n#[cfg(test)]\nmod tests {\n    #[test]\n    fn adds() {\n"
        "        assert_eq!(super::total(&[1, 2]), 4);\n    }\n}\n"
    )
    entry = _entry(tmp_path, "execution", {**CRATE, "native/src/lib.rs": failing})
    report = check.run("execution", entry)
    assert report.rules() == {"NAT-BUILD"} and "cargo test exited" in report.text()
    assert check.run("execution", entry, static=True).findings == ()
    assert not (entry / "native" / "target").exists()


CMAKE = (
    "cmake_minimum_required(VERSION 3.20)\nproject(demo_native CXX)\nenable_testing()\n"
    "add_executable(total_test total_test.cpp)\nadd_test(NAME total COMMAND total_test)\n"
)


@pytest.mark.skipif(not (_tool("cmake") and _tool("ctest")), reason="cmake is not installed")
@pytest.mark.parametrize(("result", "rules"), [("0", set()), ("1", {"NAT-BUILD"})])
def test_nat_build_runs_the_cmake_build_and_ctest(
    tmp_path: Path, result: str, rules: set[str]
) -> None:
    files = {
        "native/CMakeLists.txt": CMAKE,
        "native/total_test.cpp": f"int main() {{ return {result}; }}\n",
    }
    report = check.run("execution", _entry(tmp_path, "execution", files))
    assert report.rules() == rules, report.text()
    if rules:
        assert "ctest exited" in report.text()
