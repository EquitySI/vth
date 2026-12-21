"""``data markets list``, ``set``, ``reset`` and ``find`` (Spec 27 section 15.6).

Importing this module adds the ``markets`` group under ``data``. The commands only call
``services.symbol_lists``, which holds each broker market's symbol list and the reads of the
source's public market data.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import common as c
from vector_trading.cli.commands.data import data_app
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError

if TYPE_CHECKING:
    from vector_trading.services.sources import Http

__all__: list[str] = []

markets_app = typer.Typer(
    help="The symbol list of each broker market: what its datasets download.",
    no_args_is_help=True,
)
data_app.add_typer(markets_app, name="markets")

_MARKET = Annotated[str, typer.Argument(help="The broker market, such as binance_spot.")]

#: How often a read of the markets asks a source again after a network error or a 429/5xx. A
#: screen that shows the lists waits for the call, and with no network the default of four
#: retries kept it busy for 7.5 s before it said so.
MARKET_RETRIES = 1


@contextmanager
def _http(env: Env) -> "Iterator[Http]":
    """The client of the source reads: a host's own when it injected one (the gateway's
    tests), else a real one, as ``data download`` builds it. ``symbol_lists`` reads ``None``
    as "no network", so a command that may reach a source never passes ``None``."""
    from vector_trading.services.sources import Http  # httpx loads when a command runs

    injected = env.http()
    if injected is not None:
        yield injected
        return
    own = Http(cancel=env.cancel, log=env.notice, retries=MARKET_RETRIES)
    try:
        yield own
    finally:
        own.close()


def _for(http: "Http", market_id: str) -> "Http":
    """``http`` bound to the hosts of the source that ranks ``market_id`` (Spec 41 section 5.2);
    a market whose source is not installed reaches no host."""
    from vector_trading.services import markets
    from vector_trading.services.sources import SOURCES

    broker = markets.get(market_id).broker
    cls = SOURCES.get(broker)
    if cls is None:
        return http.bound(broker, (), 0.0)
    return http.bound(cls.id, cls.hosts or (), cls.min_delay)


def _value(value: float | None) -> str:
    return "" if value is None else f"{value:,.0f}"


def _held(row: dict[str, Any], bar: str) -> str:
    return str(len(row["downloaded"][bar]))


def _list_text(items: list[dict[str, Any]]) -> str:
    rows = [
        {
            **row,
            "count": len(row["symbols"]),
            "n_added": len(row["added"]),
            "n_removed": len(row["removed"]),
            "one_minute": _held(row, "1m"),
            "one_day": _held(row, "1d"),
            "changed": row["changed"] or "default",
        }
        for row in items
    ]
    return render.table(
        rows,
        [
            ("id", "Market", "l"),
            ("broker_name", "Broker", "l"),
            ("type", "Type", "l"),
            ("count", "Symbols", "r"),
            ("default_count", "Default", "r"),
            ("n_added", "Added", "r"),
            ("n_removed", "Removed", "r"),
            ("changed", "Changed", "l"),
            ("one_minute", "In 1m", "r"),
            ("one_day", "In 1d", "r"),
        ],
    )


def _entries_table(entries: list[dict[str, Any]]) -> str:
    rows = [{**e, "value": _value(e["value_per_day"])} for e in entries]
    return render.table(
        rows,
        [
            ("symbol", "Symbol", "l"),
            ("name", "Name", "l"),
            ("rank", "Rank", "r"),
            ("value", "Value a day", "r"),
            ("source_market", "Market", "l"),
        ],
    )


def _market_text(market: dict[str, Any]) -> str:
    head = render.record(
        [
            ("market", f"{market['id']} ({market['broker_name']} {market['type']})"),
            ("symbols", len(market["symbols"])),
            ("default", market["default_count"]),
            ("added", ", ".join(market["added"]) or "none"),
            ("removed", ", ".join(market["removed"]) or "none"),
            ("changed", market["changed"] or "default"),
        ]
    )
    return render.join(head, _entries_table(market["symbols"]))


@cmd(markets_app, "list", "vt.data.markets.v1", group="data markets")
def markets_list(env: Env) -> Result:
    """Show every broker market with its symbol list; a market without one is ranked now."""
    from vector_trading.services import markets, symbol_lists

    with _http(env) as http:
        items = [
            symbol_lists.get(env.settings, m.id, _for(http, m.id)) for m in markets.available()
        ]
    return Result("vt.data.markets.v1", {"items": items}, lambda: _list_text(items))


@cmd(markets_app, "set", "vt.data.markets.market.v1", group="data markets")
def markets_set(
    env: Env,
    market: _MARKET,
    symbols: Annotated[
        str, typer.Argument(help="Comma-separated symbols the broker lists, at most 500.")
    ],
) -> Result:
    """Replace a market's symbol list; the next download or refresh fetches it."""
    from vector_trading.services import symbol_lists

    names = c.csv(symbols)
    if not names:
        raise ConfigError(f"give the symbols of {market} as a comma-separated list.")
    with _http(env) as http:
        found = symbol_lists.save(env.settings, market, names, _for(http, market))
    return Result("vt.data.markets.market.v1", found, lambda: _market_text(found))


@cmd(markets_app, "reset", "vt.data.markets.market.v1", group="data markets")
def markets_reset(env: Env, market: _MARKET) -> Result:
    """Go back to a market's default list: its top 100 by traded value, ranked again."""
    from vector_trading.services import symbol_lists

    with _http(env) as http:
        found = symbol_lists.reset(env.settings, market, _for(http, market))
    return Result("vt.data.markets.market.v1", found, lambda: _market_text(found))


@cmd(markets_app, "find", "vt.data.markets.find.v1", group="data markets")
def markets_find(
    env: Env,
    market: _MARKET,
    query: Annotated[str, typer.Argument(help="Part of a symbol or a name, up to 64 characters.")],
) -> Result:
    """Find up to 50 symbols the broker lists, by traded value, to add to the list."""
    from vector_trading.services import symbol_lists

    with _http(env) as http:
        items = symbol_lists.find(env.settings, market, query, _for(http, market))
    text = _entries_table(items) if items else f"No symbol of {market} holds that text."
    return Result("vt.data.markets.find.v1", {"items": items}, text)
