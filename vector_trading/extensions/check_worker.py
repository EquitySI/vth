"""The runtime rules of a plugin in the community checker (``check.py``, Spec 41 sections 8.6 to
8.8).

A page whose ``src/vth-plugin.json`` says ``runtime: worker`` is one classic script the host runs in
a Web Worker with no document. The hard-code step reads it without running it (``HC-WORKER-BUNDLE``:
the entry is at most ``WORKER_ENTRY_MAX_BYTES``, the only script in ``src/``, with no ``import`` or
``export`` statement; ``HC-WORKER-DOM`` and the worker half of ``HC-NET``, in ``worker_findings``:
text in, findings out, like the scans of ``scan.py``; ``HC-WORKER-BROKER``, ``broker.read`` in a
worker whose owner is not the official one). The contract step runs it in the worker mock host
(``check_worker_host.HOST_SOURCE``, Node ``worker_threads``, offline) when those rules pass: the
host's findings are ``CON-PLUGIN`` and every view it draws is validated against ``vth.view.v1``
(``view.validate_view``), a refused one being ``HC-VIEW``. ``--static`` runs no author code, so it
skips the mock host.

An iframe page (the default runtime) of an owner other than the official one may not list
``system.read``, ``usage.read`` or ``broker.read`` (``HC-IFRAME-READ``): the host serves them to
such a plugin only as a worker, and ``broker.read`` only to the official owner.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Final

from vector_trading.errors import ConfigError
from vector_trading.extensions.check_worker_host import HOST_SOURCE
from vector_trading.extensions.manifest import (
    WORKER_ENTRY_MAX_BYTES,
    JsPluginManifest,
    parse_js_manifest,
)
from vector_trading.extensions.release import MANIFEST_OF, SRC
from vector_trading.extensions.rules import Finding
from vector_trading.extensions.view import validate_view

if TYPE_CHECKING:
    from vector_trading.extensions.check import Subject

__all__ = [
    "worker_contract",
    "worker_file",
    "worker_findings",
    "worker_hardcode",
    "worker_versions",
]

#: The files ``src/`` of a worker may not hold besides its entry: the host loads the entry alone.
_LOADED: Final = (".js", ".mjs", ".cjs", ".html", ".htm", ".css", ".wasm")
_HOST_TIMEOUT: Final = 30
#: The permissions an iframe plugin holds only when its owner is the official one (HC-IFRAME-READ).
_IFRAME_OFFICIAL: Final = ("system.read", "usage.read", "broker.read")
#: The ``HC-VIEW`` findings kept per entry: a broken tree usually repeats on every render.
_VIEW_ISSUES_MAX: Final = 10
_GLOBAL = r"(?<![\w$.])(?:(?:self|globalThis)\s*\.\s*)?"
#: What a worker plugin may never use (HC-NET): the host loads one classic script and nothing else.
_WORKER_LOADS = re.compile(
    rf"{_GLOBAL}(importScripts|SharedWorker)(?![\w$])|(?<![\w$.])(import)\s*\("
    r"|\b(new\s+Worker)(?![\w$])|\b(sendBeacon)\b"
)
#: What a worker plugin may use only with a non-empty ``connect`` (HC-NET).
_WORKER_NET = re.compile(
    rf"{_GLOBAL}(fetch(?=\s*\()|XMLHttpRequest|WebSocket|EventSource)(?![\w$])"
)
_WORKER_DOM = re.compile(
    rf"(?<![\w$.])(document|window|localStorage)(?![\w$])|{_GLOBAL}(location)\s*\.|\b(innerHTML)\b"
)
_WORKER_MODULE = re.compile(
    r"(?m)^[ \t]*(import)(?:\s+[\w$]|\s*[{*\"'`])|(?<![\w$.])(import)\s*\.\s*meta(?![\w$])"
    r"|^[ \t]*(export)(?![\w$])"
)


def _code_only(text: str) -> str:
    """``text`` with its comments and the contents of its string and template literals blanked,
    line breaks kept, so a rule reads only code. A heuristic: a regular expression literal that
    holds a quote or ``//`` blanks more than it should."""
    out = list(text)
    n, end = 0, len(text)
    while n < end:
        if text.startswith(("//", "/*"), n):
            close = "\n" if text[n + 1] == "/" else "*/"
            found = text.find(close, n + 2)
            first, stop = n, end if found < 0 else found + (2 if close == "*/" else 0)
            after = stop
        elif text[n] in "'\"`":
            stop = n + 1
            while stop < end and text[stop] != text[n] and (text[n] == "`" or text[stop] != "\n"):
                stop += 2 if text[stop] == "\\" else 1
            first, stop = n + 1, min(stop, end)  # the quotes stay
            after = stop + 1
        else:
            n += 1
            continue
        for i in range(first, stop):
            if out[i] != "\n":
                out[i] = " "
        n = after
    return "".join(out)


def _first(match: re.Match[str]) -> str:
    return re.sub(r"\s+", " ", next(g for g in match.groups() if g))


def worker_findings(path: str, text: str, *, connect: bool) -> list[Finding]:
    """``HC-NET``, ``HC-WORKER-DOM`` and the module half of ``HC-WORKER-BUNDLE`` for the entry of a
    worker plugin (``connect``: its manifest names an origin). Comments and string contents are
    not read."""
    out: list[Finding] = []
    for number, line in enumerate(_code_only(text).splitlines(), 1):
        for match in _WORKER_LOADS.finditer(line):
            name = "import()" if match.group(2) else _first(match)
            out.append(
                Finding(path, number, "HC-NET",
                        f"uses {name}; a worker plugin is one script and loads or sends nothing.")
            )  # fmt: skip
        for match in [] if connect else _WORKER_NET.finditer(line):
            out.append(
                Finding(path, number, "HC-NET", f"uses {match.group(1)} with an empty connect.")
            )
        for match in _WORKER_DOM.finditer(line):
            name = _first(match)
            fix = (
                "vth.ui.getQuery() reads the query" if name == "location" else "draw with vth.view"
            )
            out.append(
                Finding(path, number, "HC-WORKER-DOM",
                        f"names {name}, which a worker does not have; {fix}.")
            )  # fmt: skip
        for match in _WORKER_MODULE.finditer(line):
            out.append(
                Finding(path, number, "HC-WORKER-BUNDLE",
                        f"has an {_first(match)} statement; bundle it into one classic script.")
            )  # fmt: skip
    return sorted(set(out))


def _manifest(subject: Subject, runtime: str) -> JsPluginManifest | None:
    """The manifest of a page that parses and has ``runtime``."""
    if subject.type != "plugin":
        return None
    try:
        manifest = parse_js_manifest(subject.files.text(MANIFEST_OF["page"]) or "")
    except ConfigError:
        return None
    return manifest if manifest.runtime == runtime else None


def worker_versions(subject: Subject) -> dict[str, JsPluginManifest]:
    """The version of a page whose manifest parses and says ``runtime: worker``."""
    manifest = _manifest(subject, "worker")
    return {} if manifest is None else {manifest.version: manifest}


def worker_file(subject: Subject, path: str) -> bool:
    """Whether ``path`` (relative to the entry) is a file of a worker page."""
    return path in subject.files.data and _manifest(subject, "worker") is not None


def _bundle(subject: Subject, manifest: JsPluginManifest) -> list[Finding]:
    entry = f"{SRC}/{manifest.entry}"
    out: list[Finding] = []
    data = subject.files.data.get(entry)
    if data is not None and len(data) > WORKER_ENTRY_MAX_BYTES:
        out.append(
            Finding(entry, 0, "HC-WORKER-BUNDLE",
                    f"is {len(data)} bytes; a worker entry is at most {WORKER_ENTRY_MAX_BYTES} "
                    "bytes (the host serves no larger one): minify it or drop a library.")
        )  # fmt: skip
    for path in sorted(subject.files.data):
        if not path.startswith(f"{SRC}/") or path == entry:
            continue
        if path.lower().endswith(_LOADED):
            out.append(
                Finding(path, 0, "HC-WORKER-BUNDLE",
                        f"the host loads only the entry {manifest.entry}: bundle this file into "
                        "it, or move a test file to tests/ beside src/.")
            )  # fmt: skip
    text = subject.files.text(entry)
    if text is not None:
        out.extend(worker_findings(entry, text, connect=bool(manifest.connect)))
    return out


def _broker(subject: Subject, manifest: JsPluginManifest) -> list[Finding]:
    """``HC-WORKER-BROKER``: ``broker.read`` in a worker of another owner than the official one
    (Spec 41 section 8.7), refused here rather than only by the broker routes when it runs."""
    if subject.official or "broker.read" not in manifest.permissions:
        return []
    return [
        Finding(MANIFEST_OF["page"], 0, "HC-WORKER-BROKER",
                f"lists broker.read, but its owner is {subject.owner}: broker.read is for "
                "official plugins only; remove it.")
    ]  # fmt: skip


def _iframe_read(subject: Subject, manifest: JsPluginManifest) -> list[Finding]:
    """``HC-IFRAME-READ``: ``system.read``, ``usage.read`` or ``broker.read`` in an iframe plugin
    of another owner than the official one (Spec 41 sections 8.6 and 8.7). The host serves these
    to such a plugin only when it runs as a worker (``broker.read``: to the official owner only),
    so the checker refuses the page rather than let it install and get ``PERMISSION``."""
    if subject.official:
        return []
    out: list[Finding] = []
    for permission in _IFRAME_OFFICIAL:
        if permission not in manifest.permissions:
            continue
        fix = (
            "it is for official plugins only; remove it."
            if permission == "broker.read"
            else "an iframe plugin holds it only when its owner is the official one; make the "
            "plugin a worker (runtime worker, host API 4) or remove it."
        )
        out.append(
            Finding(MANIFEST_OF["page"], 0, "HC-IFRAME-READ",
                    f"lists {permission} in an iframe plugin of {subject.owner}: {fix}")
        )  # fmt: skip
    return out


def worker_hardcode(subject: Subject) -> list[Finding]:
    """The runtime rules of a plugin's manifest and code: ``HC-WORKER-BUNDLE``,
    ``HC-WORKER-DOM``, ``HC-WORKER-BROKER`` and the worker half of ``HC-NET`` for a worker,
    ``HC-IFRAME-READ`` for an iframe page."""
    worker = _manifest(subject, "worker")
    if worker is not None:
        return _bundle(subject, worker) + _broker(subject, worker)
    iframe = _manifest(subject, "iframe")
    return [] if iframe is None else _iframe_read(subject, iframe)


def _view_findings(entry: str, tree: object, kept: set[tuple[str, str]]) -> list[Finding]:
    out: list[Finding] = []
    for issue in validate_view(tree):
        if len(kept) >= _VIEW_ISSUES_MAX or (issue.rule, issue.path) in kept:
            continue
        kept.add((issue.rule, issue.path))
        out.append(
            Finding(entry, 0, "HC-VIEW",
                    f"vth.view.render: {issue.rule} at {issue.path}: {issue.message}.")
        )  # fmt: skip
    return out


def _run_host(subject: Subject, manifest: JsPluginManifest) -> list[Finding]:
    entry = f"{SRC}/{manifest.entry}"
    node = shutil.which("node")
    if node is None:
        return [
            Finding(entry, 0, "CON-PLUGIN",
                    "node is not installed; install Node.js to run a worker plugin's mock host.")
        ]  # fmt: skip
    with tempfile.TemporaryDirectory(prefix="vth-worker-host-") as scratch:
        host = Path(scratch) / "host.mjs"
        host.write_text(HOST_SOURCE, encoding="utf-8")
        command = [
            node, str(host), "--entry", str(subject.entry / entry),
            "--manifest", str(subject.entry / MANIFEST_OF["page"]),
            "--owner", subject.owner or "",
        ]  # fmt: skip
        try:
            done = subprocess.run(  # noqa: S603
                command, capture_output=True, text=True, timeout=_HOST_TIMEOUT, cwd=scratch,
                env={"PATH": os.environ.get("PATH", "")}, check=False,
            )  # fmt: skip
        except (OSError, subprocess.TimeoutExpired) as exc:
            return [
                Finding(entry, 0, "CON-PLUGIN",
                        f"the worker mock host did not finish ({type(exc).__name__}).")
            ]  # fmt: skip
    if done.returncode != 0:
        tail = done.stderr.strip()[-300:]
        return [Finding(entry, 0, "CON-PLUGIN", f"the worker mock host stopped: {tail}")]
    out: list[Finding] = []
    kept: set[tuple[str, str]] = set()
    for line in done.stdout.splitlines():
        item = json.loads(line)
        if item.get("kind") == "render":
            out.extend(_view_findings(entry, item.get("tree"), kept))
        elif item.get("kind") == "finding":
            out.append(Finding(entry, 0, "CON-PLUGIN", str(item.get("message", ""))))
    return out


def worker_contract(subject: Subject) -> list[Finding]:
    """The mock host's run of a worker page whose manifest, syntax and static worker rules pass (one
    that fails them would only crash here for the same reason)."""
    if not subject.manifest_ok or not subject.syntax_ok:
        return []
    manifest = _manifest(subject, "worker")
    if manifest is None or _bundle(subject, manifest):
        return []
    return _run_host(subject, manifest)
