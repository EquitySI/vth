"""The rules of the one-click change API (Spec 41 section 16): the refusals, the guard checks the
server can make about its caller, the limits, the audit line and the request documents.

The gateway of the local server checks no credential: ``ui_session_refusal`` refuses what the
server can see about any caller (the environment of a bot, a scheduler worker or a harness turn,
and a presented credential). The proof that a person paired the page, which a Python package, a
profile and a dataset need, is ``plugin_ui_session``.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading._core import CancelToken
from vector_trading.errors import CancelledError, ConfigError, DataError
from vector_trading.extensions import ids
from vector_trading.services import plugin_sources as rules

__all__ = [
    "TERMINAL_ONLY",
    "Audit",
    "Job",
    "Plan",
    "Refused",
    "Window",
    "audit_path",
    "config_refusal",
    "forbid",
    "git_version",
    "installed",
    "manifest_at",
    "offered",
    "parse_apply",
    "parse_pin",
    "parse_prepare",
    "plugin_id_of",
    "request_name",
    "stamp",
    "ui_session_refusal",
    "widened",
]

CONFIRM_SECONDS = 120.0
PREPARE_LIMIT, PREPARE_WINDOW = 6, 60.0
APPLY_LIMIT, APPLY_WINDOW = 10, 3600.0
PIN_LIMIT, PIN_WINDOW = 6, 60.0
REQUESTED_BY = "vth-ui"
#: The environment of a bot, a worker of the scheduler or a chat turn's harness (Spec 32).
BOT_ENV = ("VT_BOT_ID", "VT_BOT_DIR", "VT_BOT_ORIGIN")
PYTHON_KINDS = frozenset({"python", "source", "execution", "connector", "harness"})
KINDS = frozenset({"js", "profile", "execution-profile", "dataset"}) | PYTHON_KINDS
ACTIONS = ("install", "update", "remove", "use")
MAX_AUDIT_BYTES = 5 * 1024 * 1024
#: The stages of ``changeJob``; a job keeps its last ``LOG_LINES`` lines of ``LINE_CHARS`` each.
STAGES = ("resolve", "inspect", "stage", "check", "install", "verify")
LOG_LINES = 200
LINE_CHARS = 500
#: ``download`` of a job (CCR-41-34), and the longest symbol it shows.
DOWNLOAD_FIELDS = ("requests_done", "requests_total", "rows", "symbol", "symbols", "skipped")
SYMBOL_CHARS = 64
_STATUS = {
    "FORBIDDEN": 403,
    "NOT_FOUND": 404,
    "INVALID": 422,
    "RATE_LIMITED": 429,
    "BUSY": 409,
    "UNAVAILABLE": 503,
}
_SAFE_NAME = re.compile(r"[a-z0-9][a-z0-9./-]{0,119}")
_CONFIRM = re.compile(r"[A-Za-z0-9_-]{16,128}")
TERMINAL_ONLY = (
    "a {kind} item changes by click only from a paired page (Pair this page: the code shows on "
    "the terminal that runs vth serve), or from your own terminal: vth plugins {action} {name}"
)


class Refused(Exception):
    """A refusal of the change API (``changeRefusal``); nothing changed."""

    def __init__(self, code: str, reason: str, message: str) -> None:
        super().__init__(message)
        self.code, self.reason, self.message = code, reason, message
        #: What the audit line names about the refused change, when it is known.
        self.context: dict[str, Any] = {}

    @property
    def status(self) -> int:
        return _STATUS[self.code]

    def document(self) -> dict[str, str]:
        return {"code": self.code, "reason": self.reason, "message": self.message[:500]}


def forbid(reason: str, message: str) -> Refused:
    return Refused("FORBIDDEN", reason, message)


def config_refusal(exc: ConfigError) -> Refused:
    """The refusal of a service's ``ConfigError``: a running change, no git or a failed check."""
    text = rules._clean(str(exc), 300)
    if "another plugin change is running" in text:
        return Refused("BUSY", "change_running", text)
    if text.startswith("vth plugins needs git"):
        return Refused("UNAVAILABLE", "no_git", text)
    return Refused("INVALID", "check_failed", text)


@dataclass
class Plan:
    """What ``prepare`` showed, kept for ``apply``: bound to one session, used once."""

    confirm_id: str
    session: str
    action: str
    plugin_id: str
    from_version: str | None
    to_version: str | None
    commit: str | None
    content_id: str | None
    source_url: str | None
    allow_yanked: bool
    expires: float
    review: dict[str, Any]
    used: bool = False
    kind: str = "js"
    #: The digest of the reviewed catalog line of a package, profile or dataset version.
    line: str | None = None


def _counted(before: dict[str, Any], info: Mapping[str, Any]) -> dict[str, Any]:
    """The ``download`` of a job after one more report: what the report does not say stays, but
    the symbol, which is the one that is asked for now."""
    said = {
        "requests_done": info.get("chunks_done"),
        "requests_total": info.get("chunks_total"),
        **{key: info.get(key) for key in ("rows", "symbols", "skipped")},
    }
    symbol = info.get("symbol")
    return {
        **before,
        **{key: int(value) for key, value in said.items() if value is not None},
        "symbol": None if symbol is None else rules._clean(str(symbol), SYMBOL_CHARS),
    }


@dataclass
class Job:
    """A change running in the background: its stage, percent, last ``LOG_LINES`` lines and
    cancel (CCR-41-13). A cancel stops the job at its next stage until it reaches ``install``,
    the step that changes what is installed; a dataset's download stops at its next request."""

    job_id: str
    session: str
    plan: Plan
    state: str = "running"
    stage: str | None = None
    percent: float | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    done: threading.Event = field(default_factory=threading.Event)
    log: deque[str] = field(default_factory=lambda: deque(maxlen=LOG_LINES))
    token: CancelToken = field(default_factory=CancelToken)
    #: The job passed its point of no return: a cancel is refused from here.
    committed: bool = False
    #: The counts of a dataset's download (CCR-41-34); ``None`` for every other change.
    download: dict[str, Any] | None = field(init=False)
    _guard: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        downloads = self.plan.kind == "dataset" and self.plan.action != "remove"
        self.download = {**dict.fromkeys(DOWNLOAD_FIELDS), "rows": 0} if downloads else None

    def note(self, text: str) -> None:
        """One line for the log panel (a notice or a line of pip), made safe to show."""
        line = rules._clean(str(text), LINE_CHARS)
        if line:
            with self._guard:
                self.log.append(line)

    def step(self, stage: str, percent: float | None = None, label: str = "", **info: Any) -> None:
        """The progress callback of the services: raises ``CancelledError`` when a cancel was
        asked for before the job's point of no return. ``info`` is what ``downloads.run_download``
        says of its requests, then of its result."""
        with self._guard:
            if self.download is not None and info.get("symbols") is not None:
                self.committed = True  # the dataset is written: a cancel came too late
            if self.token.cancelled and not self.committed:
                raise CancelledError("the change was cancelled; nothing was installed")
            if stage == "install" and self.download is None:
                self.committed = True
            if stage in STAGES:
                self.stage = stage
            if percent is not None:
                self.percent = max(self.percent or 0.0, min(float(percent), 99.0))
            if self.download is not None and "rows" in info:
                self.download = _counted(self.download, info)
            line = rules._clean(f"{stage}: {label}", LINE_CHARS) if label else ""
            if line and (not self.log or self.log[-1] != line):
                self.log.append(line)

    def request_cancel(self) -> Refused | None:
        """Ask the job to stop; the refusal when it ended or passed its point of no return."""
        with self._guard:
            if self.state != "running":
                return Refused("BUSY", "job_done", f"the change job ended: {self.state}")
            if self.committed:
                return Refused(
                    "BUSY", "too_late", "the change is installing; it can no longer be cancelled"
                )
            self.token.cancel()
            return None

    def end(self, state: str, error: str | None = None) -> None:
        with self._guard:
            self.state, self.error = state, error
            if state == "succeeded":
                self.percent = 100.0

    def document(self) -> dict[str, Any]:
        with self._guard:
            if self.state != "running" or self.committed:
                cancel = "closed"
            else:
                cancel = "requested" if self.token.cancelled else "open"
            return {
                "state": self.state,
                "stage": self.stage,
                "percent": None if self.percent is None else round(self.percent, 1),
                "log": list(self.log),
                "cancel": cancel,
                "download": self.download,
                "result": self.result,
                "error": self.error,
            }


def ui_session_refusal(environ: Mapping[str, str], authorization: Sequence[str]) -> Refused | None:
    """``not_ui_session`` for what the server can tell is not the person's page: it runs with the
    environment of a bot, a scheduler worker or a harness turn, or the call presents a credential
    (an export key or a device token; the page never sends one)."""
    marked = [key for key in BOT_ENV if environ.get(key, "").strip()]
    if marked:
        return forbid("not_ui_session", f"this server runs as a bot or a harness ({marked[0]})")
    if authorization:
        return forbid("not_ui_session", "a call with a credential is a program's, not the page's")
    return None


def audit_path() -> Path:
    return Path.home() / ".vector-trading" / "plugins" / "audit.jsonl"


def stamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _url(value: Any) -> str | None:
    """A repository URL without any user or password in it."""
    return None if value is None else rules._clean(str(value), 300)


def _session_hash(session: str | None) -> str:
    return hashlib.sha256((session or "none").encode("utf-8")).hexdigest()[:16]


class Audit:
    """``audit.jsonl``, one JSON line per call (Spec 41 section 16.5), rotated at 5 MiB. The
    remote ``AuditLog`` writes a fixed set of request fields, not these, so it is not used."""

    def __init__(self, path: Path | None = None, wall: Callable[[], float] = time.time) -> None:
        self.path = path or audit_path()
        self._wall = wall
        self._lock = threading.Lock()

    def write(self, **fields: Any) -> None:
        name = fields.get("name")
        line = {
            "time": stamp(self._wall()),
            "step": fields["step"],
            "action": fields.get("action"),
            "kind": fields.get("kind"),
            "name": name if isinstance(name, str) and _SAFE_NAME.fullmatch(name) else None,
            "from": fields.get("from"),
            "to": fields.get("to"),
            "commit": fields.get("commit"),
            "source_url": _url(fields.get("source_url")),
            "origin": fields.get("origin", "local"),
            "session": _session_hash(fields.get("session")),
            "result": fields["result"],
            "reason": fields.get("reason"),
        }
        text = json.dumps(line, separators=(",", ":"), ensure_ascii=True) + "\n"
        with self._lock:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if self.path.is_file() and self.path.stat().st_size >= MAX_AUDIT_BYTES:
                os.replace(self.path, self.path.with_name(self.path.name + ".1"))
            with open(self.path, "a", encoding="utf-8") as out:
                out.write(text)
            if os.name == "posix":
                with contextlib.suppress(OSError):
                    self.path.chmod(0o600)


class Window:
    """At most ``limit`` calls in any ``seconds``."""

    def __init__(self, limit: int, seconds: float, clock: Callable[[], float]) -> None:
        self.limit, self.seconds, self._clock = limit, seconds, clock
        self._calls: deque[float] = deque()

    def take(self) -> bool:
        now = self._clock()
        while self._calls and self._calls[0] <= now - self.seconds:
            self._calls.popleft()
        if len(self._calls) >= self.limit:
            return False
        self._calls.append(now)
        return True


def _harness_asks(manifest: Mapping[str, Any] | None) -> dict[str, list[str]]:
    """What the table of a chat harness in ``manifest`` asks for (Spec 41 section 5.4), each name
    once and as a person reads it; three empty lists for every other kind: it has no such table."""
    table: Mapping[str, Any] = (manifest or {}).get("harness") or {}
    files = [table[key] for key in ("settings", "models_file") if table.get(key)]
    asks = {
        "programs": table.get("programs") or [],
        "environment": table.get("environment") or [],
        "reads": [f"~/{f['folder']}/{f['file']}: {name}" for f in files for name in f["fields"]],
    }
    return {what: list(dict.fromkeys(map(str, names))) for what, names in asks.items()}


def _new_words(
    old: Mapping[str, Any] | None, new: Mapping[str, Any] | None
) -> dict[str, str | None] | None:
    """``{old, new}`` when a chat harness says in other words what is sent, ``old`` null when that
    of the installed version is not known; other white space alone says nothing else."""
    if not (new or {}).get("harness"):
        return None
    now = str((new or {}).get("sends") or "")
    before = None if old is None else str(old.get("sends") or "")
    if before is not None and before.split() == now.split():
        return None
    return {"old": before, "new": now}


def widened(old: dict[str, Any] | None, new: dict[str, Any] | None) -> dict[str, Any]:
    """What the manifest ``new`` asks for that ``old`` does not: permissions, hosts (the ``connect``
    origins of a page) and credentials, and of a chat harness also the programs it starts, the
    variables it sets for them, the fields of the files that are read (``reads``) and other words on
    what is sent (``sends``, else null). Without ``old`` that is all of it."""

    def asked(manifest: dict[str, Any] | None, *keys: str) -> list[str]:
        held = manifest or {}
        return [str(name) for key in keys for name in held.get(key) or []]

    had = _harness_asks(old)
    return {
        **{
            what: [name for name in asked(new, *keys) if name not in asked(old, *keys)]
            for what, keys in (
                ("permissions", ("permissions",)),
                ("hosts", ("connect", "hosts")),
                ("credentials", ("credentials",)),
            )
        },
        **{
            what: [name for name in names if name not in had[what]]
            for what, names in _harness_asks(new).items()
        },
        "sends": _new_words(old, new),
    }


def plugin_id_of(name: str) -> str:
    """``owner/name`` or ``owner.slug`` as the plugin id; ``ConfigError`` for a bare name, because
    nobody can answer whose plugin it is."""
    text = name
    if "/" not in text and "." in text:
        owner, slug = ids.parse_python_id(text, maintainer=True)
        text = f"{owner}/{slug}"
    return ids.normalize_js_id(text)


def parse_prepare(body: Any) -> dict[str, Any]:
    """``changePrepareRequest``: ``kind``, ``action``, ``name`` and optional ``version`` and
    ``allow_yanked``; any other field, or a value of the wrong type, is ``bad_request``."""
    allowed = {"kind", "action", "name", "version", "allow_yanked"}
    bad = Refused(
        "INVALID", "bad_request", "the request is {kind, action, name, version?, allow_yanked?}"
    )
    if (
        not isinstance(body, dict)
        or set(body) - allowed
        or not {"kind", "action", "name"} <= set(body)
    ):
        raise bad
    kind, action, name = body["kind"], body["action"], body["name"]
    version, allow = body.get("version", "latest"), body.get("allow_yanked", False)
    if kind not in KINDS or action not in ACTIONS or not isinstance(allow, bool):
        raise bad
    if not isinstance(name, str) or not _SAFE_NAME.fullmatch(name):
        raise bad
    if not isinstance(version, str) or not (version == "latest" or len(version) <= 64):
        raise bad
    return {"kind": kind, "action": action, "name": name, "version": version, "allow_yanked": allow}


def parse_apply(body: Any) -> str:
    if not isinstance(body, dict) or set(body) != {"confirm_id"}:
        raise Refused("INVALID", "bad_request", "the request is {confirm_id} and nothing else")
    confirm = body["confirm_id"]
    if not isinstance(confirm, str) or not _CONFIRM.fullmatch(confirm):
        raise forbid("confirm_unknown", "this confirmation is not one this server gave")
    return confirm


def git_version() -> tuple[int, int] | None:
    """The version of ``git`` on this machine, ``None`` when there is none."""
    try:
        done = rules._run(["git", "--version"], timeout=rules.GIT_TIMEOUT)
    except (OSError, ConfigError, DataError):
        return None
    match = rules._GIT_VERSION.match((done.stdout or "").strip()) if done.returncode == 0 else None
    return (int(match[1]), int(match[2])) if match else None


def parse_pin(body: Any) -> dict[str, Any]:
    """``changePinRequest``: ``{kind, name, version}``; ``version`` null takes the pin off."""
    if not isinstance(body, dict) or set(body) != {"kind", "name", "version"}:
        raise Refused("INVALID", "bad_request", "the request is {kind, name, version}")
    kind, name, version = body["kind"], body["name"], body["version"]
    if kind not in KINDS or not isinstance(name, str) or not _SAFE_NAME.fullmatch(name):
        raise Refused("INVALID", "bad_request", "the request is {kind, name, version}")
    if version is not None and not (isinstance(version, str) and 0 < len(version) <= 64):
        raise Refused("INVALID", "bad_request", "version is a version or null")
    return {"kind": kind, "name": name, "version": version}


def request_name(body: Any) -> str | None:
    """The ``name`` a body asks for, for the audit line of a refusal (only a safe id)."""
    name = body.get("name") if isinstance(body, dict) else None
    return name if isinstance(name, str) and _SAFE_NAME.fullmatch(name) else None


def _store() -> tuple[Any, Path]:
    from vector_trading.services import js_plugins

    return js_plugins, js_plugins.plugins_root()


def installed(plugin_id: str) -> Any:
    """The layout of an installed plugin; ``None`` when nothing is served for it."""
    host, root = _store()
    found = host.layout(host.plugin_folder(root, plugin_id))
    return found if found.directory is not None else None


def manifest_at(plugin_id: str, version: str) -> dict[str, Any] | None:
    host, root = _store()
    folder = host.plugin_folder(root, plugin_id) / version
    try:
        return dict(
            host.read_manifest(folder, ids.parse_js_id(plugin_id, maintainer=True)[1]).to_dict()
        )
    except (ConfigError, OSError, ValueError):
        return None


def _by_session(ui: Mapping[str, Any]) -> dict[str, Any]:
    """A package, profile or dataset: ``click`` for a paired page, ``pair`` when this server can
    show a code, else ``terminal``."""
    if ui.get("paired"):
        return {"changes": "click", "reason": None, "message": None}
    if ui.get("can_pair"):
        return {
            "changes": "pair",
            "reason": "not_ui_session",
            "message": "pair this page: the code shows on the terminal that runs vth serve",
        }
    return {
        "changes": "terminal",
        "reason": "no_terminal",
        "message": "type vth plugins install <id> on your own terminal",
    }


def offered(*, local: bool, ui: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """What this machine offers by click (``vt.plugins.changes.v1``), for the page; ``ui`` is
    the caller's ``ui_session`` (``UiSessions.state``)."""
    session = dict(ui or {"paired": False, "expires_at": None, "can_pair": False})
    if not local:
        session = {"paired": False, "expires_at": None, "can_pair": False}
    from vector_trading.services import plugin_manager as pm

    mode, have = pm._install_mode(), git_version()
    js = {"changes": "click", "reason": None, "message": None}
    if have is None or have < rules.MIN_GIT:
        needed = ".".join(map(str, rules.MIN_GIT))
        js = {
            "changes": "none",
            "reason": "no_git",
            "message": f"install git {needed} or newer, then reload this page",
        }
    if mode == "frozen_sidecar":
        python = {
            "changes": "none",
            "reason": "frozen_bundle",
            "message": "the desktop bundle cannot run pip",
        }
    elif os.name == "nt":
        python = {
            "changes": "by_hand",
            "reason": "windows_python",
            "message": "install packages with pip as docs/cli/14_plugins.md shows",
        }
    else:
        python = _by_session(session)
    copy = _by_session(session)
    return {
        "schema": "vt.plugins.changes.v1",
        "local": local,
        "install_mode": mode,
        "git": None if have is None else f"{have[0]}.{have[1]}",
        "kinds": {
            "js": js,
            "python": python,
            "profile": copy,
            "execution-profile": copy,
            "dataset": copy,
        },
        "ui_session": session,
        "confirm_seconds": int(CONFIRM_SECONDS),
        "limits": {"prepare_per_minute": PREPARE_LIMIT, "apply_per_hour": APPLY_LIMIT},
    }
