"""What a live session rests on: the demo check, its state on disk and its paper evidence.

``live status`` and ``live stop`` are here too. The runner is ``services.live_session``; the
rules of both are Spec 33 sections 14.8 and 14.9. Nothing here calls a venue.
:func:`require_demo_account` is the one demo check of whatever trades without a person; it takes
the stored account only.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sqlite3
import time
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Final, Literal

from vector_trading.connectors import account_files, demo_guard, registry
from vector_trading.connectors.auth import credential_only_plan
from vector_trading.connectors.credentials import AccountDocument
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.service import AccountRef, utc_now
from vector_trading.errors import ConfigError
from vector_trading.lazy import httpx
from vector_trading.services import live
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.paper import _iso
from vector_trading.services.settings import Settings
from vector_trading.services.strategies import db as strategy_db
from vector_trading.services.strategies import evidence
from vector_trading.services.strategies.versions import parse_ref

__all__ = [
    "EMPTY",
    "WAITS",
    "Change",
    "Files",
    "Options",
    "Plan",
    "SendGate",
    "SessionRefused",
    "make_plan",
    "require_demo_account",
    "require_sign_in",
    "shown_state",
    "signed_out",
    "status",
    "stop",
    "sync_folder",
    "write_synced",
]

SCHEMA: Final = "vt.live.session.v1"

DEMO_ONLY: Final = "LIVE_SESSION_DEMO_ONLY"
RUNNING: Final = "LIVE_SESSION_RUNNING"
NO_EVIDENCE: Final = "LIVE_SESSION_NO_EVIDENCE"
STATE: Final = "LIVE_SESSION_STATE"
SIGN_IN: Final = "LIVE_SESSION_SIGN_IN"
HALTED: Final = "LIVE_SESSION_HALTED"
STOPPED: Final = "LIVE_SESSION_STOPPED"
INTERRUPTED: Final = "LIVE_SESSION_INTERRUPTED"
TIMEOUT: Final = "LIVE_SESSION_TIMEOUT"
CLOCK: Final = "LIVE_SESSION_CLOCK"
FAILING: Final = "LIVE_SESSION_FAILING"
ERROR: Final = "LIVE_SESSION_ERROR"
#: The session crashed too often to come back, and an order could not be settled (14.9).
CRASHING: Final = "LIVE_SESSION_CRASHING"
UNSETTLED: Final = "LIVE_SESSION_UNSETTLED"

#: Held by the one server that starts the sessions of a home again (``live_supervisor``).
SUPERVISOR_LOCK: Final = "live-supervisor.lock"

#: Why a session waits: ``wait.reason``.
WAITS: Final = ("VENUE", "SIGN_IN", "SETTLING", "FEED", "RESTART")


class SessionRefused(ConnectorError):
    """A start or a send that the runner refuses. ``code`` is one of the codes above."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message, details=details)
        self.code = code  # type: ignore[misc]


#: How the connectors of the demo accounts, in vth's own words, begin a failure. Only the part that
#: matches is shown: what follows may hold the account, a word of the venue or advice for an order.
_OWN_REASON: Final = re.compile(
    r"Binance's clock could not be measured: none of three time requests came back within \d+ ms"
    r"|could not reach Binance \(\w+\)"
    r"|Binance (?:answered with an unreadable body|is unavailable \(HTTP \d+(?: \(-?\d+\))?\))"
    r"|Binance blocked the request \(HTTP 403, web application firewall\)"
    r"|Binance (?:rate limited us|banned this IP for sending too many requests)"
    r"|Binance rejected the order(?: \(-?\d+\))?"
    r"|DNSE (?:timed out|could not be reached|is unavailable|rate limit reached|rejected the order)"
    r"|DNSE returned no (?:stock balance|buying power)"
    r"|the venue call failed \(\w+\)"
    r"|another (?:process|call) is sending or cancelling",
    re.ASCII,
)


def own_reason(code: str, message: str, details: Mapping[str, Any]) -> str | None:
    """Why a bar failed, in words of vth that name no account; ``None`` when they are not known."""
    if code == "ORDER_CONSTRAINT":
        names = [str(problem.get("field")) for problem in details.get("problems") or ()]
        known = sorted({name for name in names if name.isidentifier()})
        return f"the order does not pass: {', '.join(known)}" if known else None
    found = _OWN_REASON.match(message)
    return None if found is None else found[0]


# -- the demo check --------------------------------------------------------------------------------


def require_demo_account(document: AccountDocument | None) -> None:
    """Prove that the stored account is a demo account, or raise ``LIVE_SESSION_DEMO_ONLY``.

    This is the one demo check of whatever trades without a person: it takes the stored account
    and answers through ``demo_guard.require_demo_endpoint``, for its connector, its environment,
    the class that serves it and that class's URL, all read now. It does not look at
    ``VT_DEMO_ONLY``. A missing account and any error while checking refuse too.
    """
    problem: Exception | None = None
    key = "" if document is None else document.key
    if document is not None:
        try:
            cls = registry.resolve_account(document.connector, document.environment)
            url = demo_guard.class_base_url(cls, document.environment)
            demo_guard.require_demo_endpoint(document.connector, document.environment, cls, url)
            return
        except Exception as exc:  # whatever is wrong, the account is not proved
            problem = exc
    raise SessionRefused(
        DEMO_ONLY,
        f"account '{key}' is not proved to be a demo account, and only a demo account may trade "
        f"without a person: {', '.join(sorted(demo_guard.DEMO_ENDPOINTS))}, each on its own demo "
        "host. No setting changes this. Nothing was sent.",
        reason="demo_only",
        guard="demo_endpoint",
        account=key,
    ) from problem


class SendGate(httpx.AsyncBaseTransport):
    """The transport of a live session: it asks once more before each write reaches the network.

    A connector may still wait for an answer between the service's last check and its order
    (Binance looks for the order id first). ``refused`` is the session's own last check: it
    answers ``True`` or raises when the order must not leave. It sits under the demo guard's
    transport, which has already refused every other host.
    """

    def __init__(
        self, refused: Callable[[], bool], inner: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._refused = refused
        self._inner = inner if inner is not None else httpx.AsyncHTTPTransport(retries=2)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.method != "GET" and self._refused():
            raise SessionRefused(STOPPED, "a stop was asked for. The order was not sent.")
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


def require_sign_in(document: AccountDocument, now: datetime) -> None:
    """Refuse an account whose sign-in needs a person and has ended (DNSE's trading token)."""
    cls = registry.resolve_account(document.connector, document.environment)
    if credential_only_plan(cls) or document.has_live_session(now):
        return
    raise SessionRefused(SIGN_IN, signed_out(document.key), account=document.key)


def signed_out(key: str) -> str:
    return (
        f"the sign-in of '{key}' ended. Nothing is sent without it. Run "
        f"'vth connectors auth {key}', then 'vth live start {key}' again."
    )


@dataclass(frozen=True)
class Options:
    """What a session runs. Without ``alpha`` it runs the account's own strategy version."""

    target: str
    max_order_value: float | None
    alpha: str | None = None
    dataset: str | None = None
    max_orders_per_bar: int = live.DEFAULT_MAX_ORDERS_PER_BAR
    poll: float = 5.0
    #: The longest one bar may take, and the longest a stop waits for a call that is running.
    bar_timeout: float = 300.0
    stop_grace: float = 30.0


@dataclass(frozen=True)
class Change:
    """A session began to wait, is back or stopped: what the runner tells ``on_change`` once.

    ``reason`` says why it waits or waited (one of ``WAITS``), ``code`` why it stopped.
    """

    kind: Literal["waiting", "back", "stopped"]
    account: str
    at: datetime
    message: str
    code: str | None = None
    reason: str | None = None


# -- the files -------------------------------------------------------------------------------------


def sync_folder(folder: Path) -> None:
    """Put the names in ``folder`` on disk. A file that was renamed into it is safe only then."""
    if os.name != "posix":
        return
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_synced(path: Path, data: bytes) -> None:
    """Replace ``path`` in one step. A power cut after the return cannot bring the old one back."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    atomic_write(path, data)
    sync_folder(path.parent)


class Files:
    """The state, the stop request and the lock of one account's session."""

    def __init__(self, home: Path, ref: AccountRef) -> None:
        root = Path(home) / "connectors"
        self.state = account_files.account_file(root, ref.connector, ref.account, ".live.json")
        self.stop = account_files.account_file(root, ref.connector, ref.account, ".live.stop")
        self.lock = account_files.lock_file(root, ref.connector, ref.account, ".live.lock")

    def read(self) -> dict[str, Any] | None:
        """The stored state; ``None`` when there is none; ``LIVE_SESSION_STATE`` if unreadable."""
        try:
            # A state from before section 14.9 has no ``wait`` and no ``back``.
            found = {**_LATER, **json.loads(self.state.read_bytes())}
            if (
                found["v"] == 1
                and isinstance(found["session"], str)
                and found["state"] in ("running", "stopped")
                and all(key in found for key in EMPTY)
            ):
                if found["bar"] is not None:
                    datetime.fromisoformat(found["bar"]["at"])
                wait = found["wait"]
                if set(found["back"]) == {"count", "last_at"} and (
                    wait is None or (set(wait) == _WAIT and wait["reason"] in WAITS)
                ):
                    return found
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            pass
        raise SessionRefused(
            STATE,
            f"the session state {self.state.name} in the connectors folder of the vth home cannot "
            "be read, so the last bar is not known. Check 'vth connectors orders' for the "
            "account, move the file away, then start again. Nothing was sent.",
        )

    def write(self, state: Mapping[str, Any]) -> None:
        write_synced(self.state, (json.dumps(state, sort_keys=True) + "\n").encode())

    def stop_asked(self) -> bool:
        """Whether a stop was asked for. A request that cannot be looked for counts as one."""
        try:
            os.lstat(self.stop)
        except FileNotFoundError:
            return False
        except OSError:
            return True
        return True

    def locked(self) -> bool:
        """Whether a runner holds the lock."""
        return is_held(self.lock)


def is_held(lock: Path) -> bool:
    """Whether somebody holds the lock. Two looks, so another reader's look is not one."""
    for last in (False, True):
        if not lock.exists():
            return False
        probe = FileLock(lock)
        if probe.try_acquire():
            probe.release()
            return False
        if not last:
            time.sleep(0.05)
    return True


_WAIT: Final = frozenset({"reason", "since", "next_try", "message"})
#: The keys that section 14.9 added to the state.
_LATER: Final[Mapping[str, Any]] = {"wait": None, "back": {"count": 0, "last_at": None}}

EMPTY: Final[Mapping[str, Any]] = {
    "session": None,
    "started_at": None,
    "started_by": None,
    "stopped_at": None,
    "stop": None,
    "alpha": None,
    "strategy": None,
    "dataset": None,
    "profile": None,
    "max_order_value": None,
    "max_orders_per_bar": None,
    "evidence": None,
    "bar": None,
    "counts": {"decided": 0, "skipped": 0, "failed": 0, "orders": 0, "errors": 0},
    "checked_at": None,
    **_LATER,
}


def shown_state(
    wanted: str | None,
    stored: str | None,
    *,
    locked: bool,
    stop_asked: bool,
    waits: bool,
    in_front: bool,
) -> str:
    """The one state a person sees, for every combination of what is on disk (LIV-R7).

    ``wanted`` is the standing request and ``stored`` the state the runner wrote, each
    ``running``, ``stopped`` or ``None``; ``waits`` whether that state holds a ``wait``, and
    ``in_front`` whether the request is that of a session in front, which does not come back.
    Whoever holds the lock is alive, so a free lock never shows as ``running``.
    """
    if locked:
        if wanted == "stopped" or (stored == "running" and stop_asked):
            return "stopping"
        if stored != "running":
            return "starting"
        return "waiting" if waits else "running"
    if wanted == "running" and not in_front:
        return "waiting"
    return "none" if wanted is None and stored is None else "stopped"


def status(
    settings: Settings,
    target: str,
    *,
    supervised: bool | None = None,
    clock: Callable[[], datetime] = utc_now,
) -> dict[str, Any]:
    """The session of one account as ``vt.live.session.v1``; a local read, no venue call.

    ``supervised``: a server runs that starts the session again; ``None``: look for one.
    """
    from vector_trading.services.live_want import Want  # it needs this module

    ref = AccountRef.parse(target)
    files = Files(settings.home, ref)
    locked = files.locked()
    stored, want = files.read(), Want(settings.home, ref).read()
    wanted = None if want is None else str(want["wanted"])
    kept = None if stored is None else str(stored["state"])
    state = shown_state(
        wanted,
        kept,
        locked=locked,
        stop_asked=files.stop_asked(),
        waits=bool(stored and stored["wait"]),
        in_front=bool((want or {}).get("foreground")),
    )
    # What the file says of the session before this one is not shown while a runner starts.
    source = EMPTY if stored is None or (locked and kept != "running") else stored
    view = {
        "account": ref.key,
        "state": state,
        "needs_restart": False,
        **{key: source[key] for key in EMPTY},
        "wait": source["wait"] if state == "waiting" else None,
        "wanted": wanted == "running",
        "at": _iso(clock()),
    }
    if locked or state == "none":
        return view
    if want is not None and want["ended"] is not None:
        ended = want["ended"]
        if (view["stop"] or {}).get("code") != ended["code"]:  # else the state knows the cause too
            view["stop"] = {"code": ended["code"], "message": ended["message"], "cause": None}
    elif kept == "running" or wanted == "running":
        if supervised is None:
            supervised = is_held(files.state.parent / SUPERVISOR_LOCK)
        by_itself = state == "waiting" and supervised
        view["needs_restart"] = wanted != "stopped" and not by_itself
        bar = source["bar"] or {}
        orders = f"vth connectors orders {ref.key}"
        cut = _CUT.format(at=bar["at"], orders=orders) if bar.get("state") == "deciding" else ""
        if state == "waiting" and want is not None:
            since = (want["crashes"] or [source["checked_at"] or want["at"]])[-1]
            message = _gone(ref, want["options"], by_itself) + cut
            view["wait"] = dict(reason="RESTART", since=since, next_try=None, message=message)
            view["stop"] = None
        else:
            again = " Nothing runs now; start it again." if view["needs_restart"] else ""
            message = f"{_ENDED}restarted).{again}{cut}"
            view["stop"] = dict(code=INTERRUPTED, message=message, cause=None)
    return view


_ENDED: Final = "the process that ran the session ended without stopping it (vth or the PC was "
_CUT: Final = " It was deciding bar {at}: that bar is not decided again. Check '{orders}'."


def _gone(ref: AccountRef, options: Mapping[str, Any], by_itself: bool) -> str:
    """The words of the wait ``RESTART``, with the command that starts the same session."""
    if by_itself:
        return "The process of the session is gone. It is started again by itself."
    words = ["vth", "live", "start", ref.key]
    for name, value in sorted(options.items()):
        if value != getattr(Options, name, None):  # the ones that a start gives by itself stay out
            text = f"{value:.15g}" if isinstance(value, float) else str(value)
            words += [f"--{name.replace('_', '-')}", text]
    return (
        "The process of the session is gone. It comes back when vth serve runs. Start vth serve, "
        f"or run: {shlex.join(words)}"
    )


def stop(
    settings: Settings,
    target: str,
    *,
    wait: float = 10.0,
    clock: Callable[[], datetime] = utc_now,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Ask the session to stop and wait up to ``wait`` seconds; the answer is its status.

    From the moment the request is on disk the runner sends nothing: it looks for it right before
    each send. An order that is already on its way is finished and recorded.
    """
    ref = AccountRef.parse(target)
    files = Files(settings.home, ref)
    deadline = monotonic() + wait
    while files.locked():
        # Written again when it is gone: a runner that is just starting removes an old request.
        if not files.stop_asked():
            atomic_write(files.stop, b"stop\n")
        if monotonic() >= deadline:
            break
        sleep(0.1)
    return status(settings, ref.key, clock=clock)


# -- the paper evidence ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Plan:
    """What decides, on which dataset, and the paper evidence for it."""

    dataset: str
    evidence: str
    alpha: str = ""
    strategy: str | None = None
    profile: str | None = None
    params: Mapping[str, Any] = field(default_factory=dict)
    risk: Mapping[str, Any] = field(default_factory=dict)


def make_plan(settings: Settings, key: str, options: Options, now: datetime) -> Plan:
    """The version of the account, or the alpha, with its paper evidence; or a refusal."""
    with strategy_db.connect(settings) as conn:
        active = strategy_db.assigned(conn, key, strategy_db.stamp(now))["active"]
        if active is None or active["strategy"] is None:
            if not options.alpha:
                raise ConfigError(
                    f"{key} runs no strategy version. Assign one with 'vth strategies assign', "
                    "or name an alpha with --alpha and --dataset."
                )
            return _alpha_plan(settings, options)
        ref = f"{active['strategy']}@{active['version']}"
        if options.alpha or options.dataset:
            raise ConfigError(f"{key} runs {ref}, which pins its data; take out --alpha/--dataset.")
        name, number = parse_ref(ref)
        ctx = evidence.Context(settings, now, [], lambda _: [])
        # The gate leaves out a database it cannot read, so it is asked before and after it.
        unread = _unread(settings)
        ok, words = evidence.paper_stage(ctx, conn, name, number, False)
        if not ok:
            if unread := unread or _unread(settings):
                raise _not_read(ref, unread)
            raise SessionRefused(NO_EVIDENCE, f"{words} Nothing was started.", account=key)
        pins = strategy_db.version(conn, name, number)["pins"]
    return Plan(dataset=str(pins["data"]["dataset"]), evidence=words, strategy=ref)


def _alpha_plan(settings: Settings, options: Options) -> Plan:
    """The alpha with the parameters, profile and risk settings of its own paper session.

    Section 14.4 rule 4: the newest paper session of the alpha that followed this dataset for
    ``paper_bars`` decided bars gives them, so a session cannot run with other ones.
    """
    if not options.dataset:
        raise ConfigError("--alpha needs --dataset: the dataset its paper session followed.")
    need = int(evidence.numbers(settings)["paper_bars"])
    feed = f"dataset:{options.dataset}:follow"
    best = 0
    unread: list[str] = []
    found: list[tuple[str, Plan]] = []
    for path in evidence._archives(settings):
        try:
            with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute("SELECT * FROM sessions").fetchall()
                bars = conn.execute("SELECT COUNT(*) FROM equity WHERE decided = 1").fetchone()[0]
            if len(rows) != 1:
                continue  # the bars of a state file belong to its one session
            row = dict(rows[0])
            if (row.get("alpha"), row.get("feed")) != (options.alpha, feed) or row.get("strategy"):
                continue
            best = max(best, bars)
            if bars < need:
                continue
            params, risk = json.loads(row["params"] or "{}"), json.loads(row["risk"] or "{}")
            words = f"{bars} decided bars of {options.alpha} on a live feed (session {row['id']})"
            plan = Plan(
                options.dataset, words, str(options.alpha), None, row["profile"], params, risk
            )
            found.append((str(row["started_at"]), plan))
        except (sqlite3.Error, ValueError, KeyError) as exc:
            if not _older(exc):
                unread.append(_problem(path, exc))
    if not found and unread:
        raise _not_read(str(options.alpha), unread)
    if not found:
        raise SessionRefused(
            NO_EVIDENCE,
            f"Paper stage: {best} of {need} decided bars of {options.alpha} on a live feed of "
            f"'{options.dataset}'. Run 'vth paper start --alpha {options.alpha} --feed {feed}' "
            "until it has them. Nothing was started.",
            bars=best,
            need_bars=need,
        )
    return max(found, key=lambda item: item[0])[1]


def _older(exc: Exception) -> bool:
    """Whether the file is readable and lacks a table or a column: it is from an older vth."""
    code = getattr(exc, "sqlite_errorcode", None)
    return code is not None and code & 0xFF == sqlite3.SQLITE_ERROR


def _problem(path: Path, exc: Exception) -> str:
    code = getattr(exc, "sqlite_errorcode", None) or 0
    locked = code & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
    return f"{path.name} {'is locked by another program' if locked else 'is damaged or unreadable'}"


def _unread(settings: Settings) -> list[str]:
    """The paper databases that cannot be read now, each with what is wrong."""
    found = []
    for path in evidence._archives(settings):
        for table in ("sessions", "member_targets", "decisions"):
            try:
                with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)) as conn:
                    conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()  # noqa: S608
            except sqlite3.Error as exc:
                if not _older(exc):
                    found.append(_problem(path, exc))
                    break
    return found


def _not_read(what: str, unread: list[str]) -> SessionRefused:
    """The refusal of a start whose paper evidence is not known. It names no number of bars."""
    return SessionRefused(
        NO_EVIDENCE,
        f"the paper stage of {what} could not be read: {'; '.join(unread)}. This does not mean "
        "that bars are missing. Nothing was started. Try again.",
        reason="unreadable",
    )
