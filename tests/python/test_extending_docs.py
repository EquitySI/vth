"""The guides of ``docs/extending`` and the templates they copy (COM-08).

Two kinds of test, one file:

* **The guides.** Each guide has ten numbered steps; the three Python guides start with the sentence
  ``vth plugins install`` prints; every ``vth`` command in a fenced block names a real command and
  real options of the current CLI; the links resolve; no repository is named but the two examples.
* **The templates.** A template is not in this repository: it is the ``_template`` folder of a
  community repository. ``VTH_COMMUNITY_DIR`` is a clone of ``vth-community`` (``_template/data``,
  ``_template/execution``, ``_template/broker``) and ``VTH_PLUGINS_DIR`` a clone of ``vth-plugins``
  (``_template``); a test that needs one is skipped, with the reason, when its variable is unset.
  With them set, each test runs **the guide's own commands** on a copy of the template: the copy and
  rename commands of steps 2 and 3, then ``vth plugins install --dry-run``, ``install``, ``list`` and
  the rest of the guide's commands through the CLI, against a throwaway ``https`` git repository, a
  local package index and a throwaway ``HOME`` (the fixtures of ``test_plugin_manager.py``). Nothing
  reaches the network or the real home.

A Python package cannot be installed by ``--path`` (that works for the two catalog names only), so
the guides install it from a repository by ``--url`` and ``--folder``, as a person does; a JS plugin
installs by ``--path`` and by ``--url`` and ``--folder``.
"""

# ruff: noqa: F811

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import typer.main
from test_plugin_manager import (  # noqa: F401  (the fixtures are used by name)
    _git,
    _head,
    _Real,
    git_home,
    real,
)
from test_plugin_manager_folder import _cli

from vector_trading.extensions.manifest import parse_js_manifest, parse_package_manifest
from vector_trading.services.plugin_sources import TRUST

REPO = Path(__file__).resolve().parents[2]
GUIDES = REPO / "docs" / "extending"
SED = shutil.which("sed") or "/usr/bin/sed"
BASH = shutil.which("bash") or "/bin/bash"
COMMUNITY_VAR = "VTH_COMMUNITY_DIR"
PLUGINS_VAR = "VTH_PLUGINS_DIR"

#: The three Python guides: the template folder, the folder the guide makes, the distribution name
#: it installs by, and what `vth plugins list` says of it.
PYTHON: dict[str, dict[str, str]] = {
    "data": {
        "guide": "data-source.md",
        "folder": "data/acme",
        "dist": "vth-data-acme",
        "manifest_kind": "source",
        "list_kind": "source",
        "group": "vector_trading.sources",
    },
    "execution": {
        "guide": "execution-algo.md",
        "folder": "execution/acme",
        "dist": "vth-exec-acme",
        "manifest_kind": "execution",
        "list_kind": "execution",
        "group": "vector_trading.execution",
    },
    "broker": {
        "guide": "broker.md",
        "folder": "broker/acme",
        "dist": "vth-broker-acme",
        "manifest_kind": "connector",
        "list_kind": "connectors",
        "group": "vector_trading.connectors",
    },
}
ALL_GUIDES = [spec["guide"] for spec in PYTHON.values()] + ["js-plugin.md"]
#: The repositories the guides may print, as examples of a URL the person types.
EXAMPLE_URLS = {
    "https://github.com/EquitySI/vth-community",
    "https://github.com/EquitySI/vth-plugins",
    "https://github.com/<you>/vth-community",
}


# ---------------------------------------------------------------------- reading a guide


def guide_text(name: str) -> str:
    return (GUIDES / name).read_text(encoding="utf-8")


def steps(text: str) -> dict[int, str]:
    """The body of each ``## N. title`` section, by N."""
    parts = re.split(r"^## (\d+)\. .*$", text, flags=re.MULTILINE)
    return {int(number): body for number, body in zip(parts[1::2], parts[2::2], strict=True)}


def fenced(body: str, *languages: str) -> list[str]:
    """The text of each fenced block of ``body`` whose language is one of ``languages``."""
    found = re.findall(r"^```(\w*)\n(.*?)^```", body, flags=re.MULTILINE | re.DOTALL)
    return [text for language, text in found if language in languages]


def vth_lines(body: str) -> list[str]:
    """The ``vth ...`` command lines of the shell blocks of ``body``."""
    lines = [
        line.strip() for block in fenced(body, "text", "bash", "sh") for line in block.splitlines()
    ]
    return [line for line in lines if line.startswith("vth ")]


def all_vth_lines(name: str) -> list[tuple[int, str]]:
    return [(n, line) for n, body in steps(guide_text(name)).items() for line in vth_lines(body)]


# ---------------------------------------------------------------------- the guides themselves


@pytest.mark.parametrize("name", ALL_GUIDES)
def test_a_guide_has_ten_numbered_steps(name: str) -> None:
    text = guide_text(name)
    assert text.startswith("# Your first ")
    assert list(steps(text)) == list(range(1, 11))
    assert all(body.strip() for body in steps(text).values())


@pytest.mark.parametrize("name", [spec["guide"] for spec in PYTHON.values()])
def test_a_python_guide_starts_with_the_sentence_vth_plugins_install_prints(name: str) -> None:
    paragraphs = guide_text(name).split("\n\n")
    assert paragraphs[1] == f"**{TRUST}**"


def test_the_js_guide_says_where_a_plugin_runs() -> None:
    text = guide_text("js-plugin.md")
    for needle in (
        "sandboxed iframe",
        "content security policy",
        "read-only",
        "never runs on your machine",
    ):
        assert needle in text
    assert "no pip" in text and "terminal" in text


@pytest.mark.parametrize("name", ALL_GUIDES)
def test_a_guide_names_no_repository_but_the_two_examples(name: str) -> None:
    urls = {url.rstrip(".,") for url in re.findall(r"https?://[^\s)`\"']+", guide_text(name))}
    urls -= {"https://host"}  # the shape of an origin, in a sentence about `connect`
    assert urls <= EXAMPLE_URLS


@pytest.mark.parametrize("name", ALL_GUIDES)
def test_a_guide_links_to_files_that_exist(name: str) -> None:
    for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", guide_text(name)):
        if "://" in target:
            continue
        assert (GUIDES / target).resolve().exists(), f"{name} links to {target}"


@pytest.mark.parametrize("name", ALL_GUIDES)
def test_a_guide_prints_no_credential(name: str) -> None:
    text = guide_text(name)
    assert not re.search(r"(?i)(secret|token|password)\s*[=:]\s*['\"][^'\"<]{6,}", text)
    assert "BEGIN PRIVATE KEY" not in text


@pytest.mark.parametrize("path", ["docs/README.md", "docs/cli/14_plugins.md"])
def test_the_docs_index_and_the_plugins_page_link_the_four_guides(path: str) -> None:
    text = (REPO / path).read_text(encoding="utf-8")
    here = (REPO / path).parent
    targets = {
        (here / t).resolve() for t in re.findall(r"\]\(([^)#\s]+)\)", text) if "://" not in t
    }
    for name in ALL_GUIDES:
        assert (GUIDES / name).resolve() in targets, f"{path} does not link {name}"


# ---------------------------------------------------------------------- every command is real


def _command(tokens: list[str]) -> tuple[Any, list[str]]:
    """The click command ``vth <tokens>`` names, and the tokens left after its name."""
    from vector_trading.cli.main import app

    command: Any = typer.main.get_command(app)  # typer's own click: duck-typed below
    rest = list(tokens)
    while hasattr(command, "commands") and rest and not rest[0].startswith("-"):
        name = rest.pop(0)
        if name not in command.commands:
            raise AssertionError(
                f"'{name}' is not a command of vth (known: {sorted(command.commands)})"
            )
        command = command.commands[name]
    return command, rest


def check_command(line: str) -> None:
    """Fail unless ``line`` names a real command, real options and no more arguments than it takes."""
    tokens = shlex.split(line)
    assert tokens[0] == "vth", line
    command, rest = _command(tokens[1:])
    assert not hasattr(command, "commands"), f"'{line}' stops at a group; name its command"
    options: dict[str, Any] = {}
    for param in command.params:
        if param.param_type_name == "option":
            for name in [*param.opts, *param.secondary_opts]:
                options[name] = param
    positional = [p for p in command.params if p.param_type_name == "argument"]
    seen = 0
    index = 0
    while index < len(rest):
        token = rest[index]
        if token.startswith("--"):
            name = token.split("=", 1)[0]
            assert name == "--help" or name in options, (
                f"'{line}': {name} is not an option of `vth {command.name}`"
            )
            takes_value = name != "--help" and not options[name].is_flag and "=" not in token
            index += 2 if takes_value else 1
            continue
        seen += 1
        index += 1
    assert seen <= len(positional), f"'{line}': too many arguments for `vth {command.name}`"


def test_the_command_checker_refuses_what_is_not_a_command() -> None:
    check_command("vth plugins js-install acme-view --path acme-view --dry-run")
    for bad in (
        "vth plugins install acme --nope x",
        "vth plugins nope",
        "vth plugin list",
        "vth plugins js-remove a b",
        "vth plugins",
    ):
        with pytest.raises(AssertionError):
            check_command(bad)


@pytest.mark.parametrize("name", ALL_GUIDES)
def test_every_vth_command_of_a_guide_is_a_real_command_with_real_options(name: str) -> None:
    commands = all_vth_lines(name)
    assert len(commands) >= 4
    for _step, line in commands:
        check_command(line)


# ---------------------------------------------------------------------- the templates


def template_root(variable: str) -> Path:
    value = os.environ.get(variable)
    if not value:
        pytest.skip(
            f"{variable} is not set: point it at a clone whose _template folder holds the "
            "template (vth-community for the Python kinds, vth-plugins for the JS plugin)"
        )
    root = Path(value)
    assert (root / "_template").is_dir(), f"{variable}={value} has no _template folder"
    return root


def copy_tree(source: Path, target: Path) -> None:
    shutil.copytree(
        source, target, ignore=shutil.ignore_patterns("__pycache__", "*.egg-info", ".pytest_cache")
    )


def have_gnu_sed() -> bool:
    done = subprocess.run([SED, "--version"], capture_output=True, text=True, check=False)
    return done.returncode == 0 and "GNU" in done.stdout


def run_guide_commands(blocks: list[str], cwd: Path) -> None:
    """Run the shell lines of ``blocks`` exactly as the guide prints them, stopping at the first failure."""
    if not have_gnu_sed():
        pytest.skip("the guide's `sed -i` is GNU sed (macOS writes `sed -i ''`)")
    script = "\n".join(blocks)
    done = subprocess.run(
        [BASH, "-ec", script], cwd=cwd, capture_output=True, text=True, timeout=60, check=False
    )
    assert done.returncode == 0, f"{script}\n{done.stdout}\n{done.stderr}"


def copied_and_renamed(kind: str, tmp_path: Path) -> Path:
    """A community checkout holding the template, then the guide's steps 2 and 3 run on it; returns
    the checkout, whose ``<folder>`` is the renamed package."""
    spec = PYTHON[kind]
    work = tmp_path / "community"
    work.mkdir()
    copy_tree(template_root(COMMUNITY_VAR) / "_template", work / "_template")
    for top in PYTHON.values():
        (work / top["folder"].split("/")[0]).mkdir(exist_ok=True)  # the repository has them
    body = steps(guide_text(spec["guide"]))
    run_guide_commands(fenced(body[2], "text") + fenced(body[3], "text"), work)
    assert (work / spec["folder"] / "pyproject.toml").is_file()
    return work


@pytest.mark.parametrize("kind", sorted(PYTHON))
def test_a_template_has_a_valid_manifest_and_contacts_nothing(kind: str) -> None:
    spec = PYTHON[kind]
    folder = template_root(COMMUNITY_VAR) / "_template" / kind
    pyproject = (folder / "pyproject.toml").read_text(encoding="utf-8")
    manifest = parse_package_manifest(pyproject)
    assert manifest.kind == spec["manifest_kind"]
    assert all(host.endswith(".invalid") for host in manifest.hosts)  # never resolves
    assert 'requires = ["setuptools>=77"]' in pyproject
    assert 'build-backend = "setuptools.build_meta"' in pyproject
    files = [p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    assert {p.relative_to(folder).parts[0] for p in files} == {
        "pyproject.toml",
        "README.md",
        "src",
        "tests",
    }
    for path in files:
        text = path.read_text(encoding="utf-8")
        for host in re.findall(r"(?:https?|wss?)://([A-Za-z0-9.-]+)", text):
            assert host.endswith(".invalid"), f"{path}: {host}"
        assert not re.search(
            r"(?i)(api[_-]?key|secret|token|password)\s*=\s*['\"][A-Za-z0-9]{8,}", text
        )


@pytest.mark.parametrize("kind", sorted(PYTHON))
def test_a_template_passes_its_own_tests_once_renamed_by_the_guide(
    kind: str, tmp_path: Path
) -> None:
    """Steps 2, 3 and 6: copy, rename, then the conformance test of the guide."""
    work = copied_and_renamed(kind, tmp_path)
    folder = work / PYTHON[kind]["folder"]
    for path in folder.rglob("*"):
        if (
            path.is_file()
            and path.name != "README.md"
            and "example" in path.read_text(encoding="utf-8")
        ):
            raise AssertionError(f"{path} still says 'example' after the guide's rename")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "VT_"))}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=folder, env=env, capture_output=True, text=True, timeout=300, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr


def commit_all(work: Path) -> None:
    assert _git(work, "init", "-q").returncode == 0
    _git(work, "add", "-A")
    done = _git(work, "commit", "-q", "-m", "the template, renamed")
    assert done.returncode == 0, done.stderr


def run_cli_line(
    line: str, replace: dict[str, str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> dict[str, Any]:
    """Run one ``vth ...`` line of a guide through the CLI as a person at a terminal; its JSON data."""
    for old, new in replace.items():
        line = line.replace(old, new)
    tokens = shlex.split(line)
    assert tokens[0] == "vth", line
    done = _cli(tokens[1:], monkeypatch, tmp_path, typed=True)
    assert done.exit_code == 0, f"{line}\n{done.stdout}"
    envelope = json.loads(done.stdout)
    assert envelope["ok"] is True, line
    data: dict[str, Any] = envelope["data"]
    return data


@pytest.mark.parametrize("kind", sorted(PYTHON))
def test_the_commands_of_a_guide_install_its_template_from_a_repository(
    kind: str, real: _Real, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Steps 7, 8 and 10: the dry run, the install, `list`, `update` and `remove`, as printed."""
    spec = PYTHON[kind]
    work = copied_and_renamed(kind, tmp_path)
    shutil.rmtree(work / "_template")  # a template is copied, never installed from its folder
    commit_all(work)
    url = real.publish(work)
    head = _head(work)
    swap = {
        "https://github.com/<you>/vth-community": url,
        "https://github.com/EquitySI/vth-community": url,
        "<commit>": head,
    }
    body = steps(guide_text(spec["guide"]))
    plugins = [
        line for n in (7, 8, 10) for line in vth_lines(body[n]) if line.startswith("vth plugins ")
    ]
    assert len(plugins) == 7
    done: dict[str, dict[str, Any]] = {}
    for line in plugins:
        data = run_cli_line(line, swap, monkeypatch, tmp_path)
        verb = line.split()[2]
        done.setdefault(verb, data)
        if verb == "install" and "--dry-run" in line:
            assert data["status"] == "dry_run"
            assert data["manifest"]["kind"] == spec["manifest_kind"]
            assert data["after"]["commit"] == head
        elif verb == "list":
            (item,) = [i for i in data["items"] if i["name"] == spec["dist"]]
            assert (item["status"], item["installed"], item["kind"]) == (
                "ok",
                True,
                spec["list_kind"],
            )
            assert item["group"] == spec["group"]
            assert item["source"]["folder"] == spec["folder"]
            assert item["source"]["commit"] == head
            assert item["provides"], "the package provides nothing"
        elif verb == "remove":
            assert data["status"] == "changed"
    assert done["install"]["manifest"]["kind"] == spec["manifest_kind"]
    after = run_cli_line("vth plugins list", {}, monkeypatch, tmp_path)
    assert spec["dist"] not in [i["name"] for i in after["items"]]


# ---------------------------------------------------------------------- the JS template


def js_work(tmp_path: Path) -> Path:
    """A plugins checkout holding the template, then the guide's steps 2 and 3 run on it."""
    root = template_root(PLUGINS_VAR)
    work = tmp_path / "plugins"
    work.mkdir()
    copy_tree(root / "_template", work / "_template")
    body = steps(guide_text("js-plugin.md"))
    run_guide_commands(fenced(body[2], "text"), work)
    (manifest_text,) = fenced(body[3], "json")
    (work / "acme-view" / "vth-plugin.json").write_text(manifest_text, encoding="utf-8")
    return work


def test_the_js_template_has_a_valid_manifest_and_opens_no_connection() -> None:
    folder = template_root(PLUGINS_VAR) / "_template"
    manifest = parse_js_manifest((folder / "vth-plugin.json").read_text(encoding="utf-8"))
    assert manifest.connect == ()
    assert manifest.host_api == 1
    allowed = {".html", ".js", ".css", ".json", ".svg", ".png", ".woff2", ".txt"}
    for path in folder.rglob("*"):
        if path.is_file():
            assert path.suffix in allowed, f"{path} would be refused by js-install"
            assert not re.search(
                r"(?:https?|wss?)://[A-Za-z0-9]", path.read_text(encoding="utf-8")
            ), path


def test_the_js_guide_manifest_is_valid_and_names_the_folder() -> None:
    (text,) = fenced(steps(guide_text("js-plugin.md"))[3], "json")
    manifest = parse_js_manifest(text)
    assert manifest.name == "acme-view"
    assert manifest.connect == ()


@pytest.mark.skipif(
    shutil.which("node") is None or shutil.which("make") is None, reason="needs node and make"
)
def test_the_js_guide_checks_pass_on_the_copied_template(tmp_path: Path) -> None:
    """Step 6: `make check` of the plugins repository, on the copy."""
    root = template_root(PLUGINS_VAR)
    work = js_work(tmp_path)
    for name in ("Makefile", "validate-manifest.js"):
        shutil.copy(root / name, work / name)
    (command,) = [
        c for c in fenced(steps(guide_text("js-plugin.md"))[6], "text") if c.strip() == "make check"
    ]
    done = subprocess.run(
        command.split(), cwd=work, capture_output=True, text=True, timeout=120, check=False
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "acme-view: ok" in done.stdout


def test_the_commands_of_the_js_guide_install_its_template(
    real: _Real, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Steps 7, 8 and 10: `js-install --path` and `--url --folder`, `js-list` and `js-remove`, as printed."""
    work = js_work(tmp_path)
    monkeypatch.chdir(work)
    body = steps(guide_text("js-plugin.md"))
    path_lines = [line for n in (7, 8) for line in vth_lines(body[n])]
    assert [line.split()[2] for line in path_lines] == ["js-install", "js-install", "js-list"]
    dry, installed, listed = (run_cli_line(line, {}, monkeypatch, tmp_path) for line in path_lines)
    assert dry["status"] == "dry_run"
    assert installed["status"] == "changed"
    assert installed["manifest"]["name"] == "acme-view"
    assert [p["manifest"]["name"] for p in listed["installed"]] == ["acme-view"]
    assert listed["installed"][0]["status"] == "ok"
    assert listed["installed"][0]["source"]["kind"] == "path"

    commit_all(work)
    url = real.publish(work)
    head = _head(work)
    swap = {"https://github.com/EquitySI/vth-plugins": url, "<commit>": head}
    results = [run_cli_line(line, swap, monkeypatch, tmp_path) for line in vth_lines(body[10])]
    assert [r.get("status") for r in results][:2] == ["dry_run", "changed"]
    assert results[0]["after"]["commit"] == head
    assert [p["manifest"]["name"] for p in results[2]["installed"]] == ["acme-view"]
    assert results[2]["installed"][0]["source"]["url"] == url
    assert results[2]["installed"][0]["commit"] == head
    assert results[3]["status"] == "changed"
    assert run_cli_line("vth plugins js-list", {}, monkeypatch, tmp_path)["installed"] == []
