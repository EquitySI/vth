"""What a live session does between two decisions: it reads, it waits, and it settles.

The rules are Spec 33 sections 14.8 and 14.9; ``services.live_session`` decides the bars.

- LIV-R10: no bar is decided while an order of the runner has no known result.
- LIV-R14: nothing here sends. Its reads go through a service whose ``abandoned`` is always true.
- LIV-R15: only reads are repeated, and only here, before a bar is claimed.
- LIV-R19: without a live sign-in nothing is asked of the venue; the account file is read until a
  newer sign-in is there, and the bars that closed meanwhile are left out. A refusal of the
  sign-in that comes late counts; every other late answer is dropped.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import logging
import queue
import threading
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Final, Literal

from vector_trading.connectors.credentials import AccountDocument
from vector_trading.connectors.errors import AuthRequired, ConnectorError, VenueUnavailable
from vector_trading.connectors.service import AccountRef, ConnectorService, utc_now
from vector_trading.services import follows
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.live_errors import Action, Pauses, action
from vector_trading.services.live_journal import Journal, unanswered
from vector_trading.services.live_session_base import (
    CLOCK,
    DEMO_ONLY,
    FAILING,
    HALTED,
    RUNNING,
    SIGN_IN,
    STATE,
    STOPPED,
    UNSETTLED,
    Change,
    Files,
    Options,
    Plan,
    SessionRefused,
    own_reason,
    require_demo_account,
    require_sign_in,
)
from vector_trading.services.live_settle import READ_SECONDS, Settled, settle
from vector_trading.services.live_want import OPTIONS, Want
from vector_trading.services.paper import _iso, _parse
from vector_trading.services.settings import Settings

__all__ = ["Call", "Connect", "Ended", "Waiting", "meaning", "orders_checked", "take_lock"]

log = logging.getLogger(__name__)

#: Builds the connector service of one bar; the argument is its ``abandoned`` predicate.
Connect = Callable[[Callable[[], bool]], ConnectorService]
Emit = Callable[[str, dict[str, Any]], None]
Work = Callable[["Call"], Awaitable[Any]]
Kind = Literal["waiting", "back", "stopped"]
Reason = Literal["VENUE", "SIGN_IN", "SETTLING", "FEED", "RESTART"]

#: A clock that goes back by more than this, or a bar later than now by more, ends the session.
CLOCK_SLACK: Final = timedelta(seconds=60)
#: The feed counts as gone after this many intervals without a bar.
QUIET_INTERVALS: Final = 3
#: What ``settle`` may wait for besides its reads: 90 s, 10 s and its slack for the clock.
SETTLE_SECONDS: Final = 300.0
_LOCK_WAIT: Final = 1.0
_CHECKED_EVERY: Final = timedelta(seconds=30)
#: The longest time between two looks at the stop, the halt file and the account while it waits.
_LOOK_EVERY: Final = 5.0
#: How long the end of a session waits for ``on_change`` to be told.
_TELL_SECONDS: Final = 10.0
_EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)
_NO_ANSWER: Final = "the venue gave no answer in time. Retry later."


class Ended(Exception):
    """The session ends here, with this code, message and cause."""

    def __init__(self, code: str, message: str, cause: str | None = None) -> None:
        super().__init__(message)
        self.stop: dict[str, Any] = {"code": code, "message": message, "cause": cause}


def meaning(code: str, handed_over: bool) -> Action:
    """The one action for ``code`` (LIV-R8). The runner's own last look before a send says that
    the sign-in ended in its own code; that is the connector's ``CONNECTOR_AUTH_REQUIRED``."""
    return action("CONNECTOR_AUTH_REQUIRED" if code == SIGN_IN else code, handed_over)


def refuses(answer: Any) -> bool:
    """Whether the venue refused the sign-in with this answer. That of a cancel has two parts."""
    error = answer[0] if isinstance(answer, tuple) else answer
    return isinstance(error, ConnectorError) and meaning(error.code, False).reason == "SIGN_IN"


# -- one piece of work that can be left ------------------------------------------------------------


class Call:
    """Async work in a thread of its own, so that a call that hangs can be left.

    ``left`` is set when the runner gave the work up. Whatever could act later asks it first.
    """

    def __init__(self, work: Work, name: str) -> None:
        self.left, self.done = threading.Event(), threading.Event()
        #: Held while something is written for the runner, so nothing is after :meth:`leave`.
        self.guard = threading.Lock()
        self.outcome: tuple[str, Any] = ("error", VenueUnavailable(_NO_ANSWER))
        self.refusal: ConnectorError | None = None  # of the sign-in, when others are asked after it
        self._work = work
        self._running: list[tuple[asyncio.AbstractEventLoop, asyncio.Task[Any]]] = []
        run = contextvars.copy_context().run
        threading.Thread(target=run, args=(self._thread,), name=name, daemon=True).start()

    async def _main(self) -> Any:
        if (task := asyncio.current_task()) is not None:
            self._running.append((asyncio.get_running_loop(), task))
        return await self._work(self)

    def _thread(self) -> None:
        try:
            self.outcome = ("report", asyncio.run(self._main()))
        except BaseException as exc:  # carried to the runner, which knows what it means
            self.outcome = ("error", exc)
        finally:
            self.done.set()

    def leave(self, listen: bool = False) -> None:
        """Give the work up. ``listen``: the question that is out stays open, and is the last."""
        with self.guard:
            self.left.set()
        for loop, task in () if listen else self._running:
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(task.cancel)


class _Lent(Journal):
    """The session journal for one call: it takes no line after the runner has left that call."""

    def __init__(self, journal: Journal, call: Call) -> None:
        self.ref, self.path, self._own, self._call = journal.ref, journal.path, journal, call

    def append(self, event: Mapping[str, Any]) -> dict[str, Any]:
        with self._call.guard:
            if self._call.left.is_set():
                raise asyncio.CancelledError
            return self._own.append(event)


class Teller:
    """Hands each change to ``on_change``, in order and on a thread of its own: a callback that
    fails or hangs does not reach the session."""

    def __init__(self, on_change: Callable[[Change], None] | None) -> None:
        self._on_change = on_change
        self._changes: queue.SimpleQueue[Change | None] = queue.SimpleQueue()
        self._thread: threading.Thread | None = None

    def tell(self, change: Change) -> None:
        if self._on_change is None:
            return
        self._changes.put(change)
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="live-tell", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        while (change := self._changes.get()) is not None:
            try:
                assert self._on_change is not None  # noqa: S101 - no thread without it
                self._on_change(change)
            except BaseException as exc:
                log.warning("on_change failed with %s", type(exc).__name__)

    def close(self) -> None:
        """Give the last changes a moment: a process that ends takes its threads with it."""
        if self._thread is not None:
            self._changes.put(None)
            self._thread.join(_TELL_SECONDS)


# -- the files -------------------------------------------------------------------------------------


def take_lock(lock: FileLock, key: str) -> None:
    """Take the runner lock, or refuse: one account has one session (LIV-R4)."""
    deadline = time.monotonic() + _LOCK_WAIT
    while not lock.try_acquire():
        if time.monotonic() >= deadline:
            said = f"a live session of '{key}' is running. One account has one session: see "
            raise SessionRefused(RUNNING, f"{said}'vth live status {key}'.", account=key)
        time.sleep(0.05)


def stored(desk: ConnectorService, ref: AccountRef) -> AccountDocument:
    """The stored account, proved to be a demo one now, or a refusal."""
    if not desk.demo_only:
        raise SessionRefused(DEMO_ONLY, "the connector service is not in demo-only mode.")
    try:
        document = desk.store.load(ref.connector, ref.account)
    except Exception as exc:
        said = f"account '{ref.key}' cannot be read. Nothing was sent."
        raise SessionRefused(STATE, said) from exc
    if document is None:
        said = f"account '{ref.key}' does not exist. Add it with 'vth connectors add'."
        raise SessionRefused(STATE, f"{said} Nothing was sent.")
    require_demo_account(document)
    return document


def open_orders(desk: ConnectorService, key: str, journal: Journal) -> list[str]:
    """The runner's orders without a known result, from the files as they are now."""
    return unanswered(desk.send_journal(key).read(), desk.audit(key).read(), journal)


def orders_checked(
    settings: Settings, target: str, connect: Connect, *, clock: Callable[[], datetime] = utc_now
) -> list[str]:
    """``live start --orders-checked``: a person looked at the venue, so each order without a
    known result is settled by their word. The ids it settled; it asks no venue."""
    ref = AccountRef.parse(target)
    desk = connect(lambda: True)
    stored(desk, ref)
    lock = FileLock(Files(settings.home, ref).lock)
    take_lock(lock, ref.key)
    try:
        journal = Journal(settings.home, ref, lock)
        ids = open_orders(desk, ref.key, journal)
        lines = journal.read()
        event = {"session": lines[-1]["session"] if lines else "none", "event": "settled"}
        word = {"result": "by_person", "venue_order_id": None}
        for order_id in ids:
            journal.append({"at": _iso(clock()), **event, "client_order_id": order_id, **word})
        return ids
    finally:
        lock.release()


def finite(snapshot: Any) -> dict[str, Any]:
    """The account as the venue shows it, or ``VENUE_UNAVAILABLE`` when an amount is no number."""
    with contextlib.suppress(AttributeError, KeyError, TypeError, ValueError, InvalidOperation):
        amounts = [snapshot["cash"], snapshot.get("equity", 0)]
        for position in snapshot["positions"]:
            amounts += [position["qty"], position["avg_price"]]
        if all(Decimal(str(amount)).is_finite() for amount in amounts):
            return dict(snapshot)
    raise VenueUnavailable("the venue's account cannot be read: an amount is no number.")


# -- the waiting -----------------------------------------------------------------------------------


class Waiting:
    """The part of the runner that looks, waits and settles. It decides and sends nothing."""

    def __init__(
        self, settings: Settings, options: Options, connect: Connect, cancel: Any, emit: Emit,
        actor: str, gone: Callable[[], bool] | None, clock: Callable[[], datetime],
        monotonic: Callable[[], float], sleep: Callable[[float], None] = time.sleep,
        on_change: Callable[[Change], None] | None = None,
    ) -> None:  # fmt: skip
        self.settings, self.options, self.connect = settings, options, connect
        self.cancel, self.emit, self.actor = cancel, emit, actor
        self.gone = gone or (lambda: False)
        self.clock, self.monotonic, self.sleep = clock, monotonic, sleep
        self.ref = AccountRef.parse(options.target)
        self.files = Files(settings.home, self.ref)
        self.lock = FileLock(self.files.lock)
        self.journal = Journal(settings.home, self.ref, self.lock)
        self.teller = Teller(on_change)
        #: Reads the account and its halt file; its predicate is always true, so it never sends.
        self.desk = connect(lambda: True)
        self.state: dict[str, Any] = {}
        self.interval = timedelta(0)
        self.drift: timedelta | None = None
        self.pauses = Pauses(monotonic)
        #: When the session began or the last bar came: a feed is missed from then on.
        self.heard = clock()
        #: The time of the sign-in that the venue refused: only a newer one counts.
        self.refused: datetime | None = None
        #: The call that passed its deadline, open until the next question, and its sign-in's time.
        self.late: tuple[Call, datetime] | None = None
        #: The session waited for a sign-in up to here: a bar that closed before it is left out.
        self.missed: datetime | None = None
        self._out = False

    # -- what the files say now --

    def _account(self) -> AccountDocument:
        """The stored account, proved to be a demo one and signed in, or a refusal."""
        document = stored(self.desk, self.ref)
        require_sign_in(document, self.clock())
        return document

    def _signed_in(self, document: AccountDocument) -> bool:
        """Whether a live sign-in is stored, newer than one the venue refused (LIV-R19)."""
        if self.refused is not None and (document.authenticated_at or _EPOCH) <= self.refused:
            return False
        with contextlib.suppress(SessionRefused):
            require_sign_in(document, self.clock())
            return True
        return False

    def _asked(self) -> tuple[Plan, datetime]:
        """The plan and the options of the standing request, and its time. A comeback runs exactly
        these. It leaves when the request does not say ``running``: a stop always wins."""
        want = Want(self.settings.home, self.ref, clock=self.clock).read()
        if want is None or want["wanted"] != "running":
            raise SessionRefused(
                STOPPED,
                f"nobody wants the session of '{self.ref.key}' to run. Nothing was started.",
                account=self.ref.key,
            )
        self.options = replace(self.options, **{name: want["options"][name] for name in OPTIONS})
        return Plan(**want["plan"]), _parse(want["at"])

    def _halted(self) -> str:
        key = self.ref.key
        return f"account '{key}' is halted. Run 'vth connectors resume {key}', then start again."

    def _stop_asked(self) -> bool:
        return bool(self.cancel.cancelled or self.files.stop_asked() or self.gone())

    def _pause(self, seconds: float) -> None:
        """Wait that long, or until a stop is asked for."""
        until = self.monotonic() + seconds
        while (left := until - self.monotonic()) > 0 and not self._stop_asked():
            self.sleep(min(left, 0.2))

    # -- the state --

    def _shown(self) -> dict[str, Any]:
        return {key: self.state[key] for key in ("account", "session", "bar", "counts", "stop")}

    def _note(self, bar: datetime, state: str, reason: str | None = None,
              message: str | None = None) -> None:  # fmt: skip
        said = {} if message is None else {"message": message}
        self.state["bar"] = {"at": _iso(bar), "state": state, "reason": reason, **said}
        self.files.write(self.state)
        self.emit("bar", self._shown())

    def _write_event(self, event: str) -> None:
        at, session = _iso(self.clock()), self.state["session"]
        self.journal.append({"at": at, "session": session, "event": event})

    def _tell(self, kind: Kind, message: str, *, code: str | None = None,
              reason: str | None = None) -> None:  # fmt: skip
        if kind == "stopped":
            self._hear(cut=True)  # no request outlives its session
        self.teller.tell(Change(kind, self.ref.key, self.clock(), message, code, reason))

    def _begin(self, reason: Reason, message: str, next_try: datetime | None = None) -> None:
        """The session waits for ``reason``. Only a new reason is a change that is told."""
        before = self.state["wait"]
        new = before is None or before["reason"] != reason
        since = _iso(self.clock()) if new else before["since"]
        again = None if next_try is None else _iso(next_try)
        wait = {"reason": reason, "since": since, "next_try": again, "message": message}
        if wait != before:
            self.state["wait"] = wait
            self.files.write(self.state)
        if new:
            self._write_event("waiting")
            self._tell("waiting", message, reason=reason)

    def _resume(self) -> None:
        """The wait is over, if there was one."""
        before = self.state["wait"]
        if before is None:
            return
        self.state["wait"] = None
        self.files.write(self.state)
        self._write_event("resumed")
        self._tell("back", "the session goes on with the next bar.", reason=before["reason"])

    # -- the looks --

    def look(self, cut: bool = False) -> AccountDocument:
        """The account, or the end of a session that must not go on. It asks no venue."""
        if self._stop_asked():
            raise Ended(STOPPED, "a stop was asked for. Nothing more is sent.")
        if self.desk.halted(self.ref.key):
            raise Ended(HALTED, self._halted())
        document = stored(self.desk, self.ref)
        new = self.late is not None and (document.authenticated_at or _EPOCH) > self.late[1]
        self._hear(cut or new or not self.lock.held)
        now = self.clock()
        drift = now - _EPOCH - timedelta(seconds=self.monotonic())
        if self.drift is not None and drift < self.drift - CLOCK_SLACK:
            raise Ended(CLOCK, "the clock of this PC went back. Check it, then start again.")
        self.drift = drift
        last = datetime.fromisoformat(self.state["checked_at"])
        if now - last >= _CHECKED_EVERY:
            self.state["checked_at"] = _iso(now)
            self.files.write(self.state)
        return document

    def check(self) -> None:
        """Before every read of the dataset: end the session, wait for a sign-in, miss the feed."""
        if not self._signed_in(self.look(cut=True)):  # a late cancel frees the account's lock
            self.ready(account=False)
        quiet = self.clock() - self.heard > QUIET_INTERVALS * self.interval
        if not quiet or self._feed_runs():
            return self._resume()
        dataset = self.state["dataset"]
        said = f"no bar of '{dataset}' came for {QUIET_INTERVALS} intervals, and nothing keeps it "
        said += f"current. Run 'vth data follow {dataset}' and keep 'vth serve' running."
        self._begin("FEED", said)

    def _hear(self, cut: bool) -> None:
        """A refusal that comes after the deadline of its call counts, for the sign-in that the call
        used. Every other late answer is dropped (LIV-R19). ``cut``: the request ends here."""
        if self.late is not None and (cut or self.late[0].done.is_set()):
            (call, signed), self.late = self.late, None
            if refuses(call.refusal or call.outcome[1]):
                self.refused = signed
            call.leave()

    def _feed_runs(self) -> bool:
        """Whether ``vth data follow --list`` shows the feed of the dataset at work."""
        try:
            items = follows.listing(self.settings)["items"]
        except Exception:  # a list that cannot be read keeps nothing current
            return False
        name, runs = self.state["dataset"], ("starting", "running")
        return any(item["dataset"] == name and item["state"] in runs for item in items)

    # -- the reads before a bar is claimed --

    def ready(self, account: bool) -> AccountDocument:
        """Return once nothing stands between the session and its next decision.

        That is a live sign-in, no order without a known result and, with ``account``, a venue
        that shows the account. Only these reads are repeated (LIV-R15).
        """
        while True:
            document = self.look()
            if not self._signed_in(document):
                self._out = True
                said = f"the sign-in of '{self.ref.key}' ended. Nothing is sent without it. Run "
                said += f"'vth connectors auth {self.ref.key}'; the session then goes on by itself."
                self._begin("SIGN_IN", said)
                self._pause(min(self.options.poll, _LOOK_EVERY))
                continue
            if self._out:
                self._out, self.missed = False, self.clock()
                self.pauses.good()
            if ids := open_orders(self.desk, self.ref.key, self.journal):
                self._settle(ids, document)
            elif account:
                account = not self._reach(document)
            else:
                break
        bar = self.state["bar"]
        if bar is not None and bar["state"] in ("deciding", "unsettled"):  # settled by now
            reason = bar["reason"] or "it was cut off"
            self._note(_parse(bar["at"]), "failed", reason, bar.get("message"))
        if self.state["wait"] is not None:
            self.heard = self.clock()  # the time of a wait is not one without a feed
        self._resume()
        return document

    def refuse(self, document: AccountDocument) -> None:
        """The venue refused this sign-in: only a newer one counts from here on."""
        self.refused = document.authenticated_at or _EPOCH

    def _settle(self, ids: list[str], document: AccountDocument) -> None:
        """Ask the venue, by reading only, what became of ``ids`` (LIV-R11 to LIV-R13)."""
        count = "an order has" if len(ids) == 1 else f"{len(ids)} orders have"
        self._begin("SETTLING", f"{count} no known result. The venue is asked, by reading only.")

        async def work(call: Call) -> Settled:
            async def nap(seconds: float) -> None:
                until = self.monotonic() + seconds
                while (left := until - self.monotonic()) > 0 and not call.left.is_set():
                    self.sleep(min(left, 1.0))
                if call.left.is_set():
                    raise asyncio.CancelledError
                if not self._signed_in(stored(self.desk, self.ref)):
                    raise AuthRequired()  # it ended while this waited: the venue is not asked

            async with self.connect(lambda: True) as service:
                find, lent = service.find_order, _Lent(self.journal, call)

                async def find_order(target: str, client_order_id: str) -> dict[str, Any] | None:
                    if call.left.is_set():  # the question before this one was the last
                        raise asyncio.CancelledError
                    try:
                        return await find(target, client_order_id)
                    except ConnectorError as error:
                        call.refusal = error if refuses(error) else call.refusal
                        raise

                service.find_order = find_order  # type: ignore[method-assign]
                return await settle(service, self.ref.key, ids, lent, self.clock, sleep=nap)

        kind, value = self._read(work, SETTLE_SECONDS + 2 * READ_SECONDS * len(ids))
        if kind == "error":
            self._failed_read([value], document, ids)
        elif value.errors:
            self._failed_read(value.errors.values(), document, ids)
        else:
            self.pauses.good()

    def _reach(self, document: AccountDocument) -> bool:
        """One signed read of the account: whether the venue shows it, with amounts that count."""

        async def work(call: Call) -> dict[str, Any]:
            async with self.connect(lambda: True) as service:
                return finite(await service.account_snapshot(self.ref.key))

        kind, value = self._read(work, READ_SECONDS)
        if kind == "report":
            self.pauses.good()
            return True
        self._failed_read([value], document, [])
        return False

    def _read(self, work: Work, seconds: float) -> tuple[str, Any]:
        """Run ``work`` and look at the session meanwhile; go on without it after ``seconds``."""
        document = self.look(cut=True)
        if not self._signed_in(document):
            return "error", AuthRequired()
        looked = self.monotonic()
        deadline = looked + seconds
        call = Call(work, "live-read")
        try:
            while not call.done.wait(0.05):
                now = self.monotonic()
                if now >= deadline:
                    call.leave(listen=True)
                    self.late = call, document.authenticated_at or _EPOCH
                    return "error", VenueUnavailable(_NO_ANSWER)
                if self._stop_asked() or now - looked >= 1.0:
                    looked = now
                    self.look()
        except BaseException:
            call.leave()
            raise
        return call.outcome

    def _failed_read(self, errors: Iterable[BaseException], document: AccountDocument,
                     ids: list[str]) -> None:  # fmt: skip
        """Wait after reads that failed, or end the session on what is no lost venue or sign-in."""
        lost: ConnectorError | None = None
        refused = False
        for error in errors:
            if not isinstance(error, ConnectorError):
                raise self._unclassified(error) from error
            what = meaning(error.code, False)
            if what.kind == "end":
                said = str(error)
                if error.code == UNSETTLED:
                    said += f" Then run 'vth live start {self.ref.key}' with its options and "
                    said += "--orders-checked."
                sent = None if ids else False
                raise self._classified(error.code, error.details, said, sent) from error
            if what.reason == "SIGN_IN":
                refused = True
                self.refuse(document)
            elif lost is None or error.details.get("retry_after"):
                lost = error
        if lost is not None and not refused:
            self.lost(lost.code, str(lost), lost.details, "SETTLING" if ids else "VENUE")

    def lost(self, code: str, said: str, details: Mapping[str, Any], reason: Reason) -> None:
        """One more failed read: pause as LIV-R9 says, or end after 24 hours without a good one."""
        pause = self.pauses.failed(details.get("retry_after"))
        if pause is not None:
            why = own_reason(code, said, details) or code
            said = f"the venue does not answer: {why}. Nothing is decided until it does."
            self._begin(reason, said, self.clock() + timedelta(seconds=pause))
            until = self.monotonic() + pause
            while (left := until - self.monotonic()) > 0:
                self._pause(min(left, _LOOK_EVERY))
                if not self._signed_in(self.look()):
                    return
        if pause is None or self.pauses.over():
            said = "the venue gave no good answer for 24 hours. Nothing is sent."
            raise Ended(FAILING, said, code)

    # -- the end of a session for an error: the runner has the words --

    def _classified(self, code: str, details: Mapping[str, Any], message: str,
                    sent: bool | None) -> Ended:  # fmt: skip
        raise NotImplementedError

    def _unclassified(self, exc: BaseException, sent: bool | None = None) -> Ended:
        raise NotImplementedError
