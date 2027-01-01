# Spec 35: The Execution Model

| | |
|---|---|
| **Status** | Ready. Amends D12 of [Spec 33](33_LIVE_CONNECTORS.md). A change needs a CCR (section 13). |
| **Milestone** | M6 |
| **Code** | `vector_trading/services/execution/` (`models.py`, `runtime.py`, `journal.py`, `discovery.py`, `plugins.py`, `testing.py`, `algos/`), `vector_trading/cli/commands/exec.py`; for a run by an execution profile see [Spec 44](44_EXECUTION_PROFILES.md) |
| **Amends** | [Spec 33](33_LIVE_CONNECTORS.md) D12, [Spec 15](15_PAPER_TRADING.md) sections 7 and 10 (CCR-35-1), [Spec 19](19_CODING_RULES.md) section 3 and [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 7 (CCR-35-2) |
| **Related** | [Spec 33](33_LIVE_CONNECTORS.md) sections 3 to 9, [Spec 06](06_CAUSALITY_AND_PARITY.md) section 5, [Spec 15](15_PAPER_TRADING.md) sections 4.3 and 7, [Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) (bars), [CLI conventions](../docs/cli/01_conventions.md) section 5 |

---

## 1. Vocabulary

These are the only terms this spec adds; every later section uses them and defines no other.

| Term | Meaning |
|---|---|
| **parent** | one `ParentOrder`: symbol, side, total quantity, optional limit or limit cap, window, algo, options. The unit `vth exec run` takes and the report describes. |
| **child** | the `OrderRequest` derived from one slice; the only thing the connector service sees. |
| **slice** | one planned piece of a parent: index, due time, quantity, price rule, weight. The set of slices is persisted before the first send. |
| **window** | `[start, end)` plus an **optional** slice `interval`; aware UTC, `end > start`; when present, a positive whole number of seconds. |
| **snapshot** | the immutable input of one decision: the clock reading, the instrument constraints, the touch or `None`, the closed bars strictly before that reading, and `reference_price`. |
| **touch** | the `Quote` of a symbol: bid, ask, bid size, ask size, `at`. |
| **journal** | the append-only JSONL file of one account under `<home>/connectors/`; rows of kind `plan`, `run_started`, `slice_*`, `run_*`. |
| **plan row** | the journal's `plan` row: the persisted slice list and its content hash; a rerun reuses it. |
| **report** | the `vt.exec.run.v1` document one parent returns. |
| **profile** (the field) | the shape of the slices of one run in the report and the plan row: `touch`, `uniform` or `volume`. It is not an **execution profile**, the file that says how an order is worked ([Spec 44](44_EXECUTION_PROFILES.md)). A run by an execution profile always says `uniform`. |

## 2. Decision D14

| ID | Decision |
|---|---|
| D14 | **An executor schedules; the service guards.** A parent order is advanced by a runtime that owns the clock, the sleeper and the connector service; an algorithm is a pure `decide(snapshot, state)` that owns no connector, no service, no clock and no I/O. Every child reaches a venue only through `ConnectorService.submit`, so D8 (halt, `live_enabled`, caps, daily caps, lock, audit row), D9 (idempotent ids, attribution) and D10 (normalized constraints) apply unchanged. |

No algorithm holds a connector or the service; a half of the money path is not duplicated. The runtime
is the only object in this package with a service handle, a clock and a sleeper, and it never builds a
connector, opens a transport or reads a credential. `vth live run` (D12) stays and becomes one executor
among several (C24, section 13).

## 3. Models

All models are frozen dataclasses in `services/execution/models.py`, with `to_dict()`.

```python
Window(start, end, interval=None)  # [start, end); optional interval, positive whole seconds
ParentOrder(parent_id, account, symbol, side, qty, limit_price, window, algo, options)
Slice(index, due_at, qty, price_rule, price, weight)
Child(index, qty, price, order_type, tif)
ChildState(index, client_order_id, qty, price, status, filled_qty)
ParentState(parent, attempt, children, filled_qty, remaining_qty, next_index)
Snapshot(at, constraints, quote, history, reference_price)
Decision = Send(child) | Wait(until) | Finish(reason) | Refuse(code, message)
```

- `Decimal` everywhere money, price, quantity and weight appear; a `float` at construction is
  `TypeError` (D5). `to_dict()` writes money as decimal strings and datetimes as `YYYY-MM-DDTHH:MM:SSZ`.
- `Window`: aware UTC; `end > start`; the optional `interval` is a positive whole number of seconds
  when present. `market` and `limit` ignore it. An algorithm on the grid, such as `twap`, `vwap` and
  `best-bid-ask` of their plugins, requires it and names `--interval` when it is absent. The numbers of
  slices are computed in section 8.
- `ParentOrder.account` is the `--account` target `<connector>:<account>`; `parent_id` is required by
  the model and derived by the CLI when absent (section 7). `limit_price` is `None` or a `Decimal` on
  the instrument's tick. `options` is a JSON-native mapping validated against the algorithm's
  `options_schema`; an unknown key, a wrong type or an out-of-range value is `EXEC_PARAM` naming the
  option.
- `Slice.price_rule` is one of `market`, `limit`, `touch-join`, `touch-take`, `touch-clamped`;
  `Slice.price` is the fixed limit (`limit` and the parent cap) and `None` for the market and touch
  rules, where the price is resolved at send time. `Slice.weight` is the VWAP weight as a `Decimal`, or
  `None` for the other algorithms.
- `Child` is what becomes an `OrderRequest`: a resolved price (`None` for `MARKET`), an `OrderType` and
  a `TimeInForce`. `ChildState.status` is a Spec 33 `OrderStatus`; `filled_qty` is the service's
  reconciled value, never an estimate.
- `Snapshot.history` is a tuple of `(at, close, volume)` tuples of `Decimal`, strictly ordered and
  strictly before `Snapshot.at`; a gap is allowed (VWAP handles buckets), a future or out-of-order bar
  is refused by the source before the algorithm sees it. `Snapshot.quote` is `None` or a `Quote` (C20,
  section 9).
- `Decision` is a closed union of exactly four values. A `Send` names the next unsent slice; a `Wait`
  carries a future instant; a `Finish` carries a reason; a `Refuse` carries an `EXEC_*` code and a
  message. No fifth value exists, and no decision carries a connector handle.

## 4. `ExecutionAlgo`

```python
class ExecutionAlgo(Protocol):
    name: str                                # [a-z0-9-]+; whose a built-in name is: section 12
    version: str
    options_schema: Mapping[str, str]        # option -> int | decimal | str | enum
    contract_revision: int
    def validate(self, parent: ParentOrder, constraints: Constraints) -> None: ...
    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]: ...
    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision: ...
```

- **Pure.** `validate`, `plan` and `decide` are synchronous, do no I/O, call no `datetime.now` and no
  `random`, and hold no connector, service, clock or sleeper in scope. The same `(parent, constraints)`
  produces the same plan — same slices, same order, same `Decimal` values — and the same
  `(snapshot, state)` produces the same decision.
- `validate` raises `EXEC_PARAM` naming the field. It checks the parent's own arithmetic: `qty` on
  `step_size`, `limit_price` on `tick_size`, the window, the interval and every option. It is called
  once, before the plan row.
- `plan` returns the whole parent up front. The runtime persists it (section 11) and then walks it with
  `decide`. A plan whose quantities do not sum to `qty` exactly, or whose slice times leave the window,
  is `EXEC_PARAM` naming the algorithm; for an external algorithm it is `EXEC_PLUGIN` (section 12).
- `decide` is total over the states the runtime can present and returns exactly one `Decision`. A
  `Wait(until)` with `until <= snapshot.at` is `EXEC_PARAM`: a decision that cannot progress is refused,
  never spun on.
- `Send` must name the next unsent slice with the planned quantity and price rule. A deviation is
  `EXEC_PLUGIN` naming the algorithm, refused before any submit. A built-in deviates only when the
  venue changes the instrument's step during the window, because it works out the next slice from the
  constraints of the new reading. From the first decision that differs nothing more is sent, and the run
  ends in one of three ways: `EXEC_PLUGIN` when the slice differs and is above 0, a `run_stopped` row
  when the new step is larger than the slice, and its normal end when the slice is unchanged.
- `Finish` ends the sending phase. The runtime reconciles and decides the terminal state (section 6);
  `Finish` is not itself `DONE`.

The protocol has one required planner (`plan`) and one optional history-aware planner
(`plan_with_history`) for algorithms whose slices depend on prior-session volume. The runtime uses the
latter when it is declared and the source supplied history, and falls back to `plan` otherwise.

One more field is optional: `needs_touch`, `True` or `False`, and absent means `False`. An algorithm
that prices from the touch declares `needs_touch = True`, as `best-bid-ask` of its plugin does; the runtime asks the
algorithm and compares no name. With it, no child is decided without a usable touch that is young enough
(section 9), and the report's `profile` is `touch`. Without it, a plan with a `TOUCH_JOIN`, `TOUCH_TAKE` or
`TOUCH_CLAMPED` slice is refused before the plan row: `EXEC_PLUGIN` for an installed algorithm,
`EXEC_PARAM` naming `needs_touch` for a built-in. The field is no member of the protocol class, so an
algorithm without it keeps the type, and the revision stays 1.

An algorithm needs nothing private of the core. `vector_trading.services.execution` exports the models,
`Constraints` and `Side`, and the helpers of the built-ins and of the three official plugins (section 8): `parse_options`, `check_parent`, `grid`,
`standard_slices`, `uniform_weights`, `vwap_slices`, `slice_too_small` and `resolve_standard`.

**Contract revision 2** adds one pure method for a run by an execution profile ([Spec 44](44_EXECUTION_PROFILES.md) section 11)
and keeps the three of revision 1:

```python
class SteppingAlgo(ExecutionAlgo, Protocol):
    def next_step(self, view: StepView) -> Step: ...      # Place | TakeBack | Wait | Finish
```

- `EXEC_CONTRACT_REVISION` stays 1 and `EXEC_MAX_CONTRACT_REVISION` is 2. A class that takes its revision from the
  first name goes on being one of revision 1; a class with `next_step` writes the number 2.
- `next_step` gives exactly one step for every view and never raises. `follow(view)` is the whole answer for an even
  pace; `StepView`, `OpenOrder`, `Place`, `TakeBack`, `Step` and `follow` are exported with the other models.
- Without an execution profile an algorithm of revision 2 is planned and decided as one of revision 1: nothing calls
  `next_step`, and the plan, the decisions, the journal and the report are the same.
- A run by an execution profile ([Spec 44](44_EXECUTION_PROFILES.md) section 13) calls `validate` and `next_step` only. The
  runtime of section 5 and the state machine of section 6 are those of a run without one.

## 5. Runtime

```python
ExecutionRuntime(service, source, clock, sleep_until, home, *, notify=...)
async def run(parent: ParentOrder, *, dry_run: bool = True) -> dict[str, Any]
```

- It is the only code with a clock, a sleeper and the service. It does not import
  `vector_trading.connectors.base`, `.fake` or any venue module; the service is the only door to a
  venue, and a grep test forbids the imports.
- `clock` is the same callable the service gets, so the journal, the report and the service's own
  `created_at` agree. One reading per step.
- `sleep_until` is `async (datetime) -> None`. Production uses `asyncio.sleep`; tests advance a
  `FakeClock` and never sleep.
- `MarketSource.snapshot(target, symbol, at) -> Snapshot` is a protocol. The core source reads the
  constraints of the one instrument from `service.instrument(target, symbol)`, for every venue, through the
  one derivation helper that `services/live.py` also uses, so a venue without a list of its instruments
  works too. An unknown symbol is `EXEC_PARAM` naming `symbol`. It reads the touch through `service.quote(target, symbol, at=at)` (C21), and closed bars
  through `services/ohlcv.bars`. Bars become `Decimal(repr(x))` at that boundary and nowhere else; no
  float reaches a model.
- A source that returns a future or out-of-order bar, a non-`Decimal` money field or a `Quote`
  after `at` is refused before the algorithm sees it (`EXEC_PARAM`, zero sends), never reordered
  silently.
- `notify` is `(str) -> None` and gets a line for the person when something runs otherwise than asked
  (section 8.1); the command writes it to stderr. By default nobody hears it.
- `home` is the same `Settings.home` (`VT_HOME`) the service uses; the journal lives under it
  (section 11).
- **Test with no venue:** `execution/testing.py` ships `ScriptedSource`, `FakeClock` and
  `run_algo(algo, parent, snapshots) -> list[Decision]`. Every algorithm has a table-driven test on it.
  No network, no `sleep`.
- **Dry run** never advances the clock: one snapshot, the full plan, and each slice goes through
  `service.submit(dry_run=True)` so the guard verdict (`would_submit`) is in the report. The report has
  the same shape as a live run.
- The runtime's step loop is the only place that reads the clock, sleeps, calls `plan`/`decide`, writes
  the journal and calls `service.submit`/`service.cancel`; an algorithm cannot reach any of them.

## 6. Parent state machine

```
PLANNED ──▶ RUNNING ──▶ DONE
                │        EXPIRED
                └──────▶ STOPPED
```

| State | Meaning | Leaves when |
|---|---|---|
| `PLANNED` | `validate` passed and the plan row is durable; nothing sent. A dry run ends here. | the first child is attempted |
| `RUNNING` | at least one child was attempted: sent, duplicate, refused or failed. | a terminal condition |
| `DONE` | after the final reconcile `filled_qty == qty` and nothing rests. Exit 0. | never |
| `EXPIRED` | the window ended, or the algorithm finished, with `filled_qty < qty`; open children were cancelled first, then reconciled through `open_orders` and `fills`. Exit 1 with `EXEC_UNFILLED`. | never |
| `STOPPED` | a venue error, a halt, a no-touch refusal or a duplicate with different content. No further write of any kind. Exit is the error's own code. | never |

- Terminal states are never left. A rerun of the same parent id is a new `attempt`: it starts at
  `PLANNED`, reuses the persisted plan, reconciles through `open_orders` and `fills` before its first
  decision and repeats the sent ids, so D9 answers `duplicate: true` instead of a second order.
- **A rerun repeats what was priced.** The journal holds each child as it was priced before it is
  handed over (`slice_priced`, section 11). A rerun hands over exactly that content, whatever the
  touch says now, so the service answers `duplicate: true` or sends it once. A child without that row
  was never handed over and is priced new. A journal from before this row has none: a planned price is
  the same again, a price from the touch is not, and the run stops with `ORDER_DUPLICATE` (section 10).
- **The children are the parent's, not the attempt's.** The reconciles, the report and the cancels at
  the window end cover every child of the plan, whichever attempt sent it. A rerun of a parent whose
  fills already equal `qty`, with nothing resting, is `DONE` at once and sends nothing, also after the
  window.
- `halted: true` in the report means the stop was `CONNECTOR_HALTED`; it is the one stop that also
  forbids cancels (a cancel is a venue write).
- A child is handed to the connector service only while the clock, read again directly before the
  submit, is before the window end; a child held back by this reading is `not_sent`, and the run goes
  on to `EXPIRED`.
- `EXPIRED` cancels only the parent's own unfilled children, through `service.cancel`; those cancels
  are audited. After it none of them rests, but for a halt, which forbids the cancels: then they are
  listed. A `STOPPED` run cancels nothing and lists the resting children.
- From the window end on, a missing touch or a `Refuse` of the algorithm no longer stops the run: there
  is no child left to price, only orders to cancel, so it goes on to `EXPIRED`.
- A dry run reports `state: "PLANNED"` and exits 0 even when a slice would be refused; the refusal is a
  `skipped` slice in the report, not a failure of the command.

## 7. Child ids, `OrderRequest` and the plan

- `parent_id` matches `[a-z0-9-]{1,32}`. Given, it is used as is; absent, it is
  `x-<sha256 of the canonical parent, first 12 hex>`, so the same command repeats the same id. The
  canonical parent is the `ParentOrder` fields except `parent_id`, as JSON with sorted keys, money as
  decimal strings, datetimes ending in `Z` and no whitespace.
- A child id is `<parent_id>-<index:04d>` with `index` from 0. The venue-side mapping of ids stays the
  venue's job (D9, `venue_client_order_id`).
- `qty` must be a multiple of `step_size`; otherwise `EXEC_PARAM` naming `qty`, the step and the nearest
  lower and upper multiples. A parent is never rounded silently.
- **Plan row.** The first run writes it before any send (fields in section 11). A rerun with the same id
  and the same `content_hash` reuses it: ids and contents repeat and the service answers
  `duplicate: true`. A different hash is `EXEC_PARENT_CONFLICT`, nothing sent.
- **Child to `OrderRequest`:**

  ```python
  OrderRequest(
      client_order_id=child_id, symbol=parent.symbol, side=parent.side,
      type=child.order_type, qty=child.qty, limit_price=child.price,
      tif=child.tif, reduce_only=False, note=f"exec:{parent.parent_id}",
  )
  service.submit(parent.account, request, dry_run=dry_run,
                 reference_price=snapshot.reference_price)
  ```

  `limit_price` is set exactly when the type is `LIMIT`.
- **`reference_price`.** It is the snapshot's touch mid when a valid touch exists, else the last
  closed bar's close. The runtime passes exactly that `Decimal` to `service.submit` and records it per
  child in the report and the journal; the report never recomputes it. For the service it is a
  **floor** only ([Spec 33](33_LIVE_CONNECTORS.md) D8, CCR-33-3): the guard values every child at its
  own trusted price (a BUY LIMIT at its limit, a SELL LIMIT at `max(limit, bid)`, a `MARKET` child at
  `max(ask or bid, reference_price)`) from a touch it reads itself, and a `LIMIT` child's value ignores
  it. The cap decision is recomputed from the service row's `risk.price`, `risk.price_source` and
  `risk.quote`, not from `reference_price`.
- **Parent limit.** `market` with a `limit_price` is `EXEC_PARAM`. For `twap` and `vwap` of their plugins, a child is
  `LIMIT@limit_price IOC` when the parent has a limit (the cap, never worse) and `MARKET/DAY` when it has
  none. For `best-bid-ask`, the touch price is clamped to the parent limit — never above it for a buy,
  never below for a sell — and the slice records `price_rule: "touch-clamped"`.
- The `note` is the one field that carries the parent id (`exec:<parent_id>`); it is sanitized like any
  venue string when it comes back (D7).
- **The hash does not say where an algorithm comes from.** It has the name, the options and the slices, not
  the package. So a run that began with an algorithm of the core goes on with the plugin of the same name:
  the same plan, the same child ids, no child twice.

## 8. Algorithms

Two built-ins live in `algos/`, one small class each, registered by name: `market` and `limit`. Every other
algorithm is an installed package (section 12). `twap`, `vwap` and `best-bid-ask` are in the official plugins
`equitysi/twap`, `equitysi/vwap` and `equitysi/best-bid-ask`; their rows and rules below are what these
plugins do with the helpers of `algos/common.py`, which stay in the core. Each algorithm has `validate`,
`plan`, `decide` and a table-driven test on `run_algo`.

| Name | From | Slices | Price rule | TIF |
|---|---|---|---|---|
| `market` | the core | 1, due at `window.start` | `MARKET` | `DAY` |
| `limit` | the core | 1, due at `window.start` | `LIMIT@limit_price` (required) | `GTC`; the runtime cancels it at window end |
| `best-bid-ask` | `equitysi/best-bid-ask` | the TWAP grid | `join` (default): buy `LIMIT@bid`, sell `LIMIT@ask`; `take`: buy `LIMIT@ask`, sell `LIMIT@bid` | `GTC` for join, `IOC` for take |
| `twap` | `equitysi/twap` | `n = floor((end - start) / interval)`, `n >= 1`; slice `i` due at `start + i * interval` | `MARKET/DAY`, or `LIMIT@limit_price IOC` with a parent limit | per price rule |
| `vwap` | `equitysi/vwap` | the same grid | weights from the volume profile; `MARKET/DAY`, or `LIMIT@limit_price IOC` | per price rule |

- **TWAP quantity.** `q = floor_to_step(qty / n)` with `ROUND_DOWN` on `step_size`; the remainder goes
  on the last slice, so the sum equals `qty` exactly. `q < min_qty`, or `q * reference_price <
  min_notional`, is `EXEC_SLICE_TOO_SMALL` naming the largest workable `n`; the runtime never reduces
  `n` silently. This is the planner's own check; the service checks each child's `min_notional`
  again at its trusted price ([Spec 33](33_LIVE_CONNECTORS.md) D8), which is never below
  `reference_price` for a `MARKET` child.
- **VWAP profile.** `w_i` is the mean volume of bucket `i` over `lookback_days` prior sessions (default
  5, maximum 20), normalised to sum 1. It reads only dataset bars with `end <= window.start` — closed
  and causal (Spec 06 section 5). Fewer than 3 usable sessions, or any empty bucket, is
  `EXEC_NO_PROFILE` listing `sessions` and the empty `buckets`. `fallback=twap` is an explicit option;
  it writes `profile: "uniform"` into both the plan row and the report. There is no implicit fallback.
- **VWAP quantity.** `floor_to_step(qty * w_i)`, remainder on the last slice. A slice below `min_qty`
  or `min_notional` is `EXEC_SLICE_TOO_SMALL` with `details.qty` set to the smallest slice and
  `details.n` set to the grid count; the fix is a longer interval or a larger parent.
- **Best bid/ask.** Prices round toward the passive side onto `tick_size` (a buy bid rounds down, a sell
  ask rounds up). The runtime cancels its own prior unfilled child through `service.cancel` before the
  next slice and at window end; every cancel is an audited row. It never cancels another order.
- `interval` is required for `twap`, `vwap` and `best-bid-ask` (`EXEC_PARAM` naming `--interval`);
  `market` and `limit` ignore it, because one slice at `window.start` needs no schedule.
- **A moved name without its plugin** stops before the plan row: `EXEC_PARAM`, `The algorithm 'twap' is in
  the plugin 'equitysi/twap'. Run: vth plugins install equitysi/twap`. Nothing is planned, journaled or sent,
  in a dry run and in a live one, and no other algorithm stands in for it: a parent sliced over an hour must
  never become one market order. `vth plugins install --missing` installs the plugins that the saved
  schedules need.
- Every plan is deterministic and complete before the first send; `decide` may only resolve a touch
  price or wait for the next due time.

### 8.1 A venue without a time in force or without `MARKET` orders

An algorithm asks for what it needs, and the connector declares what its venue takes
(`Capabilities.order_types` and `tifs`, read with `service.order_forms(target)`). The runtime puts the two
together in `venue_forms.py`. It knows no venue by name, and it is the same in a dry run and a live one.

| The venue lacks | What happens |
|---|---|
| nothing that is asked for | the child goes out as the algorithm made it |
| the `GTC` or `IOC` of a `LIMIT` child, and has `DAY` | the child goes out as `DAY` |
| any other time in force of a `LIMIT` child | the run stops with `EXEC_PARAM`, `details.field: "tif"`; the child is not sent |
| `MARKET`, and the plan has a `MARKET` slice | `EXEC_PARAM`, `details.field: "limit_price"`, before the plan row |
| `MARKET`, and `market` has a limit price | the parent runs as `limit`: one `LIMIT` order at that price, and the report names `limit` |

- **What rests is cancelled.** A `DAY` child in place of `GTC` or `IOC` is treated as a `GTC` child: the
  runtime cancels it before the next slice and at window end. What it did not fill is not sent again and is
  not added to a later slice.
- **No slice goes out over an open one.** Before the next slice the runtime reads the open orders again. When
  such a `DAY` child is still listed, because the venue did not confirm the cancel or the account was halted,
  the run is `STOPPED` with `ORDER_UNKNOWN` or `CONNECTOR_HALTED`. A `GTC` child whose cancel was not
  confirmed stops the run at the window end only (section 6), as before.
- **A rerun** repeats a child as it was priced (section 6), its time in force included. Before it sends a
  child that no earlier attempt is known to have sent, it cancels the `DAY` children of earlier attempts that
  are still open, also those of a later slice. A priced child whose time in force the venue no longer has is
  not sent: `EXEC_PARAM` naming `tif`, with the advice to use a new parent id.
- No price is made here. `market` with a price on a venue that has `MARKET` orders stays `EXEC_PARAM`
  (section 7).
- The rules are `EXE-R23` to `EXE-R25` ([Spec 43](43_LOGIC_PROOF.md) section 3.2.3).

## 9. Touch source (C20, C21, C22)

```python
Quote(symbol, bid, ask, bid_size, ask_size, at)         # models.py, Decimals, aware UTC at
Connector.quote(symbol, *, at=None) -> Quote | None      # optional on the connector
Capabilities.supports_quote: bool = False                # C20
ConnectorService.quote(target, symbol, *, at=None) -> Quote | None  # C21
```

- **C20.** `Quote` is a frozen dataclass with `Decimal` prices and sizes and an aware UTC `at`; a float
  is refused. `Connector.quote` is part of the protocol but not abstract: the base implementation
  returns `None`, and a venue that has no touch leaves `supports_quote` false. A connector whose
  `supports_quote` is true but whose `quote` returns a non-`Quote` fails behaviour 29. `at` is the
  snapshot reading the caller is building: a fresh touch is stamped at it, while a cached or
  venue-timestamped touch keeps its own older `at` so the runtime can refuse it as stale. A quote
  after `at` is refused by `Snapshot`.
- **C21.** `ConnectorService.quote(target, symbol, *, at=None)` is authenticated, read-only and **writes no audit
  row**; it is allowed while the account is halted, because the halt file stops submits, not reads. It
  never asks a connector whose `supports_quote` is false (it returns `None`), shares the session and
  credential path of the other reads, and a venue error keeps its code. It passes `at` to the
  connector, so a fresh touch is stamped at the snapshot's reading and a second clock read never
  makes it future. It never opens an order path.
- **C22.** Contract behaviour 29 runs for every connector whose `supports_quote` is true and asserts:
  `Decimal` fields, `bid < ask`, positive prices and sizes, an aware `at`, the symbol sanitized per D7,
  and **zero venue writes**. A connector whose `supports_quote` is false asserts the flag is `False`
  and that `quote` returns `None`; the runtime's `EXEC_NO_QUOTE` is the refusal that follows.
- **Snapshot.** The core source sets `Snapshot.quote` from `service.quote(target, symbol, at=at)` and `reference_price` from
  the touch mid — `(bid + ask) / 2` quantized to `tick_size` with `ROUND_HALF_UP` — when the touch is
  valid, else the last closed bar's close. One value, recorded, never recomputed. It is the executor's
  value; the guard does not take it. At submit the service reads its own touch under the account lock
  ([Spec 33](33_LIVE_CONNECTORS.md) D8) and refuses a child with none that is usable (a missing,
  inverted, other-symbol or more than 5 s old or future-dated touch, or a connector without
  `supports_quote` for anything but a BUY LIMIT) as `CONNECTOR_CONFIG` with
  `details.field: "valuation"`. That refusal is not a cap refusal: the run stops (`STOPPED`, section
  10), it skips a slice only on `ORDER_CONSTRAINT`. A child that fell back to the last close is
  therefore refused when the venue has no usable touch.
- **A sandbox without market data.** `ConnectorService.quote` returns `None` for a `SANDBOX` account whose
  connector reports a gap for the symbol ([Spec 33](33_LIVE_CONNECTORS.md) section 5.8), and does not ask for
  the touch. No `LIVE` account is asked for a gap. A read that fails, of the gap or of the touch, keeps its
  code and stops the run: it is never taken for "no touch" (`EXE-R26`). An algorithm that needs no touch, such
  as `twap` with a limit price, runs without one; `best-bid-ask` ends with `EXEC_NO_QUOTE`.
- **No touch** means any of: `supports_quote` false, no quote (`None`), a quote older than
  `max_quote_age_seconds` (runtime option, default 5, on the injected clock), or `bid >= ask` / a
  non-positive price. Each is `Refuse("EXEC_NO_QUOTE")`: the run is `STOPPED`, exit 1, and **nothing is
  submitted**. Never a market order, never a last-price fallback. This holds for every algorithm with
  `needs_touch` (section 4), built in or installed.
- **Every published touch is served by its half.** The fake answers a deterministic touch, and each
  core `SANDBOX` half reads its venue's public top-of-book: Binance `GET /api/v3/ticker/bookTicker`
  (no venue timestamp, so the caller's reading is `at`), OKX `GET /api/v5/market/ticker`
  (level-one `bidPx`/`askPx`/sizes, `ts` is `at`) and DNSE `GET /price/{symbol}/quotes/latest`
  (G1 depth: highest bid, lowest offer; thousands of VND scaled to VND; GMT+7 `time` is `at`).
  Each core sandbox half declares `supports_quote = true` and answers behaviour 29. The flag is per
  **half**, not per venue: the touch comes from the half serving the account's environment. A
  `LIVE` half that does not declare it is refused with `EXEC_NO_QUOTE`, even when the core `SANDBOX`
  half of the same venue serves a touch; the external live halves declare it in their own card
  (CNX-05). A venue that publishes no touch keeps `supports_quote = false`; best-bid-ask on it is
  `EXEC_NO_QUOTE`, never a market order.

## 10. Failure semantics

Seven cases, one answer each. A later code that meets a case does not choose again.

| Case | State and action | Rows | Exit |
|---|---|---|---|
| Venue error on slice `k` (`VENUE_UNAVAILABLE`, `CONNECTOR_RATE_LIMITED`, `ORDER_REJECTED`, `ORDER_UNKNOWN`, an auth error) | `STOPPED`; no retry, no re-plan. An `UNKNOWN` must be reconciled by a person. A rerun resumes: sent slices return `duplicate: true`, slice `k` resends under its same id. | service `submit` row carrying the error code; journal `slice_failed`, `run_stopped`; slices after `k` `not_sent` | the error's own (5 or 1) |
| Halt mid-window | the service raises `CONNECTOR_HALTED` on slice `k`; `STOPPED`, `halted: true`; **zero venue writes after it**; resting children are listed, not cancelled (a cancel is a write). | one service row (slice `k`, `sent: false`); journal `run_stopped` | 1 |
| Cap refusal on slice `k` (`ORDER_CONSTRAINT`, any cap field) | **skip** slice `k` and keep the later slices; never re-plan, never roll the quantity forward. | one service row per refused slice; journal `slice_skipped{code, field}` | continues; the final state decides |
| Window ends unfilled | cancel the open children of every attempt, reconcile through `open_orders` and `fills`, `EXPIRED`, report `unfilled_qty`. | `cancel` rows; journal `run_expired` | **1**, `ok: false`, `error.code: "EXEC_UNFILLED"`, `error.details` = the full report |
| A cancel at the window end answers `ORDER_UNKNOWN` | the child was filled a moment before: go on. The reconcile after the cancels still lists it: a venue error, `STOPPED`; the child is listed and a rerun cancels it. | service `cancel` row; journal `run_stopped` | 5 |
| The fills cannot be read for the report of a stopped run | the stop cause stays; before it, `errors` holds the code of the failed read with `details.field: "filled_qty"`: the zeros of this report are not what was filled. | none | the stop cause's own |
| Duplicate child id | same content: the slice is a duplicate, counted as sent, continue. Different content (`ORDER_DUPLICATE`): `STOPPED`. | service row with `duplicate: true`; journal `slice_duplicate` or `run_stopped{conflict}` | 0 / 1 |

- **`EXEC_UNFILLED` is exit 1.** Exit 3 means "a check failed" ([CLI conventions](../docs/cli/01_conventions.md)
  section 5): a risk or constraint check rejected something. A window that ends unfilled is a completed
  run with a shortfall — the user changes the window, the slice count or the algorithm — so it is exit
  1, keeps `ok: false`, `error.code: "EXEC_UNFILLED"` and the full report under `error.details`. Exit 3
  keeps its meaning and `docs/cli/01_conventions.md` gains no new row.
- An algorithm's own `Refuse` (`EXEC_NO_QUOTE`, `EXEC_NO_PROFILE`) takes the venue-error answer without a
  service row, because nothing reached the service: `STOPPED`, journal `run_stopped{code}`, exit 1.
- Exit 0 exactly for `DONE` and for every dry run. Exit 5 keeps meaning "retryable" and is carried by
  the connector error that caused the stop; the runtime never maps a code by itself.
- `errors` in the report is ordered by slice index, then by occurrence, and carries the connector's
  `code`, `message` and `details` for every failure — including the ones that changed nothing.

## 11. Journal, audit, report and dry run

**The service's rows are the money audit.** `ConnectorService.AUDIT_ACTIONS` stays `{submit, cancel}`;
every child attempt, a refusal included, writes one audit row through the service. The journal adds no
audit row, the service never reads the journal, and a run with no child has no audit rows.

**The journal records what never reached the service.** It is append-only JSONL at
`<home>/connectors/<stem>.exec.jsonl` (the account's stem, [Spec 33](33_LIVE_CONNECTORS.md)
section 5.6), in the same audit tree as the halt and order files; `home` is `Settings.home` (`VT_HOME`). It is created `0600`, opened with append semantics, and
each row is written `\n`-terminated, flushed and `fsync`ed before the runtime proceeds. A write that
takes only a part of the row goes on until the row is whole.
`report.journal.path` is this absolute path.

Every row carries `schema: "vt.exec.journal.v1"`, `row`, `at`, `parent_id` and `attempt`. The plan row
is its own schema:

| Plan-row field | Type | Meaning |
|---|---|---|
| `row` | `"plan"` | the row kind |
| `at` | datetime `Z` | when the plan was persisted |
| `parent_id`, `attempt` | string, int | identity of the parent and this run |
| `content_hash` | 64 hex | SHA-256 of the canonical plan (parent fields and slices, not `at`) |
| `connector`, `account` | string | the `--account` target split |
| `symbol`, `side`, `qty` | string | parent identity |
| `window` | `{start, end, interval|null}` | datetimes `Z`; `interval` in seconds when present |
| `algo`, `options` | string, object | algorithm name and its validated options |
| `slices` | list | `{index, due_at, qty, price_rule, price, weight}`, prices and weights as strings |
| `contract_revision` | int | core's `CONTRACT_REVISION` at plan time |

**Priced child.** `slice_priced` is on disk before the child is handed to the service, and before the
last reading of the clock (section 6). It carries `index`, `client_order_id`, `qty`, `price` (string or
null), `order_type` and `tif`: with the plan row, the whole order. There is one per child; a rerun
reuses it. An attempt can die between this row and the hand-over, so the row does not say that the
child was sent.

The other rows — `run_started`, `slice_due`, `slice_sent`, `slice_skipped`, `slice_failed`,
`slice_duplicate`, `cancel_sent`, `run_done`, `run_expired`, `run_stopped` — carry the plan identity
plus their own fields (`index`, `client_order_id`, `qty`, `price`, `code`, `field`, `message`,
`duplicate`, `filled_qty`, `unfilled_qty`, `reason`). The journal is internal; it is not a CLI schema.

A run by an execution profile writes rows of its own into the same file, `profile_plan` first
([Spec 44](44_EXECUTION_PROFILES.md) section 13). A run without one writes none of them and reads the file as before.

**Corrupted rows.** A line that is not valid JSON, lacks `row`, lacks a required plan field, or
carries a `content_hash` that is not 64 hex, and a `slice_priced` row that is no child of the plan,
is `EXEC_PARENT_CONFLICT` with `details.reason: "plan_unreadable"`, `details.path` and
`details.line`; **nothing is sent**. A truncated final line is the same error: a half-written plan
cannot be proven. An unknown `row` value is skipped with a `WARNING` (forward compatibility), and a
plan whose hash differs from the requested parent is the same error with `reason:
"content_mismatch"`. The test truncates the plan line by one byte, reruns the same parent and asserts
zero `service.submit` calls and the named error.

**Report.** `vt.exec.run.v1`, one document per parent:

| Field | Type | Meaning |
|---|---|---|
| `parent_id`, `attempt` | string, int | identity |
| `state` | enum | `PLANNED`, `RUNNING`, `DONE`, `EXPIRED`, `STOPPED` |
| `algo`, `profile` | string | the algorithm and `touch`, `uniform` or `volume` |
| `connector`, `account`, `symbol`, `side`, `qty` | strings | the parent |
| `window` | object | `start`, `end`, `interval|null`; `interval` in seconds when present |
| `filled_qty`, `unfilled_qty` | string | reconciled at the end, over the children of every attempt |
| `reference_price` | string or null | the first snapshot's value; each slice row carries its own |
| `halted`, `dry_run` | bool | the stop cause, the mode |
| `slices` | list | `index`, `client_order_id`, `due_at`, `qty`, `price_rule`, `price`, `reference_price`, `plan_status`, `order_status`, `filled_qty`, `duplicate`, `would_submit`, `error` |
| `totals` | object | `planned`, `sent`, `would_submit`, `duplicate`, `skipped`, `failed`, `not_sent` |
| `errors` | list | `code`, `message`, `details`, ordered |
| `journal` | object | `path`, `plan_hash` |
| `execution_profile` | object or null | null without an execution profile; else what the run followed ([Spec 44](44_EXECUTION_PROFILES.md) section 13) |

`plan_status` is one of `planned`, `sent`, `duplicate`, `skipped`, `failed`, `not_sent`,
`would_submit`; `order_status` is a Spec 33 `OrderStatus` or `null`. `duplicate` is also a child that
this attempt did not hand over and an earlier one sent. `not_sent` with an `error` is a child that an
earlier attempt priced and may have sent, of which the venue lists no open order and no fill. In a dry run
a slice whose id this home has used, with nothing else against it, is `duplicate` and no error.

**Dry run.** One snapshot, the full plan, every slice through `service.submit(dry_run=True)`, no clock
advance, no sleep, no journal `slice_sent` (the journal gets the plan and `run_started` only). The
report is the same document with `dry_run: true`, `state: "PLANNED"`, `would_submit` filled from the
guard and `order_status: null`. It exits 0 even when a slice is `skipped`.

## 12. External seam

- Entry point group `vector_trading.execution`. A value is an `ExecutionAlgo` instance, a class, or a
  zero-argument callable returning classes or a collection (the C1 shape). A run of a built-in reads no
  entry point and loads no package.
- Every algorithm is checked: `name` (`[a-z0-9-]+`, and the package may have it), a non-empty `version`,
  `options_schema` keys `[a-z0-9_]+` with values in `{int, decimal, str, enum}`, `needs_touch` `True` or
  `False` when it is there, and `contract_revision` from `EXEC_CONTRACT_REVISION = 1` to
  `EXEC_MAX_CONTRACT_REVISION = 2`. A revision above or below is `EXEC_PLUGIN` naming the package and the numbers, and
  so is revision 2 without a callable `next_step`, naming the method.
- **Each package is judged alone** (`discovery.py`). A package is one installed distribution. One that
  fails to import, to pass `lint_algo` or to pass a check is broken: `ExecutionPluginError`, code
  `EXEC_PLUGIN`, naming the package and its exception class or the offending line; never a bare
  `ImportError`, and never a traceback in `details` (D7's spirit). It blocks only the names that it claims:
  those of its entry points and each algorithm name that it declared before it failed. Every other package
  runs. `discover_algos()` returns `dict[str, ExecutionAlgo]`, the algorithms that may run, sorted by name,
  and never raises for a package; `algo_problems()` returns the rest, each with its package, names and
  error.
- **A name that two packages declare** runs from neither, whatever the order; the error names both, and
  the other algorithms of both still run.
- **A name that nobody has** is `EXEC_PARAM` with the known names. While a package is broken it is
  `EXEC_PLUGIN` naming that package, because it may be the one that was meant. For `twap`, `vwap` and
  `best-bid-ask` only their official package can be meant: a broken package that is not it and does not claim
  the name leaves the sentence of section 8, `EXEC_PARAM`.
- **The built-in names.** No package may declare `market` or `limit`. `twap`, `vwap` and `best-bid-ask`
  belong to `equitysi.twap`, `equitysi.vwap` and `equitysi.best-bid-ask`, and only the official package's
  runs. In a core that still has the algorithm the core's runs, and its official package beside it is no
  error. A package of anybody else that declares one is broken, and claims nothing against the official one.
  The table is written once, `OFFICIAL_PACKAGES` in `algos/__init__.py`, and `check_algo` reads it. Two
  distribution names are one when pip calls them one.
- An algorithm receives only `(snapshot, state)`. It has no service, connector, clock or sleeper in
  scope, so it cannot submit, cancel, read a credential or advance time. `test_exec_plugins.py` loads a
  fixture package and runs it against the fake; a deliberately wrong one (a float, a non-deterministic
  id, a direct submit attempt) fails the seam.
- `lint_algo(file)` is an AST check: it refuses imports of `vector_trading.connectors`, `httpx`,
  `socket`, `time` and `random`, and calls to `datetime.now`. **`lint_algo` is a review gate, not
  isolation.** In-process code can still import anything through a dynamic import or a C extension; a
  hostile package needs a process boundary, which is out of scope and unproven here. Nothing in this
  spec claims a sandbox.

## 13. D12, the CLI and the CCR record

**C24 — D12 stays.** `vth live run` remains one shot, keeps its path (`services/live.py`) and its ids
(`<connector>-<account>-<bar_epoch>-<symbol>-<n>`); "one shot" becomes one executor among several. Both
it and `vth exec run` reach venues only through `service.submit`, proven by
`test_execution_runtime_only_calls_service` (removing the service call turns it red). `vth live run`'s
reference price stays the decision bar's close; this spec does not migrate it onto the executor.

**CLI.**

```
vth exec run --account <connector>:<account> --symbol S --side buy|sell --qty D
             --algo market|limit|<installed> --window START/END
             [--interval 5m] [--limit-price D] [--parent-id ID]
             [--touch join|take] [--lookback-days N] [--fallback twap]
             [--param KEY=VALUE ...] [--max-quote-age-seconds 5] [--dry-run|--live] [--json]
vth exec run --account <connector>:<account> --symbol S --side buy|sell --qty D
             [--execution-profile <id>[@<version>]|none]
             [--limit-price D] [--parent-id ID] [--dry-run|--live] [--json|--ndjson]
```

The second form follows an execution profile ([Spec 44](44_EXECUTION_PROFILES.md) sections 12 and 13). `--algo` and `--window`
are needed only without one, and are refused beside one.

`--param KEY=VALUE` (repeatable) sets an option the algorithm declares in `options_schema`, such as an
installed algorithm's own (section 12). The command checks every `--param` before it builds the
service: an item without `name=value` is `CONFIG_ERROR`; an unknown key, a value of another kind
(an `int` is a whole number, a `decimal` a finite decimal kept as its text, a `str` or `enum` non-empty
text) and a key given twice, or also by its own flag, are `EXEC_PARAM` naming the option. A value out
of range is the algorithm's `validate` (section 4), before the plan row. A refused `--param` plans,
writes and sends nothing. The options are part of the parent, its derived id and its plan hash.

`--touch`, `--lookback-days` and `--fallback` are other ways to write `--param touch=`,
`--param lookback_days=` and `--param fallback=`, the options of `best-bid-ask` and `vwap` of the plugins
(section 8). They reach any algorithm that declares the option; one that does not refuses the flag as it
refuses the `--param`.

`--dry-run` is the default; `--live` is the only switch that sends, and the service guard applies with
no second switch. The report schema is `vt.exec.run.v1`, documented in `docs/cli/13_exec.md` with the
schema row in `docs/cli/07_json_schemas.md`. **An algorithm with `needs_touch`, such as
`--algo best-bid-ask`, needs the half serving the account's environment to declare `supports_quote`**: the core `SANDBOX` halves of the fake, Binance,
OKX and DNSE read their published touch; a `LIVE` half that does not declare it refuses with
`EXEC_NO_QUOTE`, even when the other half of the same venue serves a touch. The command's help says
so, and the warning of every run of such an algorithm names the environment that answered.

**Exit codes.** 0 for a `DONE` run and for every dry run; 1 for every `EXEC_*` code and for the
connector/venue error that stopped the run (5 when that error is retryable); 4 for cancel; 2 for
internal. `EXEC_UNFILLED` is 1 with `ok: false` and the full report in `error.details`.

**C23 — error codes.** They are listed here and reach the CLI through the same `ConnectorError`-style
mapping; `docs/cli/01_conventions.md` section 5 gains no new exit code and no new row.

| Code | Class | Exit | `details` |
|---|---|---|---|
| `EXEC_PARAM` | `ExecutionError` | 1 | `field`, `value` |
| `EXEC_NO_QUOTE` | `ExecutionError` | 1 | `symbol`, `reason` (`unsupported`, `missing`, `stale`, `inverted`) |
| `EXEC_NO_PROFILE` | `ExecutionError` | 1 | `symbol`, `sessions`, `empty_buckets` |
| `EXEC_SLICE_TOO_SMALL` | `ExecutionError` | 1 | `qty`, `n`, `max_n` (TWAP), `min_qty`, `min_notional` |
| `EXEC_PARENT_CONFLICT` | `ExecutionError` | 1 | `parent_id`, `reason` (`content_mismatch`, `plan_unreadable`), `path`, `line` |
| `EXEC_PLUGIN` | `ExecutionPluginError` | 1 | `package`, `algo`, `reason` |
| `EXEC_UNFILLED` | `ExecutionUnfilled` | 1 | the full `vt.exec.run.v1` report |
| `EXEC_PROFILE_MISSING`, `EXEC_PROFILE_INVALID`, `EXEC_PROFILE_ALGO` | `ExecutionError` | 1 | the execution profile that cannot be used ([Spec 44](44_EXECUTION_PROFILES.md) section 12) |
| `EXEC_RULE_TIME`, `EXEC_RULE_SLICE`, `EXEC_RULE_VOLUME`, `EXEC_RULE_DATA` | `ExecutionError` | 1 | `execution_profile`, `rule`: the rule of it that refuses the order |

All subclass `ExecutionError`, which subclasses `VectorTradingError`, in
`services/execution/errors.py`. No API route is added by this spec; a later card wraps the same service
(D11).

**CCR record.**

| CCR | Change | Where |
|---|---|---|
| CCR-35-1 | The Rust order checks stay authoritative for `vth live run`; executor children are guarded by the connector service only, with no second copy of the Spec 15 checks. | [Spec 15](15_PAPER_TRADING.md) sections 7 and 10 |
| CCR-35-2 | `services/execution/` is a Python carve-out for scheduling: it holds no market, risk or accounting rule, and every money decision stays in the service or the Rust core. | [Spec 19](19_CODING_RULES.md) section 3, [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 7 |
| CCR-35-3 | `vth exec run` takes `--param KEY=VALUE` for an option the algorithm declares, checked before the service is built; `ParentOrder.options`, `options_schema` and the algorithms are unchanged. | This section, [docs/cli/13_exec.md](../docs/cli/13_exec.md) section 1.1 |
| CCR-35-4 | Sections 4, 9 and 12 (FINAL-5515). Each algorithm package is judged alone: a broken one blocks only the names it claims, and `algo_problems()` lists it. The official packages of `twap`, `vwap` and `best-bid-ask` may declare those names. `ExecutionAlgo` gains the optional `needs_touch`, and a touch price needs it. The helpers of the built-ins are public. `EXEC_CONTRACT_REVISION` stays 1. | This spec, [Spec 41](41_EXTENSION_INTERFACES.md) section 2.3, [Spec 43](43_LOGIC_PROOF.md) section 3.2.1 |
| CCR-35-5 | Sections 3, 4, 7, 8, 12, 13 and 14 (FINAL-5517). `twap`, `vwap` and `best-bid-ask` leave the core for their official plugins; the core has `market` and `limit`. A moved name without its plugin is `EXEC_PARAM` with the command that installs it, also beside a broken package that has nothing to do with it, and sends nothing. The helpers, the plan hash and `EXEC_CONTRACT_REVISION` (1) are unchanged, so an open run goes on with the plugin. | This spec, [Spec 43](43_LOGIC_PROOF.md) section 3.2.2, [docs/cli/13_exec.md](../docs/cli/13_exec.md) |
| CCR-35-6 | Sections 5, 8 and 9 (FINAL-7301). `vth exec run` works on a venue that takes `LIMIT` day orders only and has no list of its instruments and no market data: one instrument is read at a time, a reported gap of a sandbox is no touch, `DAY` stands in for a `GTC` or `IOC` that the venue lacks and is cancelled before the next slice, and a plan with a `MARKET` slice is refused before the plan row. `market` with a price runs as `limit` there. A venue with the time in force and `MARKET` gets what it got before. The plan row, the journal, the report and `EXEC_CONTRACT_REVISION` (1) are unchanged. | This spec, [Spec 33](33_LIVE_CONNECTORS.md) section 5.8, [Spec 43](43_LOGIC_PROOF.md) section 3.2.3, [docs/cli/13_exec.md](../docs/cli/13_exec.md) section 1.3 |
| CCR-35-7 | Section 1 (FINAL-7610). The field `profile` of the plan row and the report is named beside the new **execution profile** of [Spec 44](44_EXECUTION_PROFILES.md), so that nobody takes one for the other. Words only: no order, no plan and no report changes. | [Spec 44](44_EXECUTION_PROFILES.md) section 1 |
| CCR-35-8 | Sections 4 and 12 (FINAL-7611). **Contract revision 2** of an algorithm: the pure method `next_step(view)` for a run by an execution profile, beside the methods of revision 1. The core takes 1 and 2; `EXEC_CONTRACT_REVISION` stays 1 and `EXEC_MAX_CONTRACT_REVISION` is new. No run calls `next_step` yet, and every algorithm of before loads, plans, decides and reports as it did. | This spec, [Spec 41](41_EXTENSION_INTERFACES.md) section 3, [Spec 43](43_LOGIC_PROOF.md) sections 3.22 and 5, [Spec 44](44_EXECUTION_PROFILES.md) sections 9 to 11 |
| CCR-35-9 | Sections 1, 4, 11 and 13 (FINAL-7612). `vth exec run` follows an execution profile: the option `--execution-profile`, the choice of an account, the run of [Spec 44](44_EXECUTION_PROFILES.md) section 13 with rows of its own in the journal, and the new key `execution_profile` of `vt.exec.run.v1`, null without one. The codes `EXEC_PROFILE_MISSING`, `EXEC_PROFILE_ALGO` and `EXEC_RULE_*` are new. Without an execution profile the plan, the ids, the requests, the journal and the report are the same but for that key. No contract revision changes. | This spec, [Spec 44](44_EXECUTION_PROFILES.md) sections 12 and 13, [Spec 43](43_LOGIC_PROOF.md) section 3.23, [docs/cli/13_exec.md](../docs/cli/13_exec.md) section 12 |

**Closed gap.** EXE-05 gives each core venue's `SANDBOX` half its published touch (section 9); the
external `LIVE` halves declare the flag in their own card (CNX-05). A venue whose API publishes no
touch still declares `supports_quote = false`, so best-bid-ask refuses with `EXEC_NO_QUOTE`; the flag
is a data statement, not a connector limitation.

## 14. Tests and checklist

| Test | Proves |
|---|---|
| `tests/python/test_execution_models.py` | `Decimal` only (a float is `TypeError`), aware UTC, `to_dict()` strings and `Z`, the four `Decision` values. |
| `tests/exec_algos.py` | No test: the algorithms of the tests, with names of their own, on the helpers of the core. They take the place of the three plugins, which CI does not install. |
| `tests/python/test_exec_moved_algos.py` | EXE-R16 to EXE-R19 ([Spec 43](43_LOGIC_PROOF.md) section 3.2.2): the same plan, orders and journal from the core and from the plugin; a moved name without its plugin plans and sends nothing; the plugin finishes a run that the core began; `market` and `limit` send one child. |
| `tests/python/test_execution_algos.py` | Table-driven plans of `market`, `limit` and the algorithms of the tests on `ScriptedSource`: TWAP sum equals `qty` with the remainder on the last slice; VWAP reads only bars with `end <= window.start`, refuses fewer than 3 sessions, honours `fallback=twap`; best-bid-ask join/take/clamp and tick rounding; `EXEC_SLICE_TOO_SMALL` names the largest workable `n`; `Wait` is never in the past. |
| `tests/python/test_execution_runtime.py` | `test_execution_runtime_only_calls_service` (removing the call turns it red); a dry run sends nothing and exits 0; a halt mid-window leaves zero writes after it; a cap refusal skips one slice and keeps the later ones; a duplicate with the same content continues and with different content stops; a rerun repeats ids; the truncated plan row test (zero sends, `EXEC_PARENT_CONFLICT`, `plan_unreadable`); `reference_price` is recorded per child. |
| `tests/python/test_exec_plugins.py` | A fixture algorithm package loads; a broken package and a reserved name are `EXEC_PLUGIN`; each `lint_algo` refusal is red; a direct-submit attempt has no service in scope. Revision 2 loads with `next_step` and is refused without it, 3 is refused, and one of revision 2 runs without a profile as one of revision 1. |
| `tests/python/test_trading_clock.py`, `tests/python/test_exec_pace.py` | [Spec 44](44_EXECUTION_PROFILES.md) sections 9 to 11: the trading time at every edge, the hard rules, the step, its check and the even pace. |
| `tests/python/test_exec_profile_choice.py`, `tests/python/test_exec_profile_run.py`, `tests/cli/test_exec_run_profile.py` | [Spec 44](44_EXECUTION_PROFILES.md) sections 12 and 13: which profile counts and what refuses the order; every row of the run, its three ends, a crash at each step and the dry run; the same from the command line, once by the real clock. |
| `tests/python/test_exec_discovery.py` | Each package is judged alone: a broken one of any kind stops only the names it claims, two packages with one name are refused in both orders, and the names of the core belong to the core and to the official packages; a touch price needs `needs_touch`; a copy of each built-in passes `check_algo`. |
| `tests/cli/test_exec.py` | `market` and `limit` open and close a position with no plugin and while other packages are broken. A moved name without its plugin stops with no order. `--touch`, `--lookback-days` and `--fallback` reach an installed algorithm that declares the option. A TWAP dry run against the fake asserts the report; a live run of the same parent repeats each slice's `index`, `client_order_id`, `due_at`, `qty`, `price_rule`, `price` and `reference_price` and the `journal.plan_hash`, while only the mode, `attempt` and the outcome may differ (`dry_run`, `state`, `filled_qty`, `unfilled_qty`, `halted`, `totals`, `errors`, and each slice's `plan_status`, `order_status`, `filled_qty`, `duplicate`, `would_submit` and `error`); `--live` without a cap refuses and sends nothing; `EXEC_UNFILLED` is exit 1 with `ok: false` and the report in `error.details`; a best-bid-ask warning names the environment that answered and refuses `EXEC_NO_QUOTE` when that half does not declare the flag. |
| `tests/python/test_connector_contract.py` | Behaviour 29 (C22) for every connector whose `supports_quote` is true, and the `False` flag plus the `None` quote for the others. |

Checklist:

- [ ] No algorithm imports a connector or the service; the runtime is the only holder, and the grep
  test and `test_execution_runtime_only_calls_service` both pass.
- [ ] A parent id rerun with the same content sends nothing new (`duplicate: true` on every child);
  a different content is `EXEC_PARENT_CONFLICT` with zero sends.
- [ ] A truncated plan row is `EXEC_PARENT_CONFLICT` (`plan_unreadable`) with zero sends.
- [ ] A halt mid-window leaves zero venue writes after it, and the report says which children rest.
- [ ] A cap refusal skips the slice and leaves the later slices intact; the run ends `EXPIRED` and
  `EXEC_UNFILLED` when short.
- [ ] Every `EXEC_UNFILLED` is exit 1, `ok: false`, with the full report in `error.details`; no new exit
  code exists in `docs/cli/01_conventions.md`.
- [ ] Best-bid-ask is proven per half: the fake and every core `SANDBOX` half whose API publishes a
  touch answer behaviour 29, and a half without the flag refuses with `EXEC_NO_QUOTE`.
- [ ] `lint_algo` is described and used as a review gate; the spec claims no isolation.
- [ ] `make check` stays network-free.
