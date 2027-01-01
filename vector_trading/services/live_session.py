"""The live session runner: ``live start``, ``live status`` and ``live stop`` (Spec 33 §14.8-9).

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
- LIV-R2: nothing is sent after a stop was asked for, the session ended or its time ran out, but
  one cancel of each open order of a run by an execution profile (Spec 33 section 14.14).
- LIV-R3: nothing is sent when the demo check refuses, or when it cannot be made.
- LIV-R4: one runner per account; the operating system frees the lock of a process that dies.
- LIV-R5: an error the runner cannot classify ends the session. No order is sent again.

This module decides bars and says what an error means. What a session does in between (it reads,
waits for a lost venue or sign-in, and settles an order without an answer) is
``services.live_wait``, with LIV-R10, LIV-R14, LIV-R15 and LIV-R19 in
``tests/logic/test_live_session_rules.py``. On a venue without MARKET orders its orders have the
price of ``services.live_orders`` and none of them rests under a new bar (LIV-R21 to LIV-R23, in
``tests/logic/test_live_limit_rules.py``). After the claim of a bar nothing is repeated.

When the process of a session dies, or the PC restarts, the lock is free and the standing request
still says ``running``: ``live status`` reports ``waiting`` with the reason ``RESTART``, until
``services.live_supervisor`` starts the process again with ``start(..., comeback=True)``. That one
goes on with the standing request.

A bar of a symbol with a bad price (NaN, infinite, zero or negative) counts as missing: the other
symbols are decided without it, and the ``reason`` of the bar names the price. When no symbol has a
good price at a bar, the bar is skipped before its claim. An older bar never takes its place.
"""

from __future__ import annotations

import contextlib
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
from vector_trading.services import live, live_choice, live_feed, live_orders, live_profile_session
from vector_trading.services.live_errors import NOT_PLACED
from vector_trading.services.live_session_base import (
    CLOCK,
    DEMO_ONLY,
    EMPTY,
    ERROR,
    FAILING,
    HALTED,
    STOPPED,
    TIMEOUT,
    Change,
    Options,
    Plan,
    SendGate,
    SessionRefused,
    check_options,
    make_plan,
    own_reason,
    require_demo_account,
    status,
    stop,
)
from vector_trading.services.live_wait import (
    CLOCK_SLACK,
    Call,
    Connect,
    Emit,
    Waiting,
    meaning,
    open_orders,
    stored,
    take_lock,
)
from vector_trading.services.live_wait import Ended as _Ended
from vector_trading.services.paper import (
    DatasetFeed,
    _iso,
    _parse,
    load_priced,
    newest_bar,
    only_bad,
)
from vector_trading.services.settings import Settings

__all__ = [
    "STOPPED",
    "AccountRef",
    "Change",
    "Connect",
    "Emit",
    "Options",
    "SendGate",
    "SessionRefused",
    "check_options",
    "require_demo_account",
    "start",
    "status",
    "stop",
]

_ACKED: Final = frozenset({"PENDING", "NEW", "PARTIALLY_FILLED", "FILLED", "CANCELED", "EXPIRED"})
#: This many bars in a row whose orders were refused, or that took too long, end the session.
MAX_FAILURES: Final = 3
#: A bar names this many of its bad prices, and the number of the rest.
_NAMED: Final = 3


# -- the runner ------------------------------------------------------------------------------------


def _some(what: str, named: list[str]) -> str:
    more = f"; and {len(named) - _NAMED} more" if len(named) > _NAMED else ""
    return f"{what}: {'; '.join(named[:_NAMED])}{more}"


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
    sleep: Callable[[float], None] = time.sleep,
    comeback: bool = False,
    on_change: Callable[[Change], None] | None = None,
) -> dict[str, Any]:
    """Run the session in this process until it ends; return its status.

    ``connect`` builds a demo-only ``ConnectorService`` whose ``abandoned`` is the predicate it is
    given and whose ``demo_transport`` is a ``SendGate`` with the same predicate.

    ``comeback``: go on with the standing request of the account (``live_want``), with its options
    and its plan; of ``options`` only the target and the two times count. ``on_change`` is told of
    each wait, return and stop, from another thread; what it does never touches the session.
    """
    if not comeback:
        check_options(options)
    parts = (settings, options, connect, cancel, emit, actor, gone, clock, monotonic)
    return _Runner(*parts, sleep, on_change).run(comeback)


class _Runner(Waiting):
    #: Bars in a row whose order was refused or that took too long.
    failures = 0
    comeback = False
    #: The account as the last good reads before a claim used it.
    signed: AccountDocument
    #: How it prices its orders: by what the connector of the account declares (LIV-R23).
    style: live_orders.OrderStyle = "market"
    #: Its runs by an execution profile, or what a session without one does.
    runs: live_profile_session.SessionRuns | live_profile_session.NoRuns

    # -- the start --

    def run(self, comeback: bool = False) -> dict[str, Any]:
        self.comeback = comeback
        if not comeback:
            self._account()  # an account that is refused leaves no lock file
        take_lock(self.lock, self.ref.key)
        try:
            # First of all: a stop asked for from here on belongs to this session.
            with contextlib.suppress(FileNotFoundError):
                self.files.stop.unlink()
            try:
                feed, plan = self._prepare(comeback)
            except Exception as exc:
                code = exc.code if isinstance(exc, SessionRefused) else ERROR
                if comeback and code != STOPPED:  # a person who stopped it knows
                    said = str(exc) if code != ERROR else self._unclassified(exc).stop["message"]
                    self._tell("stopped", said, code=code)
                raise
            ended: dict[str, Any] | None = None
            try:
                ended = self._loop(feed, plan)
            finally:
                self._finish(ended)
        finally:
            self.lock.release()
            self.teller.close()
        return status(self.settings, self.ref.key, clock=self.clock)

    def _prepare(self, comeback: bool = False) -> tuple[DatasetFeed, Plan]:
        plan, asked_at = self._asked() if comeback else (None, None)
        before = self.files.read()
        # A session that comes back may wait for its sign-in; a start needs one.
        document = stored(self.desk, self.ref) if comeback else self._account()
        if document.max_order_value is None or document.caps_currency is None:
            raise ConfigError(
                f"account '{self.ref.key}' has no caps. Run 'vth connectors enable "
                f"{self.ref.key} --max-order-value N --caps-currency CUR' first."
            )
        if self.desk.halted(self.ref.key):
            raise SessionRefused(HALTED, self._halted())
        self.style = live_orders.style_of(document)
        now = self.clock()
        key = self.ref.key
        proved = live_choice.plan_of(self.settings, key, self.options, now, make_plan)
        plan = live_choice.going_on(plan, proved, key)
        panel, _ = load_priced(self.settings, plan.dataset)
        self.interval = timedelta(seconds=int(_core.panel_seconds(panel.interval)))
        feed = DatasetFeed(
            self.settings,
            plan.dataset,
            follow=True,
            poll=self.options.poll,
            sleep=lambda seconds: self.runs.between(seconds),
        )
        feed.history()  # every bar that exists now is history: it is never decided
        back = dict(EMPTY["back"])
        # The session that the request started goes on; an older one is over.
        kept: dict[str, Any] = {}
        if asked_at is not None:
            back = {"count": 1, "last_at": _iso(now)}
            if (
                before is not None
                and before["started_at"]
                and _parse(before["started_at"]) >= asked_at
            ):
                kept = {
                    key: before[key] for key in ("session", "started_at", "started_by", "counts")
                }
                back["count"] += before["back"]["count"]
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
            "back": back,
            # The orders that a session cancelled once: none of them is cancelled again (LIV-R22).
            "cancels": [] if before is None else list(before.get("cancels", [])),
            # The last bar that closed while its process was away and is counted (LIV-R33).
            "unseen_to": before.get("unseen_to") if before is not None and kept else None,
            **kept,
        }
        self.runs = live_profile_session.runs_of(self, plan, MAX_FAILURES)
        self.runs.begin()  # refused while an order of an earlier run by a profile may still trade
        self.files.write(self.state)
        return feed, plan

    # -- the loop --

    def _loop(self, feed: DatasetFeed, plan: Plan) -> dict[str, Any]:
        """Decide each new bar until the session ends; return why it ended."""
        try:
            self.emit("session", self._shown())
            self._write_event("back" if self.comeback else "started")
            if self.comeback:
                live_feed.name_unseen(self, feed)
                self._tell("back", "the session came back by itself.", reason="RESTART")
            self.ready(account=False)  # what an earlier process left without an answer
            for batch in feed.batches(self):
                self._bar(batch.time, plan)
        except _Ended as end:
            return end.stop
        except SessionRefused as exc:
            return {"code": exc.code, "message": str(exc), "cause": None}
        except Exception as exc:
            return self._unclassified(exc).stop
        return _Ended(ERROR, "the bars of the dataset ended.").stop

    def _bar(self, bar: datetime, plan: Plan) -> None:
        self.check()
        self.heard = self.clock()
        done = self.state["bar"]
        if done is not None and bar <= _parse(done["at"]):
            return
        if bar > self.clock() + CLOCK_SLACK:
            raise _Ended(CLOCK, f"bar {_iso(bar)} is later than the clock of this PC.")
        self.runs.seen_bar(bar)
        if (late := self._late(bar, plan)) is not None:
            return self._skip(bar, late, plan)
        if not self.runs.before_bar():
            return self._skip(bar, live_orders.STILL_OPEN, plan)
        self.signed = self.ready(account=True)
        if (late := self._late(bar, plan)) is not None:  # time passed while it waited
            return self._skip(bar, late, plan)
        # The claim is on disk before anything is decided: a crash from here on leaves a bar
        # that no later session decides, and nothing of it is repeated.
        self._note(bar, "deciding")
        kind, value = self._decide(bar, plan)
        if kind == "report":
            self._report(bar, value, plan)
            self.runs.after_bar(bar)
        else:
            self._raised(bar, value)

    def _late(self, bar: datetime, plan: Plan) -> str | None:
        """Why ``bar`` is not decided any more; ``None`` when it may be (LIV-R15)."""
        if self.missed is not None and bar <= self.missed:
            return "it closed without a sign-in"
        panel, bad = load_priced(self.settings, plan.dataset)
        newest = newest_bar(panel, bad)
        if newest is not None and newest > bar:
            return "a newer bar is there"
        if self.clock() - bar > 2 * self.interval:
            return "it is older than two bars"
        if self._handed_over(bar):
            return "an order of it was already sent"
        if prices := only_bad(panel, bad, bar):
            return _some("no symbol has a good price at it", prices)
        return None

    def _skip(self, bar: datetime, reason: str, plan: Plan) -> None:
        self.state["counts"]["skipped"] += 1
        self._note(bar, "skipped", reason)
        live_choice.require_same(self.settings, self.ref.key, plan, bar)

    def _handed_over(self, bar: datetime) -> bool:
        """Whether the send journal holds an id of this bar, from any session or ``live run``."""
        prefix = live.client_order_id(self.ref, bar, "", 0).removesuffix("-0")
        return any(key.startswith(prefix) for key in self.desk.send_journal(self.ref.key).read())

    # -- one bar --

    def _before_send(
        self, bar: datetime | None, over: threading.Event, plan: Plan | None = None
    ) -> bool:
        """The last look before an order leaves: ``True`` or an error, and nothing is sent. Without
        a ``bar`` it is the look before a cancel, which does not get too old and has no ``plan``.

        The service calls it before the send journal line and ``SendGate`` when the order leaves.
        It raises nothing but ``SessionRefused``, which the service records as a refusal.
        """
        try:
            if over.is_set() or not self.lock.held or self._stop_asked():
                return True
            if self.desk.halted(self.ref.key):
                raise SessionRefused(HALTED, self._halted())
            self._account()
            if bar is not None and self.clock() - bar > 2 * self.interval:
                raise SessionRefused(CLOCK, f"bar {_iso(bar)} is too old now. Nothing was sent.")
            if bar is not None and plan is not None:
                other = live_choice.changed(self.settings, self.ref.key, plan, bar)
                if other is not None:
                    raise SessionRefused(ERROR, other)
        except SessionRefused:
            raise
        except Exception as exc:
            raise SessionRefused(ERROR, "the check before the send failed.") from exc
        return False

    def _proved(self, service: ConnectorService) -> None:
        """Refuse a service that could reach another host than that of a demo account."""
        if not service.demo_only:
            raise SessionRefused(DEMO_ONLY, "the service is not in demo-only mode.")

    def _decide(self, bar: datetime, plan: Plan) -> tuple[str, Any]:
        """Run ``run_live`` on ``bar`` in a thread, so that a call that hangs can be left.

        A call that outlives its time is cancelled and can send nothing later: ``left`` is set,
        and the service asks :meth:`_before_send` before each send.
        """

        execution = self.runs.decision()

        async def work(call: Call) -> dict[str, Any]:
            async with self.connect(lambda: self._before_send(bar, call.left, plan)) as service:
                self._proved(service)
                return await live.run_live(
                    self.settings,
                    service=service,
                    target=self.ref.key,
                    alpha=plan.alpha,
                    dataset=plan.dataset if plan.alpha else None,
                    profile=plan.profile,
                    params=live_choice.alpha_params(plan) if plan.alpha else None,
                    risk=plan.risk,
                    strategy=plan.strategy,
                    bar=bar,
                    max_order_value=self.options.max_order_value,
                    max_orders_per_bar=self.options.max_orders_per_bar,
                    dry_run=not live_choice.sends(plan),
                    clock=self.clock,
                    order_style=self.style,
                    execution=execution,
                )

        try:
            live_choice.require_same(self.settings, self.ref.key, plan, bar)
        except Exception as exc:
            return "error", exc
        deadline = self.monotonic() + self.options.bar_timeout
        call = Call(work, "live-bar")
        asked = False
        while not call.done.wait(0.05):
            now = self.monotonic()
            if not asked and self._stop_asked():
                asked, deadline = True, min(deadline, now + self.options.stop_grace)
            if now >= deadline:
                break
        if call.done.is_set():
            return call.outcome
        call.leave()
        call.done.wait(2.0)
        cut = f"bar {_iso(bar)} did not finish in time and was cut off."
        if not asked:
            return "error", SessionRefused(TIMEOUT, cut)
        self._note(bar, "unsettled", "it was cut off")
        rest = (
            "No order of it was sent."
            if self._sent(bar) is False
            else f"Nothing more is sent. Check 'vth connectors orders {self.ref.key}' for an order "
            "without an answer."
        )
        raise _Ended(STOPPED, f"{cut} {rest}")

    def _report(self, bar: datetime, report: Any, plan: Plan) -> None:
        """Read the report of the bar; end the session on what cannot be classified."""
        try:
            orders, errors = report["orders"], report["errors"]
            codes = [str(error["code"]) for error in errors]
            sent = orders if live_choice.sends(plan) else []  # on paper no order was sent
            known = live_choice.is_report(report, self.ref.key, plan, bar) and all(
                order["status"] in _ACKED | {"REJECTED"} for order in sent
            )
        except (KeyError, TypeError):
            known = False
        if not known:
            self._note(bar, "unsettled", "its report cannot be read")
            raise _Ended(
                ERROR, self._why(self._sent(bar), "the answer of the bar cannot be read"), "REPORT"
            )
        counts = self.state["counts"]
        counts["orders"] += len(sent)
        counts["errors"] += len(errors)
        if not errors:
            self.failures = self.failures if self.runs.failed_since_bar() else 0
            counts["decided"] += 1
            left_out = [
                problem["message"]
                for row in report.get("rejected", ())
                if row.get("reason") == "BAD_PRICE"
                for problem in row["problems"]
            ]
            return self._note(bar, "done", _some("bad price", left_out) if left_out else None)
        first = errors[0]
        code, said, details = codes[0], str(first.get("message", "")), first.get("details") or {}
        if not self._goes_on(bar, code, said, details):
            known = code == "CANCELLED" or code.startswith("LIVE_")
            self._note(bar, "failed" if known else "unsettled", code)
            stored(self.desk, self.ref)  # an account that is no demo one any more is the reason
            raise self._classified(code, details, said, self._sent(bar))

    def _raised(self, bar: datetime, exc: BaseException) -> None:
        """An error before the report."""
        code = exc.code if isinstance(exc, ConnectorError) else type(exc).__name__
        details = exc.details if isinstance(exc, ConnectorError) else {}
        if self._goes_on(bar, code, str(exc), details):
            return
        sent = self._handed_over(bar)
        self._note(bar, "unsettled" if sent else "failed", code)
        stored(self.desk, self.ref)
        if isinstance(exc, ConnectorError):
            raise self._classified(code, details, str(exc), sent) from exc
        raise self._unclassified(exc, sent) from exc

    def _goes_on(self, bar: datetime, code: str, said: str, details: Mapping[str, Any]) -> bool:
        """What ``code`` means for a claimed bar (LIV-R8): ``False`` when it ends the session.

        The bar is over in any case, with the orders it did not send. Only an order that was
        refused and a bar over its time count towards :data:`MAX_FAILURES`; a lost venue has the
        24 hours of LIV-R9.
        """
        try:
            unknown = bool(open_orders(self.desk, self.ref.key, self.journal))
        except Exception:
            self._note(bar, "unsettled", code)
            raise
        what = meaning(code, unknown)
        if what.kind == "end":
            return False
        self.state["counts"]["failed"] += 1
        why = own_reason(code, said, details)
        self._note(bar, "unsettled" if unknown else "failed", code, why)
        if code in NOT_PLACED or code == TIMEOUT:
            self.failures += 1
        if self.failures >= MAX_FAILURES:
            none = " No order of the last one was sent." if self._sent(bar) is False else ""
            last = "" if why is None else f" The last one: {why}."
            text = f"{self.failures} bars in a row failed with {code}.{last}{none}"
            raise _Ended(FAILING, text, code)
        if what.reason == "SIGN_IN":
            self.refuse(self.signed)
        elif what.reason == "VENUE":
            self.lost(code, said, details, "VENUE")
        if what.kind != "go_on" or unknown:
            self.ready(account=what.reason == "VENUE")
        return True

    def _classified(
        self, code: str, details: Mapping[str, Any], message: str, sent: bool | None
    ) -> _Ended:
        """The end of a session for an error of the connector service, by its code."""
        key = self.ref.key
        # ``base_url``: the connector's own refusal of a host that is not its sandbox's.
        if details.get("reason") == "demo_only" or details.get("field") == "base_url":
            return _Ended(DEMO_ONLY, f"account '{key}' is not proved to be a demo account.", code)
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

    def _finish(self, ended: dict[str, Any] | None) -> None:
        """Write the end of the session. ``None``: the process was told to die at once."""
        stop = _Ended(STOPPED, "the runner was interrupted.").stop
        if ended is not None:
            stop = self.runs.wind_down(ended)
        now = _iso(self.clock())
        self.state |= {"state": "stopped", "stopped_at": now, "stop": stop, "wait": None}
        with contextlib.suppress(OSError):  # then the state reads as interrupted
            self.files.write(self.state)
        with contextlib.suppress(OSError, SessionRefused):
            self._write_event("stopped")
        self.emit("stopped", self._shown())
        self._tell("stopped", stop["message"], code=stop["code"])
