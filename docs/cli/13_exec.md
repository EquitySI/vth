# 13. Execution: `vth exec run`

Sources: [Spec 35](../../specs/35_EXECUTION_MODEL.md) §13 (the CLI), §11 (report and journal) and
§10 (failure semantics); [Spec 33](../../specs/33_LIVE_CONNECTORS.md) for the live guard, the caps and
the order audit. Conventions (envelope, streams, exit codes) are in
[01_conventions.md](01_conventions.md); the JSON fields are in
[07_json_schemas.md](07_json_schemas.md) §4.45.

`vth exec run` takes **one parent order** — symbol, side, total quantity, optional limit or limit cap,
window, algorithm and options — plans it into slices, persists the plan and advances it. Every child
reaches a venue only through `ConnectorService.submit`, so the halt file, `live_enabled`, the caps,
the daily caps, the lock, the idempotent client ids and the order audit apply unchanged. The command
owns no guard and no algorithm: it parses flags, derives the parent id, builds the runtime and renders
the report.

```text
vth exec run --account <connector>:<account> --symbol S --side buy|sell --qty D
             --algo market|limit|<installed> --window START/END
             [--interval 5m] [--limit-price D] [--parent-id ID]
             [--touch join|take] [--lookback-days N] [--fallback twap]
             [--param KEY=VALUE ...] [--max-quote-age-seconds 5] [--dry-run|--live] [--json]

vth exec run --account <connector>:<account> --symbol S --side buy|sell --qty D
             [--execution-profile <id>[@<version>]|none]
             [--limit-price D] [--parent-id ID] [--dry-run|--live] [--json|--ndjson]
```

The second form follows an **execution profile** ([16_exec_profiles.md](16_exec_profiles.md)), which decides the
algorithm and the times itself: section 12. Sections 1 to 11 are about a run without one.

**`--dry-run` is the default.** `--live` is the only switch that sends, and it passes straight through
to `ConnectorService.submit`: the service guard is the only guard and there is no second cap check in
the command.

## 1. Flags

| Flag | Default | Meaning |
|---|---|---|
| `--account` | required | The account, written `<connector>:<account>` (`fake:main`). |
| `--symbol` | required | The instrument, exactly as the connector lists it. |
| `--side` | required | `buy` or `sell` (case-insensitive). |
| `--qty` | required | The parent quantity as a decimal; it must be a multiple of the instrument's `step_size`. Never rounded silently. |
| `--algo` | required without an execution profile | `market` or `limit`, which are built in, or an algorithm an installed package adds (§11), such as `twap`, `vwap` and `best-bid-ask` (§1.2). A typo is `EXEC_PARAM` naming every valid algorithm, built in or installed. |
| `--window` | required without an execution profile | `START/END`, ISO 8601 UTC, whole seconds; `END` after `START`. Naive input is UTC. |
| `--interval` | none | The slice interval: `<n>s`, `<n>m`, `<n>h`, `<n>d`, or a whole number of seconds. Ignored by `market` and `limit`; required by `twap`, `vwap` and `best-bid-ask`. |
| `--limit-price` | none | The limit price of `limit`, or the cap of `best-bid-ask`, `twap` and `vwap` (never worse). On the instrument's `tick_size`. `market` takes one only on a venue without MARKET orders, and runs there as `limit` (§1.3). |
| `--parent-id` | derived | `[a-z0-9-]{1,32}`. Absent, it is `x-<sha256(canonical parent)[:12]>`, so the same command repeats the same id. |
| `--max-quote-age-seconds` | `5` | A touch older than this many seconds is stale. `--max-quote-age` is an alias. |
| `--touch` | `join` | For `best-bid-ask` of the plugin `equitysi/best-bid-ask`: `join` (passive side, GTC) or `take` (aggressive side, IOC). The same as `--param touch=`. |
| `--lookback-days` | `5` | For `vwap` of the plugin `equitysi/vwap`: prior sessions in the volume profile, 3 to 20; 1 and 2 only with `--fallback twap`. The same as `--param lookback_days=`. |
| `--fallback` | none | For `vwap` of the plugin `equitysi/vwap`: `twap` writes an explicit uniform profile instead of refusing with `EXEC_NO_PROFILE`. The same as `--param fallback=`. |
| `--execution-profile` | the one of the account | The execution profile this order follows, or `none` (§12). |
| `--param` | none | `KEY=VALUE`, repeatable: an option the algorithm declares in its `options_schema` (§1.1), such as an installed algorithm's own. |
| `--dry-run` / `--live` | dry run | The mode. A dry run never advances the clock, never sleeps and never writes a venue order. |
| `--json` | text | One `{"ok", "schema", "data"}` envelope (01 §4). |

### 1.1 `--param`

`--param KEY=VALUE` sets one option the algorithm declares, by the name and kind of its
`options_schema` (§11): an installed iceberg algorithm's `clip_qty` is `--param clip_qty=0.15`.
`--touch`, `--lookback-days` and `--fallback` are other ways to write one: `--lookback-days 7` is
`--param lookback_days=7`. They reach any algorithm that declares the option, and one that does not
declare it, such as `market`, refuses the flag.
Every `--param` is checked against the algorithm before the service is built, so a refused one plans,
writes and sends nothing:

- an item without a name and `=` is `CONFIG_ERROR`, as for the `--param` of `backtest`;
- a key the algorithm does not declare is `EXEC_PARAM` naming the key and the declared options;
- the value is read by the declared kind: an `int` as a whole number, a `decimal` as a finite
  decimal (kept as the text typed), a `str` or `enum` as its text; an empty value or one of another
  kind is `EXEC_PARAM` naming the option;
- a key given twice, in two `--param` or in `--param` and its own flag, is `EXEC_PARAM`;
- a value out of the algorithm's range is `EXEC_PARAM` from its `validate`, which runs before the
  plan row (§2).

The options are part of the parent: they go into the derived id, the plan row and the plan hash, so
another value is another parent. A run without `--param` is unchanged.

### 1.2 The algorithms

| `--algo` | From | What it does |
|---|---|---|
| `market` | built in | the whole quantity at once at the market price |
| `limit` | built in | the whole quantity at `--limit-price`, cancelled at the end of the window |
| `twap` | the plugin `equitysi/twap` | equal slices over the window |
| `vwap` | the plugin `equitysi/vwap` | slices in proportion to the volume of the last sessions |
| `best-bid-ask` | the plugin `equitysi/best-bid-ask` | equal slices at the best bid or ask |

Install a plugin in a terminal: `vth plugins install equitysi/twap`. Without it the run stops before
anything is planned or sent, dry or live, with exit code `1`:

```text
Error [EXEC_PARAM]: The algorithm 'twap' is in the plugin 'equitysi/twap'. Run: vth plugins install equitysi/twap
```

No other algorithm takes its place.

**Upgrading from a version that had the three built in.** Finish or stop the open runs first, then
upgrade and run `vth plugins install --missing`. A schedule with one of the three fails with the message
above and sends nothing until its plugin is there. A run that was stopped halfway goes on with the
plugin: the same plan, and no child twice.

The derived id uses the parent fields except the id itself, as JSON with sorted keys, money as decimal
strings, datetimes ending in `Z` and no whitespace. `--parent-id` is used as given.

### 1.3 A venue with LIMIT day orders only

Some venues take LIMIT orders that are good for the day and nothing else, such as the DNSE sandbox
(`dnse-sandbox`), which has no market data either. There every order needs a price from you:

| `--algo` | With `--limit-price` | Without it |
|---|---|---|
| `limit` | one LIMIT day order, cancelled at the end of the window | refused: it needs a price |
| `market` | runs as `limit`: one LIMIT day order at your price | refused before anything is planned |
| `twap` | one LIMIT day order per slice; what is still open is cancelled before the next slice | refused before anything is planned |
| `vwap` | as `twap`, sized by the volume of at least 3 earlier sessions in vth's own store, or evenly with `--fallback twap` | refused before anything is planned |
| `best-bid-ask` | `EXEC_NO_QUOTE`: there is no bid and no ask to follow; nothing is sent | the same |

- The refusal is `EXEC_PARAM`: `this venue takes LIMIT orders only: give --limit-price`. vth never makes up a
  price.
- vth says on stderr that it uses day orders, and that `market` runs as `limit`; the report then names `limit`.
- What a slice did not fill is not sent again and is not added to the next one, so a run may end `EXPIRED`
  with a part of the quantity.
- When the venue does not confirm that an open order was cancelled, the next slice is not sent and the run is
  `STOPPED`.

```bash
vth exec run --account dnse-sandbox:main --symbol HPG --side buy --qty 200 --algo twap --limit-price 25000 \
             --window 2026-11-24T02:15:00Z/2026-11-24T02:25:00Z --interval 5m
```

What decides is what the connector declares, so any other venue with these limits behaves the same, and a venue
that has the order types and times in force gets the orders it always got.

## 2. What one run does

1. Parses the flags, resolves the algorithm and checks every `--param` against it (§1.1). A typo or
   a refused `--param` is `EXEC_PARAM` before any service call.
2. Derives or accepts the parent id, then builds the `ParentOrder`. A bad window, quantity, limit or
   id is `CONFIG_ERROR` naming the field.
3. Reads the instrument constraints, the touch and (for `vwap`) the closed bars before
   `window.start` through the one `MarketSource`.
4. Calls the algorithm's `validate` and `plan`, then writes the **plan row** to the journal before
   any send. A rerun with the same id and content reuses the plan; a different content is
   `EXEC_PARENT_CONFLICT` and nothing is sent.
5. **Dry run:** one snapshot, every slice through `service.submit(dry_run=True)`, and no clock
   advance. The journal gets `plan` and `run_started` only. The report is `state: "PLANNED"`,
   `dry_run: true`, `would_submit` filled from the guard and `order_status: null`. The command exits
   `0`, even when the guard would skip a slice.
6. **Live run:** walks the plan with the runtime's clock and sleeper, submits each child, records every
   slice in the journal and reconciles through the service's `open_orders` and `fills`. At
   `window.end` the runtime cancels its own unfilled children (each cancel is an audited row), then
   decides the terminal state.
7. Prints the `vt.exec.run.v1` report and exits with the code of §5.

## 3. The window and the interval

- The window is `[start, end)`, aware UTC, and `end > start`. A datetime with sub-second precision is
  refused (`CONFIG_ERROR`): the plan, the journal and the report are whole seconds.
- `market` and `limit` take one slice at `window.start` and ignore `--interval`.
- `twap`, `vwap` and `best-bid-ask` use `n = floor((end - start) / interval)` slices, `n >= 1`; a
  window shorter than one interval is `EXEC_PARAM`.
- TWAP quantities are `floor_to_step(qty / n)` with the remainder on the last slice, so the slices sum
  to `qty` exactly. A slice below `min_qty` or `min_notional` is `EXEC_SLICE_TOO_SMALL`, whose
  `details.max_n` names the largest workable slice count; the runtime never lowers `n` silently.

## 4. The report (`vt.exec.run.v1`)

One document per parent. The runtime returns it; the command does not recompute a field. Field-level
types are in [07_json_schemas.md](07_json_schemas.md) §4.45.

| Field | Meaning |
|---|---|
| `schema` | `vt.exec.run.v1` |
| `parent_id`, `attempt` | The parent, and this run's attempt (a rerun increments it) |
| `state` | `PLANNED`, `RUNNING`, `DONE`, `EXPIRED` or `STOPPED` |
| `algo`, `profile` | The algorithm and its price source: `touch`, `uniform` or `volume` |
| `connector`, `account`, `symbol`, `side`, `qty` | The parent identity |
| `window` | `start`, `end`, `interval` (whole seconds or `null`) |
| `filled_qty`, `unfilled_qty` | Reconciled through the service; never an estimate |
| `reference_price` | The first snapshot's value: the touch mid, else the last closed close, as computed by the source. The service takes it only as a floor (Spec 33 D8): it values a BUY LIMIT child at its limit with no touch, and every other child from a touch it reads itself, so such a child is refused (`CONNECTOR_CONFIG`, field `valuation`, run `STOPPED`) when the venue has no usable touch. It is not an input; a `MARKET` child with no such value is `EXEC_PARAM` (`details.field: "reference_price"`) with zero sends. Every slice row carries its own |
| `halted`, `dry_run` | The stop was `CONNECTOR_HALTED`; the mode |
| `slices` | `index`, `client_order_id`, `due_at`, `qty`, `price_rule`, `price`, `reference_price`, `plan_status`, `order_status`, `filled_qty`, `duplicate`, `would_submit`, `error` |
| `totals` | `planned`, `sent`, `would_submit`, `duplicate`, `skipped`, `failed`, `not_sent` |
| `errors` | `code`, `message`, `details`, `exit_code`, and `slice` when the error names one; ordered by slice then occurrence |
| `journal` | `path` (absolute) and `plan_hash` (SHA-256 of the canonical plan) |
| `execution_profile` | `null`, or what the run followed (§12.6) |

`plan_status` is one of `planned`, `sent`, `duplicate`, `skipped`, `failed`, `not_sent`,
`would_submit`; `order_status` is a Spec 33 `OrderStatus` or `null`. Prices, quantities and weights
are decimal **strings**; a datetime ends in `Z`. No credential, header or venue response appears in
the report. In a dry run a slice whose id was used before, with nothing else against it, is
`duplicate` and no error.

## 5. Exit codes

No new exit code exists. The table of [01_conventions.md](01_conventions.md) §5 is unchanged.

| Outcome | Exit | stdout |
|---|---|---|
| A `DONE` run | `0` | `vt.exec.run.v1` |
| Every dry run, including one whose slices the guard would skip | `0` | `vt.exec.run.v1` |
| `STOPPED` by a connector/venue error or by an algorithm `Refuse` (`EXEC_NO_QUOTE`, or `EXEC_PARAM` for a `MARKET` child with no reference price) | the stop cause's own code: `1`, or `5` when retryable | `vt.exec.run.v1`, with the cause in `errors[-1]` |
| `EXPIRED` with `filled_qty < qty` | `1` | `vt.error.v1`, `error.code: "EXEC_UNFILLED"`, `error.details` = the full report |
| A refusal before the report, in validation or planning (`EXEC_PARAM` from `validate`, `EXEC_NO_PROFILE`, `EXEC_SLICE_TOO_SMALL`, `EXEC_PLUGIN`, `EXEC_PARENT_CONFLICT`) | `1` | `vt.error.v1` with that code and its `details` |
| Cancelled by the user | `4` | the usual `CANCELLED` envelope |
| An unexpected failure | `2` | `INTERNAL` |

`EXEC_UNFILLED` is **1**, not 3: a window that ends short is a completed run with a shortfall the
user changes (window, slice count or algorithm), not a failed check. Exit 3 keeps meaning "a check
failed".

A connector error that stops a live run is a **report**, not an empty failure: the command produced
the `vt.exec.run.v1` document and the exit code carries the cause. Read `errors[-1].code` and
`errors[-1].details`, and the slice rows for what was sent. This is the same convention as
`vth live run` ([12_live.md](12_live.md) §2).

## 6. Worked example: a dry market plan

The fake account needs only credentials and a cap; a dry run sends nothing.

```bash
vth connectors add fake --account main --env sandbox --fields-file -
vth connectors auth fake:main
vth connectors enable fake:main --max-order-value 100000 --caps-currency USDT
vth exec run --account fake:main --symbol BTCUSDT --side buy --qty 0.301 \
  --algo market --window 2026-01-05T09:00:00Z/2026-01-05T10:00:00Z --json
```

The window must still be open at the reading. A window that has already ended is still planned, but
the one snapshot is after `window.end`: the first unsent slice is `skipped` with reason `window-end`,
any later slices stay `not_sent` (for this plan of one slice: `totals.skipped` 1), and the dry run still
exits `0`. Use a current window to see `would_submit`.

The default is a dry run, so this exits `0` and prints (with a current window):

```json
{
  "ok": true,
  "schema": "vt.exec.run.v1",
  "data": {
    "schema": "vt.exec.run.v1",
    "parent_id": "x-…",
    "attempt": 1,
    "state": "PLANNED",
    "algo": "market",
    "profile": "uniform",
    "connector": "fake",
    "account": "main",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "qty": "0.301",
    "window": {
      "start": "2026-01-05T09:00:00Z",
      "end": "2026-01-05T10:00:00Z",
      "interval": null
    },
    "filled_qty": "0",
    "unfilled_qty": "0.301",
    "reference_price": "31000.00",
    "halted": false,
    "dry_run": true,
    "slices": [
      {
        "index": 0,
        "client_order_id": "x-…-0000",
        "due_at": "2026-01-05T09:00:00Z",
        "qty": "0.301",
        "price_rule": "market",
        "price": null,
        "reference_price": "31000.00",
        "plan_status": "would_submit",
        "order_status": null,
        "filled_qty": "0",
        "duplicate": false,
        "would_submit": true,
        "error": null
      }
    ],
    "totals": {
      "planned": 1,
      "sent": 0,
      "would_submit": 1,
      "duplicate": 0,
      "skipped": 0,
      "failed": 0,
      "not_sent": 0
    },
    "errors": [],
    "journal": {
      "path": "/home/me/vt/connectors/fake-main.exec.jsonl",
      "plan_hash": "…64 hex…"
    }
  }
}
```

`plan_status: "would_submit"` says the service guard would accept the slice; the audit row the service
wrote has `dry_run: true` and `sent: false`, and the fake's order book is empty.

With the plugin `equitysi/twap` installed, `--algo twap --interval 30m` splits the same quantity over the
same window into two slices: `0.150` at 09:00 and `0.151` at 09:30.

## 7. Worked example: a live limit

Add `--live`; nothing else changes.

```bash
vth exec run --account fake:main --symbol BTCUSDT --side buy --qty 0.01 --algo limit \
  --limit-price 31000 --window 2026-01-05T09:00:00Z/2026-01-05T09:30:00Z --live --json
```

The fake accepts the GTC limit and leaves it resting (`order_status: "NEW"`). At the window end the
runtime cancels its own child through `ConnectorService.cancel`, which is audited like a submit, and
the slot cannot be filled; the run is `EXPIRED`:

```
$ echo $?
1
# the --json document is vt.error.v1
# error.code    EXEC_UNFILLED
# error.details the full vt.exec.run.v1 report:
#   state        EXPIRED
#   slices[0]    plan_status "sent", order_status "CANCELED", price "31000", filled_qty "0"
#   totals       sent 1, not_sent 0
#   errors[0]    EXEC_UNFILLED
```

The audit file `$VT_HOME/connectors/fake-main.orders.jsonl` holds two rows for the run, `submit` then
`cancel`, both `sent: true` and `dry_run: false`. A live send without the account's cap never reaches
the venue: the service refuses with `CONNECTOR_CONFIG` (details `field: "max_order_value"`), the
report is `STOPPED` with that error, one audit row has `sent: false`, and the command exits `1`.

## 8. The touch source per connector and half

An installed algorithm that declares `needs_touch`, such as `best-bid-ask` of the plugin
`equitysi/best-bid-ask`, needs a venue touch; `market` and `limit` do not declare it. The touch comes
from the **half serving the account's environment**: a connector declares one with `Capabilities.supports_quote`, and the command reads it
through `ConnectorService.quote`; the report's `profile` is `touch`. The command's help names the
rule, and every such run names the environment that answered in its warning.

The table of connectors, their touch endpoints and their `supports_quote` per half is in
[11_connectors.md](11_connectors.md) §6, so a new venue is added in one place.

A half whose `supports_quote` is false is never asked: the run refuses with `EXEC_NO_QUOTE`
(`details.reason: "unsupported"`), `STOPPED`, exit `1`, and nothing is submitted. A declared touch
that answers `None` for the symbol is `missing`, a touch older than `--max-quote-age-seconds` is
`stale`, and an inverted or non-positive touch is `inverted`. None of these falls back to a market
order or a last-trade price.

## 9. The journal

The runtime appends one JSONL file per account: `$VT_HOME/connectors/<stem>.exec.jsonl`
(created `0600`), with the account's stem of Spec 33 section 5.6: `fake-main.exec.jsonl` for
`fake:main`, `fake-%44esk%2D1.exec.jsonl` for `fake:Desk-1`. The report's `journal.path` is this absolute path and `journal.plan_hash` is the
plan's content hash. The plan row is written **before** the first send; the later rows are
`run_started`, `slice_due`, `slice_priced`, `slice_sent`, `slice_skipped`, `slice_failed`,
`slice_duplicate`, `cancel_sent`, `run_done`, `run_expired` and `run_stopped`. `slice_priced` holds a
child as it was priced (`qty`, `price`, `order_type`, `tif`) and is written before the child is handed
to the service; it does not say that the child was sent. A rerun reuses a plan with the same
`parent_id` and hash and repeats each priced child exactly as its row has it. The service answers
`duplicate: true` for each repeated child id, or `ORDER_UNKNOWN`, which stops the run, when that
child's first send has no recorded answer (reconcile
at the venue first; Spec 33 section 5.6); a different hash is `EXEC_PARENT_CONFLICT` with zero
sends. A truncated or unreadable plan row is the same error with `details.reason: "plan_unreadable"`.

The journal is internal. It is not a CLI schema; use the report.

## 10. Surfaces

`vth exec run` is gateway-enabled (it appears in the desktop allow-list) like
`vth connectors submit`: a client can plan a dry run or ask the service to send. The service, not the
transport, decides: `--live` still needs the account's cap and passes every guard. A run that needs a
terminal-only prompt does not exist here; the command never prompts.

The report is also the input to the next step: a `parent_id` and attempt from a dry run can be rerun
with `--live` unchanged, and the slice ids repeat, so the venue answers a duplicate instead of placing
a second order.

## 11. External algorithms

An installed package adds algorithms through the entry point group `vector_trading.execution`
([Spec 35](../../specs/35_EXECUTION_MODEL.md) §12). The value is an `ExecutionAlgo` instance, a
class (created with no arguments) or a zero-argument callable returning those or a list of them:

```toml
[project.entry-points."vector_trading.execution"]
my-algos = "my_algos:algorithms"
```

`--algo <name>` looks for a built-in first, so a run of `market` or `limit` never imports a package. Any other name loads the installed packages, each on its own, and
checks each one before anything is planned:

- before the package's code runs, `lint_algo` reads every `.py` file of the entry point's top-level
  module or package; after loading, it also reads the file that defines each algorithm's class;
- `name` matches `[a-z0-9-]+` and is not a built-in name. Only `equitysi.twap`, `equitysi.vwap` and
  `equitysi.best-bid-ask` may declare the name that they are called after;
- `version` is a non-empty string and `contract_revision` is `1` or `2`; an algorithm of revision 2 also
  has `next_step`, which a run by an execution profile calls (§12);
- `options_schema` maps `[a-z0-9_]+` keys to `int`, `decimal`, `str` or `enum`, and `validate`,
  `plan` and `decide` are callable;
- `needs_touch`, when it is there, is `True` or `False`. An algorithm that plans a touch price must declare
  `True`; the run then follows §8 like `best-bid-ask`. Without it such a plan is `EXEC_PLUGIN` before the
  plan row.

`lint_algo` refuses an import of `vector_trading.connectors`, `httpx`, `socket`, `time` or `random`
or of a submodule (a from-import is checked as its joined target, a relative one from the package
it sits in, and a constant `__import__` or `importlib.import_module` too), and any use of an
attribute named `now`, `utcnow` or `today`.

An editable install (`pip install -e`) of an execution package is refused, because its install record
lists no source files, so there is nothing to check. Install the package without editable mode:
`pip install <folder>`.

Any failure, including an import error or an exception raised while loading, is `EXEC_PLUGIN`
(exit `1`) with `details` `package`, `algo` (when known) and `reason`. The message names the package
and the exception class or the offending `file:line`; it never carries a traceback or the
exception's own text.

A broken package stops only a run of a name it claims: the name of its entry point, and each algorithm
name that it declared before it failed. Built-in runs and the algorithms of every other package go on. Two
more cases are `EXEC_PLUGIN`:

- a name that two packages declare: it runs from neither, and the message names both. Uninstall one;
- a name that nobody has, while a package is broken: it may be the one you meant. With no broken package
  it is `EXEC_PARAM` and lists the names you can use. For `twap`, `vwap` and `best-bid-ask` only their own
  plugin can be the one you meant, so another broken package leaves the message of §1.2.

`vth plugins list` shows which package is broken and why.

During the run the runtime holds the package to its plan: a plan that is not a tuple of `Slice`,
does not sum to `qty` or leaves the window, a decision that is not `Send`, `Wait`, `Finish` or
`Refuse`, or a child whose index, quantity, order type or price departs from the plan (or is worse
than the parent's limit) is `EXEC_PLUGIN` before that child reaches the service. Every child still
goes through `ConnectorService.submit`, so the dry-run default, `--live`, the caps, the halt file and
the deterministic client ids apply to an installed algorithm exactly as to a built-in. An option the
algorithm declares reaches it through `--param KEY=VALUE` (§1.1).

**`lint_algo` is a review gate, not a sandbox.** An installed package runs in the same process as
the command: a dynamic import with a computed name, `getattr`, `exec` or a C extension gets past it,
and so does any module the algorithm imports from outside its own package. Install only packages
you have reviewed.

## 12. A run by an execution profile

Sources: [Spec 44](../../specs/44_EXECUTION_PROFILES.md) sections 12 and 13.

```bash
vth exec run --account binance-demo:main --symbol BTCUSDT --side buy --qty 0.5 \
             --execution-profile local/careful@1.0.0            # a dry run: the schedule and what refuses it
vth exec run --account binance-demo:main --symbol BTCUSDT --side buy --qty 0.5 \
             --execution-profile local/careful@1.0.0 --live     # works the order to its end
```

### 12.1 Which one counts

The profile of the order (`--execution-profile`) counts, else the one a person picked for the account with
`vth exec profiles use` ([16_exec_profiles.md](16_exec_profiles.md) section 5), else none. `--execution-profile none` is a
choice too: the order then follows none, whatever the account follows. Two profiles are never mixed.

**A chosen profile is never passed over.** One that is missing or was changed refuses the order, and no other one takes its
place. While one is in force, `--algo`, `--window`, `--interval`, `--param`, `--touch`, `--lookback-days`, `--fallback` and
`--max-quote-age-seconds` are `EXEC_PARAM`: leave them out, or give `--execution-profile none`.

### 12.2 What refuses the order

All of it is checked before anything is written or sent. Exit code `1`.

| Code | When |
|---|---|
| `EXEC_PROFILE_MISSING` | the profile or the version is not on this computer; the text names the command that gets it |
| `EXEC_PROFILE_INVALID` | the file is incomplete, contradicts itself or was changed, or is not the one that was picked |
| `EXEC_PROFILE_ALGO` | the algorithm is not installed, has another major version, follows no execution profile (as `market` and `limit`), or refuses its options |
| `EXEC_RULE_TIME` | the hours are over for this trading day, or no trading time is left |
| `EXEC_RULE_SLICE` | the largest slice is below the smallest order of the venue |
| `EXEC_RULE_VOLUME` | the profile limits the share of the volume, and no 1-minute bars of the symbol are kept here; the text has the `vth data follow` command |
| `EXEC_RULE_DATA` | the venue gives no quote of the symbol, or none that is new enough |

The venue must take `LIMIT` orders that rest; one that takes none is `EXEC_PARAM`.

### 12.3 While it runs

The command stays until the run is over. It looks at the quote, its own orders and the new fills every tenth of the pace, at
least every 15 s and at most every 2 s, and at each second that the rules name. Every order is a `LIMIT` order, is
checked against every hard rule once more and goes through `ConnectorService.submit`: the demo check, the caps and Halt are
as for every order, and the profile can only make them tighter.

| What happens | What the run does |
|---|---|
| a hard rule allows nothing now, such as in a break | it waits |
| a cap of the account refuses | it waits for the next slice |
| the venue rejects an order | it takes its open orders back and is `STOPPED` with the code of the venue |
| a send or a cancel has no answer | it only reads until the answer is known, at most 90 s; then it is `STOPPED` and `unknown_qty` says how much may still fill |
| the venue answers an order as filled | all of it counts as filled, also while the venue's list of fills does not show it yet |
| `vth connectors halt` | it writes nothing any more, no cancel either, and is `STOPPED`. Its open order stays at the venue |
| Ctrl-C, or a terminate signal | it takes its open orders back, waits for their results and is `STOPPED`, exit code `4` |
| the process dies | see 12.5 |

The run takes it that the venue lists a fill before the order leaves the open orders. A venue that does not can make it count a
canceled or expired order with less than it filled, and send that part again.

### 12.4 The three ends

`timing.at_end` of the profile says what happens to a rest. In all three no order of the run is left open at the venue.

| `at_end` | The end |
|---|---|
| `last-order` | `last_order_before` the latest end the open order is taken back, its result is read, and one order that crosses goes out for the rest, inside every hard rule. What is still left is `EXPIRED` |
| `cancel` | the open order is taken back; a rest is `EXPIRED` with `EXEC_UNFILLED`, exit code `1` |
| `leave` | the same, and the rest is accepted: `DONE` with `rest_qty`, exit code `0` |

### 12.5 After a crash

Give the same command again with the same `--parent-id`. It first settles what the run had open, then goes on while trading
time is left. Without `--parent-id` the command goes on with the newest run of the same order and profile that has not
ended; the id is in the report.

**Without `--parent-id` one command at a time works an order.** While one works it, the same command given again, with the
version of the profile named or not, sends nothing: `EXEC_PARENT_CONFLICT`. It sends nothing either while a command with a
`--parent-id` of its own starts the order, until that one has written its run down. It also never goes on with a run that
has ended: it sends nothing when that run ends before the command can take it, or when a run of this order that began in
this same second has ended already. Read the result of that run first: a new command sends the order once more. A process
that is killed holds nothing. To send one order twice side by side, give the second command a `--parent-id` of its own.
Commands with ids of their own do not turn each other away. Other orders run side by side.

**An unfinished run of an earlier day is ended first.** Its latest end is over, so the command takes its open order back, reads
the results, sends nothing new and reports that run: `EXPIRED` with what it filled, or `DONE`. The new order then takes the
command once more. A new `--parent-id` starts it at once, but leaves the old run unfinished and its order at the venue.

**A run keeps what it started with.** The profile with its version and its content, the version of the algorithm, the time
and the price of the decision come from the first journal row, also when a newer version was installed since.

* `EXEC_PARENT_CONFLICT`: the `--parent-id` belongs to another order, another profile or a run without one, or another
  process works that run now. Without `--parent-id`: another process works or starts this order, or the run of it has ended.
  Nothing is sent.
* The profile was removed or changed, or the algorithm is gone or has another version: the run takes its open orders back,
  reads their results, sends nothing new and is `STOPPED` with the code of 12.2.

### 12.6 The report and the dry run

`execution_profile` of the report has the `id`, the `version`, the `sha256`, `from` (`order`, `strategy` or `account`; no
strategy can choose one yet), the `rules` with their kind, the time of the decision, the unit of a price, the latest end and the
time of the last order, `rest_qty` and `unknown_qty`. Each of `slices` is one order as it went out. The fields are in
[07_json_schemas.md](07_json_schemas.md) §4.45.

**A dry run** waits for nothing, sends nothing and writes no row in the execution journal. Its `slices` are an even pace from
now on when every slice fills at once; an algorithm may shape them in another way. `errors` has everything that would refuse
the order now: the rules of 12.2 and, as `EXEC_WOULD_REFUSE`, each check of the service on the first order. It exits `0`, except
when the profile, its algorithm or the order itself cannot be used at all.

It also compares the plan with the daily caps of the account, for each UTC day:

* `orders_per_day`: `planned` (one order for each slice), `sent` (counted so far), `cap` and `fits`; `null` without
  `max_orders_per_day`.
* `value_per_day`: the same for the value at the price of the decision, against `max_notional_per_day`, in the currency of the caps.

```text
On 2026-07-01 (UTC) the plan is 10 orders, 4 were sent, and the account allows 12 orders per day. The run waits at the cap and can end with a rest.
```

That refuses nothing. An order that is taken back and sent again, and the last order, count too, so a run can need more than
`planned`.

### 12.7 Progress

With `--ndjson` the command prints one row for each change and the report as the last row:

```json
{"event": "exec", "change": "sent", "at": "2026-07-01T09:00:00Z", "parent_id": "x-5d0c7f21a9be", "attempt": 1, "client_order_id": "x-5d0c7f21a9be-0000", "...": "..."}
```

`change` is `started`, `sent`, `not_sent`, `filled`, `taken_back`, `settled`, `waits` (with the `code` and the `rule`), `done`,
`expired` or `stopped`.

### 12.8 What follows none

`vth connectors submit`, the order ticket and an order of an agent stay single orders with the price that was typed. When the
account follows an execution profile, their dry run says so in the check `execution_profile`. A live session and
`vth live run` do follow it: they work the order of each bar by the profile in force ([12](12_live.md) section 4a,
[15](15_live_session.md) section 2.1). To limit every order of an account, set its caps.
