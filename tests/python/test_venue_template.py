"""Spec 34, section 7: the venue template's clean renders and its mutation matrix.

A clean render of each mode must import and pass the whole ``ConnectorContract`` in a subprocess.
Every template line tagged ``# REQ:<name>`` is then deleted: the render must still succeed for
every mode, and the owner mode's contract run must go red **on the behaviour that names the
requirement**. A tag whose deletion stays green is an "untested requirement".
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "docs" / "venue-template"
RENDERER = ROOT / "scripts" / "render_venue_template.py"
MODES = ("sandbox", "live", "both")
VENUE = "example"
PACKAGE = VENUE
LIVE_PACKAGE = f"{VENUE}_live"
TAG = re.compile(r"#\s*REQ:([a-z0-9-]+)")

#: tag -> (the mode whose half carries it, the behaviour node that must name the failure).
#: A deletion may also turn other modes red; the named node is the requirement's own proof.
MATRIX: dict[str, tuple[str, str]] = {
    "hosts-live": ("sandbox", "test_22_sandbox_on_a_distinct_host_carries_no_marker"),
    "markers": ("sandbox", "test_22b_sandbox_on_a_shared_host_carries_every_marker"),
    "request-headers": ("sandbox", "test_22b_sandbox_on_a_shared_host_carries_every_marker"),
    "environment": ("sandbox", "test_28_the_environment_fence"),
    "host-fence": ("sandbox", "test_a_request_outside_the_sandbox_hosts_is_never_sent"),
    "contract-revision": ("sandbox", "test_registry_gate_contract_revision"),
    "sealed-sign": ("sandbox", "test_27_the_mapping_is_defined_once"),
}


@dataclass(frozen=True)
class Run:
    """One pytest subprocess: its exit code, the red node names, and the tail of its output."""

    mode: str
    package: str
    returncode: int
    red: frozenset[str]
    output: str


def _render(mode: str, out: Path, template_dir: Path = TEMPLATE) -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(RENDERER),
            "--mode",
            mode,
            "--venue",
            VENUE,
            "--out",
            str(out),
            "--template-dir",
            str(template_dir),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"render {mode} failed:\n{result.stdout}\n{result.stderr}"


def _tree(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _clean_env() -> dict[str, str]:
    """No inherited account home, alpha path or connector plugin: the render stands alone."""
    drop = {"VT_HOME", "VT_ALPHAS_DIR", "VT_CONNECTORS", "PYTHONPATH", "PYTEST_ADDOPTS"}
    env = {key: value for key, value in os.environ.items() if key not in drop}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


_BOOTSTRAP = """\
import importlib
import sys

core, external, target = sys.argv[1:4]
sys.path.insert(0, core)
sys.path.insert(0, external)
package = importlib.import_module("{package}")
sys.modules["vector_trading.connectors.venues.{package}"] = package
import pytest

raise SystemExit(
    pytest.main(
        [target, "-q", "--tb=no", "-rfE", "-p", "no:cacheprovider", "-o", "addopts="]
    )
)
"""


def _red_nodes(output: str) -> frozenset[str]:
    """The behaviour names pytest reported as failed or errored, from its short summary."""
    nodes: set[str] = set()
    for raw in output.splitlines():
        line = raw.strip()
        for prefix in ("FAILED ", "ERROR "):
            if line.startswith(prefix):
                node = line[len(prefix) :].split(" ")[0]
                if "::" in node:
                    nodes.add(node.rsplit("::", 1)[-1])
    return frozenset(nodes)


def _run_contract(
    mode: str,
    package: str,
    target: Path,
    *,
    root: Path,
    core: Path | None = None,
    tmp_path: Path,
) -> Run:
    """Run one generated ``testing.py`` in a subprocess and report its red behaviours."""
    env = _clean_env()
    if core is None:
        env["PYTHONPATH"] = str(root)
        command = [
            sys.executable,
            "-m",
            "pytest",
            str(target),
            "-q",
            "--tb=no",
            "-rfE",
            "-p",
            "no:cacheprovider",
            "-o",
            "addopts=",
        ]
        cwd = root
    else:
        # The external live half imports the core base by its published path; the rendered core
        # package is aliased there, exactly as an installed core would be.
        script = tmp_path / f"_bootstrap_{mode}.py"
        script.write_text(_BOOTSTRAP.format(package=PACKAGE), encoding="utf-8")
        command = [sys.executable, str(script), str(core), str(root), str(target)]
        cwd = root
    result = subprocess.run(command, capture_output=True, text=True, env=env, cwd=cwd, timeout=900)
    return Run(
        mode=mode,
        package=package,
        returncode=result.returncode,
        red=_red_nodes(result.stdout + result.stderr),
        output=(result.stdout + result.stderr)[-6000:],
    )


def _contract_runs(out: Path, mode: str, tmp_path: Path) -> list[Run]:
    """Every generated contract case of one rendered mode."""
    if mode == "sandbox":
        return [
            _run_contract(
                mode,
                PACKAGE,
                out / PACKAGE / "testing.py",
                root=out,
                tmp_path=tmp_path,
            )
        ]
    if mode == "live":
        return [
            _run_contract(
                mode,
                PACKAGE,
                out / PACKAGE / "testing.py",
                root=out,
                tmp_path=tmp_path,
            )
        ]
    return [
        _run_contract(
            "both-core",
            PACKAGE,
            out / "core" / PACKAGE / "testing.py",
            root=out / "core",
            tmp_path=tmp_path,
        ),
        _run_contract(
            "both-live",
            LIVE_PACKAGE,
            out / "external" / LIVE_PACKAGE / "testing.py",
            root=out / "external",
            core=out / "core",
            tmp_path=tmp_path,
        ),
    ]


# ---------------------------------------------------------------------- clean renders


@pytest.mark.parametrize("mode", MODES)
def test_clean_render_imports_and_passes_the_contract(mode: str, tmp_path: Path) -> None:
    """Each mode renders, imports, and its half passes the generated contract case."""
    out = tmp_path / mode
    _render(mode, out)
    for run in _contract_runs(out, mode, tmp_path):
        assert run.returncode == 0, (
            f"the clean {run.mode} render is not green; red behaviours: {sorted(run.red)}\n"
            f"{run.output}"
        )


@pytest.mark.parametrize("mode", MODES)
def test_second_render_is_byte_identical(mode: str, tmp_path: Path) -> None:
    """Deterministic output: a second render of one input is byte-identical (Spec 34, section 7)."""
    first = tmp_path / "first" / mode
    second = tmp_path / "second" / mode
    _render(mode, first)
    _render(mode, second)
    assert _tree(first) == _tree(second), f"the {mode} render is not deterministic"


def test_render_listing_is_sorted_and_relative(tmp_path: Path) -> None:
    """The renderer prints the files it wrote, sorted, so a review can read the file set."""
    out = tmp_path / "both"
    result = subprocess.run(
        [
            sys.executable,
            str(RENDERER),
            "--mode",
            "both",
            "--venue",
            VENUE,
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    listed = result.stdout.splitlines()
    assert listed == sorted(listed)
    assert all(Path(line).is_relative_to(out.resolve()) for line in listed)


# ---------------------------------------------------------------------- capabilities


def _with_toml_value(template_dir: Path, key: str, raw_value: str) -> None:
    manifest = template_dir / "venue.toml"
    text = manifest.read_text(encoding="utf-8")
    updated, count = re.subn(
        rf"^{re.escape(key)}\s*=.*$",
        f"{key} = {raw_value}",
        text,
        count=1,
        flags=re.MULTILINE,
    )
    assert count == 1, f"{key} not found in {manifest}"
    manifest.write_text(updated, encoding="utf-8")


def _rendered_halves(out: Path, mode: str) -> list[tuple[Path, str, str, Path | None]]:
    """Return ``(file_path, module_name, class_name, core_root)`` for each half in ``mode``."""
    if mode == "sandbox":
        return [(out / PACKAGE / "sandbox.py", f"{PACKAGE}.sandbox", "ExampleSandbox", None)]
    if mode == "live":
        return [(out / PACKAGE / "client.py", f"{PACKAGE}.client", "ExampleLive", None)]
    return [
        (
            out / "core" / PACKAGE / "sandbox.py",
            f"{PACKAGE}.sandbox",
            "ExampleSandbox",
            None,
        ),
        (
            out / "external" / LIVE_PACKAGE / "client.py",
            f"{LIVE_PACKAGE}.client",
            "ExampleLive",
            out / "core",
        ),
    ]


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("supports_quote", [False, True])
def test_supports_quote_renders_in_all_modes(
    mode: str, supports_quote: bool, tmp_path: Path
) -> None:
    """Every mode emits ``Capabilities.supports_quote`` from ``venue.toml``."""
    template = tmp_path / "template"
    shutil.copytree(TEMPLATE, template)
    _with_toml_value(template, "supports_quote", "true" if supports_quote else "false")
    out = tmp_path / mode
    _render(mode, out, template_dir=template)

    expected_literal = f"supports_quote={supports_quote},"
    for path, module_name, cls_name, core_root in _rendered_halves(out, mode):
        assert expected_literal in path.read_text(encoding="utf-8")
        root = out / "core" if mode == "both" and core_root is None else out
        if mode == "both" and core_root is not None:
            root = out / "external"
        env = _clean_env()
        snippet = (
            "import importlib, sys; "
            + (
                f"sys.path.insert(0, {str(core_root)!r}); "
                f"sys.modules['vector_trading.connectors.venues.{PACKAGE}'] = "
                f"importlib.import_module({PACKAGE!r}); "
                if core_root is not None
                else ""
            )
            + f"sys.path.insert(0, {str(root)!r}); "
            + f"cls = getattr(importlib.import_module({module_name!r}), {cls_name!r}); "
            + f"assert cls.capabilities.supports_quote is {supports_quote!r}"
        )
        probe = subprocess.run(
            [sys.executable, "-c", snippet],
            capture_output=True,
            text=True,
            env=env,
        )
        assert probe.returncode == 0, f"{probe.stdout}\n{probe.stderr}"


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("raw_value", ['"true"', '"false"', "1", "0", '["false"]'])
def test_supports_quote_rejects_non_boolean_values(
    mode: str, raw_value: str, tmp_path: Path
) -> None:
    """Non-boolean ``supports_quote`` values in ``venue.toml`` fail rendering."""
    template = tmp_path / "template"
    shutil.copytree(TEMPLATE, template)
    _with_toml_value(template, "supports_quote", raw_value)
    result = subprocess.run(
        [
            sys.executable,
            str(RENDERER),
            "--mode",
            mode,
            "--venue",
            VENUE,
            "--out",
            str(tmp_path / "out"),
            "--template-dir",
            str(template),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert "supports_quote" in result.stderr
    assert "boolean" in result.stderr


@pytest.mark.parametrize(
    "field",
    ["supports_cancel", "supports_partial_fill", "supports_stream", "supports_quote"],
)
def test_capability_booleans_reject_non_boolean_values(field: str, tmp_path: Path) -> None:
    """All boolean capability flags in ``venue.toml`` validate strict bool type."""
    template = tmp_path / "template"
    shutil.copytree(TEMPLATE, template)
    _with_toml_value(template, field, '"false"')
    result = subprocess.run(
        [
            sys.executable,
            str(RENDERER),
            "--mode",
            "live",
            "--venue",
            VENUE,
            "--out",
            str(tmp_path / "out"),
            "--template-dir",
            str(template),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert field in result.stderr
    assert "boolean" in result.stderr


# ---------------------------------------------------------------------- requirements


def _template_tags() -> dict[str, list[Path]]:
    tags: dict[str, list[Path]] = {}
    for path in sorted(TEMPLATE.glob("*.tmpl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            for tag in TAG.findall(line):
                tags.setdefault(tag, []).append(path)
    return tags


def test_requirements_lists_exactly_the_template_tags() -> None:
    """``REQUIREMENTS.md`` names exactly the tags the templates carry, and every tag has a case."""
    tags = set(_template_tags())
    listed = set(re.findall(r"REQ:([a-z0-9-]+)", (TEMPLATE / "REQUIREMENTS.md").read_text()))
    assert listed == tags, (
        "REQUIREMENTS.md and the templates disagree: "
        f"only in the doc {sorted(listed - tags)}, only in the templates {sorted(tags - listed)}"
    )
    assert set(MATRIX) == tags, (
        f"every template tag needs a mutation case; missing {sorted(tags - set(MATRIX))}, "
        f"stale {sorted(set(MATRIX) - tags)}"
    )
    for tag, paths in _template_tags().items():
        assert len(paths) == 1, (
            f"REQ:{tag} is on {len(paths)} lines ({', '.join(str(path.name) for path in paths)}); "
            "one line per requirement keeps the deletion case unambiguous"
        )


@pytest.mark.parametrize("tag", sorted(MATRIX))
def test_deleting_a_tagged_line_turns_its_behaviour_red(tag: str, tmp_path: Path) -> None:
    """Delete the tagged line, render every mode, and require the named behaviour to go red."""
    mode, node = MATRIX[tag]
    mutated = tmp_path / "template"
    shutil.copytree(TEMPLATE, mutated)
    deleted = 0
    for path in sorted(mutated.glob("*.tmpl")):
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        kept = [line for line in lines if tag not in TAG.findall(line)]
        deleted += len(lines) - len(kept)
        path.write_text("".join(kept), encoding="utf-8")
    assert deleted == 1, f"REQ:{tag} marks {deleted} template lines, expected exactly one"

    # Every mode still renders: a requirement line is never load-bearing for the renderer.
    for rendered_mode in MODES:
        _render(rendered_mode, tmp_path / rendered_mode, template_dir=mutated)

    run = _contract_runs(tmp_path / mode, mode, tmp_path)[0]
    assert run.returncode != 0, (
        f"deleting REQ:{tag} stayed green in mode {mode}: untested requirement — no test names "
        "the rule the line teaches"
    )
    assert node in run.red, (
        f"deleting REQ:{tag} went red on {sorted(run.red)}, not on the behaviour that names the "
        f"requirement ({node})"
    )
