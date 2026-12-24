"""The guides of ``docs/extending``, the templates they start from, and the release page (COM-08,
PLG-11).

Three kinds of test, one file:

* **The pages.** Each first-entry guide has ten numbered steps; the three Python guides start with
  the sentence ``vth plugins install`` prints; every ``vth`` command in a fenced block of a guide or
  of ``releases.md`` names a real command and real options of the current CLI; the links resolve;
  no repository is named but the examples.
* **The templates.** A template is not in this repository: it is ``_template/<type>`` of the
  community repository. ``VTH_COMMUNITY_DIR`` is a clone of it (``_template/dataset``,
  ``_template/execution``, ``_template/connector``, ``_template/page``, its ``Makefile``, ``mk/`` and
  ``scripts/``; ``make install-js`` there for the plugin checks); a test that needs it is skipped,
  with the reason, when the variable is unset. With it set, each test runs **the guide's own
  commands** on a copy: ``make new`` of step 2, ``make check`` and ``make build`` of step 6 once the
  placeholders are replaced, then ``vth plugins install --dry-run``, ``install``, ``list`` and
  ``remove`` through the CLI, against a throwaway ``https`` git repository, a local package index
  and a throwaway ``HOME`` (the fixtures of ``test_plugin_manager.py``).
* **Releases.** The commands of ``releases.md`` section 6 run in order against a fixture
  community repository: a JS plugin published as 1.0.0, then 1.1.0 (a commit with a higher version
  in ``src/vth-plugin.json``), is installed, updated, pinned and rolled back, with the root
  ``index.json``, a version 3 catalog, written by hand and, when ``VTH_COMMUNITY_DIR`` is
  set, by the repository's own catalog generator; a package's commands run over the catalog
  fixture of ``test_plugin_versions_python.py``. Nothing reaches the network or the real home.
"""

# ruff: noqa: F811

from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import zlib
from collections.abc import Callable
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
from test_plugin_versions_python import EXEC, World, world  # noqa: F401
from typer.testing import CliRunner

from vector_trading.extensions import ids
from vector_trading.extensions.catalog import CATALOG_SCHEMA_V3
from vector_trading.extensions.manifest import parse_js_manifest, parse_package_manifest
from vector_trading.extensions.rules import PLACEHOLDER_MARK
from vector_trading.services import js_plugins
from vector_trading.services.plugin_sources import TRUST, registry
from vector_trading.services.plugin_sources.raw_http import Reply
from vector_trading.services.plugin_sources.raw_source import FRESH_SECONDS, RawSource

REPO = Path(__file__).resolve().parents[2]
GUIDES = REPO / "docs" / "extending"
BASH = shutil.which("bash") or "/bin/bash"
MAKE = shutil.which("make")
COMMUNITY_VAR = "VTH_COMMUNITY_DIR"
#: The login the tests publish under, for the guides' ``<you>``.
LOGIN = "alice"

#: The three Python guides: the template (a kind), the folder the guide makes, the id it installs by,
#: and what `vth plugins list` says of it.
PYTHON: dict[str, dict[str, str]] = {
    "dataset": {
        "guide": "data-source.md",
        "folder": f"dataset/{LOGIN}/acme",
        "manifest_kind": "dataset",
        "list_kind": "dataset",
        "group": "vector_trading.sources",
        "example": "my-dataset",
    },
    "execution": {
        "guide": "execution-algo.md",
        "folder": f"execution/{LOGIN}/acme",
        "manifest_kind": "execution",
        "list_kind": "execution",
        "group": "vector_trading.execution",
        "example": "my-execution",
    },
    "connector": {
        "guide": "broker.md",
        "folder": f"connector/{LOGIN}/acme",
        "manifest_kind": "connector",
        "list_kind": "connector",
        "group": "vector_trading.connectors",
        "example": "my-connector",
    },
}
PACKAGE_ID = f"{LOGIN}.acme"
PLUGIN_FOLDER = f"page/{LOGIN}/acme-view"
ALL_GUIDES = [spec["guide"] for spec in PYTHON.values()] + ["js-plugin.md"]
PAGES = [*ALL_GUIDES, "releases.md"]
#: The repositories the pages may print, as examples of a URL.
EXAMPLE_URLS = {
    "https://github.com/EquitySI/vth-community",
    "https://github.com/<you>/vth-community",
}
#: The kind and the folder each guide starts and checks, as the page prints them.
MADE = {
    "data-source.md": ("dataset", "dataset/<you>/acme"),
    "execution-algo.md": ("execution", "execution/<you>/acme"),
    "broker.md": ("connector", "connector/<you>/acme"),
    "js-plugin.md": ("page", "page/<you>/acme-view"),
}


# ---------------------------------------------------------------------- reading a page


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


def as_typed(line: str) -> str:
    """``line`` with the guide's ``<you>`` replaced by the test's login."""
    return line.replace("<you>", LOGIN)


# ---------------------------------------------------------------------- the pages themselves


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
def test_a_guide_starts_from_make_new_under_your_login(name: str) -> None:
    body = steps(guide_text(name))
    (line,) = [line for block in fenced(body[2], "text") for line in block.splitlines()]
    assert re.fullmatch(r"make new TYPE=[a-z]+ OWNER=<you> SLUG=[a-z-]+", line)
    assert [c for c in fenced(body[6], "text")[0].splitlines() if c][0].startswith("make check ")


@pytest.mark.parametrize("name", ALL_GUIDES)
def test_a_guide_makes_checks_and_builds_one_entry_of_its_kind(name: str) -> None:
    kind, folder = MADE[name]
    body = steps(guide_text(name))
    slug = folder.rsplit("/", 1)[1]
    assert fenced(body[2], "text") == [f"make new TYPE={kind} OWNER=<you> SLUG={slug}\n"]
    assert f"`{folder}`" in body[2]
    wanted = [f"make {verb} TYPE={kind} ENTRY={folder}" for verb in ("check", "build")]
    assert fenced(body[6], "text")[0].splitlines() == wanted
    pushed = " ".join(line for n in (7, 9) for block in fenced(body[n], "text") for line in [block])
    assert f"git add {folder} " in pushed


@pytest.mark.parametrize("name", ALL_GUIDES)
def test_a_guide_keeps_the_code_in_src_and_the_listing_in_the_readme(name: str) -> None:
    text = guide_text(name)
    body = steps(text)
    for needle in ("`README.md`", "`changelog`", "`summary`", "`assets/`", "at most 12", "3 MB"):
        assert needle in body[5], needle
    for needle in ("No folder is copied", "`changelog`", "`README.md`", "pull request"):
        assert needle in body[10].replace("\n", " "), needle
    assert "`ENT-RELEASED`" in body[10] and "`ENT-VERSION-FOLDER`" in body[10]
    for old in ("entry.json", "DESCRIPTION.txt", "CHANGELOG.md", "/1.0.0", "version folder"):
        assert old not in text, old
    kind, folder = MADE[name]
    if kind == "page":
        paths = [line.split("--path ")[1].split()[0] for line in vth_lines(body[7])]
        assert paths == [f"{folder}/src"] * 2
    else:
        installs = [line for n in (7, 8) for line in vth_lines(body[n]) if "--folder" in line]
        assert [line.split("--folder ")[1].split()[0] for line in installs] == [folder] * 2


def test_the_release_page_names_the_ids_the_catalog_and_the_moved_addresses() -> None:
    text = guide_text("releases.md")
    for needle in (
        "`kimnt93.ppo`",
        "`vth.community_kimnt93.ppo`",
        "`kimnt93/yahoo-chart`",
        "`equitysi`",
        "`index.json`",
        "**Only the catalog workflow writes it**",
        "`scripts/build_catalog.py`",
        "`/plugins/js/<name>`",
        "`/plugins/<owner>/<name>`",
        "make check",
        "make build",
        '"yanked": true',
        "--allow-yanked",
    ):
        assert needle in text, needle
    assert list(steps(text)) == list(range(1, 9))


@pytest.mark.parametrize("name", PAGES)
def test_a_page_names_no_repository_but_the_examples(name: str) -> None:
    urls = {url.rstrip(".,") for url in re.findall(r"https?://[^\s)`\"']+", guide_text(name))}
    urls -= {"https://host"}  # the shape of an origin, in a sentence about `connect`
    assert urls <= EXAMPLE_URLS


@pytest.mark.parametrize("name", PAGES)
def test_a_page_links_to_files_that_exist(name: str) -> None:
    for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", guide_text(name)):
        if "://" in target:
            continue
        assert (GUIDES / target).resolve().exists(), f"{name} links to {target}"


@pytest.mark.parametrize("name", PAGES)
def test_a_page_prints_no_credential(name: str) -> None:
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
    if path.endswith("14_plugins.md"):
        assert (GUIDES / "releases.md").resolve() in targets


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


@pytest.mark.parametrize("name", PAGES)
def test_every_vth_command_of_a_page_is_a_real_command_with_real_options(name: str) -> None:
    commands = all_vth_lines(name)
    assert len(commands) >= 4
    for _step, line in commands:
        check_command(line)


# ---------------------------------------------------------------------- a community checkout


def community_root() -> Path:
    value = os.environ.get(COMMUNITY_VAR)
    if not value:
        pytest.skip(
            f"{COMMUNITY_VAR} is not set: point it at a clone of the community repository, whose "
            "_template/<type> folders hold the templates"
        )
    root = Path(value)
    for need in ("Makefile", "mk", "scripts/new_entry.py", "scripts/build_catalog.py"):
        assert (root / need).exists(), f"{COMMUNITY_VAR}={value} has no {need}"
    for kind in (*PYTHON, "page"):
        assert (root / "_template" / kind).is_dir(), f"{COMMUNITY_VAR}={value}: no _template/{kind}"
    return root


def community_copy(tmp_path: Path) -> Path:
    """A git-free copy of the community checkout's tools and templates, with no entry."""
    root = community_root()
    work = tmp_path / "community"
    work.mkdir()
    skip = shutil.ignore_patterns(
        "__pycache__", "*.egg-info", ".pytest_cache", ".mypy_cache", ".ruff_cache", "node_modules"
    )
    for name in ("Makefile", "CORE_REVISION"):
        if (root / name).is_file():
            shutil.copy(root / name, work / name)
    for name in ("mk", "scripts", "_template"):
        shutil.copytree(root / name, work / name, ignore=skip)
    node = root / "scripts" / "js-host" / "node_modules"
    if node.is_dir():
        (work / "scripts" / "js-host" / "node_modules").symlink_to(node)
    return work


def run_shell(blocks: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    """Run the shell lines of ``blocks`` as the page prints them, ``<you>`` as the test's login and
    ``make`` running this Python; stops at the first failure."""
    if MAKE is None:
        pytest.skip("the guide's commands need make")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "VT_"))}
    env.update(PYTHON=sys.executable, PYTHONDONTWRITEBYTECODE="1")
    script = "\n".join(as_typed(block) for block in blocks)
    return subprocess.run(
        [BASH, "-ec", script], cwd=cwd, env=env, capture_output=True, text=True, timeout=600,
        check=False,
    )  # fmt: skip


def png(shade: int) -> bytes:
    """A plain 1280x720 PNG of one grey ``shade``: an image of the entry's own."""
    row = b"\x00" + bytes([shade]) * (1280 * 3)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    header = struct.pack(">IIBBBBB", 1280, 720, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(row * 720, 9))
        + chunk(b"IEND", b"")
    )


def make_own(folder: Path) -> None:
    """Step 5's README: every ``vth-template-placeholder`` replaced, in the text and in the pictures
    (a new image of the entry's own), and one picture the description shows."""
    readme = folder / "README.md"
    text = readme.read_text(encoding="utf-8")
    assert PLACEHOLDER_MARK in text
    assets = folder / "assets"
    for shade, path in enumerate(sorted(assets.rglob("*")) if assets.is_dir() else []):
        if path.is_file() and PLACEHOLDER_MARK.encode() in path.read_bytes():
            new = path.with_suffix(".png")
            path.unlink()
            new.write_bytes(png(20 * (shade + 1)))
            text = text.replace(f"assets/{path.name}", f"assets/{new.name}")
    assets.mkdir(exist_ok=True)
    (assets / "own.png").write_bytes(png(200))
    text = text.replace(PLACEHOLDER_MARK, "Acme, written for this test")
    text = re.sub(r"(?m)^summary: .*$", "summary: Acme, written for this test.", text)
    readme.write_text(f"{text}\n![A plain grey picture](assets/own.png)\n", encoding="utf-8")


def made_by_the_guide(kind: str, tmp_path: Path) -> tuple[Path, Path]:
    """A community copy, then the guide's step 2 (and, for a plugin, step 3's manifest); returns
    the checkout and the entry folder."""
    guide = PYTHON[kind]["guide"] if kind in PYTHON else "js-plugin.md"
    work = community_copy(tmp_path)
    body = steps(guide_text(guide))
    done = run_shell(fenced(body[2], "text"), work)
    assert done.returncode == 0, done.stdout + done.stderr
    folder = work / (PYTHON[kind]["folder"] if kind in PYTHON else PLUGIN_FOLDER)
    if kind == "page":
        (manifest,) = fenced(body[3], "json")
        (folder / "src" / "vth-plugin.json").write_text(manifest, encoding="utf-8")
    return work, folder


def text_files(folder: Path) -> list[Path]:
    return [
        p
        for p in folder.rglob("*")
        if p.is_file()
        and "__pycache__" not in p.parts
        and p.suffix not in {".webp", ".png", ".jpg"}
    ]


# ---------------------------------------------------------------------- the templates


@pytest.mark.parametrize("kind", sorted(PYTHON))
def test_a_template_has_a_valid_manifest_and_contacts_nothing(kind: str) -> None:
    spec = PYTHON[kind]
    folder = community_root() / "_template" / kind
    pyproject = (folder / "pyproject.toml").read_text(encoding="utf-8")
    manifest = parse_package_manifest(pyproject)
    assert manifest.kind == spec["manifest_kind"]
    assert all(host.endswith((".example", ".invalid")) for host in manifest.hosts)  # never resolve
    assert 'requires = ["setuptools>=77"]' in pyproject
    assert 'build-backend = "setuptools.build_meta"' in pyproject
    tops = {p.relative_to(folder).parts[0] for p in text_files(folder)}
    assert {"pyproject.toml", "src", "tests", "README.md"} <= tops
    assert not {"entry.json", "DESCRIPTION.txt", "CHANGELOG.md"} & tops
    for path in text_files(folder):
        text = path.read_text(encoding="utf-8")
        for host in re.findall(r"(?:https?|wss?)://([A-Za-z0-9.-]+)", text):
            prose = path.suffix == ".md"  # a page that names a host contacts nothing
            assert prose or host.endswith((".example", ".invalid")), f"{path}: {host}"
        assert not re.search(
            r"(?i)(api[_-]?key|secret|token|password)\s*=\s*['\"][A-Za-z0-9]{8,}", text
        )


def test_the_js_template_has_a_valid_manifest_and_opens_no_connection() -> None:
    src = community_root() / "_template" / "page" / "src"
    manifest = parse_js_manifest((src / "vth-plugin.json").read_text(encoding="utf-8"))
    assert (manifest.connect, manifest.host_api, manifest.version) == ((), 1, "1.0.0")
    allowed = {".html", ".js", ".css", ".json", ".svg", ".png", ".woff2", ".txt"}
    for path in src.rglob("*"):
        if path.is_file():
            assert path.suffix in allowed, f"{path} would be refused by js-install"
            assert not re.search(
                r"(?:https?|wss?)://[A-Za-z0-9]", path.read_text(encoding="utf-8")
            ), path


def test_the_js_guide_manifest_is_valid_and_names_the_plugin() -> None:
    (text,) = fenced(steps(guide_text("js-plugin.md"))[3], "json")
    manifest = parse_js_manifest(text)
    assert (manifest.name, manifest.version, manifest.connect) == ("acme-view", "1.0.0", ())


def _needs_node(kind: str) -> None:
    if kind != "page":
        return
    if shutil.which("node") is None:
        pytest.skip("the plugin checks need node")
    if not (community_root() / "scripts" / "js-host" / "node_modules").is_dir():
        pytest.skip(f"the plugin checks need jsdom: run `make install-js` in {COMMUNITY_VAR}")


@pytest.mark.parametrize("kind", [*sorted(PYTHON), "page"])
def test_the_entry_the_guide_makes_passes_make_check_once_it_is_your_own(
    kind: str, tmp_path: Path
) -> None:
    """Steps 2, 5 and 6: `make new`, then `make check` fails on the placeholders alone, then passes
    once they are the entry's own; then `make build`."""
    _needs_node(kind)
    work, folder = made_by_the_guide(kind, tmp_path)
    example = PYTHON[kind]["example"] if kind in PYTHON else "my-page"
    for path in text_files(folder):
        text = path.read_text(encoding="utf-8")
        assert example not in text and example.replace("-", "_") not in text, path
    guide = PYTHON[kind]["guide"] if kind in PYTHON else "js-plugin.md"
    check, build = [c for c in fenced(steps(guide_text(guide))[6], "text")[0].splitlines() if c]
    first = run_shell([check], work)
    found = set(re.findall(r"(?m)^ {5}([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+) ", first.stdout))
    assert first.returncode != 0
    assert found == {"ENT-PLACEHOLDER"}, first.stdout + first.stderr
    make_own(folder)
    done = run_shell([check], work)
    assert done.returncode == 0, done.stdout + done.stderr
    if kind in PYTHON and importlib.util.find_spec("pip") is None:
        return  # `make build` installs a package with pip, which this Python lacks
    built = run_shell([build], work)
    assert built.returncode == 0, built.stdout + built.stderr


def commit_all(work: Path) -> None:
    assert _git(work, "init", "-q").returncode == 0
    _git(work, "add", "-A")
    done = _git(work, "commit", "-q", "-m", "the entry, made by the guide")
    assert done.returncode == 0, done.stderr


def run_cli_line(
    line: str, replace: dict[str, str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> dict[str, Any]:
    """Run one ``vth ...`` line of a page through the CLI as a person at a terminal; its JSON data."""
    for old, new in replace.items():
        line = line.replace(old, new)
    tokens = shlex.split(as_typed(line))
    assert tokens[0] == "vth", line
    done = _cli(tokens[1:], monkeypatch, tmp_path, typed=True)
    assert done.exit_code == 0, f"{line}\n{done.stdout}"
    envelope = json.loads(done.stdout)
    assert envelope["ok"] is True, line
    data: dict[str, Any] = envelope["data"]
    return data


@pytest.mark.parametrize("kind", sorted(PYTHON))
def test_the_commands_of_a_guide_install_its_entry_from_a_repository(
    kind: str, real: _Real, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Steps 7 and 8: the dry run, the install and `list`, as printed, then `remove`."""
    spec = PYTHON[kind]
    work, folder = made_by_the_guide(kind, tmp_path)
    make_own(folder)
    for name in ("_template", "scripts", "mk", "Makefile", "CORE_REVISION"):
        target = work / name
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
    commit_all(work)
    url = real.publish(work)
    head = _head(work)
    swap = {"https://github.com/<you>/vth-community": url, "<commit>": head}
    body = steps(guide_text(spec["guide"]))
    lines = [line for n in (7, 8) for line in vth_lines(body[n]) if line.startswith("vth plugins ")]
    assert [line.split()[2] for line in lines] == ["install", "install", "list"]
    dry, installed, listed = (run_cli_line(line, swap, monkeypatch, tmp_path) for line in lines)
    assert dry["status"] == "dry_run"
    assert dry["manifest"]["kind"] == spec["manifest_kind"]
    assert dry["after"]["commit"] == head
    assert installed["status"] == "changed"
    (item,) = [i for i in listed["items"] if ids.pip_key(i["name"]) == ids.pip_key(PACKAGE_ID)]
    assert (item["status"], item["installed"], item["kind"]) == ("ok", True, spec["list_kind"])
    assert item["group"] == spec["group"]
    assert (item["source"]["folder"], item["source"]["commit"]) == (spec["folder"], head)
    assert item["provides"], "the package provides nothing"
    removed = run_cli_line("vth plugins remove <you>.acme", {}, monkeypatch, tmp_path)
    assert removed["status"] == "changed"
    after = run_cli_line("vth plugins list", {}, monkeypatch, tmp_path)
    assert ids.pip_key(PACKAGE_ID) not in [ids.pip_key(i["name"]) for i in after["items"]]


def test_the_commands_of_the_js_guide_install_its_entry_from_the_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Steps 7 and 8: `js-install --path` of the page's `src/`, dry run then real, and `js-list`."""
    work, _folder = made_by_the_guide("page", tmp_path)
    monkeypatch.chdir(work)
    body = steps(guide_text("js-plugin.md"))
    lines = [line for n in (7, 8) for line in vth_lines(body[n])]
    assert [line.split()[2] for line in lines] == ["js-install", "js-install", "js-list"]
    dry, installed, listed = (run_cli_line(line, {}, monkeypatch, tmp_path) for line in lines)
    assert dry["status"] == "dry_run"
    assert installed["status"] == "changed"
    assert installed["manifest"]["name"] == "acme-view"
    (row,) = listed["installed"]
    assert (row["plugin_id"], row["current"], row["status"]) == (
        f"{LOGIN}/acme-view",
        "1.0.0",
        "ok",
    )
    assert row["source"]["kind"] == "path"


# ---------------------------------------------------------------------- releases


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


class Raw:
    """The raw host of the fixture repository: a path on ``main`` from the working tree, and a path
    with a commit from that commit."""

    prefix = "/test/community/"

    def __init__(self, repo: Path) -> None:
        self.repo = repo

    def get(self, path: str, *, etag: str | None, limit: int, timeout: float = 10.0) -> Reply:
        assert path.startswith(self.prefix), path
        ref, _, name = path[len(self.prefix) :].partition("/")
        if ref == "main":
            file = self.repo / name
            return Reply(200, None, file.read_bytes()) if file.is_file() else Reply(404, None, b"")
        assert re.fullmatch(r"[0-9a-f]{40}", ref), path
        shown = _git(self.repo, "show", f"{ref}:{name}")
        if shown.returncode != 0:
            return Reply(404, None, b"")
        return Reply(200, None, shown.stdout.encode())


def test_the_fake_raw_host_answers_a_path_with_a_commit(git_home: Path, tmp_path: Path) -> None:
    assert _git(tmp_path, "init", "-q").returncode == 0
    (tmp_path / "a.txt").write_text("one\n", encoding="utf-8")
    _commit(tmp_path, "one")
    first = _head(tmp_path)
    (tmp_path / "a.txt").write_text("two\n", encoding="utf-8")
    raw = Raw(tmp_path)
    answers = [
        raw.get(f"/test/community/{path}", etag=None, limit=100)
        for path in ("main/a.txt", f"{first}/a.txt", f"{first}/b.txt", f"{'0' * 40}/a.txt")
    ]
    assert [(a.status, a.body) for a in answers] == [
        (200, b"two\n"), (200, b"one\n"), (404, b""), (404, b""),
    ]  # fmt: skip


RELEASED_PLUGIN = "kimnt93/acme-view"


def _plugin_version(repo: Path, version: str) -> None:
    """The code of ``version`` in the one place of the plugin, ``src/``."""
    folder = repo / "page" / "kimnt93" / "acme-view" / "src"
    folder.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema": "vth.plugin.v1", "name": "acme-view", "title": "Acme view", "version": version,
        "entry": "index.html", "icon": "plugin", "host_api": 1, "permissions": [], "connect": [],
        "sends": "Nothing leaves the browser.",
    }  # fmt: skip
    (folder / "vth-plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "index.html").write_text(f"<p>{version}</p>\n", encoding="utf-8")


def _by_hand(repo: Path, released: dict[str, str]) -> None:
    """A version 3 ``index.json`` of ``released``, version to commit."""
    line = {
        "kind": "page", "owner": "kimnt93", "name": "acme-view", "title": "Acme view",
        "latest": list(released)[-1],
        "versions": [{"version": v, "commit": commit} for v, commit in released.items()],
    }  # fmt: skip
    document = {
        "schema": "vth.plugin.catalog.v3", "revision": len(released),
        "generated_at": "2026-12-15T00:00:00Z", "entries": [line],
    }  # fmt: skip
    (repo / "index.json").write_text(json.dumps(document, indent=1), encoding="utf-8")


def _commit(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    done = _git(repo, "commit", "-q", "-m", message)
    assert done.returncode == 0, done.stderr


def vth_typed(line: str, monkeypatch: pytest.MonkeyPatch, data: Path) -> dict[str, Any]:
    """``line`` through the CLI as a person at a terminal, in the current ``HOME``."""
    from vector_trading.cli import runner
    from vector_trading.cli.main import app

    tokens = shlex.split(line)
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(sys, "argv", tokens)
    done = CliRunner().invoke(app, [*tokens[1:], "--json", "--home", str(data)])
    assert done.exit_code == 0, f"{line}\n{done.stdout}"
    envelope = json.loads(done.stdout.strip().splitlines()[-1])
    assert envelope["ok"] is True, line
    result: dict[str, Any] = envelope["data"]
    return result


def release_block(kind: str) -> list[str]:
    """The lines of the block of ``releases.md`` section 6 for a package or a JS plugin."""
    blocks = fenced(steps(guide_text("releases.md"))[6], "text")
    (block,) = [b for b in blocks if ("kimnt93/" in b) == (kind == "js")]
    return [line for line in block.splitlines() if line]


def run_release(
    repo: Path, publish: Callable[[str], None], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Publish 1.0.0, install it, publish 1.1.0, then the rest of section 6 as printed: find the
    update, take it, pin it and roll back to 1.0.0."""
    clock = Clock()
    source = RawSource(
        "github", "https://github.com/test/community", cache=tmp_path / "cache", clock=clock,
        http=Raw(repo), stage_url=repo.as_uri(),
    )  # fmt: skip
    monkeypatch.setattr(registry, "sources", lambda: (source,))
    store = tmp_path / "plugins-js"
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(store))
    data = tmp_path / "vth-data"
    install_old, versions, update, pin, back, prune = release_block("js")
    folder = js_plugins.plugin_folder(store, RELEASED_PLUGIN)

    def current() -> dict[str, Any]:
        found: dict[str, Any] = json.loads((folder / "current.json").read_text())
        return found

    publish("1.0.0")
    assert vth_typed(install_old, monkeypatch, data)["after"]["version"] == "1.0.0"
    publish("1.1.0")
    clock.now += FRESH_SECONDS + 1  # the copy of the catalog is ten minutes old
    listed = vth_typed(versions, monkeypatch, data)
    assert [(v["version"], v["installed"]) for v in listed["versions"]] == [
        ("1.1.0", False),
        ("1.0.0", True),
    ]
    taken = vth_typed(update, monkeypatch, data)
    assert (taken["before"]["version"], taken["after"]["version"]) == ("1.0.0", "1.1.0")
    assert vth_typed(pin, monkeypatch, data)["status"] == "changed"
    assert (current()["version"], current()["pinned"]) == ("1.1.0", True)
    rolled = vth_typed(back, monkeypatch, data)
    assert (rolled["before"]["version"], rolled["after"]["version"]) == ("1.1.0", "1.0.0")
    assert (current()["version"], current()["pinned"]) == ("1.0.0", True)
    assert vth_typed(prune, monkeypatch, data)["status"] == "unchanged"  # 1.0.0 and the one before
    assert sorted(p.name for p in folder.iterdir() if p.is_dir()) == ["1.0.0", "1.1.0"]


def test_the_release_commands_update_pin_and_roll_back_a_plugin(
    git_home: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Section 6 for a JS plugin, its ``index.json`` written by hand as the catalog workflow
    would: one commit per released version, and no folder for it."""
    repo = tmp_path / "community"
    repo.mkdir()
    assert _git(repo, "init", "-q").returncode == 0
    released: dict[str, str] = {}

    def publish(version: str) -> None:
        _plugin_version(repo, version)
        _commit(repo, f"release {version}")
        released[version] = _head(repo)
        _by_hand(repo, released)
        _commit(repo, f"chore(catalog): add {version}")

    run_release(repo, publish, monkeypatch, tmp_path)


def test_the_release_commands_work_on_what_the_catalog_generator_writes(
    git_home: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Section 6 on the community repository's own tools: `make new`, a higher version in the
    manifest and its note as the JS guide's step 10 says, and `index.json` written by
    `scripts/build_catalog.py`. A clone whose generator does not write version 3 is skipped."""
    repo = community_copy(tmp_path)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "VT_"))}
    made = subprocess.run(
        [sys.executable, "scripts/new_entry.py", "--type", "page", "--owner", "kimnt93",
         "--slug", "acme-view"],
        cwd=repo, env=env, capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip
    assert made.returncode == 0, made.stderr
    entry = repo / "page" / "kimnt93" / "acme-view"
    make_own(entry)
    assert _git(repo, "init", "-q").returncode == 0
    _commit(repo, "the tools and the plugin's entry")

    def publish(version: str) -> None:
        if version != "1.0.0":
            path = entry / "src" / "vth-plugin.json"
            manifest = json.loads(path.read_text())
            path.write_text(json.dumps({**manifest, "version": version}, indent=2) + "\n")
            log = (entry / "README.md").read_text()
            assert "\nchangelog:\n" in log
            note = f'\nchangelog:\n  "{version}": A fix.\n'
            (entry / "README.md").write_text(log.replace("\nchangelog:\n", note, 1))
            _commit(repo, f"release {version}")
        built = subprocess.run(
            [sys.executable, "scripts/build_catalog.py", "--repo", str(repo)],
            cwd=repo, env=env, capture_output=True, text=True, timeout=120, check=False,
        )  # fmt: skip
        assert built.returncode == 0, built.stdout + built.stderr
        _commit(repo, f"chore(catalog): write index.json for {version}")
        catalog = json.loads((repo / "index.json").read_text())
        if catalog["schema"] != CATALOG_SCHEMA_V3:
            pytest.skip(f"the generator of this clone writes {catalog['schema']}, not releases")
        (line,) = [p for p in catalog["entries"] if p["name"] == "acme-view"]
        assert line["latest"] == version

    run_release(repo, publish, monkeypatch, tmp_path)


def test_the_release_commands_update_pin_and_roll_back_a_package(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Section 6 for a package: the catalog of ``test_plugin_versions_python.py`` releases 1.0.0
    and 1.1.0 of its package, which stands in for the page's ``kimnt93.ppo``."""
    data = tmp_path / "vth-data"
    lines = [line.replace("kimnt93.ppo", EXEC) for line in release_block("package")]
    install_old, listing, update, pin, back, unpin = lines
    assert vth_typed(install_old, monkeypatch, data)["after"]["version"] == "1.0.0"
    (item,) = [i for i in vth_typed(listing, monkeypatch, data)["items"] if i["name"] == EXEC]
    assert (item["version"], item["latest"], item["update_available"]) == ("1.0.0", "1.1.0", True)
    assert vth_typed(update, monkeypatch, data)["after"]["version"] == "1.1.0"
    assert vth_typed(pin, monkeypatch, data)["status"] == "changed"
    assert vth_typed(back, monkeypatch, data)["after"]["version"] == "1.0.0"
    assert vth_typed(unpin, monkeypatch, data)["status"] == "changed"
