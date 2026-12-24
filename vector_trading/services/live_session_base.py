"""What a live session rests on: the demo check, its state on disk and its paper evidence.

``live status`` and ``live stop`` are here too. The runner is ``services.live_session``; the
rules of both are Spec 33 section 14.8. Nothing here calls a venue. :func:`require_demo_account`
is the one demo check of whatever trades without a person; it takes the stored account only.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Final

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
    "Files",
    "Options",
    "Plan",
    "SendGate",
    "SessionRefused",
    "make_plan",
    "require_demo_account",
    "require_sign_in",
    "signed_out",
    "status",
    "stop",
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


class SessionRefused(ConnectorError):
    """A start or a send that the runner refuses. ``code`` is one of the codes above."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message, details=details)
        self.code = code  # type: ignore[misc]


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


# -- the files -------------------------------------------------------------------------------------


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
            found = json.loads(self.state.read_bytes())
            if (
                found["v"] == 1
                and isinstance(found["session"], str)
                and found["state"] in ("running", "stopped")
                and all(key in found for key in EMPTY)
            ):
                if found["bar"] is not None:
                    datetime.fromisoformat(found["bar"]["at"])
                return dict(found)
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
        self.state.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic_write(self.state, (json.dumps(state, sort_keys=True) + "\n").encode())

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
        """Whether a runner holds the lock. Two looks, so another reader's look is not one."""
        for last in (False, True):
            if not self.lock.exists():
                return False
            probe = FileLock(self.lock)
            if probe.try_acquire():
                probe.release()
                return False
            if not last:
                time.sleep(0.05)
        return True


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
}


def _view(ref: AccountRef, stored: Mapping[str, Any] | None, state: str, now: datetime) -> Any:
    shown = {key: (stored or EMPTY)[key] for key in EMPTY}
    return {
        "account": ref.key,
        "state": state,
        "needs_restart": False,
        **shown,
        "at": _iso(now),
    }


def status(
    settings: Settings, target: str, *, clock: Callable[[], datetime] = utc_now
) -> dict[str, Any]:
    """The session of one account as ``vt.live.session.v1``; a local read, no venue call."""
    ref = AccountRef.parse(target)
    files = Files(settings.home, ref)
    locked = files.locked()
    stored = files.read()
    if locked:
        running = stored is not None and stored["state"] == "running"
        name = "starting" if not running else "stopping" if files.stop_asked() else "running"
        return dict(_view(ref, stored if running else None, name, clock()))
    if stored is None:
        return dict(_view(ref, None, "none", clock()))
    view = dict(_view(ref, stored, "stopped", clock()))
    if stored["state"] == "running":
        cut = (stored["bar"] or {}).get("state") == "deciding"
        view["needs_restart"] = True
        view["stop"] = {
            "code": INTERRUPTED,
            "message": "the process that ran the session ended without stopping it (vth or the "
            "PC was restarted). Nothing runs now; start it again."
            + (
                f" It was deciding bar {stored['bar']['at']}: that bar is not decided again. "
                f"Check 'vth connectors orders {ref.key}'."
                if cut
                else ""
            ),
            "cause": None,
        }
    return view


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
        ok, words = evidence.paper_stage(ctx, conn, name, number, False)
        if not ok:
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
            if (row["alpha"], row["feed"]) != (options.alpha, feed) or row.get("strategy"):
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
        except (sqlite3.Error, ValueError, KeyError):
            continue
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
