"""The manifest and syntax steps of the community checker (``check.py``, steps 2 and 3).

The manifest: a package's ``[tool.vth]`` and ``[project]`` (kind, ``adjusted`` for a data source,
the id as its name, its entry points inside its own module), and the ``vth-plugin.json``,
``profile.yaml`` or ``dataset.json`` of each version of a copy kind. The syntax: Python, JSON and
YAML parse, a plugin's JavaScript passes ``node --check`` (it parses and runs nothing), its HTML
passes the host's content security policy, it calls only the ``vth`` namespaces its permissions
name, and an execution algorithm passes the engine's lint."""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import tomllib
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import yaml

from vector_trading.errors import ConfigError
from vector_trading.extensions import entry as entries
from vector_trading.extensions import ids
from vector_trading.extensions.contracts import GROUP_OF_KIND, parse_dataset
from vector_trading.extensions.manifest import parse_js_manifest, parse_package_manifest
from vector_trading.extensions.rules import CATALOG_KIND_OF, KIND_OF, PACKAGE_TYPES, Finding

if TYPE_CHECKING:
    from vector_trading.extensions.check import Subject

__all__ = ["step_manifest", "step_syntax"]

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


# ---------------------------------------------------------------------------- (2) the manifest


def _tool_text(table: dict[str, Any]) -> str:
    """``[tool.vth]`` written back as TOML for the core's parser (strings, integers, booleans and
    lists of them, which JSON writes as valid TOML)."""
    lines = ["[tool.vth]"]
    for key, value in table.items():
        lines.append(f"{json.dumps(str(key))} = {json.dumps(value)}")
    return "\n".join(lines) + "\n"


def _package_manifest(subject: Subject) -> list[Finding]:
    text = subject.files.text("pyproject.toml")
    if text is None:
        return [Finding("pyproject.toml", 0, "MAN-PARSE", "is missing or not UTF-8 text.")]
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        return [Finding("pyproject.toml", 0, "MAN-PARSE", f"is not valid TOML ({exc}).")]
    tool = document.get("tool")
    table = dict(tool.get("vth") or {}) if isinstance(tool, dict) else {}
    adjusted = table.pop("adjusted", None)
    try:
        subject.package = parse_package_manifest(_tool_text(table) if table else text)
    except ConfigError as exc:
        return [Finding("pyproject.toml", 0, "MAN-PARSE", str(exc))]
    out: list[Finding] = []
    wanted = CATALOG_KIND_OF[subject.type]
    if subject.package.kind != wanted:
        out.append(
            Finding("pyproject.toml", 0, "MAN-KIND",
                    f"[tool.vth] kind is {subject.package.kind}; a {subject.type} entry is "
                    f"{wanted}.")
        )  # fmt: skip
    if subject.type == "data":
        if not isinstance(adjusted, bool):
            out.append(
                Finding("pyproject.toml", 0, "MAN-ADJUSTED",
                        "[tool.vth] adjusted = true or false: are the prices adjusted for splits "
                        "and dividends?")
            )  # fmt: skip
        subject.adjusted = adjusted if isinstance(adjusted, bool) else None
    elif adjusted is not None:
        out.append(
            Finding("pyproject.toml", 0, "MAN-PARSE", "adjusted is a field of a data source only.")
        )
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


def _copy_manifests(subject: Subject) -> list[Finding]:
    if not subject.versions:
        return [Finding(".", 0, "MAN-PARSE", "no version folder <major.minor.patch>/.")]
    name = {"plugin": "vth-plugin.json", "profile": "profile.yaml", "dataset": "dataset.json"}
    out: list[Finding] = []
    for version in subject.versions:
        path = f"{version}/{name[subject.type]}"
        text = subject.files.text(path)
        if text is None:
            out.append(Finding(path, 0, "MAN-PARSE", "is missing or not UTF-8 text."))
            continue
        try:
            if subject.type == "plugin":
                manifest = parse_js_manifest(text)
                named = subject.slug or manifest.name
                if manifest.version != version or manifest.name != named:
                    raise ConfigError(
                        f"names {manifest.name} {manifest.version}; the folder is "
                        f"{named}/{version}."
                    )
                subject.plugin = manifest
            elif subject.type == "profile":
                entries.check_profile_text(text)
            else:
                parse_dataset(text)
        except ConfigError as exc:
            out.append(Finding(path, 0, "MAN-PARSE", str(exc)))
    return out


def step_manifest(subject: Subject) -> list[Finding]:
    found = (
        _package_manifest(subject) if subject.type in PACKAGE_TYPES else _copy_manifests(subject)
    )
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
            except ValueError as exc:
                out.append(Finding(path, getattr(exc, "lineno", 0), "SYN-JSON", f"{exc}."))
        elif name.endswith((".yaml", ".yml")):
            try:
                yaml.safe_load(text)
            except yaml.YAMLError as exc:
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
    out: list[Finding] = []
    if subject.plugin is None:
        return []
    held = set(subject.plugin.permissions)
    connect = subject.plugin.connect
    for number, line in enumerate(text.splitlines(), 1):
        for match in _JS_NAMESPACE.finditer(line):
            needed = _JS_NAMESPACES[match.group(1)]
            if needed not in held:
                out.append(
                    Finding(path, number, "JS-API",
                            f"calls vth.{match.group(1)} without the permission {needed}.")
                )  # fmt: skip
        if not connect:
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
