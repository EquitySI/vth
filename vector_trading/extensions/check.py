"""The community checker: one command that verifies an entry of any type (Spec 41 sections 6, 17).

    python -m vector_trading.extensions.check --type <type> --entry <path> [--base REF] [--static]
                                              [--only STEP]

``<type>`` is ``execution``, ``data``, ``broker``, ``plugin``, ``profile`` or ``dataset``;
``<path>`` is the entry's folder in the community repository (``data/<owner>.<slug>``,
``plugins/<owner>/<name>``, ...). The steps run in this order, each rule of ``rules.py`` in its
step: (1) layout and ``entry.json``; (2) the manifest; (3) syntax; (4) the input to output contract
on the entry's fixtures, offline; (5) the HARD-CODE scan; (6) the SECRET scan, and with ``--base``
over every line added since ``REF``. ``--static`` skips step 4: **nothing of the author is imported
or run**, which is the mode for an untrusted contribution. Step 4 imports and runs the author's code
in this process: run it only on code you trust, or in a sandbox.

Output: one line per finding, ``RULE-ID path:line message``, secrets redacted to their first four
characters and their length, then a summary line. Exit 0 when no ``fail`` rule fired (warnings
allowed), 1 when one did, 2 on a usage error. Nothing here opens a network connection: the contract
runs use a transport that serves only the entry's fixture, and ``git`` (for ``--base``) reads the
local repository.

**Fixtures of the checker.** ``check_fixtures/<rule id>/{bad,good}/fixture.json`` names a base
entry (``check_fixtures/_base/<type>/``) and the files to add, change or remove (a file's text may
be a list of parts, joined, so that no secret pattern is written whole in this repository), and
optionally commits to make after the base (``history``). ``materialize`` builds one in a folder;
the command builds one when ``--entry`` is such a fixture folder.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Final

import httpx
import yaml

from vector_trading.errors import ConfigError
from vector_trading.extensions import entry as entries
from vector_trading.extensions import ids, scan
from vector_trading.extensions.contracts import (
    DATASET_HOSTS,
    FILE_MAX_BYTES,
    GROUP_OF_KIND,
    DownloadRequest,
    Http,
    Kind,
    parse_dataset,
)
from vector_trading.extensions.manifest import (
    JsPluginManifest,
    PackageManifest,
    parse_js_manifest,
    parse_package_manifest,
)
from vector_trading.extensions.rules import (
    PACKAGE_TYPES,
    RULES,
    STEPS,
    TYPES,
    Finding,
    Step,
    rule,
)

__all__ = [
    "FIXTURES",
    "Report",
    "main",
    "materialize",
    "run",
]

#: The fixtures of the checker's own rules.
FIXTURES: Final = Path(__file__).with_name("check_fixtures")

_CATALOG_KIND: Final = {
    "execution": "execution",
    "data": "source",
    "broker": "connector",
    "plugin": "js",
    "profile": "profile",
    "dataset": "dataset",
}
_KIND: Final[dict[str, Kind]] = {"execution": "execution", "data": "source", "broker": "connector"}
_TOP_FOLDER: Final = {"execution": "execution", "data": "data", "broker": "broker"}
_SEMVER = re.compile(r"\d{1,9}\.\d{1,9}\.\d{1,9}(?:-[0-9A-Za-z.-]{1,32})?")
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
_CORE_HOSTS: Final = frozenset(
    {
        *(url.removeprefix("https://") for url in DATASET_HOSTS.values()),
        "api.binance.com",
        "fapi.binance.com",
        "scanner.tradingview.com",
    }
)
_CALENDAR_WEEK: Final = ("2026-01-05", "2026-01-11")
_GIT_TIMEOUT: Final = 60
_NODE_TIMEOUT: Final = 20
_FIXTURE_FILE: Final = "fixture.json"
#: Where a fixture of each type sits in a community repository, unless it names its own folder.
_FIXTURE_ENTRY: Final = {
    "execution": "execution/kimnt93.demo",
    "data": "data/kimnt93.demo",
    "broker": "broker/kimnt93.demo",
    "plugin": "plugins/kimnt93/demo",
    "profile": "profiles/kimnt93/demo",
    "dataset": "datasets/kimnt93/demo",
}
_CHECK_FIXTURE: Final = "tests/fixtures/check.json"


# ------------------------------------------------------------------------------------- reading


@dataclass
class Files:
    """The files of an entry: relative path to bytes (at most ``FILE_MAX_BYTES + 1`` read), and
    the symbolic links found, which are never followed."""

    data: dict[str, bytes] = field(default_factory=dict)
    links: list[str] = field(default_factory=list)

    def text(self, path: str) -> str | None:
        raw = self.data.get(path)
        if raw is None or b"\0" in raw:
            return None
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return None

    def texts(self) -> Iterator[tuple[str, str]]:
        for path in sorted(self.data):
            text = self.text(path)
            if text is not None:
                yield path, text


def _read(entry: Path) -> Files:
    files = Files()
    for folder, dirs, names in os.walk(entry):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        here = Path(folder)
        for name in sorted(names) + [d for d in dirs if (here / d).is_symlink()]:
            path = here / name
            rel = path.relative_to(entry).as_posix()
            if path.is_symlink():
                files.links.append(rel)
                continue
            with path.open("rb") as handle:
                files.data[rel] = handle.read(FILE_MAX_BYTES + 1)
        dirs[:] = [d for d in dirs if not (here / d).is_symlink()]
    return files


@dataclass
class Subject:
    """What the checker knows of the entry so far."""

    type: str
    entry: Path
    files: Files
    owner: str | None = None
    slug: str | None = None
    versions: tuple[str, ...] = ()
    package: PackageManifest | None = None
    adjusted: bool | None = None
    project: dict[str, Any] = field(default_factory=dict)
    plugin: JsPluginManifest | None = None
    manifest_ok: bool = False
    syntax_ok: bool = True

    @property
    def official(self) -> bool:
        return self.owner == ids.MAINTAINER_OWNER


# ------------------------------------------------------------------------------- (1) the entry


def _owner_and_name(subject: Subject) -> list[Finding]:
    name = subject.entry.name
    try:
        if subject.type in PACKAGE_TYPES:
            owner, dot, slug = name.partition(".")
            if dot:
                ids.check_owner(owner, maintainer=owner == ids.MAINTAINER_OWNER)
                ids.check_slug(slug)
                subject.owner, subject.slug = owner, slug
            else:
                folder = f"{_TOP_FOLDER[subject.type]}/{name}"
                legacy = [p for p in ids.LEGACY.values() if p.folder == folder]
                if not legacy:
                    raise ConfigError(f"the folder must be <owner>.<slug>; found {name!r}.")
                subject.owner, subject.slug = ids.MAINTAINER_OWNER, legacy[0].slug
        else:
            owner = subject.entry.parent.name
            ids.check_owner(owner, maintainer=owner == ids.MAINTAINER_OWNER)
            ids.check_js_name(name)
            subject.owner, subject.slug = owner, name
    except ConfigError as exc:
        return [Finding(".", 0, "ENT-OWNER", str(exc))]
    return []


def _versions(subject: Subject) -> None:
    if subject.type in PACKAGE_TYPES:
        text = subject.files.text("pyproject.toml")
        try:
            project = tomllib.loads(text or "").get("project", {})
        except tomllib.TOMLDecodeError:
            project = {}
        subject.project = project if isinstance(project, dict) else {}
        version = subject.project.get("version")
        subject.versions = (version,) if isinstance(version, str) else ()
    else:
        tops = {path.split("/", 1)[0] for path in subject.files.data if "/" in path}
        subject.versions = tuple(sorted(v for v in tops if _SEMVER.fullmatch(v)))


def _step_entry(subject: Subject) -> list[Finding]:
    out = _owner_and_name(subject)
    _versions(subject)
    for link in subject.files.links:
        out.append(Finding(link, 0, "ENT-FILE", "is a symbolic link; an entry holds plain files."))
    kind = _CATALOG_KIND[subject.type]
    try:
        checked = entries.check_entry_files(kind, subject.files.data, subject.versions)
        tags: tuple[str, ...] | None = checked.entry.tags
        license_id: str | None = checked.entry.license
    except ConfigError as exc:
        out.append(Finding("entry.json", 0, "ENT-FILE", str(exc)))
        tags, license_id = _loose_entry(subject.files.text("entry.json"))
    if subject.owner is not None and not subject.official:
        if tags is not None and entries.COMMUNITY_TAG not in tags:
            out.append(
                Finding("entry.json", 0, "ENT-TAG",
                        f"a community entry carries the tag {entries.COMMUNITY_TAG} in tags.")
            )  # fmt: skip
        if license_id == "Proprietary":
            out.append(
                Finding("entry.json", 0, "ENT-LICENSE",
                        "Proprietary is for official entries; pick an open license.")
            )  # fmt: skip
    if "_template" not in subject.entry.resolve().parts:
        mark = entries.PLACEHOLDER_MARK.encode()
        for path, data in sorted(subject.files.data.items()):
            if mark in data:
                out.append(
                    Finding(path, 0, "ENT-PLACEHOLDER",
                            "still holds the template's placeholder; replace it with the real "
                            "content.")
                )  # fmt: skip
    return out


def _loose_entry(text: str | None) -> tuple[tuple[str, ...] | None, str | None]:
    """The tags and license of an ``entry.json`` the template refused, when they are readable."""
    try:
        document = json.loads(text or "")
    except ValueError:
        return None, None
    if not isinstance(document, dict):
        return None, None
    tags = document.get("tags")
    license_id = document.get("license")
    return (
        tuple(t for t in tags if isinstance(t, str)) if isinstance(tags, list) else None,
        license_id if isinstance(license_id, str) else None,
    )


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
    wanted = _CATALOG_KIND[subject.type]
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
    group = GROUP_OF_KIND[_KIND[subject.type]]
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


def _step_manifest(subject: Subject) -> list[Finding]:
    found = (
        _package_manifest(subject) if subject.type in PACKAGE_TYPES else _copy_manifests(subject)
    )
    subject.manifest_ok = not found
    return found


# ------------------------------------------------------------------------------- (3) the syntax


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


def _step_syntax(subject: Subject) -> list[Finding]:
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


# ----------------------------------------------------------------------------- (4) the contract


@contextlib.contextmanager
def _imported(entry: Path) -> Iterator[None]:
    """``<entry>/src`` importable for the duration, and the ``vth`` namespace forgotten before and
    after, so that two entries never see each other's modules."""

    def forget() -> None:
        for name in [n for n in sys.modules if n == "vth" or n.startswith("vth.")]:
            del sys.modules[name]
        importlib.invalidate_caches()

    saved = list(sys.path)
    forget()
    sys.path.insert(0, str(entry / "src"))
    try:
        yield
    finally:
        sys.path[:] = saved
        forget()


def _load(value: str) -> Any:
    module, _, attribute = value.partition(":")
    target: Any = importlib.import_module(module.strip())
    for part in attribute.strip().split("."):
        if part:
            target = getattr(target, part)
    return target


def _entry_points(subject: Subject) -> list[str]:
    if subject.package is None:
        return []
    points = subject.project.get("entry-points", {})
    values = points.get(GROUP_OF_KIND[_KIND[subject.type]]) if isinstance(points, dict) else None
    return [str(values[key]) for key in sorted(values)] if isinstance(values, dict) else []


def _fixture_http(entry: Path) -> tuple[Http, dict[str, Any]] | str:
    """The fixture transport of a source: ``tests/fixtures/check.json`` is ``{"request": {market,
    symbols, interval, start, end}, "responses": [{url, status, json | text}]}``. A request is
    answered by the first response whose ``url`` starts the request's URL; any other request is
    refused, as a network is never reached."""
    path = entry / _CHECK_FIXTURE
    if not path.is_file() or path.is_symlink():
        return f"there is no {_CHECK_FIXTURE}: give the fixture request and responses."
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        answers = list(document["responses"])
        wanted = dict(document["request"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return f"{_CHECK_FIXTURE} is not a fixture ({type(exc).__name__})."

    def serve(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        for answer in answers:
            if isinstance(answer, dict) and url.startswith(str(answer.get("url", "\0"))):
                status = int(answer.get("status", 200))
                if "json" in answer:
                    body = json.dumps(answer["json"])  # NaN and infinity stay as JSON allows
                    headers = {"Content-Type": "application/json"}
                    return httpx.Response(status, text=body, headers=headers)
                return httpx.Response(status, text=str(answer.get("text", "")))
        raise httpx.ConnectError(f"no fixture answers {url[:120]}", request=request)

    return Http(transport=httpx.MockTransport(serve), retries=0), wanted


def _stamp(text: Any) -> datetime:
    when = datetime.fromisoformat(str(text))
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def _run_source(subject: Subject, cls: Any) -> list[Finding]:
    from vector_trading.extensions import testing

    out: list[Finding] = []
    try:
        testing.check_source(cls)
    except testing.ExtensionCheckError as exc:
        return [Finding("src", 0, "CON-SOURCE", p) for p in exc.problems]
    built = _fixture_http(subject.entry)
    if isinstance(built, str):
        return [Finding(_CHECK_FIXTURE, 0, "CON-FRAME", built)]
    http, wanted = built
    try:
        request = DownloadRequest(
            source=cls.id,
            market=str(wanted["market"]),
            symbols=[str(s) for s in wanted["symbols"]],
            interval=str(wanted["interval"]),
            start=_stamp(wanted["start"]),
            end=_stamp(wanted["end"]),
        )
        frame = cls(http).load(request, None)
    except Exception as exc:  # the author's code: any failure is a finding
        return [
            Finding(_CHECK_FIXTURE, 0, "CON-FRAME", f"load failed: {type(exc).__name__}: {exc}")
        ]
    for problem in testing.check_frame(frame):
        out.append(Finding(_CHECK_FIXTURE, 0, "CON-FRAME", problem))
    return out


def _run_package(subject: Subject) -> list[Finding]:
    from vector_trading.extensions import testing

    out: list[Finding] = []
    rule_id = {"data": "CON-SOURCE", "execution": "CON-ALGO", "broker": "CON-CONNECTOR"}
    with _imported(subject.entry):
        for value in _entry_points(subject):
            try:
                target = _load(value)
            except Exception as exc:  # the author's import
                out.append(
                    Finding("pyproject.toml", 0, rule_id[subject.type],
                            f"importing {value} failed: {type(exc).__name__}: {exc}")
                )  # fmt: skip
                continue
            try:
                if subject.type == "data":
                    out.extend(_run_source(subject, target))
                elif subject.type == "execution":
                    testing.check_algo(target, lint=False)
                else:
                    testing.check_connector(target)
            except testing.ExtensionCheckError as exc:
                out.extend(Finding("src", 0, rule_id[subject.type], p) for p in exc.problems)
    return out


def _run_profile(subject: Subject) -> list[Finding]:
    from vector_trading import _core
    from vector_trading.services.profiles import parse_profile

    out: list[Finding] = []
    for version in subject.versions:
        path = f"{version}/profile.yaml"
        try:
            profile = parse_profile(subject.files.text(path) or "")
            days = _core.TradingCalendar(profile).trading_days(*_CALENDAR_WEEK)
        except Exception as exc:  # the core's loader reports every problem in its message
            out.append(Finding(path, 0, "CON-PROFILE", f"{type(exc).__name__}: {exc}"[:500]))
            continue
        if not days:
            out.append(
                Finding(path, 0, "CON-PROFILE",
                        f"has no trading day from {_CALENDAR_WEEK[0]} to {_CALENDAR_WEEK[1]}.")
            )  # fmt: skip
    return out


def _offline() -> Http:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("the checker is offline", request=request)

    return Http(transport=httpx.MockTransport(refuse), retries=0)


def _run_dataset(subject: Subject) -> list[Finding]:
    from vector_trading.services.sources.binance import BinanceSource
    from vector_trading.services.sources.dnse import DnseSource
    from vector_trading.services.sources.yahoo import YahooSource

    classes: dict[str, Any] = {"binance": BinanceSource, "dnse": DnseSource, "yahoo": YahooSource}
    out: list[Finding] = []
    for version in subject.versions:
        path = f"{version}/dataset.json"
        recipe = parse_dataset(subject.files.text(path) or "")
        for n, item in enumerate(recipe.requests):
            where = f"requests[{n}]"
            source = classes[item.source](_offline())
            if item.group is not None:
                if item.market not in [m.id for m in source.markets]:
                    out.append(
                        Finding(path, 0, "CON-DATASET",
                                f"{where}: {item.source} has no market {item.market}.")
                    )  # fmt: skip
                continue
            start = datetime.combine(date.fromisoformat(item.start), datetime.min.time(), UTC)
            request = DownloadRequest(
                source=item.source,
                market=item.market,
                symbols=list(item.symbols),
                interval=item.interval,
                start=start,
                end=start + timedelta(days=30),
            )
            try:
                source.check(request)
                chunks = source.plan(request)
            except Exception as exc:  # the core's sources refuse with their own errors
                out.append(Finding(path, 0, "CON-DATASET", f"{where}: {type(exc).__name__}: {exc}"))
                continue
            if not chunks:
                out.append(Finding(path, 0, "CON-DATASET", f"{where}: plans no chunk."))
    return out


def _step_contract(subject: Subject) -> list[Finding]:
    if not subject.manifest_ok or not subject.syntax_ok:
        return []
    if subject.type in PACKAGE_TYPES:
        return _run_package(subject)
    if subject.type == "profile":
        return _run_profile(subject)
    if subject.type == "dataset":
        return _run_dataset(subject)
    return []


# -------------------------------------------------------------------------- (5) and (6) the scans


def _context(subject: Subject) -> scan.Context:
    from vector_trading.services.execution.algos import BUILTIN_ALGOS
    from vector_trading.services.sources.binance import BinanceSource
    from vector_trading.services.sources.dnse import DnseSource
    from vector_trading.services.sources.synthetic import SyntheticSource
    from vector_trading.services.sources.tradingview import TradingViewSource
    from vector_trading.services.sources.yahoo import YahooSource

    hosts: set[str] = set()
    credentials: set[str] = set()
    if subject.package is not None:
        hosts.update(subject.package.hosts)
        hosts.update(h.partition(":")[0] for h in subject.package.hosts)
        credentials.update(subject.package.credentials)
    if subject.plugin is not None:
        for origin in subject.plugin.connect:
            host = origin.split("://", 1)[1]
            hosts.update({host, host.partition(":")[0]})
    cores = (BinanceSource, DnseSource, SyntheticSource, TradingViewSource, YahooSource)
    return scan.Context(
        type=subject.type,
        hosts=frozenset(hosts),
        credentials=frozenset(credentials),
        core_sources=frozenset(str(c.id) for c in cores),
        core_hosts=_CORE_HOSTS,
        core_algos=frozenset(BUILTIN_ALGOS),
    )


def _step_hardcode(subject: Subject) -> list[Finding]:
    ctx = _context(subject)
    out: list[Finding] = []
    for path, text in subject.files.texts():
        out.extend(scan.hardcode_findings(path, text, ctx))
    if subject.type == "data" and subject.package is not None:
        shared = sorted(set(subject.package.hosts) & ctx.core_hosts)
        if shared:
            out.append(
                Finding("pyproject.toml", 0, "W-BUILTIN-SOURCE",
                        f"hosts {', '.join(shared)} are a core source's; prefer the built-in "
                        "source (vth data sources).")
            )  # fmt: skip
    return out


def _secret_message(secret: scan.Secret) -> str:
    return (
        f"{secret.label} {scan.redact(secret.value)}: treat it as leaked, rotate it, then remove "
        "it from the file and the history."
    )


def _step_secret(subject: Subject, base: str | None) -> list[Finding]:
    out: list[Finding] = []
    for path, data in sorted(subject.files.data.items()):
        if scan.secret_file(path.rsplit("/", 1)[-1], data):
            out.append(
                Finding(path, 0, "SEC-FILE",
                        "is a secret file; delete it, rotate what it held, keep it out of git.")
            )  # fmt: skip
    present: set[str] = set()
    for path, text in subject.files.texts():
        for secret in scan.secrets_in(path, enumerate(text.splitlines(), 1)):
            present.add(secret.value)
            out.append(Finding(path, secret.line, secret.rule, _secret_message(secret)))
    if base is not None:
        out.extend(_history(subject.entry, base, present))
    return out


def _git(entry: Path, *args: str) -> subprocess.CompletedProcess[str]:
    git = shutil.which("git")
    if git is None:
        raise ConfigError("--base needs git, which is not installed.")
    env = {
        "PATH": os.environ.get("PATH", ""),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "HOME": str(entry),
        "LC_ALL": "C",
    }
    return subprocess.run(  # noqa: S603
        [git, "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-C", str(entry),
         *args],
        capture_output=True, text=True, timeout=_GIT_TIMEOUT, env=env, check=False,
        encoding="utf-8", errors="replace",
    )  # fmt: skip


def _history(entry: Path, base: str, present: set[str]) -> list[Finding]:
    """``SEC-HISTORY``: the secret rules over every line added by a commit of ``base..HEAD`` under
    the entry; a secret that is still in a file is already reported there."""
    if base.startswith("-"):
        raise ConfigError(f"--base {base!r} is not a git ref.")
    done = _git(
        entry, "log", "-p", "--no-color", "--no-ext-diff", "--no-textconv", "--unified=0",
        "--format=%x00commit %H", "--relative", f"{base}..HEAD", "--", ".",
    )  # fmt: skip
    if done.returncode != 0:
        raise ConfigError(f"git log {base}..HEAD failed: {done.stderr.strip()[:300]}")
    out: list[Finding] = []
    path, commit, line = "", "", 0
    for raw in done.stdout.splitlines():
        if raw.startswith("\0commit "):
            commit = raw.split()[1][:12]
        elif raw.startswith("+++ "):
            path = raw[4:].removeprefix("b/")
        elif raw.startswith("@@"):
            match = re.search(r"\+(\d+)", raw)
            line = int(match.group(1)) if match else 0
        elif raw.startswith("+"):
            for secret in scan.secrets_in(path, [(line, raw[1:])]):
                if secret.value not in present:
                    message = f"commit {commit} added {_secret_message(secret)}"
                    out.append(Finding(path, secret.line, "SEC-HISTORY", message))
            line += 1
    return sorted(set(out))


# ---------------------------------------------------------------------------------- the runner


@dataclass(frozen=True)
class Report:
    """The findings of one run, in the order of the steps, and the exit code."""

    findings: tuple[Finding, ...]

    @property
    def failed(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if rule(f.rule).level == "fail")

    @property
    def warnings(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if rule(f.rule).level == "warn")

    @property
    def exit_code(self) -> int:
        return 1 if self.failed else 0

    def rules(self) -> set[str]:
        return {f.rule for f in self.findings}

    def text(self) -> str:
        lines = [f.text() for f in self.findings]
        lines.append(f"{len(self.failed)} failed, {len(self.warnings)} warnings.")
        return "\n".join(lines) + "\n"


def run(
    type_: str,
    entry: Path,
    *,
    base: str | None = None,
    static: bool = False,
    only: str | None = None,
) -> Report:
    """Check the entry folder ``entry`` of ``type_``. ``static`` runs no author code; ``only``
    runs one step (``frame`` is the data contract step); ``base`` adds the history scan."""
    if type_ not in TYPES:
        raise ConfigError(f"--type must be one of {', '.join(TYPES)}; found {type_!r}.")
    if not entry.is_dir() or entry.is_symlink():
        raise ConfigError(f"--entry {entry} is not a folder.")
    subject = Subject(type_, entry, _read(entry))
    wanted: set[str] = set(STEPS) if only is None else {"contract" if only == "frame" else only}
    if only == "frame" and type_ != "data":
        raise ConfigError("--only frame checks a data source.")
    if static and only in ("contract", "frame"):
        raise ConfigError("--static runs no author code, so it has no contract step.")
    steps: dict[Step, Callable[[], list[Finding]]] = {
        "entry": lambda: _step_entry(subject),
        "manifest": lambda: _step_manifest(subject),
        "syntax": lambda: _step_syntax(subject),
        "contract": lambda: [] if static else _step_contract(subject),
        "hardcode": lambda: _step_hardcode(subject),
        "secret": lambda: _step_secret(subject, base),
    }
    findings: list[Finding] = []
    for step in STEPS:
        found = steps[step]()
        if step in wanted:
            findings.extend(sorted(set(found)))
    order = {item.id: n for n, item in enumerate(RULES)}
    findings.sort(key=lambda f: (STEPS.index(rule(f.rule).step), order[f.rule], f))
    return Report(tuple(findings))


# ---------------------------------------------------------------------------------- fixtures


def _apply(root: Path, change: dict[str, Any]) -> None:
    for rel in change.get("remove", []):
        target = root / rel
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        else:
            target.unlink(missing_ok=True)
    for rel, content in change.get("files", {}).items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        text = "".join(content) if isinstance(content, list) else str(content)
        target.write_text(text, encoding="utf-8")


def materialize(fixture: Path, dest: Path) -> tuple[str, Path, str | None]:
    """Build the fixture folder ``fixture`` under ``dest``: ``(type, entry folder, base ref)``.

    ``fixture.json`` is ``{"type", "entry", "files", "remove", "history"}``: the base entry
    ``_base/<type>/`` is copied to ``dest/<entry>`` (by default the folder of ``kimnt93``'s
    ``demo`` of that type), then the files beside ``fixture.json`` and the ``files`` and
    ``remove`` of the document are applied. With ``history`` (a list of such
    changes) ``dest`` becomes a git repository whose first commit is the base ref, and each change
    is one more commit."""
    document = json.loads((fixture / _FIXTURE_FILE).read_text(encoding="utf-8"))
    type_ = str(document["type"])
    entry = dest / str(document.get("entry") or _FIXTURE_ENTRY[type_])
    shutil.copytree(FIXTURES / "_base" / type_, entry)
    for item in sorted(fixture.rglob("*")):
        rel = item.relative_to(fixture)
        if item.is_file() and rel.as_posix() != _FIXTURE_FILE:
            (entry / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(item, entry / rel)
    _apply(entry, document)
    history = document.get("history")
    if not history:
        return type_, entry, None
    ident = ["-c", "user.name=vth-check", "-c", "user.email=check@vth.invalid"]
    _git(dest, "init", "-q")
    _git(dest, "add", "-A")
    _git(dest, *ident, "commit", "-q", "-m", "base")
    base = _git(dest, "rev-parse", "HEAD").stdout.strip()
    for n, change in enumerate(history):
        _apply(entry, change)
        _git(dest, "add", "-A")
        _git(dest, *ident, "commit", "-q", "-m", f"change {n + 1}")
    return type_, entry, base


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m vector_trading.extensions.check",
        description="Check a community entry: layout, manifest, syntax, contract, hard-coded "
        "values and secrets (Spec 41 section 17).",
    )
    parser.add_argument("--type", required=True, choices=TYPES, dest="type_")
    parser.add_argument("--entry", required=True, type=Path, help="The entry's folder.")
    parser.add_argument("--base", help="Also scan every line added since this git ref.")
    parser.add_argument(
        "--static", action="store_true", help="Run no author code: skip the contract step."
    )
    parser.add_argument("--only", choices=(*STEPS, "frame"), help="Run one step.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        with tempfile.TemporaryDirectory(prefix="vth-check-") as scratch:
            entry: Path = args.entry
            base = args.base
            if (entry / _FIXTURE_FILE).is_file() and entry.resolve().is_relative_to(FIXTURES):
                kind, entry, made = materialize(entry, Path(scratch))
                if kind != args.type_:
                    raise ConfigError(f"the fixture is a {kind} entry, not {args.type_}.")
                base = base or made
            report = run(args.type_, entry, base=base, static=args.static, only=args.only)
    except ConfigError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    sys.stdout.write(report.text())
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
