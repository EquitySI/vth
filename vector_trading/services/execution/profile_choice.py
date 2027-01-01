"""Which execution profile an order follows, and the choice of an account (Spec 44 section 12).

The profile of the order counts, else that of the strategy, else that of the account, else none
(``EXP-R2``). The narrowest choice wins whole, and ``none`` is a choice too. A chosen profile that
cannot be used refuses the order with its code: no other one takes its place.

The choice of an account is one row of the store, with the version and the SHA-256 of the file at
that time. An update of a plugin changes nothing in it. A version that was removed and stored again
with other content is ``EXEC_PROFILE_INVALID`` until a person picks again. Reading a choice opens
the store read only: it makes no file, upgrades nothing and waits for no writer.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal, TypeVar, cast
from zoneinfo import ZoneInfo

from vector_trading import _core
from vector_trading.errors import ConfigError, StoreError
from vector_trading.extensions.catalog import version_key
from vector_trading.services.execution.algos import EXEC_CONTRACT_REVISION, SteppingAlgo, get_algo
from vector_trading.services.execution.algos.common import parse_options
from vector_trading.services.execution.errors import (
    ExecutionError,
    ExecutionProfileAlgo,
    ExecutionProfileBar,
    ExecutionProfileInvalid,
    ExecutionProfileMissing,
)
from vector_trading.services.execution.profiles import store
from vector_trading.services.execution.profiles.model import ExecutionProfile
from vector_trading.services.execution.trading_clock import schedule
from vector_trading.services.settings import Settings

__all__ = [
    "NONE",
    "Choice",
    "Chosen",
    "From",
    "Pick",
    "algo_of",
    "bar_problem",
    "choices",
    "document",
    "for_bars",
    "narrowest",
    "of_text",
    "options_of",
    "pick",
    "picked",
    "refuse_an_account_with_one",
    "single_order_checks",
    "take",
    "wanted",
]

#: The word of a person who wants no execution profile.
NONE: Final = "none"
#: Where a choice came from, the narrowest first.
From = Literal["order", "strategy", "account"]
_T = TypeVar("_T")
_TABLE: Final = "execution_profile_choices"


# ---------------------------------------------------------------------- which one counts


def narrowest(
    order: _T | None, strategy: _T | None, account: _T | None
) -> tuple[_T, From] | tuple[None, None]:
    """The choice that counts and where it came from: ``EXP-R2``. ``None`` is no choice, and a
    choice of none is a choice like any other."""
    if order is not None:
        return order, "order"
    if strategy is not None:
        return strategy, "strategy"
    if account is not None:
        return account, "account"
    return None, None


@dataclass(frozen=True)
class Pick:
    """A profile somebody chose: its id, its version when the choice names one, and the SHA-256
    when the choice fixed it."""

    id: str
    version: str | None
    sha256: str | None
    origin: From

    def __str__(self) -> str:
        return self.id + (f"@{self.version}" if self.version else "")


@dataclass(frozen=True)
class Chosen:
    """The stored version that an order follows, read and checked, and where the choice came
    from. ``text`` is the file, byte for byte."""

    id: str
    version: str
    sha256: str
    origin: From
    profile: ExecutionProfile
    text: str

    def __str__(self) -> str:
        return f"{self.id}@{self.version}"


def wanted(settings: Settings, account: str, option: str | None) -> Pick | None:
    """The choice that counts for one order of ``account``; ``option`` is what the order says,
    ``None`` when it says nothing. ``None`` when none is chosen. Nothing is checked here but the
    words of ``option``."""
    order: Pick | str | None = None
    if option is not None:
        order = NONE if option == NONE else _named(settings, option)
    held = None if order is not None else picked(settings, account)
    of_account = None if held is None else Pick(held.id, held.version, held.sha256, "account")
    found, _ = narrowest(order, None, of_account)
    return found if isinstance(found, Pick) else None


def for_bars(settings: Settings, account: str, row: Mapping[str, Any] | None) -> Pick | None:
    """The choice that counts for the orders of the bars of ``account`` (``EXP-R2``): that of the
    strategy, which ``row``, the assignment in force, holds, else that of the account. An order of a
    bar has no choice of its own. ``None`` when none is chosen."""
    told = None if row is None or row.get("strategy") is None else row.get("execution_profile")
    of_strategy: Pick | str | None = None
    if told is not None:
        of_strategy = NONE
        if told["id"] != NONE:
            of_strategy = Pick(told["id"], told["version"], told["sha256"], "strategy")
    held = None if of_strategy is not None else picked(settings, account)
    of_account = None if held is None else Pick(held.id, held.version, held.sha256, "account")
    found, _ = narrowest(None, of_strategy, of_account)
    return found if isinstance(found, Pick) else None


def of_text(settings: Settings, text: str) -> dict[str, str | None]:
    """``--execution-profile`` as an assignment keeps it (Spec 40 section 10.7): the id ``none``,
    else the id with the version and the SHA-256 that the profile has now. One that is not here, or
    cannot be read, keeps what the text names, with no hash; ``take`` says what is wrong."""
    if text == NONE:
        return {"id": NONE}
    found = replace(_named(settings, text), origin="strategy")
    try:
        chosen = take(settings, found)
    except (ExecutionProfileInvalid, ExecutionProfileMissing):
        return {"id": found.id, "version": found.version, "sha256": None}
    return {"id": chosen.id, "version": chosen.version, "sha256": chosen.sha256}


def _named(settings: Settings, text: str) -> Pick:
    """``[<owner>/]<name>[@<version>]`` as a pick of the order. A name that no profile here has
    stays as it is: ``take`` refuses it, and a run that began with it is still found."""
    owner, name, version = store.split(text)
    if owner is None and not store.owners_of(settings, name):
        return Pick(name, version, None, "order")
    if owner is None:
        owner = store.find(settings, text)[0]  # refused when two owners have the name
    return Pick(f"{owner}/{name}", version, None, "order")


def take(settings: Settings, pick: Pick) -> Chosen:
    """The profile of ``pick``, read from the store: ``EXEC_PROFILE_MISSING`` when it is not there,
    ``EXEC_PROFILE_INVALID`` when it is not what was chosen."""
    owner, name, _ = store.split(pick.id)
    if owner is None:
        raise _missing(pick.id, pick.version)
    version = pick.version or store.current(settings, owner, name)
    record = None if version is None else store.stored(settings, owner, name, version)
    if record is None:
        raise _missing(pick.id, version)
    if pick.sha256 is not None and record.sha256 != pick.sha256:
        raise ExecutionProfileInvalid(
            f"{pick.id}@{version} was stored again with other content after it was picked, so the "
            "choice does not count. Look at it and pick it again: vth exec profiles show "
            f"{pick.id}@{version}",
            details={"field": "file", "allowed": "the content that was picked"},
        )
    record, profile = store.load(settings, record.owner, record.name, record.version)
    text = store.text_of(record)
    return Chosen(pick.id, record.version, record.sha256, pick.origin, profile, text)


def _missing(profile_id: str, version: str | None) -> ExecutionProfileMissing:
    """Names the plugin that brings the profile, and the command."""
    shown = profile_id + (f"@{version}" if version else "")
    owner, _, name = profile_id.rpartition("/")
    details: dict[str, Any] = {"execution_profile": profile_id, "version": version}
    if owner == store.LOCAL:
        how = "It is your own. Store its file again: vth exec profiles save FILE"
    else:
        plugin = f"{owner or '<owner>'}/{name}"
        at = f" --version {version}" if version else ""
        how = f"It is the plugin '{plugin}'. Run: vth plugins install {plugin}{at}"
        details["plugin"] = plugin if owner else None
    return ExecutionProfileMissing(
        f"the execution profile {shown} is not on this computer. {how}", details=details
    )


# ---------------------------------------------------------------------- its algorithm


def options_of(profile: ExecutionProfile) -> dict[str, Any]:
    """The options of the profile as an order has them: whole numbers, and the rest as text."""
    return {
        name: value if isinstance(value, int) else str(value)
        for name, value in profile.algorithm.options.items()
    }


def algo_of(chosen: Chosen) -> SteppingAlgo:
    """The installed algorithm of the profile, or ``EXEC_PROFILE_ALGO``: not installed, another
    major version, no ``next_step``, or an option that it does not have."""
    wants = chosen.profile.algorithm
    try:
        algo = get_algo(wants.name)
    except ExecutionError as error:
        raise _algo(chosen, str(error), **error.details) from None
    version = str(algo.version)
    if version.partition(".")[0] != wants.version:
        raise _algo(
            chosen,
            f"it follows the algorithm '{wants.name}' of version {wants.version}, and version "
            f"{version} is installed",
            installed=version,
        )
    revision = getattr(algo, "contract_revision", EXEC_CONTRACT_REVISION)
    if revision <= EXEC_CONTRACT_REVISION or not callable(getattr(algo, "next_step", None)):
        raise _algo(chosen, f"the algorithm '{wants.name}' {version} follows no execution profile")
    try:
        parse_options(wants.name, algo.options_schema, options_of(chosen.profile))
    except ExecutionError as error:
        raise _algo(chosen, str(error), **error.details) from None
    return cast(SteppingAlgo, algo)


def _algo(chosen: Chosen, why: str, **details: Any) -> ExecutionProfileAlgo:
    return ExecutionProfileAlgo(
        f"the execution profile {chosen} cannot be followed: {why.rstrip('.')}.",
        details={**details, "execution_profile": chosen.id, "version": chosen.version},
    )


# ---------------------------------------------------------------------- the bars of a strategy

#: The days from now on in which a day is looked for that the market and the hours share.
_LOOK_AHEAD: Final = timedelta(days=21)


def bar_problem(
    chosen: Chosen, market: Mapping[str, Any], interval: str, now: datetime
) -> ExecutionProfileBar | None:
    """``EXEC_PROFILE_BAR`` when no bar of ``interval`` by the calendar of the market profile
    ``market`` closes while trading time of the profile is left, so no order of a bar would ever go
    out (Spec 44 section 15). With ``always`` trading time never ends."""
    timing = chosen.profile.timing
    if timing.hours is None:
        return None
    calendar, zone = _core.TradingCalendar(dict(market)), ZoneInfo(timing.hours.timezone)
    first: datetime | None = None
    days = calendar.trading_days(now.date().isoformat(), (now + _LOOK_AHEAD).date().isoformat())
    for day in days:
        for end in _bar_ends(calendar, day, interval):
            if end.astimezone(zone).weekday() not in timing.hours.days:
                continue
            first = first or end
            if schedule(timing, end) is not None:
                return None
    details: dict[str, Any] = {"execution_profile": chosen.id, "version": chosen.version}
    if first is None:
        return ExecutionProfileBar(
            f"the market of the strategy and {chosen} have no trading day in common, so no order "
            "of a bar would ever go out. Choose another execution profile.",
            details={**details, "bar": None},
        )
    before = timing.latest_end.before_close or timedelta(0)
    last = max(span.end for span in timing.hours.sessions) - int(before.total_seconds() // 60)
    bar = {
        "interval": interval,
        "closes": first.astimezone(zone).strftime("%H:%M"),
        "trading_ends": f"{last // 60:02d}:{last % 60:02d}",
        "timezone": timing.hours.timezone,
    }
    return ExecutionProfileBar(
        f"the first bar of {interval} of a trading day closes at {bar['closes']} "
        f"({bar['timezone']}), and trading of {chosen} ends at {bar['trading_ends']}, so no order "
        "of a bar would ever go out. Choose another execution profile.",
        details={**details, "bar": bar},
    )


def _bar_ends(calendar: Any, day: str, interval: str) -> Iterator[datetime]:
    """The ends of the bars of ``interval`` of one trading day: every length of it from the open,
    and the close. A bar of a day or more ends at the close."""
    step = timedelta(seconds=float(_core.panel_seconds(interval)))
    close = datetime.fromisoformat(calendar.session_close(day))
    end = close if step >= timedelta(days=1) else datetime.fromisoformat(calendar.session_open(day))
    while end < close:
        end = min(end + step, close)
        yield end
    if step >= timedelta(days=1):
        yield close


# ---------------------------------------------------------------------- the choice of an account


@dataclass(frozen=True)
class Choice:
    """What a person picked for an account."""

    account: str
    id: str
    version: str
    sha256: str
    picked_at: str


def choices(settings: Settings) -> list[Choice]:
    """The choices of all accounts, by account. A store that is not there, or that is older than
    the table, holds none. ``StoreError`` when it cannot be read: never an empty answer."""
    return _read(settings, "ORDER BY account", ())


def picked(settings: Settings, account: str) -> Choice | None:
    """The choice of one account, or ``None``."""
    return next(iter(_read(settings, "WHERE account = ?", (account,))), None)


def _read(settings: Settings, which: str, values: tuple[str, ...]) -> list[Choice]:
    path = settings.db_path
    if not path.exists():
        return []
    try:
        uri = f"{path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as conn:
            table = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?"
            if conn.execute(table, (_TABLE,)).fetchone() is None:
                return []
            rows = conn.execute(
                f"SELECT account, profile, version, sha256, picked_at FROM {_TABLE} {which}",  # noqa: S608 - both are constants of this module
                values,
            ).fetchall()
    except sqlite3.Error as error:
        raise StoreError(
            f"the choice of execution profiles cannot be read ({error}), so no order goes out "
            "for it. Check the database file."
        ) from None
    return [Choice(*(str(value) for value in row)) for row in rows]


def pick(settings: Settings, account: str, text: str, now: datetime) -> Chosen | None:
    """Fix the profile ``text`` for an account, with its version and its hash, or take the choice
    away with ``none``. A profile that cannot be used, or whose algorithm follows none, is refused
    and the earlier choice stays."""
    from vector_trading.services.store import Store

    chosen = None if text == NONE else take(settings, _named(settings, text))
    if chosen is not None:
        algo_of(chosen)
    at = now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    held = Store(settings.db_path)
    try:
        with held._tx() as conn:
            if chosen is None:
                conn.execute(f"DELETE FROM {_TABLE} WHERE account = ?", (account,))  # noqa: S608
            else:
                conn.execute(
                    f"INSERT OR REPLACE INTO {_TABLE} "  # noqa: S608
                    "(account, profile, version, sha256, picked_at) VALUES (?,?,?,?,?)",
                    (account, chosen.id, chosen.version, chosen.sha256, at),
                )
    finally:
        held.close()
    return chosen


def document(settings: Settings, account: str) -> dict[str, Any]:
    """The choice of an account as it is now: the version and the hash that were picked, when, what
    is wrong with it, and a newer version that is here. All null when none is picked. It changes
    nothing."""
    choice = picked(settings, account)
    facts: dict[str, Any] = {"account": account}
    if choice is None:
        empty = ("id", "version", "sha256", "picked_at", "problem", "newer")
        return facts | dict.fromkeys(empty)
    problem: Mapping[str, str] | None = None
    try:
        algo_of(take(settings, Pick(choice.id, choice.version, choice.sha256, "account")))
    except ExecutionError as error:
        problem = {"code": error.code, "message": str(error)}
    return facts | {
        "id": choice.id,
        "version": choice.version,
        "sha256": choice.sha256,
        "picked_at": choice.picked_at,
        "problem": problem,
        "newer": _newer(settings, choice),
    }


def _newer(settings: Settings, choice: Choice) -> str | None:
    owner, name, _ = store.split(choice.id)
    highest = store.newest(store.versions(settings, str(owner), name))
    if highest is None or version_key(highest) <= version_key(choice.version):
        return None
    return highest


def single_order_checks(settings: Settings, account: str) -> list[dict[str, Any]]:
    """What the dry run of one order with a typed price says more about an account that follows an
    execution profile: such an order follows none. Nothing for an account without one."""
    try:
        choice = picked(settings, account)
    except StoreError as error:
        detail = f"this order follows no execution profile; {error}"
    else:
        if choice is None:
            return []
        detail = (
            f"{account} follows {choice.id}@{choice.version}, but this is a single order with the "
            "price you typed: it does not follow it. vth exec run does"
        )
    return [{"name": "execution_profile", "ok": True, "detail": detail}]


def refuse_an_account_with_one(settings: Settings, account: str) -> None:
    """``CONFIG_ERROR`` for an account with a chosen profile: a live session and ``vth live run``
    cannot follow one yet, and a chosen profile is never passed over in silence."""
    choice = picked(settings, account)
    if choice is None:
        return
    raise ConfigError(
        f"{account} follows the execution profile {choice.id}@{choice.version}, and a live session "
        "and vth live run cannot follow one yet. Nothing was sent. To run without one: "
        f"vth exec profiles use {account} {NONE}"
    )
