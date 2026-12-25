"""The live session runner: ``live start``, ``live status`` and ``live stop`` (Spec 33 §14.8).

One runner per account calls the one-shot run (``services.live.run_live``) once for each bar that
closes after the start. It runs on demo accounts only: :func:`require_demo_account` proves the
stored account at the start, at every poll and again right before each send, and the connector
service is built in demo-only mode, so it also proves the open connector's own URL. The check
before a send runs twice: before the send journal line, and at the transport, right before the
order leaves (``SendGate``). No option, setting or environment variable turns any of it off.

The rules, each with a property test in ``tests/cli/test_live_session.py``:

- LIV-R1: one bar is decided at most once, across crashes and restarts. The bar is claimed on
  disk before it is decided, bars that exist at the start are history, and a bar that has a line
  in the send journal is skipped.
- LIV-R2: nothing is sent after a stop was asked for, the session ended or its time ran out.
- LIV-R3: nothing is sent when the demo check refuses, or when it cannot be made.
- LIV-R4: one runner per account; the operating system frees the lock of a process that dies.
- LIV-R5: an error the runner cannot classify ends the session. No order is sent again.

The process that runs ``live start`` is the session. When it dies, or the PC restarts, the lock is
free and the state still says ``running``: ``live status`` reports ``stopped`` with
``needs_restart`` and nothing starts by itself.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import math
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from typing import Any, Final

from vector_trading import _core
from vector_trading.connectors.credentials import AccountDocument
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.service import AccountRef, ConnectorService, utc_now
from vector_trading.errors import ConfigError
from vector_trading.services import data as data_service
from vector_trading.services import live
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.live_session_base import (
    CLOCK,
    DEMO_ONLY,
    EMPTY,
    ERROR,
    FAILING,
    HALTED,
    RUNNING,
    SIGN_IN,
    STATE,
    STOPPED,
    TIMEOUT,
    Files,
    Options,
    Plan,
    SendGate,
    SessionRefused,
    make_plan,
    own_reason,
    require_demo_account,
    require_sign_in,
    signed_out,
    status,
    stop,
)
from vector_trading.services.paper import DatasetFeed, _iso
from vector_trading.services.settings import Settings

__all__ = [
    "STOPPED",
    "Options",
    "SendGate",
    "SessionRefused",
    "require_demo_account",
    "start",
    "status",
    "stop",
]

#: The order was refused and is known not to be at the venue: the next bar may go on.
_NOT_PLACED: Final = frozenset({"ORDER_CONSTRAINT", "ORDER_REJECTED"})
#: The venue did not answer. The next bar may go on only when the bar handed nothing to it.
_NOT_REACHED: Final = frozenset({"VENUE_UNAVAILABLE", "CONNECTOR_RATE_LIMITED"})
_AUTH: Final = frozenset(
    {"CONNECTOR_AUTH_REQUIRED", "CONNECTOR_AUTH_FAILED", "CONNECTOR_CHALLENGE_EXPIRED"}
)
_ACKED: Final = frozenset({"PENDING", "NEW", "PARTIALLY_FILLED", "FILLED", "CANCELED", "EXPIRED"})
#: This many failed bars in a row end the session.
MAX_FAILURES: Final = 3
#: A clock that goes back by more than this, or a bar later than now by more, ends the session.
CLOCK_SLACK: Final = timedelta(seconds=60)
_LOCK_WAIT: Final = 1.0
_CHECKED_EVERY: Final = timedelta(seconds=30)


class _Ended(Exception):
    """The session ends here, with this code, message and cause."""

    def __init__(self, code: str, message: str, cause: str | None = None) -> None:
        super().__init__(message)
        self.stop = {"code": code, "message": message, "cause": cause}


# -- the runner ------------------------------------------------------------------------------------


#: Builds the connector service of one bar; the argument is its ``abandoned`` predicate.
Connect = Callable[[Callable[[], bool]], ConnectorService]
Emit = Callable[[str, dict[str, Any]], None]


def start(
    settings: Settings,
    options: Options,
    connect: Connect,
    *,
    cancel: Any,
    emit: Emit = lambda name, payload: None,
    actor: str = "user",
    gone: Callable[[], bool] | None = None,
    clock: Callable[[], datetime] = utc_now,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Run the session in this process until it ends; return its status.

    ``connect`` builds a demo-only ``ConnectorService`` whose ``abandoned`` is the predicate it is
    given and whose ``demo_transport`` is a ``SendGate`` with the same predicate.
    """
    value = options.max_order_value
    if value is None or not math.isfinite(value) or value <= 0:
        raise ConfigError(
            "live start needs --max-order-value: a finite number greater than zero, the largest "
            "value of one order."
        )
    if options.max_orders_per_bar < 1:
        raise ConfigError("--max-orders-per-bar must be at least 1.")
    if not math.isfinite(options.poll) or not 0 < options.poll <= 3600:
        raise ConfigError("--poll must be more than 0 and at most 3600 seconds.")
    parts = (settings, options, connect, cancel, emit, actor, gone, clock, monotonic)
    return _Runner(*parts).run()


class _Runner:
    def __init__(
        self,
        settings: Settings,
        options: Options,
        connect: Connect,
        cancel: Any,
        emit: Emit,
        actor: str,
        gone: Callable[[], bool] | None,
        clock: Callable[[], datetime],
        monotonic: Callable[[], float],
    ) -> None:
        self.settings, self.options, self.connect = settings, options, connect
        self.cancel, self.emit, self.actor, self.gone = cancel, emit, actor, gone
        self.clock, self.monotonic = clock, monotonic
        self.ref = AccountRef.parse(options.target)
        self.files = Files(settings.home, self.ref)
        self.lock = FileLock(self.files.lock)
        #: Reads the account and its halt file; its predicate is always true, so it never sends.
        self.desk = connect(lambda: True)
        self.state: dict[str, Any] = {}
        self.failures = 0
        self.interval = timedelta(0)
        self.drift: timedelta | None = None

    # -- the start --

    def run(self) -> dict[str, Any]:
        self._account()
        deadline = self.monotonic() + _LOCK_WAIT
        while not self.lock.try_acquire():
            if self.monotonic() >= deadline:
                raise SessionRefused(
                    RUNNING,
                    f"a live session of '{self.ref.key}' is running. One account has one "
                    f"session: see 'vth live status {self.ref.key}'.",
                    account=self.ref.key,
                )
            time.sleep(0.05)
        try:
            # First of all: a stop asked for from here on belongs to this session.
            with contextlib.suppress(FileNotFoundError):
                self.files.stop.unlink()
            feed, plan = self._prepare()
            ended: dict[str, Any] | None = None
            try:
                ended = self._loop(feed, plan)
            finally:
                self._finish(ended)
        finally:
            self.lock.release()
        return status(self.settings, self.ref.key, clock=self.clock)

    def _account(self) -> AccountDocument:
        """The stored account, proved to be a demo one and signed in, or a refusal."""
        if not self.desk.demo_only:
            raise SessionRefused(DEMO_ONLY, "the connector service is not in demo-only mode.")
        try:
            document = self.desk.store.load(self.ref.connector, self.ref.account)
        except Exception as exc:
            raise SessionRefused(
                STATE, f"account '{self.ref.key}' cannot be read. Nothing was sent."
            ) from exc
        if document is None:
            raise SessionRefused(
                STATE,
                f"account '{self.ref.key}' does not exist. Add it with 'vth connectors add'. "
                "Nothing was sent.",
            )
        require_demo_account(document)
        require_sign_in(document, self.clock())
        return document

    def _prepare(self) -> tuple[DatasetFeed, Plan]:
        before = self.files.read()
        document = self._account()
        if document.max_order_value is None or document.caps_currency is None:
            raise ConfigError(
                f"account '{self.ref.key}' has no caps. Run 'vth connectors enable "
                f"{self.ref.key} --max-order-value N --caps-currency CUR' first."
            )
        if self.desk.halted(self.ref.key):
            raise SessionRefused(HALTED, self._halted())
        now = self.clock()
        plan = make_plan(self.settings, self.ref.key, self.options, now)
        panel = data_service.load_panel(self.settings, plan.dataset)
        self.interval = timedelta(seconds=int(_core.panel_seconds(panel.interval)))
        feed = DatasetFeed(
            self.settings, plan.dataset, follow=True, poll=self.options.poll, sleep=self._pause
        )
        feed.history()  # every bar that exists now is history: it is never decided
        self.state = {
            **EMPTY,
            "v": 1,
            "account": self.ref.key,
            "state": "running",
            "session": "l_" + uuid.uuid4().hex[:8],
            "started_at": _iso(now),
            "started_by": self.actor,
            "alpha": plan.alpha or None,
            "strategy": plan.strategy,
            "dataset": plan.dataset,
            "profile": plan.profile,
            "max_order_value": self.options.max_order_value,
            "max_orders_per_bar": self.options.max_orders_per_bar,
            "evidence": plan.evidence,
            # The last bar of the session before this one: it is not decided again either.
            "bar": None if before is None else before["bar"],
            "counts": dict(EMPTY["counts"]),
            "checked_at": _iso(now),
        }
        self.files.write(self.state)
        return feed, plan

    def _halted(self) -> str:
        key = self.ref.key
        return f"account '{key}' is halted. Run 'vth connectors resume {key}', then start again."

    def _shown(self) -> dict[str, Any]:
        return {key: self.state[key] for key in ("account", "session", "bar", "counts", "stop")}

    # -- the loop --

    def _loop(self, feed: DatasetFeed, plan: Plan) -> dict[str, Any]:
        """Decide each new bar until the session ends; return why it ended."""
        try:
            self.emit("session", self._shown())
            for batch in feed.batches(self):
                self._bar(batch.time, plan)
        except _Ended as end:
            return end.stop
        except SessionRefused as exc:
            return {"code": exc.code, "message": str(exc), "cause": None}
        except Exception as exc:
            return self._unclassified(exc).stop
        return _Ended(ERROR, "the bars of the dataset ended.").stop

    def check(self) -> None:
        """End the session when it must not go on. The feed calls this before every read."""
        if self._stop_asked():
            raise _Ended(STOPPED, "a stop was asked for. Nothing more is sent.")
        if self.desk.halted(self.ref.key):
            raise _Ended(HALTED, self._halted())
        self._account()
        now = self.clock()
        drift = now - _EPOCH - timedelta(seconds=self.monotonic())
        if self.drift is not None and drift < self.drift - CLOCK_SLACK:
            raise _Ended(CLOCK, "the clock of this PC went back. Check it, then start again.")
        self.drift = drift
        last = datetime.fromisoformat(self.state["checked_at"])
        if now - last >= _CHECKED_EVERY:
            self.state["checked_at"] = _iso(now)
            self.files.write(self.state)

    def _stop_asked(self) -> bool:
        return bool(
            self.cancel.cancelled
            or self.files.stop_asked()
            or (self.gone is not None and self.gone())
        )

    def _pause(self, seconds: float) -> None:
        """Wait for the next poll, or until a stop is asked for."""
        until = self.monotonic() + seconds
        while (left := until - self.monotonic()) > 0 and not self._stop_asked():
            time.sleep(min(left, 0.2))

    def _bar(self, bar: datetime, plan: Plan) -> None:
        self.check()
        now = self.clock()
        done = self.state["bar"]
        if done is not None and bar <= datetime.fromisoformat(done["at"]):
            return
        if bar > now + CLOCK_SLACK:
            raise _Ended(CLOCK, f"bar {_iso(bar)} is later than the clock of this PC.")
        newest = data_service.load_panel(self.settings, plan.dataset).end
        if newest is not None and newest > bar:
            return self._skip(bar, "a newer bar is there")
        if now - bar > 2 * self.interval:
            return self._skip(bar, "it is older than two bars")
        if self._handed_over(bar):
            return self._skip(bar, "an order of it was already sent")
        # The claim is on disk before anything is decided: a crash from here on leaves a bar
        # that no later session decides.
        self._note(bar, "deciding")
        kind, value = self._decide(bar, plan)
        if kind == "report":
            self._report(bar, value)
        else:
            self._raised(bar, value)

    def _note(
        self, bar: datetime, state: str, reason: str | None = None, message: str | None = None
    ) -> None:
        said = {} if message is None else {"message": message}
        self.state["bar"] = {"at": _iso(bar), "state": state, "reason": reason, **said}
        self.files.write(self.state)
        self.emit("bar", self._shown())

    def _skip(self, bar: datetime, reason: str) -> None:
        self.state["counts"]["skipped"] += 1
        self._note(bar, "skipped", reason)

    def _handed_over(self, bar: datetime) -> bool:
        """Whether the send journal holds an id of this bar, from any session or ``live run``."""
        prefix = live.client_order_id(self.ref, bar, "", 0).removesuffix("-0")
        return any(key.startswith(prefix) for key in self.desk.send_journal(self.ref.key).read())

    # -- one bar --

    def _before_send(self, bar: datetime, over: threading.Event) -> bool:
        """The last look before an order leaves: ``True`` or an error, and nothing is sent.

        The service calls it before the send journal line and ``SendGate`` when the order leaves.
        It raises nothing but ``SessionRefused``, which the service records as a refusal.
        """
        try:
            if over.is_set() or not self.lock.held or self._stop_asked():
                return True
            if self.desk.halted(self.ref.key):
                raise SessionRefused(HALTED, self._halted())
            self._account()
            if self.clock() - bar > 2 * self.interval:
                raise SessionRefused(CLOCK, f"bar {_iso(bar)} is too old now. Nothing was sent.")
        except SessionRefused:
            raise
        except Exception as exc:
            raise SessionRefused(ERROR, "the check before the send failed.") from exc
        return False

    def _decide(self, bar: datetime, plan: Plan) -> tuple[str, Any]:
        """Run ``run_live`` on ``bar`` in a thread, so that a call that hangs can be left.

        A call that outlives its time is cancelled and can send nothing later: ``over`` is set,
        and the service asks :meth:`_before_send` before each send.
        """
        over, done = threading.Event(), threading.Event()
        box: list[tuple[str, Any]] = []
        running: list[tuple[asyncio.AbstractEventLoop, asyncio.Task[Any]]] = []

        async def work() -> dict[str, Any]:
            task = asyncio.current_task()
            if task is not None:
                running.append((asyncio.get_running_loop(), task))
            async with self.connect(lambda: self._before_send(bar, over)) as service:
                if not service.demo_only:
                    raise SessionRefused(DEMO_ONLY, "the service is not in demo-only mode.")
                return await live.run_live(
                    self.settings,
                    service=service,
                    target=self.ref.key,
                    alpha=plan.alpha,
                    dataset=plan.dataset if plan.alpha else None,
                    profile=plan.profile,
                    params=plan.params,
                    risk=plan.risk,
                    strategy=plan.strategy,
                    bar=bar,
                    max_order_value=self.options.max_order_value,
                    max_orders_per_bar=self.options.max_orders_per_bar,
                    dry_run=False,
                    clock=self.clock,
                )

        def thread() -> None:
            try:
                box.append(("report", asyncio.run(work())))
            except BaseException as exc:  # carried to the runner, which ends the session
                box.append(("error", exc))
            finally:
                done.set()

        context = contextvars.copy_context()
        threading.Thread(target=context.run, args=(thread,), name="live-bar", daemon=True).start()
        deadline = self.monotonic() + self.options.bar_timeout
        asked = False
        while not done.wait(0.05):
            now = self.monotonic()
            if not asked and self._stop_asked():
                asked, deadline = True, min(deadline, now + self.options.stop_grace)
            if now >= deadline:
                break
        if not done.is_set():
            over.set()
            for loop, task in running:
                with contextlib.suppress(RuntimeError):
                    loop.call_soon_threadsafe(task.cancel)
            done.wait(2.0)
            self._note(bar, "unsettled", "it was cut off")
            raise _Ended(
                STOPPED if asked else TIMEOUT,
                f"bar {_iso(bar)} did not finish in time and was cut off. "
                + (
                    "No order of it was sent."
                    if self._sent(bar) is False
                    else "Nothing more is sent. Check 'vth connectors orders "
                    f"{self.ref.key}' for an order without an answer."
                ),
            )
        return box[0]

    def _report(self, bar: datetime, report: Any) -> None:
        """Read the report of the bar; end the session on what cannot be classified."""
        try:
            orders, errors = report["orders"], report["errors"]
            codes = [str(error["code"]) for error in errors]
            known = (
                report["bar"] == _iso(bar)
                and report["account"] == self.ref.key
                and report["dry_run"] is False
                and all(order["status"] in _ACKED | {"REJECTED"} for order in orders)
            )
        except (KeyError, TypeError):
            known = False
        if not known:
            self._note(bar, "unsettled", "its report cannot be read")
            raise _Ended(
                ERROR, self._why(self._sent(bar), "the answer of the bar cannot be read"), "REPORT"
            )
        counts = self.state["counts"]
        counts["orders"] += len(orders)
        counts["errors"] += len(errors)
        if not errors:
            self.failures = 0
            counts["decided"] += 1
            return self._note(bar, "done")
        first = errors[0]
        if codes[0] in _NOT_PLACED or (
            codes[0] in _NOT_REACHED and not self._journal_has(str(first["client_order_id"]))
        ):
            return self._failed(bar, codes[0], str(first.get("message")), first.get("details"))
        settled = codes[0] in _AUTH or codes[0] == "CANCELLED" or codes[0].startswith("LIVE_")
        self._note(bar, "failed" if settled else "unsettled", codes[0])
        self._account()  # an account that is no demo account any more is the reason to give
        said = str(first.get("message", ""))
        raise self._classified(codes[0], first.get("details") or {}, said, self._sent(bar))

    def _raised(self, bar: datetime, exc: BaseException) -> None:
        """An error before the report: nothing of the bar may have been sent to go on."""
        sent = self._handed_over(bar)
        code = exc.code if isinstance(exc, ConnectorError) else type(exc).__name__
        if code in _NOT_REACHED and not sent:
            return self._failed(bar, code, str(exc), getattr(exc, "details", None))
        self._note(bar, "unsettled" if sent else "failed", code)
        self._account()
        if isinstance(exc, ConnectorError):
            raise self._classified(code, exc.details, str(exc), sent) from exc
        raise self._unclassified(exc, sent) from exc

    def _failed(self, bar: datetime, code: str, said: str, details: Any) -> None:
        """A bar that failed for a known reason with no order in doubt: go on, but not forever."""
        self.failures += 1
        self.state["counts"]["failed"] += 1
        why = own_reason(code, said, details or {})
        self._note(bar, "failed", code, why)
        if self.failures >= MAX_FAILURES:
            none = " No order of the last one was sent." if self._sent(bar) is False else ""
            last = "" if why is None else f" The last one: {why}."
            text = f"{self.failures} bars in a row failed with {code}.{last}{none}"
            raise _Ended(FAILING, text, code)

    def _classified(
        self, code: str, details: Mapping[str, Any], message: str, sent: bool | None
    ) -> _Ended:
        """The end of a session for an error of the connector service, by its code."""
        key = self.ref.key
        # ``base_url``: the connector's own refusal of a host that is not its sandbox's.
        if details.get("reason") == "demo_only" or details.get("field") == "base_url":
            return _Ended(DEMO_ONLY, f"account '{key}' is not proved to be a demo account.", code)
        if code in _AUTH:
            return _Ended(SIGN_IN, signed_out(key), code)
        if code == "CANCELLED":
            return _Ended(STOPPED, "a stop was asked for. The next order was not sent.", code)
        if code == "CONNECTOR_HALTED":
            return _Ended(HALTED, self._halted(), code)
        if code.startswith("LIVE_SESSION_"):
            return _Ended(code, message)
        why = details.get("reason")
        shown = f"{code} ({why})" if isinstance(why, str) and why.isidentifier() else code
        if sent:
            return _Ended(ERROR, self._why(True, f"an order ended with {shown}"), code)
        said = self._own_words(code, details, message)
        return _Ended(ERROR, self._why(sent, f"the bar failed with {shown}", said), code)

    def _unclassified(self, exc: BaseException, sent: bool | None = None) -> _Ended:
        """The end of a session for an unexpected error: its own words only when vth wrote them.

        ``sent`` is ``None`` for an error outside a decision, where no order is in question.
        """
        name, said = type(exc).__name__, ""
        if isinstance(exc, ConfigError):
            said = str(exc)
        elif isinstance(exc, ConnectorError):
            said = self._own_words(exc.code, exc.details, str(exc))
        if sent is None:
            return _Ended(ERROR, said or f"{name} came up. Nothing is sent again.", name)
        after = " after an order was sent" if sent else ""
        return _Ended(ERROR, self._why(sent, f"the bar failed with {name}{after}", said), name)

    def _own_words(self, code: str, details: Mapping[str, Any], message: str) -> str:
        """The message of a check that vth made itself, without the account; else nothing.

        Such an error names the ``field`` that is wrong. The text of any other one may come from
        the venue and name an account there.
        """
        if code != "CONNECTOR_CONFIG" or not details.get("field"):
            return ""
        key = self.ref.key
        said = message.replace(f"account '{key}'", "the account").replace(key, "the account")
        return said[:1].upper() + said[1:]

    def _why(self, sent: bool | None, what: str, said: str = "") -> str:
        """The words of an end: of an order only when one of the bar was handed to the venue."""
        if sent is False:
            return f"no order was sent: {what}. {said or 'Remove the cause, then start again.'}"
        unsure = "" if sent else " It is not known whether an order was sent."
        return (
            f"{what}, which the session does not go on after.{unsure}{' ' if said else ''}{said} "
            f"Nothing is sent again. Read 'vth connectors orders {self.ref.key}' and the venue's "
            "open orders, then start again."
        )

    def _sent(self, bar: datetime) -> bool | None:
        """Whether an order of ``bar`` was handed over; ``None`` when the journal cannot say."""
        try:
            return self._handed_over(bar)
        except Exception:
            return None

    def _journal_has(self, order_id: str) -> bool:
        return order_id in self.desk.send_journal(self.ref.key).read()

    def _finish(self, ended: dict[str, Any] | None) -> None:
        """Write the end of the session. ``None``: the process was told to die at once."""
        self.state["state"] = "stopped"
        self.state["stopped_at"] = _iso(self.clock())
        self.state["stop"] = ended or _Ended(STOPPED, "the runner was interrupted.").stop
        with contextlib.suppress(OSError):  # then the state reads as interrupted
            self.files.write(self.state)
        self.emit("stopped", self._shown())


_EPOCH: Final = datetime.fromisoformat("1970-01-01T00:00:00+00:00")
