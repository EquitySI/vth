"""An alpha's universe (Spec 27 section 15.7, D-132): the alpha picks its symbols by filtering over
the symbol lists of several broker markets at one bar size.

* :func:`resolve` turns a universe into the symbols it chooses;
* :func:`fitting_profiles`, :func:`check_fit` and :func:`assumptions` apply the fit rule of D-132;
* :func:`panel` builds the alpha's dataset ``data_<alpha>`` from the markets' datasets.

Nothing here reaches the network: a run reads the lists and the datasets that are on disk.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from vector_trading.errors import ConfigError, DataError
from vector_trading.lazy import polars as pl
from vector_trading.services import data as data_service
from vector_trading.services import dataset_meta, markets, symbol_lists
from vector_trading.services import profiles as profile_service
from vector_trading.services.settings import Settings

#: The venues a built-in profile was made for. A venue is a broker market, and for a market that
#: spans several exchanges (``dnse_stock``) one exchange of it.
_MADE_FOR: dict[str, tuple[str, ...]] = {
    "binance_spot": ("binance_spot",),
    "binance_perp": ("binance_perp",),
    "vn_stock_hose": ("dnse_stock/hose",),
    "vn_stock_hnx": ("dnse_stock/hnx",),
    "vn_stock_upcom": ("dnse_stock/upcom",),
    "vn_futures_vn30": ("dnse_futures",),
}

Lists = Mapping[str, Mapping[str, Any]]


def of_recipe(data: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The universe of a data recipe, ``None`` for a recipe of instruments or none."""
    found = (data or {}).get("universe")
    return found if isinstance(found, dict) else None


def check(universe: Mapping[str, Any]) -> None:
    """Refuse a universe that names a market that is not a broker market, or an ``include`` key of
    a market the universe does not hold."""
    for market_id in universe["markets"]:
        markets.get(market_id)
    held = set(universe["markets"])
    for key in universe["include"]:
        if key.partition(":")[0] not in held:
            raise ConfigError(
                f"include '{key}' is not a symbol of a market of the universe "
                f"({', '.join(universe['markets'])}). Add the market or take the key out."
            )


# ---- resolve -----------------------------------------------------------------------------------


def _order(entry: Mapping[str, Any]) -> tuple[Any, ...]:
    """By traded value from high to low; no value last; then by rank, then by symbol."""
    value, rank = entry["value_per_day"], entry["rank"]
    return (
        value is None,
        -(value or 0.0),
        rank is None,
        rank or 0,
        entry["symbol"],
    )


def _matches(entry: Mapping[str, Any], filter_: Mapping[str, Any]) -> bool:
    text = str(filter_["search"]).strip().lower()
    if text and text not in entry["symbol"].lower() and text not in entry["name"].lower():
        return False
    if filter_["categories"] and entry["category"] not in filter_["categories"]:
        return False
    least = filter_["min_value"]
    return least is None or (entry["value_per_day"] is not None and entry["value_per_day"] >= least)


def _entries(
    settings: Settings | None, market_id: str, lists: Lists | None
) -> list[dict[str, Any]]:
    if lists is not None:
        return list((lists.get(market_id) or {}).get("symbols") or [])
    if settings is None:
        raise ValueError("resolve needs the settings of a home, or the lists")
    return symbol_lists.entries(settings, market_id)


def resolve(
    settings: Settings | None, universe: Mapping[str, Any], *, lists: Lists | None = None
) -> list[dict[str, Any]]:
    """The symbols a universe chooses: per market, the list's symbols that match ``search`` (symbol
    or name), ``categories`` and ``min_value``, by traded value, the first ``top``; then
    ``include`` is added and ``exclude`` removed. The result is by market, in the universe's order,
    then as sorted. A row is ``{key, market, symbol, entry}``; ``key`` is ``<market>:<symbol>``.

    ``lists`` gives each market's list (``MarketSymbols``); without it the lists are read from
    the home of ``settings``, files only."""
    filter_ = universe["filter"]
    include, exclude = set(universe["include"]), set(universe["exclude"])
    out: list[dict[str, Any]] = []
    listed: set[str] = set()
    for market_id in universe["markets"]:
        entries = _entries(settings, market_id, lists)
        listed |= {f"{market_id}:{e['symbol']}" for e in entries}
        found = sorted((e for e in entries if _matches(e, filter_)), key=_order)
        if filter_["top"] is not None:
            found = found[: filter_["top"]]
        taken = {e["symbol"] for e in found}
        by_hand = sorted(
            (
                e
                for e in entries
                if e["symbol"] not in taken and f"{market_id}:{e['symbol']}" in include
            ),
            key=_order,
        )
        out += [
            {
                "key": f"{market_id}:{e['symbol']}",
                "market": market_id,
                "symbol": e["symbol"],
                "entry": e,
            }
            for e in (*found, *by_hand)
            if f"{market_id}:{e['symbol']}" not in exclude
        ]
    unknown = sorted(include - listed)
    if unknown:
        raise ConfigError(
            f"include '{unknown[0]}' is not a symbol of a market's list. Only a symbol of a "
            "list can be chosen: see the lists with: vth data markets list."
        )
    return out


# ---- the fit rule (D-132) ------------------------------------------------------------------------


def currency_of(universe: Mapping[str, Any]) -> str | None:
    """The currency of every market of the universe, ``None`` while they differ."""
    found = {markets.get(m).currency for m in universe["markets"]}
    return next(iter(found)) if len(found) == 1 else None


def fitting_profiles(settings: Settings, universe: Mapping[str, Any]) -> list[str]:
    """The profiles that fit the universe: every market of it has the profile's currency and time
    zone. Only the profiles a backtest takes (kind ``spot``) are listed."""
    footing = {(markets.get(m).currency, markets.get(m).timezone) for m in universe["markets"]}
    if len(footing) != 1:
        return []
    (currency, timezone) = next(iter(footing))
    return sorted(
        row["id"]
        for row in profile_service.list_profiles(settings)
        if row["valid"]
        and row["kind"] == "spot"
        and row["profile"]["currency"] == currency
        and row["profile"]["timezone"] == timezone
    )


def check_fit(settings: Settings, data: Mapping[str, Any] | None, profile_id: str) -> None:
    """Refuse a run of an alpha over a universe with a profile that does not fit it, naming the
    markets that differ. A recipe of instruments, or none, is not checked."""
    universe = of_recipe(data)
    if universe is None:
        return
    profile = profile_service.get_profile(settings, profile_id)
    differ = [
        f"{m.id} ({m.currency}, {m.timezone})"
        for m in map(markets.get, universe["markets"])
        if (m.currency, m.timezone) != (profile.currency, profile.timezone)
    ]
    if differ:
        raise ConfigError(
            f"profile '{profile_id}' ({profile.currency}, {profile.timezone}) does not fit the "
            f"universe: {', '.join(differ)} differ. A profile fits when every market has its "
            "currency and time zone; markets of two currencies are traded together in a book."
        )


def _venue(row: Mapping[str, Any]) -> str:
    market = markets.get(row["market"])
    return market.id if market.source_market else f"{market.id}/{row['entry']['source_market']}"


def _made_for(profile_id: str) -> tuple[str, ...]:
    known = _MADE_FOR.get(profile_id)
    if known is not None:
        return known
    return (profile_id,) if any(m.id == profile_id for m in markets.MARKETS) else ()


def assumptions(
    settings: Settings,
    spec: Any,
    profile_id: str,
    request: Mapping[str, Any],
    *,
    lists: Lists | None = None,
) -> list[str]:
    """The line a run of an alpha over a universe adds to its assumptions: the venues of the
    chosen symbols that the profile was not made for. ``[]`` when there are none, and when the
    run names its own dataset (the universe is not read then)."""
    universe = of_recipe(getattr(spec, "data", None))
    if universe is None or request.get("dataset"):
        return []
    venues = list(dict.fromkeys(_venue(r) for r in resolve(settings, universe, lists=lists)))
    made = _made_for(profile_id.rsplit("/", 1)[-1].removesuffix(".yaml"))
    unlike = [v for v in venues if v not in made]
    if not unlike:
        return []
    return [
        f"Profile {profile_id} was not made for {', '.join(unlike)}: its lot, tick, fee and "
        "short rules apply to every instrument of the panel."
    ]


# ---- the panel -----------------------------------------------------------------------------------


def _by_market(rows: list[dict[str, Any]]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for row in rows:
        out.setdefault(row["market"], []).append(row["symbol"])
    return out


def not_downloaded(settings: Settings, rows: list[dict[str, Any]], bar: str) -> list[str]:
    """What stops a run, each with the command to run: a market's dataset that does not exist,
    or one that lacks chosen symbols."""
    problems = []
    for market_id, symbols in _by_market(rows).items():
        dataset_id = markets.dataset_id(market_id, bar)
        if not (settings.data_dir / f"{dataset_id}.parquet").is_file():
            problems.append(
                f"{dataset_id} is not downloaded: run: vth data download --id {dataset_id}"
            )
            continue
        have = set(symbol_lists.held(settings, market_id, bar))
        lacking = [s for s in symbols if s not in have]
        if lacking:
            shown = ", ".join(lacking[:5]) + (
                f" and {len(lacking) - 5} more" if len(lacking) > 5 else ""
            )
            problems.append(f"{dataset_id} lacks {shown}: run: vth data refresh {dataset_id}")
    return problems


def _key(settings: Settings, universe: Mapping[str, Any], rows: list[dict[str, Any]]) -> str:
    """Changes when the universe, a market's list or a dataset's fingerprint changes."""
    lists = {
        m: hashlib.sha256(
            json.dumps(symbol_lists.entries(settings, m), sort_keys=True).encode()
        ).hexdigest()
        for m in universe["markets"]
    }
    prints = {
        d: data_service.dataset_info(settings, d)["fingerprint"]
        for d in (markets.dataset_id(m, universe["bar"]) for m in _by_market(rows))
    }
    text = json.dumps([universe, [r["key"] for r in rows], lists, prints], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _renamed(frames: dict[str, pl.DataFrame]) -> dict[str, dict[str, str]]:
    """Per market, the new name of each name that two markets of the universe give:
    ``<name>_<MARKET ID>`` in capitals."""
    seen: dict[str, int] = {}
    for frame in frames.values():
        for name in frame["symbol"].unique().to_list():
            seen[name] = seen.get(name, 0) + 1
    shared = {name for name, count in seen.items() if count > 1}
    return {
        market: {
            n: f"{n}_{market.upper()}" for n in frame["symbol"].unique().to_list() if n in shared
        }
        for market, frame in frames.items()
    }


def _read(settings: Settings, rows: list[dict[str, Any]], bar: str) -> dict[str, pl.DataFrame]:
    frames: dict[str, pl.DataFrame] = {}
    for market_id, symbols in _by_market(rows).items():
        dataset_id = markets.dataset_id(market_id, bar)
        try:
            frame = data_service.read_frame(settings, dataset_id, symbols)
        except DataError as exc:
            raise ConfigError(
                f"{dataset_id} has no bars of the chosen symbols. Refresh it with: "
                f"vth data refresh {dataset_id}."
            ) from exc
        frames[market_id] = frame.select(data_service.REQUIRED)
    return frames


def _instruments(
    settings: Settings,
    frames: dict[str, pl.DataFrame],
    renamed: dict[str, dict[str, str]],
    bar: str,
) -> tuple[list[dict[str, Any]], dict[tuple[str, str, str], tuple[str, float | None]]]:
    """One summary row per instrument of the panel, and what the datasets' sidecars know of each:
    every instrument keeps its venue (Spec 27 section 10.5)."""
    summary: list[dict[str, Any]] = []
    series: dict[tuple[str, str, str], tuple[str, float | None]] = {}
    for market_id, names in renamed.items():
        target = settings.data_dir / f"{markets.dataset_id(market_id, bar)}.parquet"
        sidecar = dataset_meta.load_raw(dataset_meta.sidecar_path(target)) or {}
        chosen = set(frames[market_id]["symbol"].to_list())
        for found in sidecar.get("instruments") or []:
            if found["name"] not in chosen:
                continue
            name = names.get(found["name"], found["name"])
            key = (found["source"], found["market"], name)
            summary.append(
                {"source": found["source"], "market": found["market"], "instrument": name}
            )
            series[key] = (found.get("vendor_symbol") or found["name"], found.get("scale"))
    return summary, series


def panel(settings: Settings, alpha: str, universe: Mapping[str, Any]) -> str:
    """Build the alpha's panel ``data_<alpha>`` from the markets' datasets, cut to the symbols the
    universe chooses, and return its id. A name that two markets give is ``<name>_<MARKET ID>``.
    It is built again when the universe, a market's list or a dataset's fingerprint changed."""
    from vector_trading.services import downloads

    check(universe)
    rows = resolve(settings, universe)
    if not rows:
        raise ConfigError(
            f"the universe of alpha '{alpha}' chooses no symbol. Loosen the filter, tick a "
            "symbol, or make the lists with: vth data markets list."
        )
    problems = not_downloaded(settings, rows, universe["bar"])
    if problems:
        raise ConfigError("; ".join(problems))
    dataset_id = f"data_{alpha}"
    key = _key(settings, universe, rows)
    meta = downloads.read_meta(settings, dataset_id)
    target = settings.data_dir / f"{dataset_id}.parquet"
    if meta and meta.get("recipe_key") == key and target.is_file():
        return dataset_id
    frames = _read(settings, rows, universe["bar"])
    names = _renamed(frames)
    joined = pl.concat(
        [f.with_columns(pl.col("symbol").replace(names[m])) for m, f in frames.items()],
        how="diagonal_relaxed",
    ).sort("datetime", "symbol")
    data_service.to_panel(joined)  # the Rust validator refuses a file it would reject
    summary, series = _instruments(settings, frames, names, universe["bar"])
    described = dataset_meta.selection_panel(
        {"universe": dict(universe)},
        summary,
        series,
        interval=universe["bar"],
        alpha=alpha,
        recipe_key=key,
    )
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    try:
        created = (dataset_meta.load_raw(dataset_meta.sidecar_path(target)) or {}).get("created")
    except DataError:
        created = None
    dataset_meta.save(target, joined, described, created=created)
    data_service._PANELS.clear()
    return dataset_id
