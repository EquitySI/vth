"""The manifest and syntax steps of the community checker (``check.py``, steps 2 and 3).

The manifest: a package's ``[tool.vth]`` and ``[project]`` (kind, ``adjusted`` for a data source,
the id as its name, its entry points inside its own module), and the ``vth-plugin.json``,
``profile.yaml``, ``execution-profile.yaml`` or ``dataset.json`` in ``src/`` of the other kinds;
each states the version of the entry. The syntax: Python, JSON and YAML parse, a plugin's JavaScript
passes ``node --check`` (it parses and runs nothing), its HTML passes the host's content security
policy, it calls only the ``vth`` namespaces its permissions name, and an execution algorithm passes
the engine's lint. An entry whose version the catalog (``index.json``) marks yanked is read by the
secret scan alone (``yanked_folders``)."""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
from collections.abc import Collection
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING, Final

import yaml

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.check_release import listed_version, shape_of_form
from vector_trading.extensions.check_worker import worker_file
from vector_trading.extensions.contracts import GROUP_OF_KIND, parse_dataset
from vector_trading.extensions.execution_profile_file import parse_execution_profile_file
from vector_trading.extensions.manifest import parse_js_manifest, parse_package_manifest
from vector_trading.extensions.profile_file import parse_profile_file
from vector_trading.extensions.release import MANIFEST_OF, stated_version
from vector_trading.extensions.rules import KIND_OF, PACKAGE_FORMS, Finding, Form

if TYPE_CHECKING:
    from vector_trading.extensions.check import Subject

__all__ = ["step_manifest", "step_syntax", "yanked_folders"]

_JS_NAMESPACES: Final = {
    "market": "market.read",
    "system": "system.read",
    "usage": "usage.read",
    "broker": "broker.read",
}
_JS_NAMESPACE = re.compile(r"\bvth\.(market|system|usage|broker)\b")
_JS_NET = re.compile(
    r"(?<![\w$.])(fetch\s*\(|WebSocket\b|XMLHttpRequest\b|EventSource\b)|sendBeacon\s*\("
    r"|(?<![\w$.])import\s*\(|window\.open\s*\("
)
_NODE_TIMEOUT: Final = 20


# -------------------------------------------------------------------------- the yanked version


def yanked_folders(
    type_: Form, entry: Path, named: Collection[str], catalog: Path | None
) -> tuple[str, ...]:
    """The version the manifest of the entry states, when ``named`` holds it or the catalog
    ``catalog`` (``index.json``, version 1, 2 or 3) marks it yanked; else nothing. (A version was
    a folder once, hence the name.)"""
    shape = shape_of_form(type_)
    manifest = entry / MANIFEST_OF[shape]
    if manifest.is_symlink() or not manifest.is_file():
        return ()
    version = stated_version(shape, manifest.read_text(encoding="utf-8", errors="replace"))
    if version is None:
        return ()
    listed = None if catalog is None else listed_version(catalog, type_, entry, version)
    if version in named or (listed is not None and listed[0].get("yanked") is True):
        return (version,)
    return ()


# ---------------------------------------------------------------------------- (2) the manifest


def _package_manifest(subject: Subject) -> list[Finding]:
    text = subject.files.text("pyproject.toml")
    if text is None:
        return [Finding("pyproject.toml", 0, "MAN-PARSE", "is missing or not UTF-8 text.")]
    try:
        subject.package = parse_package_manifest(text)
    except ConfigError as exc:
        return [Finding("pyproject.toml", 0, "MAN-PARSE", str(exc))]
    out: list[Finding] = []
    if not subject.versions:
        out.append(
            Finding("pyproject.toml", 0, "MAN-PARSE",
                    "[project] states no version: write version = \"1.0.0\" there, not under "
                    "dynamic.")
        )  # fmt: skip
    wanted = KIND_OF[subject.type]
    if subject.package.kind != wanted:
        out.append(
            Finding("pyproject.toml", 0, "MAN-KIND",
                    f"[tool.vth] kind is {subject.package.kind}; this entry is a {wanted}.")
        )  # fmt: skip
    if subject.type == "data" and subject.package.adjusted is None:
        out.append(
            Finding("pyproject.toml", 0, "MAN-ADJUSTED",
                    "[tool.vth] adjusted = true or false: are the prices adjusted for splits "
                    "and dividends?")
        )  # fmt: skip
    out.extend(_package_names(subject))
    return out


def _package_names(subject: Subject) -> list[Finding]:
    if subject.owner is None or subject.slug is None or subject.package is None:
        return []
    out: list[Finding] = []
    legacy = ids.legacy_package(str(subject.project.get("name", "")))
    module = ids.import_path(subject.owner, subject.slug)
    if legacy is None:
        expected = f"{subject.owner}.{subject.slug}"
        if ids.pip_key(str(subject.project.get("name", ""))) != ids.pip_key(expected):
            out.append(
                Finding("pyproject.toml", 0, "MAN-NAME",
                        f"[project].name must be the id {expected}.")
            )  # fmt: skip
        folder = "src/" + module.replace(".", "/")
        if f"{folder}/__init__.py" not in subject.files.data:
            out.append(Finding(folder, 0, "MAN-NAME", "the package's __init__.py is missing."))
        above = [p for p in ("src/vth/__init__.py",) if p in subject.files.data]
        for path in above:
            out.append(
                Finding(path, 0, "MAN-NAME",
                        "vth is an implicit namespace package: remove this file.")
            )  # fmt: skip
    group = GROUP_OF_KIND[KIND_OF[subject.type]]
    points = subject.project.get("entry-points", {})
    values = points.get(group) if isinstance(points, dict) else None
    if not isinstance(values, dict) or not values:
        out.append(
            Finding("pyproject.toml", 0, "MAN-ENTRYPOINT",
                    f"no entry point in [project.entry-points.\"{group}\"].")
        )  # fmt: skip
    elif legacy is None:
        for key, value in sorted(values.items()):
            target = str(value).partition(":")[0]
            if target != module and not target.startswith(f"{module}."):
                out.append(
                    Finding("pyproject.toml", 0, "MAN-ENTRYPOINT",
                            f"entry point {key} = {value!r} is outside {module}.")
                )  # fmt: skip
    return out


def _copy_manifest(subject: Subject) -> list[Finding]:
    """The manifest in ``src/`` of a kind of plain files; it states the version."""
    if subject.built_in is not None:
        return []  # the core's own profile: the contract step loads it
    path = MANIFEST_OF[shape_of_form(subject.type)]
    text = subject.files.text(path)
    if text is None:
        return [Finding(path, 0, "MAN-PARSE", "is missing or not UTF-8 text.")]
    try:
        if subject.type == "plugin":
            manifest = parse_js_manifest(text)
            if subject.slug is not None and manifest.name != subject.slug:
                raise ConfigError(f"names {manifest.name}; the folder is {subject.slug}.")
            subject.plugin = manifest
        elif subject.type == "profile":
            parse_profile_file(text, src=True)
        elif subject.type == "execution-profile":
            parse_execution_profile_file(subject.files.data[path], name=subject.slug)
        else:
            parse_dataset(text, src=True)
    except ConfigError as exc:
        return [Finding(path, 0, "MAN-PARSE", str(exc))]
    except RecursionError:
        return [Finding(path, 0, "MAN-PARSE", "is nested too deeply.")]
    return []


def step_manifest(subject: Subject) -> list[Finding]:
    found = _package_manifest(subject) if subject.type in PACKAGE_FORMS else _copy_manifest(subject)
    subject.manifest_ok = not found
    return found


# ------------------------------------------------------------------------------ (3) the syntax


def _data_url(value: str) -> bool:
    return value.strip().lower().startswith("data:")


class _Html(HTMLParser):
    """Collects what the host's content security policy would block: inline script and handlers,
    and files loaded from a URL."""

    def __init__(self) -> None:
        super().__init__()
        self.problems: list[tuple[int, str]] = []
        self._in_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        line = self.getpos()[0]
        named = dict(attrs)
        for key, value in attrs:
            if key.startswith("on"):
                self.problems.append((line, f"an inline handler {key}=."))
            remote = value is not None and re.match(r"(?i)\s*(?:[a-z]+:|//)", value) is not None
            if key in ("src", "href") and remote and value and not _data_url(value):
                self.problems.append((line, f"loads {value[:80]} from a URL."))
        if tag == "script":
            self._in_script = True
            if not named.get("src"):
                self.problems.append((line, "an inline script; put it in a .js file."))

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._in_script = False

    def handle_data(self, data: str) -> None:
        if self._in_script and data.strip():
            self.problems.append((self.getpos()[0], "an inline script; put it in a .js file."))


def _node_check(path: Path) -> str | None:
    """``None`` when ``node --check`` accepts the file (it parses, it runs nothing)."""
    node = shutil.which("node")
    if node is None:
        return "node is not installed; install Node.js to check the syntax of a plugin."
    try:
        done = subprocess.run(  # noqa: S603
            [node, "--check", str(path)],
            capture_output=True,
            text=True,
            timeout=_NODE_TIMEOUT,
            env={"PATH": os.environ.get("PATH", "")},
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"node --check did not finish ({type(exc).__name__})."
    if done.returncode == 0:
        return None
    lines = [line for line in done.stderr.splitlines() if "Error" in line]
    return (lines[0] if lines else "node --check refused it.")[:300]


def step_syntax(subject: Subject) -> list[Finding]:
    out: list[Finding] = []
    for path, text in subject.files.texts():
        name = path.rsplit("/", 1)[-1]
        if name.endswith(".py"):
            try:
                ast.parse(text, filename=path)
            except SyntaxError as exc:
                out.append(Finding(path, exc.lineno or 0, "SYN-PYTHON", f"{exc.msg}."))
                subject.syntax_ok = False
        elif name.endswith(".json") and name != "entry.json":
            try:
                json.loads(text)
            except (ValueError, RecursionError) as exc:
                out.append(Finding(path, getattr(exc, "lineno", 0), "SYN-JSON", f"{exc}."))
        elif name.endswith((".yaml", ".yml")):
            try:
                yaml.safe_load(text)
            except (yaml.YAMLError, ValueError, RecursionError) as exc:
                mark = getattr(exc, "problem_mark", None)
                out.append(Finding(path, (mark.line + 1) if mark else 0, "SYN-YAML", "not YAML."))
        if subject.type != "plugin":
            continue
        if name.endswith((".js", ".mjs")):
            problem = _node_check(subject.entry / path)
            if problem is not None:
                out.append(Finding(path, 0, "SYN-JS", problem))
        if name.endswith((".html", ".htm")):
            parser = _Html()
            parser.feed(text)
            for line, message in parser.problems:
                out.append(Finding(path, line, "SYN-HTML", f"has {message}"))
        if name.endswith((".js", ".mjs", ".html", ".htm")):
            out.extend(_js_api(subject, path, text))
    if subject.type == "execution":
        out.extend(_lint(subject))
    return out


def _js_api(subject: Subject, path: str, text: str) -> list[Finding]:
    """``JS-API`` and ``JS-NET`` against the manifest of the entry."""
    out: list[Finding] = []
    manifest = subject.plugin
    if manifest is None:
        return []
    held = set(manifest.permissions)
    connect = manifest.connect
    worker = worker_file(subject, path)  # a worker's network calls are HC-NET's (check_worker)
    for number, line in enumerate(text.splitlines(), 1):
        for match in _JS_NAMESPACE.finditer(line):
            needed = _JS_NAMESPACES[match.group(1)]
            if needed not in held:
                out.append(
                    Finding(path, number, "JS-API",
                            f"calls vth.{match.group(1)} without the permission {needed}.")
                )  # fmt: skip
        if not connect and not worker:
            for match in _JS_NET.finditer(line):
                out.append(
                    Finding(path, number, "JS-NET",
                            f"uses {match.group(0).rstrip('( ')} with an empty connect.")
                )  # fmt: skip
    return out


def _lint(subject: Subject) -> list[Finding]:
    from vector_trading.services.execution.plugins import lint_algo

    out: list[Finding] = []
    for path in sorted(subject.files.data):
        if path.startswith("src/") and path.endswith(".py"):
            try:
                problems = lint_algo(subject.entry / path)
            except (OSError, SyntaxError, ValueError):
                continue
            for problem in problems:
                out.append(Finding(path, _line_of(problem), "SYN-LINT", problem.split(": ", 1)[-1]))
    return out


def _line_of(problem: str) -> int:
    match = re.search(r":(\d+)\b", problem)
    return int(match.group(1)) if match else 0
