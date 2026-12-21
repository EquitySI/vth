"""The community checker: one command that verifies an entry of any type (Spec 41 sections 6, 17).

    python -m vector_trading.extensions.check --type <kind> --entry <path> [--base REF] [--static]
                                              [--only STEP] [--catalog INDEX] [--yanked VERSION]

``<kind>`` is one of the five kinds, ``profile``, ``connector``, ``dataset``, ``execution`` or
``page`` (a former name is read as its kind: ``plugin`` and ``js`` are ``page``, ``data`` and
``source`` are ``dataset``, ``broker`` is ``connector``). A ``dataset`` entry with a
``pyproject.toml`` is a Python package, else a recipe. ``<path>`` is the entry's folder in the
community repository (``page/<owner>/<name>``, ``dataset/<owner>/<name>``, or a version 1 folder
such as ``data/<owner>.<slug>``). The steps run in this order, each rule of ``rules.py`` in its
step: (1) layout and the listing (``README.md`` or ``entry.json``); (2) the manifest, and the
Python-only rule (``PY-ONLY``: no compiled code); (3) syntax; (4) the input to output contract on
the entry's fixtures, offline; (5) the HARD-CODE scan; (6) the SECRET scan, and with ``--base`` over
every line added since ``REF``. ``--static`` skips step 4: **nothing of the author is imported or
run**, which is the mode for an untrusted contribution. Step 4 imports and runs the author's code in
this process: run it only on code you trust, or in a sandbox.

**Versions.** Each version folder is checked against its own manifest. Steps 1 to 5 skip the folder
of a version ``--catalog INDEX`` (``index.json``) marks yanked, or ``--yanked VERSION`` names; the
secret scan still reads it. The summary names them; an entry with no version left to check passes.

Output: one line per finding, ``RULE-ID path:line message``, secrets redacted to their first four
characters and their length, then a summary line. Exit 0 when no ``fail`` rule fired (warnings
allowed), 1 when one did, 2 on a usage error. Nothing here opens a network connection: the contract
runs use a transport that serves only the entry's fixture, and ``git`` (for ``--base``) reads the
local repository.

**Fixtures of the checker.** ``check_fixtures/<rule id>/{bad,good}/fixture.json`` names a base entry
by its form (``check_fixtures/_base/<form>/``, ``rules.FORMS``) and the files to add, change or
remove (a file's text may be a list of parts, joined, so that no secret pattern is written whole in
this repository), and optionally commits to make after the base (``history``). ``materialize``
builds one in a folder; the command builds one when ``--entry`` is such a fixture folder.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable, Collection, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from vector_trading.errors import ConfigError
from vector_trading.extensions import entry as entries
from vector_trading.extensions import ids, scan
from vector_trading.extensions.check_contract import step_contract
from vector_trading.extensions.check_syntax import step_manifest, step_syntax, yanked_folders
from vector_trading.extensions.check_worker import worker_contract, worker_hardcode
from vector_trading.extensions.contracts import (
    DATASET_HOSTS,
    FILE_MAX_BYTES,
    FORMER_KINDS,
    plugin_kind,
)
from vector_trading.extensions.manifest import JsPluginManifest, PackageManifest
from vector_trading.extensions.rules import (
    CATALOG_KIND_OF,
    COMMUNITY_TAG,
    FORMS,
    KIND_OF_FORM,
    PACKAGE_FORMS,
    PLACEHOLDER_MARK,
    RULES,
    STEPS,
    TYPES,
    Finding,
    Form,
    Step,
    form_of,
    rule,
)
from vector_trading.lazy import yaml

__all__ = ["BUILT_IN_VERSION", "FIXTURES", "Report", "main", "materialize", "run"]

#: The fixtures of the checker's own rules.
FIXTURES: Final = Path(__file__).with_name("check_fixtures")
#: The one version of a built-in profile entry (Spec 41 section 17.3): it has no version folder.
BUILT_IN_VERSION: Final = "1.0.0"

_TOP_FOLDER: Final = {"execution": "execution", "data": "data", "broker": "broker"}
_SEMVER = re.compile(r"\d{1,9}\.\d{1,9}\.\d{1,9}(?:-[0-9A-Za-z.-]{1,32})?")
_CORE_HOSTS: Final = frozenset(
    {
        *(url.removeprefix("https://") for url in DATASET_HOSTS.values()),
        "api.binance.com",
        "fapi.binance.com",
        "scanner.tradingview.com",
    }
)
_GIT_TIMEOUT: Final = 60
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


def _read(entry: Path, skip: Collection[str] = ()) -> Files:
    files = Files()
    for folder, dirs, names in os.walk(entry):
        here = Path(folder)
        dirs[:] = sorted(d for d in dirs if d != ".git" and not (here == entry and d in skip))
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
    """What the checker knows of the entry so far. ``type`` is its form (``rules.FORMS``), which
    the steps read; ``kind`` is its kind."""

    type: Form
    entry: Path
    files: Files
    owner: str | None = None
    slug: str | None = None
    versions: tuple[str, ...] = ()
    package: PackageManifest | None = None
    project: dict[str, Any] = field(default_factory=dict)
    plugin: JsPluginManifest | None = None
    #: The manifest of each version folder of a plugin whose ``vth-plugin.json`` parses.
    plugins: dict[str, JsPluginManifest] = field(default_factory=dict)
    #: The ``market_id`` of a built-in profile: the core's own profile the entry stands for.
    built_in: str | None = None
    #: The yanked version folders the steps skip.
    skipped: tuple[str, ...] = ()
    manifest_ok: bool = False
    syntax_ok: bool = True

    @property
    def official(self) -> bool:
        return self.owner == ids.MAINTAINER_OWNER

    @property
    def kind(self) -> str:
        return KIND_OF_FORM[self.type]


# ------------------------------------------------------------------------------- (1) the entry


def _owner_and_name(subject: Subject) -> list[Finding]:
    name = subject.entry.name
    try:
        if subject.type in PACKAGE_FORMS:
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
    if subject.type in PACKAGE_FORMS:
        text = subject.files.text("pyproject.toml")
        try:
            project = tomllib.loads(text or "").get("project", {})
        except tomllib.TOMLDecodeError:
            project = {}
        subject.project = project if isinstance(project, dict) else {}
        version = subject.project.get("version")
        subject.versions = (version,) if isinstance(version, str) else ()
    else:
        subject.built_in = _built_in(subject)
        if subject.built_in is not None:
            subject.versions = (BUILT_IN_VERSION,)
            return
        tops = {path.split("/", 1)[0] for path in subject.files.data if "/" in path}
        subject.versions = tuple(sorted(v for v in tops if _SEMVER.fullmatch(v)))


def _built_in(subject: Subject) -> str | None:
    """The ``market_id`` a profile entry stands for when it is a built-in: an official entry
    (``profiles/equitysi/<name>``) whose name, ``-`` read as ``_``, is a profile the core ships.
    Its catalog line has the locator ``built_in`` and it holds no ``profile.yaml``."""
    from vector_trading.services.profiles import BUILTIN_DIR

    if subject.type != "profile" or not subject.official or subject.slug is None:
        return None
    market = subject.slug.replace("-", "_")
    if not entries.BUILT_IN_ID.fullmatch(market) or not (BUILTIN_DIR / f"{market}.yaml").is_file():
        return None
    return market


def _step_entry(subject: Subject) -> list[Finding]:
    out = _owner_and_name(subject)
    _versions(subject)
    for link in subject.files.links:
        out.append(Finding(link, 0, "ENT-FILE", "is a symbolic link; an entry holds plain files."))
    kind = CATALOG_KIND_OF[subject.type]
    built_in = subject.built_in is not None
    try:
        checked = entries.check_entry(
            kind, subject.files.data, subject.versions, built_in=built_in, files_only=not built_in
        )
        tags: tuple[str, ...] | None = checked.entry.tags
        license_id: str | None = checked.entry.license
    except ConfigError as exc:
        out.append(Finding(_listing_file(subject), 0, "ENT-FILE", str(exc)))
        tags, license_id = _loose_entry(subject)
    if subject.owner is not None and not subject.official:
        if tags is not None and COMMUNITY_TAG not in tags:
            out.append(
                Finding(_listing_file(subject), 0, "ENT-TAG",
                        f"a community entry carries the tag {COMMUNITY_TAG} in tags.")
            )  # fmt: skip
        if license_id == "Proprietary":
            out.append(
                Finding(_listing_file(subject), 0, "ENT-LICENSE",
                        "Proprietary is for official entries; pick an open license.")
            )  # fmt: skip
    if "_template" not in subject.entry.resolve().parts:
        mark = PLACEHOLDER_MARK.encode()
        for path, data in sorted(subject.files.data.items()):
            if mark in data:
                out.append(
                    Finding(path, 0, "ENT-PLACEHOLDER",
                            "still holds the template's placeholder; replace it with the real "
                            "content.")
                )  # fmt: skip
    return out


def _listing_file(subject: Subject) -> str:
    """``README.md`` for a version 2 entry, ``entry.json`` for a version 1 one."""
    data = subject.files.data
    return "README.md" if "README.md" in data and "entry.json" not in data else "entry.json"


def _loose_entry(subject: Subject) -> tuple[tuple[str, ...] | None, str | None]:
    """The tags and license of a listing the template refused, when they are readable."""
    text = subject.files.text(_listing_file(subject)) or ""
    document: Any = None
    if _listing_file(subject) == "README.md":
        match = re.match(r"\A---[ \t]*\r?\n(.*?)\r?\n---", text, re.DOTALL)
        try:
            document = yaml.safe_load(match.group(1)) if match else None
        except yaml.YAMLError:
            return None, None
    else:
        try:
            document = json.loads(text)
        except ValueError:
            return None, None
    if not isinstance(document, dict):
        return None, None
    tags, license_id = document.get("tags"), document.get("license")
    return (
        tuple(t for t in tags if isinstance(t, str)) if isinstance(tags, list) else None,
        license_id if isinstance(license_id, str) else None,
    )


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


def _step_secret(subject: Subject, files: Files, base: str | None) -> list[Finding]:
    out: list[Finding] = []
    for path, data in sorted(files.data.items()):
        if scan.secret_file(path.rsplit("/", 1)[-1], data):
            out.append(
                Finding(path, 0, "SEC-FILE",
                        "is a secret file; delete it, rotate what it held, keep it out of git.")
            )  # fmt: skip
    present: set[str] = set()
    for path, text in files.texts():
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
        "PATH": os.environ.get("PATH", ""), "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_GLOBAL": os.devnull, "HOME": str(entry), "LC_ALL": "C",
    }  # fmt: skip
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
    #: The yanked versions the run skipped; ``all_yanked``: they were every version of the entry.
    skipped: tuple[str, ...] = ()
    all_yanked: bool = False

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
        if self.skipped:
            lines.append(
                f"skipped yanked versions ({len(self.skipped)}): {', '.join(self.skipped)}."
            )
        if self.all_yanked:
            lines.append("every version of the entry is yanked: no version folder was checked.")
        lines.append(f"{len(self.failed)} failed, {len(self.warnings)} warnings.")
        return "\n".join(lines) + "\n"


def run(
    type_: str,
    entry: Path,
    *,
    base: str | None = None,
    static: bool = False,
    only: str | None = None,
    yanked: Collection[str] = (),
    catalog: Path | None = None,
) -> Report:
    """Check the entry folder ``entry`` of the kind ``type_`` (one of the five, a former kind name
    or a form). ``static`` runs no author code; ``only`` runs one step (``frame`` is the data
    contract step); ``base`` adds the history scan. Only the secret scan reads a version folder
    ``yanked`` names or the catalog ``catalog`` marks yanked."""
    if type_ not in TYPES and type_ not in FORMER_KINDS and type_ not in FORMS:
        raise ConfigError(f"--type must be one of {', '.join(TYPES)}; found {type_!r}.")
    if not entry.is_dir() or entry.is_symlink():
        raise ConfigError(f"--entry {entry} is not a folder.")
    type_ = form_of(type_, package=(entry / "pyproject.toml").is_file())
    files = _read(entry)
    skipped = yanked_folders(type_, entry, yanked, catalog)
    subject = Subject(type_, entry, _read(entry, skipped) if skipped else files, skipped=skipped)
    wanted: set[str] = set(STEPS) if only is None else {"contract" if only == "frame" else only}
    if only == "frame" and type_ != "data":
        raise ConfigError("--only frame checks a dataset package (a data source).")
    if static and only in ("contract", "frame"):
        raise ConfigError("--static runs no author code, so it has no contract step.")
    steps: dict[Step, Callable[[], list[Finding]]] = {
        "entry": lambda: _step_entry(subject),
        "manifest": lambda: step_manifest(subject) + scan.compiled_findings(subject.files.data),
        "syntax": lambda: step_syntax(subject),
        "contract": lambda: [] if static else step_contract(subject) + worker_contract(subject),
        "hardcode": lambda: _step_hardcode(subject) + worker_hardcode(subject),
        "secret": lambda: _step_secret(subject, files, base),
    }
    findings: list[Finding] = []
    for step in STEPS:
        found = steps[step]()
        if step in wanted:
            findings.extend(sorted(set(found)))
    order = {item.id: n for n, item in enumerate(RULES)}
    findings.sort(key=lambda f: (STEPS.index(rule(f.rule).step), order[f.rule], f))
    return Report(tuple(findings), skipped, all_yanked=bool(skipped) and not subject.versions)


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
    for rel, size in change.get("pad", {}).items():
        target = root / rel
        line = "// " + "x" * 96 + "\n"
        missing = max(0, int(size) - target.stat().st_size)
        target.write_text(
            target.read_text(encoding="utf-8") + line * (missing // len(line) + 1), encoding="utf-8"
        )


def materialize(fixture: Path, dest: Path) -> tuple[str, Path, str | None]:
    """Build the fixture folder ``fixture`` under ``dest``: ``(form, entry folder, base ref)``.

    ``fixture.json`` is ``{"type", "entry", "files", "remove", "pad", "history"}``, ``type`` being
    the form of the base entry (``rules.FORMS``): ``_base/<type>/`` is copied to ``dest/<entry>``
    (by default the folder of ``kimnt93``'s ``demo`` of that type), then the files beside
    ``fixture.json`` and the ``files`` and ``remove`` of the document are applied, and each file of
    ``pad`` grows by comment lines to at least its size in bytes (no large file sits in this
    repository). With ``history`` (a list of such changes) ``dest`` becomes a git repository whose
    first commit is the base ref, and each change is one more commit."""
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
    parser.add_argument(
        "--type", required=True, choices=(*TYPES, *FORMER_KINDS), dest="type_",
        help="The entry's kind; a former name (plugin, data, broker, js, source) is its kind.",
    )  # fmt: skip
    parser.add_argument("--entry", required=True, type=Path, help="The entry's folder.")
    parser.add_argument("--base", help="Also scan every line added since this git ref.")
    parser.add_argument(
        "--static", action="store_true", help="Run no author code: skip the contract step."
    )
    parser.add_argument("--only", choices=(*STEPS, "frame"), help="Run one step.")
    parser.add_argument(
        "--catalog", type=Path, help="The catalog (index.json): skip the versions it marks yanked."
    )
    parser.add_argument(
        "--yanked", action="append", default=[], metavar="VERSION",
        help="Skip this version folder, marked yanked in the catalog (repeatable).",
    )  # fmt: skip
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        with tempfile.TemporaryDirectory(prefix="vth-check-") as scratch:
            entry: Path = args.entry
            base = args.base
            if (entry / _FIXTURE_FILE).is_file() and entry.resolve().is_relative_to(FIXTURES):
                form, entry, made = materialize(entry, Path(scratch))
                if KIND_OF_FORM[form] != plugin_kind(args.type_):  # type: ignore[index]
                    raise ConfigError(
                        f"the fixture is a {KIND_OF_FORM[form]} entry, "  # type: ignore[index]
                        f"not {args.type_}."
                    )
                base = base or made
            report = run(
                args.type_, entry, base=base, static=args.static, only=args.only,
                yanked=args.yanked, catalog=args.catalog,
            )  # fmt: skip
    except ConfigError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    sys.stdout.write(report.text())
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
