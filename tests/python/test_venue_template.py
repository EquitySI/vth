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
import tomllib
from dataclasses import dataclass
from pathlib import Path

import pytest

from vector_trading.extensions import check

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "docs" / "venue-template"
RENDERER = ROOT / "scripts" / "render_venue_template.py"
MODES = ("sandbox", "live", "both")
VENUE = "example"
OWNER = "someone"
#: mode -> the plugins it renders: the connector's id, its Python module and its class.
SANDBOX = ("example-sandbox", "vth.community_someone.example_sandbox", "ExampleSandbox")
LIVE = ("example", "vth.community_someone.example", "ExampleLive")
PLUGINS = {"sandbox": (SANDBOX,), "live": (LIVE,), "both": (SANDBOX, LIVE)}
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


#: The page of a plugin that is not a placeholder.
README = """---
kind: connector
title: "Example"
summary: "Example Exchange, spot, with an API key."
tags: [vth-community, broker]
license: MIT
support_url: https://github.com/someone/plugins/issues
changelog:
  "0.1.0": "The first version."
---

Example connects vth to Example Exchange.
"""


@dataclass(frozen=True)
class Run:
    """One pytest subprocess: its exit code, the red node names, and the tail of its output."""

    plugin: str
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
            "--owner",
            OWNER,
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


def _folder(out: Path, plugin: tuple[str, str, str]) -> Path:
    return out / "connector" / OWNER / plugin[0]


def _contract_run(out: Path, plugin: tuple[str, str, str]) -> Run:
    """Run the tests of one plugin folder in a subprocess, as its own ``pytest`` does."""
    folder = _folder(out, plugin)
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=line", "-rfE", "-p", "no:cacheprovider"],
        capture_output=True,
        text=True,
        env=_clean_env(),
        cwd=folder,
        timeout=900,
    )
    return Run(
        plugin=plugin[0],
        returncode=result.returncode,
        red=_red_nodes(result.stdout + result.stderr),
        output=(result.stdout + result.stderr)[-6000:],
    )


# ---------------------------------------------------------------------- clean renders


@pytest.fixture(scope="module")
def rendered(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("rendered")
    _render("both", out)
    return out


@pytest.mark.parametrize("plugin", PLUGINS["both"], ids=lambda plugin: plugin[0])
def test_clean_render_imports_and_passes_the_contract(
    plugin: tuple[str, str, str], rendered: Path
) -> None:
    """Each plugin folder stands alone: its own tests run in it and are green."""
    run = _contract_run(rendered, plugin)
    assert run.returncode == 0, (
        f"the clean {run.plugin} render is not green; red behaviours: {sorted(run.red)}\n"
        f"{run.output}"
    )


@pytest.mark.parametrize("plugin", PLUGINS["both"], ids=lambda plugin: plugin[0])
def test_the_layout_is_the_one_of_a_plugin(plugin: tuple[str, str, str], rendered: Path) -> None:
    folder = _folder(rendered, plugin)
    package = "src/" + plugin[1].replace(".", "/")
    assert sorted(_tree(folder)) == sorted(
        [
            "docs/venue.toml",
            "pyproject.toml",
            f"{package}/__init__.py",
            f"{package}/_example/NOTES.md",
            f"{package}/_example/__init__.py",
            f"{package}/_example/base.py",
            f"{package}/_example/testing.py",
            f"{package}/_example/wire.py",
            f"{package}/connector.py",
            "tests/test_contract.py",
        ]
    )
    project = tomllib.loads((folder / "pyproject.toml").read_text("utf-8"))
    assert project["project"]["name"] == f"{OWNER}.{plugin[0]}"
    assert project["project"]["entry-points"] == {
        "vector_trading.connectors": {plugin[0]: f"{plugin[1]}.connector:{plugin[2]}"}
    }
    assert project["tool"]["vth"]["hosts"] == ["api.example.invalid"]


@pytest.mark.parametrize("plugin", PLUGINS["both"], ids=lambda plugin: plugin[0])
def test_the_checker_of_the_plugins_takes_the_folder(
    plugin: tuple[str, str, str],
    rendered: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """With a README, which is the person's to write, the folder passes the checker of an entry."""
    folder = tmp_path / "connector" / OWNER / plugin[0]
    shutil.copytree(_folder(rendered, plugin), folder)
    (folder / "README.md").write_text(README, encoding="utf-8")
    code = check.main(["--type", "connector", "--entry", str(folder), "--static"])
    assert code == 0, capsys.readouterr().out


def test_the_two_plugins_of_a_venue_share_the_same_code(rendered: Path) -> None:
    shared = [
        _tree(_folder(rendered, plugin) / "src" / plugin[1].replace(".", "/") / "_example")
        for plugin in PLUGINS["both"]
    ]
    assert shared[0] == shared[1] and len(shared[0]) == 5


@pytest.mark.parametrize("mode", ["sandbox", "live"])
def test_one_mode_writes_the_folder_that_both_writes(
    mode: str, rendered: Path, tmp_path: Path
) -> None:
    _render(mode, tmp_path)
    (plugin,) = PLUGINS[mode]
    assert _tree(tmp_path / "connector") == {
        name: text
        for name, text in _tree(rendered / "connector").items()
        if name.startswith(f"{OWNER}/{plugin[0]}/")
    }


@pytest.mark.parametrize("place", ["", "connectors", "connectors/venues", "connectors/venues/new"])
def test_nothing_is_written_into_the_core(place: str) -> None:
    core = ROOT / "vector_trading"
    before = sorted(path for path in core.rglob("*.py"))
    words = ["--mode", "sandbox", "--venue", VENUE, "--out", str(core / place)]
    result = subprocess.run([sys.executable, str(RENDERER), *words], capture_output=True, text=True)
    assert result.returncode == 2
    assert "a venue's code is a plugin, never a part of vector_trading" in result.stderr
    assert sorted(path for path in core.rglob("*.py")) == before
    assert not (core / place / "connector").exists()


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


@pytest.mark.parametrize("supports_quote", [False, True])
def test_supports_quote_renders_in_both_plugins(supports_quote: bool, tmp_path: Path) -> None:
    """Every plugin declares ``Capabilities.supports_quote`` from ``venue.toml``."""
    template = tmp_path / "template"
    shutil.copytree(TEMPLATE, template)
    _with_toml_value(template, "supports_quote", "true" if supports_quote else "false")
    out = tmp_path / "out"
    _render("both", out, template_dir=template)
    for plugin in PLUGINS["both"]:
        snippet = (
            "import importlib, sys; sys.path.insert(0, 'src'); "
            f"cls = getattr(importlib.import_module('{plugin[1]}.connector'), {plugin[2]!r}); "
            f"assert cls.capabilities.supports_quote is {supports_quote!r}"
        )
        probe = subprocess.run(
            [sys.executable, "-c", snippet],
            capture_output=True,
            text=True,
            env=_clean_env(),
            cwd=_folder(out, plugin),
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

    run = _contract_run(tmp_path / mode, PLUGINS[mode][0])
    assert run.returncode != 0, (
        f"deleting REQ:{tag} stayed green in mode {mode}: untested requirement — no test names "
        "the rule the line teaches"
    )
    assert node in run.red, (
        f"deleting REQ:{tag} went red on {sorted(run.red)}, not on the behaviour that names the "
        f"requirement ({node})"
    )
