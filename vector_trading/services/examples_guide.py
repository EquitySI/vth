"""The guide ``EXAMPLES.md`` of ``vth examples generate`` (Spec 18 section 8.2)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from vector_trading.examples import book as example_book
from vector_trading.services.examples_book import BOOK_FILE


def guide(
    built: datetime,
    states: Mapping[int, str],
    dataset: str,
    profile: str,
    demos: tuple[str, ...],
    department: str,
    bot_rows: tuple[tuple[str, str, str], ...],
) -> str:
    def mark(*indexes: int) -> str:
        bad = any(states.get(index) != "ok" for index in indexes)
        return " (not all made: see examples.log)" if bad else ""

    bots = ", ".join(f"`{bot_id}`" for bot_id, _name, _template in bot_rows)
    alphas = ", ".join(f"`{name}`" for name in demos)
    return f"""# The examples

Built on {built:%Y-%m-%d %H:%M} UTC by `vth examples generate`. Everything here is simulated and
generated on this PC: it is **not market data**. Delete it any time.

## What was created

- **Dataset `{dataset}`**{mark(2)}: 8 symbols, daily bars 2021-01-01 to 2024-12-31, from the
  `factor-sim` market of the `synthetic` source. One shared market factor; every symbol has a slow
  trend and a fast gap that reverts (Spec 27).
- **Alphas** in `alphas/`{mark(1)}: {alphas}. Open them in Alphas to read the code and the
  parameters.
- **Runs**{mark(3, 4, 5, 6)}: one backtest per demo alpha on profile `{profile}`, made up for
  the examples and in `profiles/` too. A comparison of
  `demo_trend` with its risk controls{mark(7)}. An optimization of `demo_momentum` over
  `lookback` with a train and test split{mark(8)}: a short lookback fails and a long one earns. A
  walk-forward optimization of `demo_reversion` over `window`{mark(9)}. They are on the Runs page.
- **A book**{mark(14)}: `{example_book.BOOK_NAME}`, two legs on simulated data: long stocks (the
  `demo_momentum` alpha on `{dataset}`, profile `{example_book.STOCK_PROFILE}`, kind stock) hedged
  by a short index future (dataset `{example_book.FUTURES_DATASET}`, profile
  `{example_book.FUTURE_PROFILE}`, kind future, rolled each month). Both profiles are in
  `profiles/` and the book is `{BOOK_FILE}` in this folder; its run is on the Runs page, with each
  leg beside the book.
- **Bots** in the `{department}` department{mark(10, 11, 12, 13)}: {bots}, made from the shipped
  templates. None was started. They name no harness, so a chat uses the first agent CLI that is
  ready on this computer; choose another in a bot's settings.

## Read it

Open Alphas, Runs, Bots and Data. Or on the command line:

```bash
vth runs list
vth alphas show demo_momentum
vth bots list
vth backtest --book {BOOK_FILE} --validate     # check the book; nothing is computed
```

## Run it again

```bash
vth examples generate --force     # the same inputs reuse the stored runs
```

A failed step is written to `examples.log` in this folder.
"""
