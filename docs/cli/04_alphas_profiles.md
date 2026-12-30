# 04. Alphas and Market Profiles: `vth alphas`, `vth profiles`

Sources: [Spec 11](../../specs/11_ALPHA_REGISTRY_AND_PLAYBOOK.md) §1 to §4, §6;
[Spec 07](../../specs/07_MARKET_PROFILES.md) §2 to §7; [Spec 13](../../specs/13_CLI.md) §5.
Common rules: [01_conventions.md](01_conventions.md). Tags: **[spec]** / **[proposed]**
([legend](README.md#2-legend)). Numbers are illustrative.

None of these commands supports `--ndjson`. None touches the snapshot database.

---

# Part A. `vth alphas`

An **alpha** is a function `def alpha(df, **params) -> Series` in its own file, registered with
`@register_alpha("name", description=..., lookback=..., tags=...)`. The CLI never contains alpha
logic; it calls `discover_alphas`, `get_alpha`, `load_strategy_file` and the import checker.

Alphas are discovered in `--alphas-dir` (default `./alphas`): every `*.py` file at the top level, not
recursive, skipping names that start with `_`. A file that fails to import is **reported and
skipped**; the rest still load.

## A1. `vth alphas list`

**Purpose.** List every registered alpha with its parameters.

| Flag | Default | Meaning |
|---|---|---|
| (global) `--alphas-dir DIR` | `./alphas` | Directory to discover. |

Behaviour: `discover_alphas(alphas_dir)`; output sorted by name. A load failure appears in `errors`
and does **not** change the exit code (still 0) **[proposed]**; a missing directory is an empty list
with a notice.

Markdown:

```markdown
## Alphas

| Name | Description | Parameters | Lookback | Tags | File |
|---|---|---|---:|---|---|
| cs_momentum | Hold the top N symbols by return, above their EMA | lookback:int=20, ema_span:int=50, top_n:int=5 | - | - | alphas/cs_momentum.py |
| sample_momentum | Top 20% by 20-bar return, above the 50-bar EMA | lookback:int=20, ema_span:int=50, top_pct:float=0.2 | - | momentum | alphas/sample_momentum.py |

### Load errors

| File | Message |
|---|---|
| alphas/broken.py | import of 'os' is not allowed (line 2) |
```

- Parameter cell format: `name:type=default` joined by `, `.
- The `Load errors` section is printed only when there are errors. Empty list: the heading and
  `No alphas found in ./alphas.`

JSON (`vt.alphas.list.v1`):

```json
{
  "ok": true,
  "schema": "vt.alphas.list.v1",
  "data": {
    "items": [
      {
        "name": "sample_momentum",
        "description": "Top 20% by 20-bar return, above the 50-bar EMA",
        "params": [
          {"name": "lookback", "type": "int", "default": 20},
          {"name": "ema_span", "type": "int", "default": 50},
          {"name": "top_pct", "type": "float", "default": 0.2}
        ],
        "lookback": null,
        "tags": ["momentum"],
        "source_file": "alphas/sample_momentum.py"
      }
    ],
    "errors": [{"file": "alphas/broken.py", "message": "import of 'os' is not allowed (line 2)"}]
  }
}
```

An `items` entry is `AlphaSpec.to_dict()` (JSON-safe, without the function). `type` is one of `int`,
`float`, `bool`, `str`.

## A2. `vth alphas show NAME`

**Purpose.** One alpha in detail: description, parameters, declared lookback, file, source hash.

Behaviour: discover, then `get_alpha(NAME)`; unknown name is `ALPHA_NOT_FOUND` with close matches.

Markdown:

```markdown
## Alpha: sample_momentum

| Field | Value |
|---|---|
| Description | Top 20% by 20-bar return, above the 50-bar EMA |
| Declared lookback | - |
| Tags | momentum |
| Source file | alphas/sample_momentum.py |
| Source sha256 | 5d1c0b... |

### Parameters

| Name | Type | Default |
|---|---|---|
| lookback | int | 20 |
| ema_span | int | 50 |
| top_pct | float | 0.2 |

Override with `--set`, for example: vth backtest -a sample_momentum --set lookback=25
```

JSON (`vt.alphas.show.v1`): the same object as one `items` entry above plus `"source_sha": "5d1c0b..."`
(lower-case hex of the whole 64 characters) and `owner`: who first saved a source under this name,
`{"kind": "agent", "id": "quant", "name": "Quant Lin"}` or `{"kind": "person", "id": "user", "name": null}`.
`name` is `null` for a person and for an agent that was deleted; `owner` is `null` when it is not known (a file
written by hand, an alpha from before owners were kept). A later save by somebody else does not change it.

## A3. `vth alphas new NAME`

**Purpose.** Create a strategy file from a template so a new alpha starts correct.

| Argument / flag | Default | Meaning |
|---|---|---|
| `NAME` | required | Alpha name, `^[a-z][a-z0-9_]*$`. The file is `<alphas-dir>/<NAME>.py` (one alpha per file, file name = alpha name). |
| `--force` | off | Overwrite an existing file **[proposed]**. |

Behaviour **[proposed where noted]**:

1. Validate the name (`CONFIG_ERROR` with the rule).
2. Refuse if the file exists (`CONFIG_ERROR`, "use --force") or if the name is already registered
   from another file (`ALPHA_DUPLICATE`).
3. Create `--alphas-dir` if missing, write the template below, and report the path.

The file must pass `vth alphas lint` and run in `vth backtest` ([Spec 11](../../specs/11_ALPHA_REGISTRY_AND_PLAYBOOK.md) §7).
Template (`{name}` is replaced; the function is named like the alpha):

```python
"""{name}: describe the idea in one line (what it buys, what it avoids)."""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha("{name}", description="TODO: one-line description")
def {name}(df: DataFrame, lookback: int = 20, ema_span: int = 50) -> Series:
    """Hold symbols with positive momentum while above their EMA.

    Returns a raw target weight per row. The platform clips and scales it.
    """
    trend_ok = df["close"] > ta.ts_ema(df["close"], span=ema_span)
    momentum = df["close"].pct_change(lookback)
    return (momentum > 0) & trend_ok
```

Markdown:

```markdown
## Created alphas/my_alpha.py

Next steps:

1. Edit the file.
2. vth alphas lint alphas/my_alpha.py
3. vth check -a my_alpha
4. vth backtest -a my_alpha
```

JSON (`vt.alphas.new.v1`, **[proposed schema]**):

```json
{"ok": true, "schema": "vt.alphas.new.v1", "data": {"name": "my_alpha", "file": "alphas/my_alpha.py"}}
```

## A4. `vth alphas lint FILE`

**Purpose.** Run the strategy import check on a file **without importing it**
([Spec 11](../../specs/11_ALPHA_REGISTRY_AND_PLAYBOOK.md) §4): the source is parsed with `ast`.

The checks, each reporting the line number:

| Check | Violation |
|---|---|
| Imports | An `import` or `from ... import` of a module outside `math`, `typing`, `__future__`, `vector_trading` and `vector_trading.ta` |
| Alpha surface | A name of `vector_trading` other than `DataFrame`, `Series`, `register_alpha`, `register_ta`, `ta` and `get_alpha` (only as `get_alpha(name).bind(...)`), or of `ta` other than its operators, `Series`, `register_ta` and the guard `"ts_x" not in ta.CUSTOM` |
| Calls | `eval`, `exec`, `compile`, `open`, `__import__`, `globals`, `getattr` on a module |
| Attributes | Access to attributes starting with `_` on `vector_trading` objects |
| Dunder names | Binding a `__dunder__` name such as `__name__` (a method of a class may be one) |

It is a lint, **not a security boundary**. A missing file is a `CONFIG_ERROR` ("file not found")
**[proposed]**.

Passing, Markdown:

```markdown
## Lint: alphas/my_alpha.py

No problems found.
```

Passing, JSON (`vt.alphas.lint.v1`, **[proposed schema]**):

```json
{"ok": true, "schema": "vt.alphas.lint.v1", "data": {"file": "alphas/my_alpha.py", "valid": true, "problems": []}}
```

Failing (exit 1, code `ALPHA_IMPORT`; see [01 §7](01_conventions.md#7-report-commands-check-validate-lint-proposed)):
stdout (Markdown) shows

```markdown
## Lint: alphas/bad.py

| Line | Message |
|---|---|
| 2 | import of 'os' is not allowed |
| 9 | call to 'open' is not allowed |
```

stderr shows `Error [ALPHA_IMPORT]: alphas/bad.py has 2 problems`. With `--json` stdout is the error
envelope whose `details` is `{"file": "alphas/bad.py", "valid": false, "problems": [{"line": 2, "message": "import of 'os' is not allowed"}]}`.

---

## A5. `vth alphas pool NAME...` (weighted pool, PORT-00)

Compares alphas by the daily returns of their latest successful backtest (or `--run alpha=run_id`):
the correlation of each pair on the days both have, each alpha's return and Sharpe, the equal-weight
pool, and the alphas outside the pool that move least with it. Read-only: it starts, promotes or
trades nothing.

```bash
vth alphas pool A B [C ...] [--run A=RUN_ID] [--no-suggest]
                  [--weights equal|inverse-vol|custom] [--weight A=W ...] [--json]
```

Without `--weights` and `--weight` the result is the same as before (schema `vt.alphas.pool.v1`).
With them the data also has `portfolio`, the alphas combined:

| Option | Weights |
|---|---|
| `--weights equal` | `1/n` each |
| `--weights inverse-vol` | `1 / std` of each alpha's daily returns over its **whole** history, scaled to sum to 1 |
| `--weight A=W` (repeat; `--weights custom` optional) | your positive numbers, scaled to sum to 1 |

Rules:

- 2 to 40 alphas, each named once. With custom weights every alpha has exactly one weight, each a
  finite number above 0 (leave an alpha out instead of giving it 0); an alpha without a successful
  backtest is an error. With `equal` and `inverse-vol` it is listed in `missing` and the rest are
  weighted, if 2 or more remain.
- `inverse-vol` refuses an alpha whose volatility is zero or undefined (fewer than 2 daily
  returns). A standard deviation of at most 1e-9 of the alpha's mean absolute daily return is
  float rounding (constant returns, for example) and counts as zero.
- Weights are divided by the largest before they are summed, so very large numbers do not
  overflow; a weight below 1e-12 of the largest is refused, because it would round to 0.
- An alpha whose equity falls to 0 or below (a daily return of -100% or worse, or a non-finite
  one) is refused with the date: its returns after that day are not defined.
- Where the combined return does not move beyond float rounding (alphas that offset each other
  exactly), the diversification ratio is null with a reason and the combined Sharpe is null with
  volatility 0. The same holds for an alpha's own row in the table.
- Different history lengths use the **union** of days: each day is weighted over the alphas that
  have a return that day, their weights scaled to sum to 1. `alphas_per_day` gives the count for
  every day and `stats.overlap_days` the days that have all of them.
- The diversification ratio is weighted average volatility / combined volatility on the days every
  alpha has a return (`diversification.days`); with fewer than 2 such days it is null with a
  `reason`.
- Sharpe is the mean / sample std of daily returns times sqrt(252), as for the pool. No NaN or
  infinity is printed: a figure that cannot be computed is null.

What the figures are not:

- `inverse-vol` weights are fitted on the same period that the figures measure, so they use that
  period's future: those figures are **in-sample, not out of sample** (`in_sample: true`).
  Correlations describe the period shown; they are not a forecast.
- The combined curve mixes the equity curves of separate backtests. It ignores netting of positions
  between alphas, shared fees and capacity, so it is not a tradable result and does not show that
  combining improves returns. Turnover is **not computed** (`turnover.value` is null): equity
  curves cannot tell how the alphas' trades would net.

On a temporary home (`vth data sample --bars 400`, two backtested alphas), the old call:

```text
$ vth alphas pool sample_momentum second_alpha
Alpha            Run               Days  Return  Sharpe  Mean |corr|
sample_momentum  4963becc19017389    16  0.0029  0.4479       0.7569
second_alpha     b22a8b5a1f97fb88    16  0.0348  1.2753       0.7569

days           16
sharpe         0.8125
annual_return  0.3893
total_return   0.0211
mdd            -0.1249
start          2024-01-02
end            2024-01-17
```

Inverse-volatility weights (the pool part is printed first, then the combined table):

```text
$ vth alphas pool sample_momentum second_alpha third_alpha --weights inverse-vol --no-suggest
Alpha                   Weight  Days  Return  Sharpe  Vol (yr)   Max DD
combined (inverse-vol)    100%    16  +2.47%  0.9192    60.74%  -11.40%
sample_momentum         38.26%    16  +0.29%  0.4479    84.69%  -17.12%
second_alpha            61.74%    16  +3.48%  1.2753    52.48%   -9.78%

diversification ratio    1.0669
ratio days (all alphas)  16
alphas a day             2..2
rule                     union: each day is weighted over the alphas that have a return that day, their weights renormalised to sum to 1
turnover                 Not computed: the pool reads only equity curves. Combined turnover needs the alphas' positions, and netting between alphas cannot be seen in their equity.

Inverse-volatility weights are fitted on the same period that the figures measure: they use that period's future, so these figures are in-sample, not out of sample.
Correlations and the diversification ratio are measured on the whole period shown; they describe that period and are not a forecast.
The combined curve mixes the stored equity curves of separate backtests. It ignores netting of positions between alphas, shared fees and capacity, so it is not a tradable result and says nothing about whether combining improves returns.
```

`third_alpha` had no successful backtest there, so it was left out and listed in `missing`.
Custom weights need a backtest for every alpha, and a weight of 0 is refused:

```text
$ vth alphas pool sample_momentum second_alpha third_alpha --weight sample_momentum=2 --weight second_alpha=1 --weight third_alpha=1 --no-suggest
Error [CONFIG_ERROR]: no successful backtest: third_alpha. Run them first.
$ vth alphas pool sample_momentum second_alpha --weight sample_momentum=0 --weight second_alpha=1
Error [CONFIG_ERROR]: the weight of sample_momentum must be positive, got 0.0; leave the alpha out instead of giving it 0.
```

The web page (Alphas, Pool tab) shows the same call: a weight editor with **Equal**,
**Inverse Vol** and your own weights, the combined curve against each alpha, its drawdown and a
risk table. The route `POST /api/v1/alphas/pool` takes `weights` (`equal`, `inverse-vol`,
`custom`) and `custom` (`{"alpha": weight}`, at most 40) next to `alphas`, `runs` and `suggest`.


## A6. `vth alphas evals` and `vth alphas auto-eval`

When the switch is on, a chat turn that changed an alpha file gets an evaluation after the
reply is stored: a `vth check` of the new revision and a `vth backtest` of the old and the new
revision, each in its own limited child process, on the request and dataset of your newest
stored backtest of that alpha ([Spec 29](../../specs/29_CHAT_HARNESSES.md) §9).

**This is not a sandbox.** With the switch on, the alpha code an AI changed runs as you, on
this computer, scheduled turns included. The limits stop a step that runs too long or uses too
much memory (Linux) or CPU (Linux, macOS); they do not stop it from reading or writing your
files or using the network. The switch is off by default. Turn it on only if you accept that.

```text
$ vth alphas auto-eval
auto-eval  off

When on, the alpha code an AI changed in a chat turn runs as you, on this computer.
$ vth alphas auto-eval on
auto-eval  on

When on, the alpha code an AI changed in a chat turn runs as you, on this computer.
```

Only a person turns it on: `on` works when you type it on your own terminal, or with the switch
on the Alphas page of the web app. A chat turn's harness, a bot, the Father, the phone, the
desktop app and other programs that start vth are refused; `off` works for every caller that may
run the command.

```text
$ vth alphas evals --session 3f2a9c
auto-eval  on

Created (UTC)                Alpha     File       Change   State    Reason
2026-11-30T08:00:00.000000Z  momentum  probe.py   changed  done
2026-11-30T08:00:00.000000Z  quiet     other.py   changed  skipped  no stored backtest of 'quiet': run vth backtest -a quiet -d <dataset> once
```

`--session ID` shows one chat session, `--limit N` takes 1 to 200 records (50 by default),
newest first. With `--json` each record has its `benchmark` (`{run_id, dataset, profile}`), the
`check` result and the `before` and `after` metrics (`vt.alphas.evals.v1`,
[07_json_schemas.md](07_json_schemas.md) §4.47). Reading the records first fails a `running`
record older than 15 minutes ("interrupted") and a `queued` one older than 40 minutes ("never
started").

`vth alphas eval-run` and `vth alphas eval-step` are started by `chat send` and by the
supervisor; they are not in the gateway, and the Father and the phone are refused them.

## A7. `vth alphas setup NAME --lookahead`

`vth alphas setup NAME` shows the run setup an alpha declares and its checks, and runs nothing.
With `--lookahead` it also checks that setup for look-ahead before you start its run: it computes
the weights of five sampled bars and the last one again without the later bars, for each cell of
the matrix, and stops at the first cell where a weight differs.

```text
$ vth alphas setup momentum -d sample_panel --lookahead
...
Checks
Look-ahead: passed. Cells checked: 1. Bars tested: 6.
```

An alpha that uses future data gets a refused check that names the symbol, the bar and the two
weights. The option does not go with `--run`; every backtest checks for look-ahead itself before
it runs. Nothing is stored. An alpha that fails, or that takes longer than the check allows, is
the error of the command.

---

# Part B. `vth profiles`

A **market profile** describes the venue rules the simulation needs (quantity step, minimum order
value, fees, short and leverage limits, trading calendar). It is YAML. The only built-in is
`binance_spot`; user profiles live in `--profiles-dir` (default `./profiles`) and may use
`extends: binance_spot`. The profiles of other markets (`binance_perp`, `vn_stock_hose`, `vn_stock_hnx`,
`vn_stock_upcom`, `vn_futures_vn30`) are official plugins, each named as its id with
`-` for `_`: `vth plugins install equitysi/vn-stock-hose` puts the file into the same directory. A command that needs a missing one, by its id or through the
`extends` of a file, stops and gives that command. A user profile with the same `market_id` as a built-in **overrides** it and
the CLI prints a one-line notice on stderr. `get_profile(id)` looks in the user directory first.

## Fields of a profile ([Spec 07](../../specs/07_MARKET_PROFILES.md) §2)

| Field | Type | Required | Rule |
|---|---|---|---|
| `market_id` | string | yes | `^[a-z0-9_]+$`; lookup is case-insensitive |
| `description` | string | no | One line |
| `currency` | string | yes | 3 to 5 upper-case letters (`USDT`, `USD`) |
| `timezone` | string | yes | IANA name (`UTC`) |
| `trading_sessions` | list of string | yes | Each `HH:MM-HH:MM`, increasing, non-overlapping; `00:00-24:00` is all day |
| `weekmask` | string | no (`"1111111"`) | 7 characters `0`/`1`, Monday first |
| `holidays` | list of date | no (`[]`) | ISO dates |
| `trading_days_per_year` | integer | yes | 1 to 366; annualizes metrics |
| `allow_short` | boolean | yes | May a position be negative (simulated, free to hold) |
| `max_leverage` | number | no (`1.0`) | `>= 1`; gross leverage ceiling |
| `lot_size` | number | yes | `> 0`; quantity step |
| `min_qty` | number | no (= `lot_size`) | `>= lot_size` |
| `min_notional` | number | no (`0`) | `>= 0`; smaller orders are dropped (exits exempt) |
| `tick_size` | number | no | `> 0`; informational in v1 |
| `taker_fee_bps` | number | yes | `>= 0` |
| `maker_fee_bps` | number | no (= taker) | `>= 0`; reserved |
| `extends` | string | no | Copy every field from that profile, then apply this file. `market_id` must still be given and differ. Cycles are rejected. File-only key. |

Unknown keys are rejected with a "did you mean" hint. Removed keys (`account_model`,
`settlement_trading_days`, `price_band_pct`, `tax_on_sell_bps`, `initial_margin_pct`,
`contract_multiplier`, `price_scale`) fail with
"Field 'x' is not supported in this version (see Spec 07, section 1)."

## B1. `vth profiles list`

Lists built-in and user profiles. User profiles that override a built-in appear once, with the user
file as `source`.

Markdown:

```markdown
## Profiles

| Market id | Description | Currency | Source |
|---|---|---|---|
| binance_spot | Binance spot market, default fee tier, USDT quote | USDT | builtin |
| binance_spot_longshort | Research profile that allows free short positions (not realistic) | USDT | profiles/binance_spot_longshort.yaml |
```

JSON (`vt.profiles.list.v1`):

```json
{"ok": true, "schema": "vt.profiles.list.v1",
 "data": {"items": [
   {"market_id": "binance_spot", "description": "Binance spot market, default fee tier, USDT quote", "currency": "USDT", "source": "builtin"},
   {"market_id": "binance_spot_longshort", "description": "Research profile that allows free short positions (not realistic)", "currency": "USDT", "source": "profiles/binance_spot_longshort.yaml"}
 ]}}
```

A user file that fails validation does not stop the listing; it is reported on stderr as a notice
**[proposed]**.

## B2. `vth profiles show ID|FILE`

Shows one profile after `extends` is resolved. The argument is an id, or a path (same rule as
`--profile`: exists as a file, ends in `.yaml`/`.yml`, or contains a separator). Unknown id:
`CONFIG_ERROR` listing the known ids **[proposed]**; an invalid file: `PROFILE_INVALID`.

Markdown:

```markdown
## Profile: binance_spot

| Field | Value |
|---|---|
| Source | builtin |
| Description | Binance spot market, default fee tier, USDT quote |
| Currency | USDT |
| Timezone | UTC |
| Trading sessions | 00:00-24:00 |
| Weekmask | 1111111 |
| Holidays | - |
| Trading days per year | 365 |
| Allow short | false |
| Max leverage | 1.00 |
| Lot size | 0.00001 |
| Min qty | 0.00001 |
| Min notional | 5.00 |
| Tick size | 0.01 |
| Taker fee (bps) | 10.00 |
| Maker fee (bps) | 10.00 |
```

JSON (`vt.profiles.show.v1`): the full profile dict (`MarketProfile.to_dict()`, stable key order,
field names as in the table above, `holidays` as ISO date strings) **plus** `"source"`:

```json
{"ok": true, "schema": "vt.profiles.show.v1",
 "data": {"market_id": "binance_spot", "description": "Binance spot market, default fee tier, USDT quote",
          "currency": "USDT", "timezone": "UTC", "trading_sessions": ["00:00-24:00"],
          "weekmask": "1111111", "holidays": [], "trading_days_per_year": 365,
          "allow_short": false, "max_leverage": 1.0, "lot_size": 0.00001, "min_qty": 0.00001,
          "min_notional": 5.0, "tick_size": 0.01, "taker_fee_bps": 10.0, "maker_fee_bps": 10.0,
          "source": "builtin"}}
```

## B3. `vth profiles validate FILE`

Validates one YAML file. `validate_profile_dict` collects **all** problems before raising one
`ProfileValidationError` ([Spec 07](../../specs/07_MARKET_PROFILES.md) §3). Rules are listed above and
in Spec 07 §2.5.

Passing, Markdown:

```markdown
## Profile valid: profiles/my_exchange.yaml

No problems found.
```

Passing, JSON (`vt.profiles.validate.v1`):

```json
{"ok": true, "schema": "vt.profiles.validate.v1", "data": {"valid": true, "problems": []}}
```

Failing (exit 1, code `PROFILE_INVALID`, [01 §7](01_conventions.md#7-report-commands-check-validate-lint-proposed)).
stdout (Markdown):

```markdown
## Profile invalid: profiles/my_exchange.yaml

| Field | Message |
|---|---|
| lot_size | must be > 0, got 0 |
| trading_sessions[1] | '9am-5pm' is not HH:MM-HH:MM |
| board_lot | unknown field; did you mean 'lot_size'? |
```

stderr: `Error [PROFILE_INVALID]: profile 'my_exchange' is invalid (3 problems)`. With `--json`, stdout is

```json
{"ok": false, "schema": "vt.error.v1",
 "error": {"code": "PROFILE_INVALID", "message": "profile 'my_exchange' is invalid (3 problems)",
           "details": {"valid": false,
                       "problems": [{"field": "lot_size", "message": "must be > 0, got 0"},
                                    {"field": "trading_sessions[1]", "message": "'9am-5pm' is not HH:MM-HH:MM"},
                                    {"field": "board_lot", "message": "unknown field; did you mean 'lot_size'?"}]}}}
```

## B4. `vth profiles init`

Writes a starter YAML.

| Flag | Default | Meaning |
|---|---|---|
| `-o, --output FILE` | `<profiles-dir>/my_exchange.yaml` **[proposed default]** | Where to write. Parent directory is created. |
| `--extends ID` | none | Write a short file that extends a profile instead of the full field list. |
| `--force` | off | Overwrite an existing file **[proposed]**. |

`market_id` in the file is the output file's stem when it matches `^[a-z0-9_]+$` and differs from the
extended id, else `my_exchange` **[proposed]**. An existing file without `--force` is
`CONFIG_ERROR`. The written file must pass `vth profiles validate` (a test checks it).

Without `--extends`:

```yaml
# Market profile. Check it with: vth profiles validate <this file>
market_id: my_exchange
description: My venue
currency: USDT

timezone: UTC
trading_sessions: ["00:00-24:00"]
weekmask: "1111111"
holidays: []
trading_days_per_year: 365

allow_short: false
max_leverage: 1.0
lot_size: 0.00001
min_qty: 0.00001
min_notional: 5.0
tick_size: 0.01

taker_fee_bps: 10.0
maker_fee_bps: 10.0
```

With `--extends binance_spot`:

```yaml
# Changes on top of binance_spot. Check it with: vth profiles validate <this file>
extends: binance_spot
market_id: my_exchange
description: My venue, based on binance_spot
# taker_fee_bps: 7.5
# allow_short: true
# max_leverage: 2.0
```

Markdown: `## Created profiles/my_exchange.yaml` followed by `Next: vth profiles validate profiles/my_exchange.yaml`.
JSON (`vt.profiles.init.v1`, **[proposed schema]**): `{"file": "profiles/my_exchange.yaml", "market_id": "my_exchange", "extends": null}`.

## B5. `vth profiles calendar ID`

Lists the trading days of a profile in a date range, using `TradingCalendar`
([Spec 07](../../specs/07_MARKET_PROFILES.md) §4).

| Argument / flag | Default | Meaning |
|---|---|---|
| `ID` | required | Profile id or file path. |
| `--from DATE` | required | First date (inclusive). |
| `--to DATE` | required | Last date (inclusive). At most 3660 days after `--from`, otherwise `CONFIG_ERROR` **[proposed]**. |

There is no default range: the CLI never reads a hidden clock. A day is listed when
`is_trading_day(date)` (weekmask and holidays). `open` and `close` are `session_open(date)` and
`session_close(date)` in UTC.

Markdown (`binance_spot`, 2026-01-01 to 2026-01-03, **[proposed layout]**):

```markdown
## Calendar: binance_spot

| Field | Value |
|---|---|
| Timezone | UTC |
| Range | 2026-01-01 to 2026-01-03 |
| Trading days | 3 |

| Date | Session open | Session close |
|---|---|---|
| 2026-01-01 | 2026-01-01T00:00:00Z | 2026-01-02T00:00:00Z |
| 2026-01-02 | 2026-01-02T00:00:00Z | 2026-01-03T00:00:00Z |
| 2026-01-03 | 2026-01-03T00:00:00Z | 2026-01-04T00:00:00Z |
```

JSON (`vt.profiles.calendar.v1`, **[proposed schema]**):

```json
{"ok": true, "schema": "vt.profiles.calendar.v1",
 "data": {"market_id": "binance_spot", "timezone": "UTC", "from": "2026-01-01", "to": "2026-01-03",
          "count": 3,
          "days": [{"date": "2026-01-01", "open": "2026-01-01T00:00:00Z", "close": "2026-01-02T00:00:00Z"}]}}
```

## Examples

```bash
vth alphas list --json | jq -r '.data.items[].name'
vth alphas show sample_momentum
vth alphas new my_alpha && vth alphas lint alphas/my_alpha.py
vth profiles list
vth profiles show binance_spot --json
vth profiles init -o profiles/my_exchange.yaml --extends binance_spot
vth profiles validate profiles/my_exchange.yaml --json
vth profiles calendar binance_spot --from 2026-01-01 --to 2026-01-31
```

## Tests

`alphas`: list with a broken file (still exit 0, error reported); show for a known and an unknown
name; `new` creates a file that passes `lint` and runs in `backtest`; `lint` rejects `import os`,
`import numpy`, `open(...)` and accepts every playbook file. `profiles`: every problem is reported
at once; "did you mean" and "not supported" messages; `extends` and a cycle; `init` output validates;
calendar for a 24x7 profile and a weekday session profile (holiday, weekend, year boundary).
Each command has a Markdown golden test and a `--json` test validated against its schema.
