"""The public stage check (``vector_trading.services.plugin_stage.check_stage``, Spec 41 section
17.6): the installer's stage rule and check child on a stage laid out as ``pip --target`` does."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from vector_trading.errors import ConfigError
from vector_trading.extensions import check
from vector_trading.services.plugin_stage import StageReport, check_stage

MODULE = "vth/community_kimnt93/demo"
SOURCE = check.FIXTURES / "_base" / "execution" / "src" / MODULE
VALUE = "vth.community_kimnt93.demo:DemoSlicer"


def _stage(tmp_path: Path, value: str = VALUE, *extra: str) -> Path:
    stage = tmp_path / "stage"
    shutil.copytree(SOURCE, stage / MODULE)
    info = stage / "kimnt93_demo-1.0.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: kimnt93.demo\nVersion: 1.0.0\n")
    sources = [path.relative_to(stage).as_posix() for path in stage.rglob("*.py")]
    (info / "RECORD").write_text("".join(f"{path},,\n" for path in sources))
    (info / "entry_points.txt").write_text(f"[vector_trading.execution]\ndemo = {value}\n")
    for name in extra:
        (stage / name).mkdir()
    return stage


@pytest.mark.parametrize("name", ["kimnt93.demo", "kimnt93/demo"])
def test_a_good_namespaced_stage_passes_the_rule_and_the_check_child(
    name: str, tmp_path: Path
) -> None:
    report = check_stage(name, _stage(tmp_path), kind="execution")
    assert report == StageReport("kimnt93.demo", "1.0.0", "vth.community_kimnt93.demo", None)
    assert report.ok


def test_a_stage_with_anything_else_is_refused_before_any_code_runs(tmp_path: Path) -> None:
    report = check_stage("kimnt93.demo", _stage(tmp_path, VALUE, "bin"), kind="execution")
    assert not report.ok and (report.version, report.package) == (None, None)
    assert report.error is not None and "extra entries bin" in report.error


@pytest.mark.parametrize(
    ("tag", "file", "named"),
    [
        ("cp314-cp314-linux_x86_64", None, "built for cp314-cp314-linux_x86_64, not py3-none-any"),
        ("py3-none-any", f"{MODULE}/_fast.so", f"{MODULE}/_fast.so is compiled code"),
    ],
)
def test_a_stage_with_compiled_code_is_refused_before_any_code_runs(
    tag: str, file: str | None, named: str, tmp_path: Path
) -> None:
    stage = _stage(tmp_path)
    (stage / MODULE / "__init__.py").write_text("raise SystemExit(3)\n")
    (info,) = stage.glob("*.dist-info")
    (info / "WHEEL").write_text(f"Wheel-Version: 1.0\nTag: {tag}\n")
    if file is not None:
        (stage / file).write_text("")
    report = check_stage("kimnt93.demo", stage, kind="execution")
    assert (report.version, report.package) == (None, None)
    assert report.error is not None and named in report.error


def test_a_pure_wheel_passes(tmp_path: Path) -> None:
    stage = _stage(tmp_path)
    (info,) = stage.glob("*.dist-info")
    (info / "WHEEL").write_text("Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
    assert check_stage("kimnt93.demo", stage, kind="execution").ok


def test_an_entry_point_the_child_cannot_load_is_refused(tmp_path: Path) -> None:
    stage = _stage(tmp_path, "vth.community_kimnt93.demo:Missing")
    report = check_stage("kimnt93.demo", stage, kind="execution")
    assert not report.ok and report.version == "1.0.0"
    assert report.error is not None and "raised AttributeError during import" in report.error


def test_a_normalized_name_cannot_skip_the_namespace_rule(tmp_path: Path) -> None:
    report = check_stage("kimnt93-demo", _stage(tmp_path), kind="execution")
    assert report.error is not None and "holds vth/, the namespace" in report.error


def test_the_kind_is_one_of_the_manifest_kinds(tmp_path: Path) -> None:
    with pytest.raises(
        ConfigError, match="kind must be one of connector, dataset, execution, harness, source"
    ):
        check_stage("kimnt93.demo", _stage(tmp_path), kind="connectors")
    wrong = check_stage("kimnt93.demo", _stage(tmp_path / "x"), kind="source")
    assert wrong.error is not None and "entry points outside" in wrong.error
