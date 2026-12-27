"""The community checker: one command that verifies an entry of any type (Spec 41 sections 6, 17).

    python -m vector_trading.extensions.check --type <kind> --entry <path> [--base REF] [--static]
                                              [--only STEP] [--catalog INDEX] [--yanked VERSION]
                                              [--repository DIR] [--place PATH]

``<kind>`` is one of the five kinds, ``profile``, ``connector``, ``dataset``, ``execution`` or
``page`` (a former name is read as its kind: ``plugin`` and ``js`` are ``page``, ``data`` and
``source`` are ``dataset``, ``broker`` is ``connector``). A ``dataset`` entry with a
``pyproject.toml`` is a Python package, else a recipe. ``<path>`` is the entry's folder in the
community repository (``<kind>/<owner>/<name>``; a package may also be in ``<owner>.<name>``). The
steps run in this order, each rule of ``rules.py`` in its step: (1) layout and the listing
(``README.md`` or ``entry.json``); (2) the manifest, and the Python-only rule (``PY-ONLY``: no
compiled code); (3) syntax; (4) the input to output contract on the entry's fixtures, offline; (5)
the HARD-CODE scan; (6) the SECRET scan, and with ``--base`` over every line added since ``REF``.
``--static`` skips step 4: **nothing of the author is imported or run**, which is the mode for an
untrusted contribution. Step 4 imports and runs the author's code in this process: run it only on
code you trust, or in a sandbox.

**Versions.** The code is in ``src/`` and the manifest states the one version of the entry: a
version is a release, not a folder (``ENT-VERSION-FOLDER``). When that version is released already,
the code must equal the release (``ENT-RELEASED``, ``check_release``): its files are read from the
git clone that holds the entry, or from ``--repository DIR`` with the entry in the folder ``--place
PATH`` of it, at the commit ``--catalog INDEX`` (``index.json``) lists or at the release tag. With
nothing to compare, the summary says why. When the catalog marks the version yanked, or ``--yanked
VERSION`` names it, only the secret scan reads the entry, and the summary says so.

Output: one line per finding, ``RULE-ID path:line message``, secrets redacted to their first four
characters and their length, then a summary line. Exit 0 when no ``fail`` rule fired (warnings
allowed), 1 when one did, 2 on a usage error or a clone without the history the release rule needs.
Nothing here opens a network connection: the contract runs use a transport that serves only the
entry's fixture, and ``git`` (for ``--base`` and the release rule) reads the local repository.

**Fixtures of the checker.** ``check_fixtures/<rule id>/{bad,good}/fixture.json`` names a base entry
by its form (``check_fixtures/_base/<form>/``, ``rules.FORMS``) and the files to add, change or
remove (a file's text may be a list of parts, joined, so that no secret pattern is written whole in
this repository), and optionally commits to make after the base (``history``), whose first commit
may carry a release tag (``tag``). ``materialize`` builds one in a folder; the command builds one
when ``--entry`` is such a fixture folder.
"""

from __future__ import annotations

import argparse
import json
import os
import re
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
from vector_trading.extensions.check_release import (
    clone_of,
    identity,
    listed_version,
    released_findings,
    shape_of_form,
    version_folder_findings,
)
from vector_trading.extensions.check_repo import FIXTURE_FILE, FIXTURES, materialize
from vector_trading.extensions.check_repo import git as _git
from vector_trading.extensions.check_syntax import step_manifest, step_syntax, yanked_folders
from vector_trading.extensions.check_worker import worker_contract, worker_hardcode
from vector_trading.extensions.contracts import (
    FILE_MAX_BYTES,
    FORMER_KINDS,
    plugin_kind,
)
from vector_trading.extensions.manifest import JsPluginManifest, PackageManifest, ships_manifest
from vector_trading.extensions.release import MANIFEST_OF, stated_version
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

#: The one version of a built-in profile entry (Spec 41 section 17.3): it has no file to state it.
BUILT_IN_VERSION: Final = "1.0.0"

#: The host behind the public mirror that the core's ``binance`` source reads.
_MIRRORED_HOSTS: Final = frozenset({"api.binance.com"})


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
        here = Path(folder)
        dirs[:] = sorted(d for d in dirs if d != ".git")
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
    #: The version the manifest states; empty when it states none.
    versions: tuple[str, ...] = ()
    package: PackageManifest | None = None
    project: dict[str, Any] = field(default_factory=dict)
    plugin: JsPluginManifest | None = None
    #: The ``market_id`` of a built-in profile: the core's own profile the entry stands for.
    built_in: str | None = None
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
    try:
        owner, name = identity(subject.type, subject.entry)
        ids.check_owner(owner, maintainer=owner == ids.MAINTAINER_OWNER)
        if subject.type in PACKAGE_FORMS:
            ids.check_slug(name)
        else:
            ids.check_js_name(name)
    except ConfigError as exc:
        return [Finding(".", 0, "ENT-OWNER", str(exc))]
    subject.owner, subject.slug = owner, name
    return []


def _versions(subject: Subject) -> None:
    """The one version of the entry, read once from its manifest (``release.stated_version``)."""
    subject.built_in = _built_in(subject)
    if subject.built_in is not None:
        subject.versions = (BUILT_IN_VERSION,)
        return
    shape = shape_of_form(subject.type)
    text = subject.files.text(MANIFEST_OF[shape])
    version = None if text is None else stated_version(shape, text)
    subject.versions = () if version is None else (version,)
    if shape == "package":
        try:
            project = tomllib.loads(text or "").get("project", {})
        except (tomllib.TOMLDecodeError, RecursionError):
            project = {}
        subject.project = project if isinstance(project, dict) else {}


def _built_in(subject: Subject) -> str | None:
    """The ``market_id`` a profile entry stands for when it is a built-in: an official entry
    (``profile/equitysi/<name>``) whose name, ``-`` read as ``_``, is a profile the core ships.
    Its catalog line has the locator ``built_in`` and it holds no ``profile.yaml``; an entry with a
    ``src/profile.yaml`` of its own is an ordinary one, which takes over the id."""
    from vector_trading.services.profiles import BUILTIN_DIR

    if subject.type != "profile" or not subject.official or subject.slug is None:
        return None
    if MANIFEST_OF["profile"] in subject.files.data:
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
            kind, subject.files.data, subject.versions, built_in=built_in, files_only=not built_in,
            identity=(subject.owner, subject.slug) if subject.owner and subject.slug else None,
        )  # fmt: skip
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
    out.extend(version_folder_findings(shape_of_form(subject.type), list(subject.files.data)))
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


def _step_released(
    subject: Subject, catalog: Path | None, repository: Path | None, place: str | None
) -> tuple[list[Finding], str | None]:
    """``ENT-RELEASED``, or why the entry was not compared with a release."""
    if subject.built_in is not None:
        return [], "a built-in profile holds no released file"
    version = subject.versions[0] if subject.versions else None
    listed = None
    if catalog is not None and version is not None:
        listed = listed_version(catalog, subject.type, subject.entry, version)
    clone = clone_of(subject.entry, repository, place)
    return released_findings(subject.type, subject.files.data, version, clone, listed)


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
        except (yaml.YAMLError, ValueError, RecursionError):
            return None, None
    else:
        try:
            document = json.loads(text)
        except (ValueError, RecursionError):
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
    from vector_trading.services.sources import CORE_SOURCES, MOVED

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
    # the package that takes over a core source is no copy of it
    plugin = f"{subject.owner}/{subject.slug}"
    cores = {id_: cls for id_, cls in CORE_SOURCES.items() if MOVED.get(id_) != plugin}
    return scan.Context(
        type=subject.type,
        hosts=frozenset(hosts),
        credentials=frozenset(credentials),
        origins=frozenset(subject.package.origins if subject.package is not None else ()),
        core_sources=frozenset(cores),
        core_hosts=frozenset(host for cls in cores.values() for host in cls.hosts or ())
        | (_MIRRORED_HOSTS if "binance" in cores else frozenset()),
        core_algos=frozenset(BUILTIN_ALGOS),
    )


def _worker_note(subject: Subject) -> tuple[str, ...]:
    """The note for a dataset package without credentials that does not ship its manifest: a worker
    downloads from an installed source only when it can read there that it needs none."""
    if subject.type != "data" or subject.package is None or subject.package.credentials:
        return ()
    if ships_manifest(subject.files.text("pyproject.toml") or ""):
        return ()
    return (
        "the package has credentials = [] but does not ship its pyproject.toml, so downloads "
        "from it stay on the main and no worker takes them; add license-files = "
        '["LICENSE", "pyproject.toml"] to [project].',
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
    #: The version of the entry when it is yanked; ``all_yanked``: only the secret scan ran.
    skipped: tuple[str, ...] = ()
    all_yanked: bool = False
    #: Why the entry was not compared with a release; ``None`` when it was, or was not asked to be.
    not_compared: str | None = None
    #: What the author may want to know; a note breaks no rule.
    notes: tuple[str, ...] = ()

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
            lines.append("the version of the entry is yanked: only the secret scan read it.")
        if self.not_compared is not None:
            lines.append(f"not compared with a release: {self.not_compared}.")
        lines += [f"note: {note}" for note in self.notes]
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
    repository: Path | None = None,
    place: str | None = None,
) -> Report:
    """Check the entry folder ``entry`` of the kind ``type_`` (one of the five, a former kind name
    or a form). ``static`` runs no author code; ``only`` runs one step (``frame`` is the data
    contract step); ``base`` adds the history scan. Only the secret scan reads an entry whose
    version ``yanked`` names or the catalog ``catalog`` marks yanked. ``repository`` is the git
    clone whose releases the entry is compared with and ``place`` the folder of the entry in it
    (``""`` for its root); by default the clone that holds the entry."""
    if type_ not in TYPES and type_ not in FORMER_KINDS and type_ not in FORMS:
        raise ConfigError(f"--type must be one of {', '.join(TYPES)}; found {type_!r}.")
    if not entry.is_dir() or entry.is_symlink():
        raise ConfigError(f"--entry {entry} is not a folder.")
    type_ = form_of(type_, package=(entry / "pyproject.toml").is_file())
    files = _read(entry)
    skipped = yanked_folders(type_, entry, yanked, catalog)
    subject = Subject(type_, entry, files)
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
    not_compared: str | None = None
    for step in STEPS:
        if skipped and step != "secret":
            continue
        found = steps[step]()
        if step in wanted:
            findings.extend(sorted(set(found)))
        if step == "entry" and step in wanted:
            found, not_compared = _step_released(subject, catalog, repository, place)
            findings.extend(found)
    order = {item.id: n for n, item in enumerate(RULES)}
    findings.sort(key=lambda f: (STEPS.index(rule(f.rule).step), order[f.rule], f))
    notes = () if skipped or "manifest" not in wanted else _worker_note(subject)
    return Report(tuple(findings), skipped, bool(skipped), not_compared, notes)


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
        "--catalog",
        type=Path,
        help="The catalog (index.json): the release of the version, and whether it is yanked.",
    )
    parser.add_argument(
        "--yanked", action="append", default=[], metavar="VERSION",
        help="This version is yanked: read the entry with the secret scan alone (repeatable).",
    )  # fmt: skip
    parser.add_argument(
        "--repository", type=Path, metavar="DIR",
        help="The git clone whose releases the entry is compared with (default: the clone that "
        "holds the entry).",
    )  # fmt: skip
    parser.add_argument(
        "--place", metavar="PATH", help='The entry\'s folder in that clone ("" for its root).'
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        with tempfile.TemporaryDirectory(prefix="vth-check-") as scratch:
            entry: Path = args.entry
            base = args.base
            if (entry / FIXTURE_FILE).is_file() and entry.resolve().is_relative_to(FIXTURES):
                form, entry, made = materialize(entry, Path(scratch))
                if KIND_OF_FORM[form] != plugin_kind(args.type_):  # type: ignore[index]
                    raise ConfigError(
                        f"the fixture is a {KIND_OF_FORM[form]} entry, "  # type: ignore[index]
                        f"not {args.type_}."
                    )
                base = base or made
            report = run(
                args.type_, entry, base=base, static=args.static, only=args.only,
                yanked=args.yanked, catalog=args.catalog, repository=args.repository,
                place=args.place,
            )  # fmt: skip
    except ConfigError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    sys.stdout.write(report.text())
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
