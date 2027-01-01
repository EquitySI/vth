"""What a run by an execution profile keeps, and how a rerun finds it again (Spec 44 section 13).

The rows are in the execution journal of the account (Spec 35 section 11), each on the disk before
the next step. The first one, ``profile_plan``, holds all that the run started with: the profile
with its text and its hash, the version of the algorithm, the time and the price of the decision,
where the choice came from and the unit of a price. A rerun goes by that row and by nothing newer
(``EXP-R16``). An order has its row before it is handed over, so after a crash it is known that it
may have been sent. A row that cannot be read is ``EXEC_PARENT_CONFLICT``, and nothing is sent.

The run of a live session or of ``live run`` says so in its first row (``by``): no command goes on
with it, and its orders count for the limits of the runs after it (Spec 44 section 15).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from functools import partial
from pathlib import Path
from typing import Any, Final, cast

from vector_trading.connectors.account_files import account_file
from vector_trading.connectors.models import OrderStatus, Side
from vector_trading.services.bots._lock import FileLock, is_locked
from vector_trading.services.execution.errors import ExecutionParentConflict
from vector_trading.services.execution.journal import JOURNAL_SCHEMA, ExecJournal
from vector_trading.services.execution.models import iso_z
from vector_trading.services.execution.profile_choice import Chosen, From, Pick
from vector_trading.services.execution.profiles.model import ExecutionProfile
from vector_trading.services.execution.profiles.own_orders import OwnOrder
from vector_trading.services.execution.profiles.read import read_profile
from vector_trading.services.execution.trading_clock import as_decimal

__all__ = [
    "BY_BARS",
    "Asked",
    "Past",
    "RunJournal",
    "Started",
    "began_by_bars",
    "close_past",
    "derived_id",
    "find_started",
    "held_by_one",
    "held_order",
    "held_start",
    "past_runs",
    "refuse_an_ended_run",
    "replayed",
]

#: What a run of a live session and one of ``live run`` say in their first row (``by``).
BY_BARS: Final = ("session", "live_run")
_PLAN: Final = "profile_plan"
_ENDS: Final = frozenset({"profile_done", "profile_expired", "profile_stopped"})
#: The names of the lock of one start. A command takes the first that nobody holds.
_NAMES: Final = 100


@dataclass(frozen=True)
class Asked:
    """The order as a person gave it."""

    account: str
    symbol: str
    side: Side
    qty: Decimal
    limit_price: Decimal | None

    def content(self) -> dict[str, Any]:
        return {
            "account": self.account,
            "symbol": self.symbol,
            "side": self.side.value,
            "qty": str(self.qty.normalize()),
            "limit_price": None if self.limit_price is None else str(self.limit_price.normalize()),
        }


@dataclass(frozen=True)
class Started:
    """What a run started with. It is never anything else, whatever is installed later."""

    parent_id: str
    asked: Asked
    chosen: Chosen
    algo_version: str
    #: The time of the decision, in whole seconds.
    decided: datetime
    #: The touch of the decision; ``None`` when there was none. ``price`` is its middle.
    bid: Decimal | None
    ask: Decimal | None
    price: Decimal | None
    price_unit: str

    @property
    def content_hash(self) -> str:
        """The order, the profile and the decision: what makes this run this run."""
        content = {
            **self.asked.content(),
            "execution_profile": [self.chosen.id, self.chosen.version, self.chosen.sha256],
            "decided": iso_z(self.decided),
        }
        return _hash(content)

    def row(self) -> dict[str, Any]:
        """The first row, without its frame."""
        chosen = self.chosen
        algorithm = {"name": chosen.profile.algorithm.name, "version": self.algo_version}
        return {
            **self.asked.content(),
            "qty": str(self.asked.qty),
            "content_hash": self.content_hash,
            "execution_profile": {
                "id": chosen.id,
                "version": chosen.version,
                "sha256": chosen.sha256,
                "from": chosen.origin,
                "values": chosen.profile.values,
                "text": chosen.text,
            },
            "algorithm": algorithm,
            "decision": {
                "at": iso_z(self.decided),
                "price": _text(self.price),
                "bid": _text(self.bid),
                "ask": _text(self.ask),
            },
            "price_unit": self.price_unit,
        }


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _hash(content: Mapping[str, Any]) -> str:
    text = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def derived_id(asked: Asked, pick: Pick, decided: datetime) -> str:
    """``x-<12 hex>`` of the order, the profile and the second of the decision."""
    content = {**asked.content(), "execution_profile": str(pick), "decided": iso_z(decided)}
    return "x-" + _hash(content)[:12]


# ---------------------------------------------------------------------- reading a run again


def _read(row: Mapping[str, Any]) -> Started:
    """A ``profile_plan`` row; ``ValueError``, ``KeyError`` or ``TypeError`` for a damaged one."""
    told = row["execution_profile"]
    data = str(told["text"]).encode("utf-8")
    if hashlib.sha256(data).hexdigest() != told["sha256"]:
        raise ValueError("the profile of the row is not the one of its hash")
    profile: ExecutionProfile = read_profile(data)
    if told["from"] not in ("order", "strategy", "account"):
        raise ValueError("the row does not say where the choice came from")
    chosen = Chosen(
        str(told["id"]),
        str(told["version"]),
        str(told["sha256"]),
        cast(From, told["from"]),
        profile,
        str(told["text"]),
    )
    limit, decision = row["limit_price"], row["decision"]
    asked = Asked(
        account=str(row["account"]),
        symbol=str(row["symbol"]),
        side=Side(row["side"]),
        qty=Decimal(row["qty"]),
        limit_price=None if limit is None else Decimal(limit),
    )
    return Started(
        parent_id=str(row["parent_id"]),
        asked=asked,
        chosen=chosen,
        algo_version=str(row["algorithm"]["version"]),
        decided=datetime.fromisoformat(decision["at"]),
        bid=_money(decision["bid"]),
        ask=_money(decision["ask"]),
        price=_money(decision["price"]),
        price_unit=str(row["price_unit"]),
    )


def _money(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


def find_started(
    journal: ExecJournal, asked: Asked, pick: Pick, parent_id: str | None
) -> Started | None:
    """The run that this command goes on with, or ``None`` for a new one.

    With a parent id it is the run of that id, and another order, another profile or a run without
    one under that id is ``EXEC_PARENT_CONFLICT``. Without one it is the newest run of the same
    order and profile that has not ended: a process that died leaves one. The run of a session or
    of ``live run`` is never one of these.
    """
    rows = journal.read(parent_id or "")
    if parent_id is not None:
        mine = [row for row in rows if row.get("parent_id") == parent_id]
        if not mine:
            return None
        if mine[0].get("row") != _PLAN:
            raise _conflict(parent_id, "it is the id of a run without an execution profile")
        started = _readable(mine[0])
        if started.asked.content() != asked.content():
            raise _conflict(parent_id, "it is the id of another order")
        if not _same(pick, started.chosen):
            raise _conflict(
                parent_id, f"it follows the execution profile {started.chosen}, not {pick}"
            )
        return started
    ended = {row.get("parent_id") for row in rows if row.get("row") in _ENDS}
    for row in reversed(rows):
        if row.get("row") != _PLAN or row.get("parent_id") in ended or row.get("by"):
            continue
        if row.get("account") != asked.account or row.get("symbol") != asked.symbol:
            continue
        started = _readable(row)
        if started.asked.content() == asked.content() and _same(pick, started.chosen):
            return started
    return None


def _same(pick: Pick, chosen: Chosen) -> bool:
    """Whether a command means the profile that a run follows. One that names no version means the
    version of the run, also when a newer one is here by now. One without an owner names a profile
    that is not here any more."""
    return (
        pick.id in (chosen.id, chosen.id.rpartition("/")[2])
        and pick.version in (None, chosen.version)
        and pick.sha256 in (None, chosen.sha256)
    )


def _readable(row: Mapping[str, Any]) -> Started:
    try:
        return _read(row)
    except (ArithmeticError, KeyError, TypeError, ValueError) as error:
        why = f"its first journal row cannot be read ({type(error).__name__})"
        raise _conflict(str(row.get("parent_id")), why) from None


def _conflict(parent_id: str, why: str) -> ExecutionParentConflict:
    return ExecutionParentConflict(
        f"parent '{parent_id}' cannot be used: {why}. Nothing was sent. Use a new --parent-id.",
        details={"parent_id": parent_id, "reason": "content_mismatch"},
    )


# ---------------------------------------------------------------------- one process for each run


@contextlib.contextmanager
def held_order(home: Path, asked: Asked, pick: Pick, parent_id: str | None) -> Iterator[None]:
    """Only one command without a parent id works an order by a profile at a time, from before it
    looks for its run until it ends: one that sees no run yet would start a second one. For the
    same reason it is turned away while a command with a parent id starts that order
    (``held_start``). A command that names its run takes no such lock. The version is left out,
    because a command that names none goes on with a run of any version."""
    if parent_id is not None:
        yield
        return
    key = _order_key(asked, pick)
    busy = ExecutionParentConflict(
        "another vth process works this order by this execution profile now, so nothing was sent. "
        "Wait for it to end and read its result before you give the command again. To send the "
        "order once more beside it, give a new --parent-id.",
        details={"reason": "content_mismatch"},
    )
    with _locked(home, asked.account, f"order.{key}", busy):  # no parent id has a dot
        if _one_starts(home, asked.account, key):
            raise busy
        yield


@contextlib.contextmanager
def held_start(
    home: Path, asked: Asked, pick: Pick, parent_id: str | None
) -> Iterator[Callable[[], None]]:
    """A command with a parent id holds this from before it looks for its run until that run has
    its first row, and says that with what this gives: until then no other command can find the
    run (``EXP-R21``). Without a parent id it holds nothing."""
    if parent_id is None:
        yield lambda: None
        return
    name = f"starting.{_order_key(asked, pick)}.{parent_id}"
    # A name can be held: by a command that looks at it, or by one with the same parent id.
    for number in range(_NAMES):
        path = _lock_path(home, asked.account, f"{name}.{number}")
        if (lock := _take(path)) is not None:
            break
    else:
        raise _conflict(parent_id, "another vth process works this run now")
    try:
        yield partial(_drop, lock, path)
    finally:
        _drop(lock, path)


def _one_starts(home: Path, account: str, key: str) -> bool:
    """Whether a command with a parent id starts this order now."""
    names = _lock_path(home, account, f"starting.{key}.*")
    return any(is_locked(path) for path in names.parent.glob(names.name))


def _order_key(asked: Asked, pick: Pick) -> str:
    return _hash({**asked.content(), "execution_profile": pick.id})[:12]


@contextlib.contextmanager
def held_by_one(home: Path, account: str, parent_id: str) -> Iterator[None]:
    """Only one process works a run."""
    busy = _conflict(parent_id, "another vth process works this run now")
    with _locked(home, account, parent_id, busy):
        yield


def refuse_an_ended_run(journal: ExecJournal, parent_id: str) -> None:
    """A command without a parent id never goes on with a run that has ended. Ask it under the
    lock of the run: the run can have ended since the command looked for it."""
    rows = journal.read(parent_id)
    if any(row.get("parent_id") == parent_id and row.get("row") in _ENDS for row in rows):
        raise ExecutionParentConflict(
            f"parent '{parent_id}' cannot be used: its run has ended, and a command without "
            "--parent-id does not go on with an ended run. Nothing was sent. Read the result of "
            "that run before you give the command again: a new command sends the order once more.",
            details={"parent_id": parent_id, "reason": "content_mismatch"},
        )


@contextlib.contextmanager
def _locked(home: Path, account: str, what: str, busy: ExecutionParentConflict) -> Iterator[None]:
    """One holder for each ``what`` of the account, else ``busy``. The lock goes with the process,
    also when it is killed."""
    path = _lock_path(home, account, what)
    lock = _take(path)
    if lock is None:
        raise busy
    try:
        yield
    finally:
        _drop(lock, path)


def _lock_path(home: Path, account: str, what: str) -> Path:
    connector, _, name = account.partition(":")
    return account_file(Path(home) / "connectors", connector, name, f".exec-{what}.lock")


def _take(path: Path) -> FileLock | None:
    """The lock of ``path``, or ``None`` when somebody holds it."""
    lock = FileLock(path)
    # A lock on a file that another process has just taken away holds nobody back: take it again.
    while lock.try_acquire():
        try:
            if os.stat(path).st_ino == os.fstat(cast(int, lock._fd)).st_ino:
                return lock
        except FileNotFoundError:
            pass
        lock.release()
    return None


def _drop(lock: FileLock, path: Path) -> None:
    """Take the file away and let go of it; nothing when that was done."""
    if lock.held:
        with contextlib.suppress(OSError):
            path.unlink()
        lock.release()


# ---------------------------------------------------------------------- the rows of a run


class RunJournal:
    """The rows of one attempt of one run."""

    def __init__(self, journal: ExecJournal, parent_id: str) -> None:
        self.journal, self.parent_id = journal, parent_id
        self.rows = [row for row in journal.read(parent_id) if row.get("parent_id") == parent_id]
        self.attempt = 1 + sum(row.get("row") == "profile_started" for row in self.rows)

    def write(self, row: str, at: datetime, **fields: Any) -> dict[str, Any]:
        """Append one row; it is on the disk when this returns."""
        written = {
            "schema": JOURNAL_SCHEMA,
            "row": row,
            "at": iso_z(at),
            "parent_id": self.parent_id,
            "attempt": self.attempt,
            **fields,
        }
        self.journal.append(written)
        self.rows.append(written)
        return written

    def order(self, one: OwnOrder, tif: str) -> dict[str, Any]:
        """The row of an order, before it is handed over."""
        return self.write(
            "profile_order",
            one.sent_at,
            index=one.index,
            client_order_id=one.client_order_id,
            sent_at=one.sent_at.isoformat(),
            qty=str(one.qty),
            price=str(one.price),
            value_price=_text(one.value_price),
            cross=one.cross,
            last=one.last,
            tif=tif,
        )

    def orders(self) -> list[OwnOrder]:
        """The orders of the earlier attempts (:func:`replayed`)."""
        return replayed(self.rows, self.parent_id)


def replayed(rows: Iterable[Mapping[str, Any]], parent_id: str) -> list[OwnOrder]:
    """The orders of the rows of a run: each as its last row leaves it. What no row says to be over
    may still be at the venue."""
    found: dict[str, OwnOrder] = {}
    try:
        for row in rows:
            _replay(found, row)
    except (ArithmeticError, KeyError, TypeError, ValueError) as error:
        why = f"a journal row of it cannot be read ({type(error).__name__})"
        raise _conflict(parent_id, why) from None
    return list(found.values())


def _replay(found: dict[str, OwnOrder], row: Mapping[str, Any]) -> None:
    kind = str(row["row"])
    if kind == "profile_order":
        sent_at = datetime.fromisoformat(row["sent_at"])
        found[row["client_order_id"]] = OwnOrder(
            index=int(row["index"]),
            client_order_id=str(row["client_order_id"]),
            qty=Decimal(row["qty"]),
            price=Decimal(row["price"]),
            value_price=_money(row["value_price"]),
            cross=row["cross"] is True,
            last=row["last"] is True,
            sent_at=sent_at,
            earlier=sent_at,
        )
        return
    one = found.get(str(row.get("client_order_id")))
    if one is None:
        return
    one.earlier = datetime.fromisoformat(str(row["at"]))
    by = one.earlier + timedelta(seconds=1)  # a row's time is cut to the second
    if kind == "profile_sent":
        one.known = True
        one.value_price = _money(row["value_price"])
        # The order audit keeps the answer too, but it is not synced, and a bad line is skipped.
        if row["order_status"] == OrderStatus.FILLED.value:
            one.answered_filled(by)
    elif kind == "profile_taken_back":
        one.over = True
    elif kind == "profile_not_sent":
        one.last = one.handed = False
        one.settle()
    elif kind == "profile_settled":
        # Without a time what it filled would count in every later interval (Spec 44 section 13).
        one.had_filled(Decimal(row["filled_qty"]), by)
        one.ended_as = row["order_status"]
        one.settle()


# -- the runs of earlier processes ----------------------------------------------------------------


@dataclass(frozen=True)
class Past:
    """A run of a live session or of ``live run`` as the execution journal holds it."""

    parent_id: str
    symbol: str
    side: Side
    qty: Decimal
    orders: tuple[OwnOrder, ...]
    ended: bool


def began_by_bars(journal: ExecJournal) -> bool:
    """Whether a live session or ``live run`` ever began a run of the account. It looks at the bytes
    only, so a damaged journal of runs that a person started stops nothing here."""
    try:
        data = journal.path.read_bytes()
    except FileNotFoundError:
        return False
    # As ``ExecJournal.append`` writes the field of a first row.
    return any(f'"by":"{who}"'.encode() in data for who in BY_BARS)


def past_runs(journal: ExecJournal) -> list[Past]:
    """The runs that a live session or ``live run`` began. No process goes on with them, and their
    orders count for the limits of the runs after them (Spec 44 section 15)."""
    written: dict[str, list[Mapping[str, Any]]] = {}
    plans: dict[str, Mapping[str, Any]] = {}
    for row in journal.read():
        parent = str(row.get("parent_id"))
        if row.get("row") == _PLAN and row.get("by") in BY_BARS:
            plans[parent] = row
        written.setdefault(parent, []).append(row)
    found = []
    for parent, plan in plans.items():
        rows = written[parent]
        try:
            symbol, side = str(plan["symbol"]), Side(plan["side"])
            qty = Decimal(str(plan["qty"]))
        except (ArithmeticError, KeyError, ValueError) as error:
            why = f"its first row cannot be read ({type(error).__name__})"
            raise _conflict(parent, why) from None
        ended = any(row.get("row") in _ENDS for row in rows)
        found.append(Past(parent, symbol, side, qty, tuple(replayed(rows, parent)), ended))
    return found


def close_past(journal: ExecJournal, past: Past, at: datetime, code: str) -> None:
    """Write that a run of an earlier process is over, with what is known of its orders."""
    filled = sum((Fraction(one.filled) for one in past.orders), Fraction(0))
    unknown = sum((Fraction(one.rest) for one in past.orders), Fraction(0))
    RunJournal(journal, past.parent_id).write(
        "profile_stopped",
        at,
        filled_qty=str(as_decimal(filled)),
        rest_qty=str(as_decimal(max(Fraction(0), Fraction(past.qty) - filled))),
        unknown_qty=str(as_decimal(unknown)),
        code=code,
    )
