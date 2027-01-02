# Spec 33: Live Connectors

| | |
|---|---|
| **Status** | Ready. Authoritative contract for the `Connector` protocol. A change needs a CCR (section 12). Section 14 is planned, not built: what is missing for live trading and the order of work ([D-110](24_DECISIONS_AND_OPEN_QUESTIONS.md)); it changes no contract. Its section 14.6, the account trail, is built (CCR-33-7), and so is its section 14.8, the live session runner, for demo accounts only (CCR-33-10); its section 14.9, the session that runs around the clock (CCR-33-12, CCR-33-14), is built but for the orders of a venue without MARKET orders (`LIV-R21` to `LIV-R23`); its section 14.10, agents that trade demo accounts, is built (CCR-33-11), and so are its section 14.11, who may order (CCR-33-13), its section 14.12, the event stream of an account (CCR-33-17), and its section 14.13, a session on paper or live (CCR-33-25). Section 15 is planned, not built: Alpaca Markets, Interactive Brokers, Bitget, Gate.io and HTX, and Bybit's derivatives ([D-116](24_DECISIONS_AND_OPEN_QUESTIONS.md)); its venue table of the account center (15.5) is built. |
| **Milestone** | M6 |
| **Code** | `vector_trading/connectors/` (`models.py`, `errors.py`, `base.py`, `registry.py`, `fake.py`, `contract.py`, `stream.py`), `vector_trading/connectors/venues/` (the id rule, the host fence and the venue table), `tests/python/test_connector_contract.py`, `tests/python/test_venue_halves.py` |
| **Amends** | [Spec 15](15_PAPER_TRADING.md) section 10 (the "custom broker" is this `Connector`), [Spec 19](19_CODING_RULES.md) section 3 and [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 7 (one Python carve-out) |
| **Related** | [03 Data model](03_DATA_MODEL_AND_CONTRACTS.md) sections 9 and 10, [13 CLI](13_CLI.md), [15 Paper trading](15_PAPER_TRADING.md) sections 4.3 and 7, [20 Testing](20_TESTING_AND_QUALITY.md), [34 Sandbox and live halves](34_SANDBOX_LIVE_SPLIT.md) (D13 replaces D3), [35 Execution model](35_EXECUTION_MODEL.md) (D14 amends D12) |

---

## 1. Goal and non-goals

Paper trading ([Spec 15](15_PAPER_TRADING.md)) never sends an order anywhere. This spec adds **live and
sandbox execution** through one normalized adapter, the `Connector`, so that the paper engine, the
one-shot live run and the CLI share one contract and one test suite. Core ships the contract, the
registry and four fake connectors (three registered). Every connector of a venue is a plugin discovered
through an entry point ([Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 13): the sandbox connector,
`<venue>-sandbox`, of a venue that has a sandbox, and the live connector, `<venue>`. A venue connector
serves one environment: an account takes it and is never promoted.

Non-goals: no connector of a venue in core; no autonomous in-engine trading loop (a later card, D12); no order type
beyond `MARKET` and `LIMIT`; no webhooks; no order routing across venues; no order entry or credential
entry on mobile. A venue stream only starts a read: `open_orders` and `fills_since` stay the one way to
reconcile (section 14.12).

## 2. Decisions (frozen; a change needs a CCR)

| ID | Decision |
|---|---|
| D1 | **One protocol.** `Connector` carries the [Spec 15](15_PAPER_TRADING.md) section 4.3 `Broker` methods with identical semantics (`connect`, `close`, `account`, `submit`, `cancel`, `open_orders`, `fills_since`) plus `instruments`, `constraints`, `capabilities`, `fields`, `auth_steps`. The Spec 15 "custom broker" is this object. |
| D2 | **Connectors are Python; the money rules of the simulator stay in Rust.** A venue needs signed HTTP, token refresh and multi-step one-time codes, written by people outside this repository. The order checks and risk limits of a simulated account stay in `crates/vt-core` and are reached through `_core` (the `Simulator` limits `max_order_value` and `max_orders_per_bar`). The caps and the order value of a live account are checked in the Python connector service (D8). A connector never owns a risk rule. |
| D3 | **Replaced by D13** ([Spec 34](34_SANDBOX_LIVE_SPLIT.md)). Both halves of a venue are plugins that declare an entry point in the group `vector_trading.connectors` (Spec 34 section 13); core ships none. The row stays so older references resolve. `make check` stays network-free. |
| D4 | **Auth is a declarative step machine.** A connector declares an ordered tuple of `AuthStep` descriptors; each names its inputs (`FieldSpec`), never its rendering. Every client renders the same descriptors. The pending step is persisted server-side so a wizard resumes after a reload or from another client. |
| D5 | **One vocabulary, `Decimal` everywhere.** Money and quantity are `Decimal` in Python and **strings** in JSON; a `float` is rejected at construction. Datetimes are aware UTC, written `...Z`. Documents use the envelope `{"ok", "schema", "data"}` of [Spec 13](13_CLI.md). |
| D6 | **The account is the addressable unit**, written `<connector>:<account>`. It stores an `environment` (`SANDBOX` or `LIVE`) from `capabilities.environments`; the venue maps it to its own test host. |
| D7 | **Secrets never leave the machine unencrypted.** Credentials and session tokens are stored encrypted by the connector service; the API returns `present: true` and a masked fingerprint only. No secret appears in logs, events, audit rows, errors or `repr`. Every string that originates at the venue — an error `message`, a venue `code`, an order or request id, an echoed header or any fragment of a request or response payload — is sanitized at the parse boundary before it reaches `details`, a log call, an audit row or an exception; a connector never relies on the message being the only echo. Sanitizing masks every known credential and session value in the string, bounds it and keeps it on one line; a venue `code` that fails its safe shape after masking is `UNKNOWN`, never the raw string. |
| D8 | **Dry run by default; reaching a venue is an explicit state.** The service sends nothing unless the call carries `dry_run=false`. A `SANDBOX` account may send with a `max_order_value` cap and no `live_enabled`; a `LIVE` account needs `live_enabled` **and** `max_order_value`. A per-account `halt` file stops submits. Every submit writes an append-only audit row. The guard lives **only in the connector service**, never in a connector (C7, C12); its caps and the value of an order are proved there (`CAP-R1` to `CAP-R6`, `VAL-R1`, [Spec 43](43_LOGIC_PROOF.md) section 3.12). **A caller can only tighten** (CCR-33-27): `submit(..., limits=CallerLimits(max_order_value))` hands over a cap of the caller for this order, a finite number above 0, and the guard compares the order with the smaller one of it and the account's `max_order_value`. An account without a cap still sends nothing. `live run` and the live session give their `--max-order-value`; `vth connectors submit`, `vth exec run` without an execution profile and a confirmed action give none. A run by an execution profile ([Spec 44](44_EXECUTION_PROFILES.md) section 13, CCR-33-28) gives the value of its largest slice and `max_quote_age`, and a touch then counts at the shorter one of that age and the 5 s (`EXP-R12`). A breach of `max_order_value`, `max_orders_per_day` or `max_notional_per_day` is `ORDER_CONSTRAINT` with `problems[0].field` naming that cap (for `max_order_value` also `of`, `run` or `account`, and the `price` and `value` that were compared; the caller's cap when both are equal), the halt file alone is `CONNECTOR_HALTED`, and no venue or service picks a third answer. **The service values every order itself** (CCR-33-3), under the account lock, after `constraints()` and before the first cap, at one trusted price: a BUY LIMIT at its `limit_price`; a SELL LIMIT at `max(limit_price, bid)`; a BUY MARKET at `max(ask, reference_price)`; a SELL MARKET at `max(bid, reference_price)`. The caller's `reference_price` is a floor: it can raise a MARKET order's value, never lower it, and a LIMIT order ignores it. Every order except a BUY LIMIT needs the touch, which the service reads itself (`Connector.quote`, at the service clock); the position mark is never used. One exception, on `SANDBOX` only (CCR-33-9, section 5.8): where the venue has no market data there is no touch, a LIMIT order of either side is valued at its `limit_price`, and a MARKET order is refused with reason `no_market_data`. A touch is usable when the connector class declares `supports_quote` (else reason `unsupported`), `quote()` returns a `Quote` (`missing`), its symbol equals `constraints.symbol` (`symbol`), bid and ask are finite and positive with `bid < ask` (`inverted`), and it is at most 5 s from the service clock in either direction (`stale`). An unauthenticated dry run reads nothing and reports `missing`. An order with no usable touch is refused before any venue write as `CONNECTOR_CONFIG` with `details.field = "valuation"` and `details.reason`; a dry run shows check `valuation` false. A venue error on the read keeps its code and nothing is sent. That one price feeds the MARKET `min_notional` check (D10), `max_order_value`, `risk.order_value` and through it both daily caps, and the check right before the send. That last check reads both caps again and compares the smaller one with the order value of the first check; the touch is not read a second time. `order_value`, the daily sums and the cap differences are exact (precision 60, `Inexact` and `Rounded` trapped); a result that would round is refused with reason `inexact`. The audit `risk` carries `price`, `price_source` (`limit`, `bid`, `ask` or `reference_price`) and `quote` (`bid`, `ask`, `at`; also when the touch is refused). What a cap bounds: a BUY LIMIT fills at or below its limit; a SELL is valued at its proceeds at the read and a gap or an auction can fill it higher; a BUY MARKET has no upper bound (only level 1 is read, a larger order walks the book, the price can move before the match), so its value is a lower bound of its cost; fees are not in the value; the daily caps add up values, not fills. On binance the touch has no venue time (`bookTicker`), so its age is at most one round trip and cannot be checked. `submit` and `cancel` hold a per-account file lock, `<home>/connectors/locks/<stem>.lock` (the account's file stem, section 5.6), across processes, inside the per-instance `asyncio.Lock` and for the whole call, audit row included. The wait of a `submit` counts from its start and covers both locks together; a `cancel` waits in its own process for as long as it takes, because an order left open is the riskier side, and its wait for the file lock counts alone. A wait over `lock_wait` (30 s by default, polled every 50 ms) is `CONNECTOR_RATE_LIMITED` with `retry_after` 1, audited, and nothing is sent; the id stays free. The MCP bound of [Spec 38](38_LIVE_EXPORT.md) section 7.4 relies on the BUY LIMIT value above (`qty x limit_price`, no touch, no `reference_price`), so the grant limits and the account caps check one number. **The caps have one currency** (CCR-33-6): each account stores `caps_currency`, 2 to 10 ASCII letters or digits kept upper case (lower case is upper-cased; anything else, a non-ASCII look-alike included, is refused), and `max_order_value`, `max_notional_per_day` and every order value are amounts in it. There is no default and no inference from the venue or the account currency, and `vth connectors enable` needs `--caps-currency` every time it sets the caps. A real submit needs it: when it is missing the order is refused before any venue read as `CONNECTOR_CONFIG` with `details.field = "caps_currency"`. Before valuation the service reads `Connector.instrument(symbol)` and sends only when its `quote` equals `caps_currency` exactly; another currency is `ORDER_CONSTRAINT` with `problems[0].field = "caps_currency"`. Nothing is converted and there is no stablecoin parity: USDT, USDC and USD are three currencies. An answer that is not the `Instrument` of `constraints.symbol` is `CONNECTOR_CONFIG` with `details.field = "instrument"`, and a venue error on the read keeps its code; nothing is sent either way. A dry run shows check `caps_currency`. The stored currency is read again right before the send, and a currency changed or removed meanwhile, by any process, stops the order. The audit `risk` carries `currency`. Account documents are version 2; a version 1 document reads with no caps currency, so an account added before it sends nothing real until it is enabled again with `--caps-currency`, and an older build refuses a version 2 document. |
| D9 | **Idempotency and attribution are mandatory.** `client_order_id` is required and chosen by the caller. A repeat with the same content returns the existing `OrderAck` with `duplicate: true`; the same id with different content is `ORDER_DUPLICATE`. `open_orders` plus `fills_since` is the only reconciliation path; `UNKNOWN` is a legal status and is never guessed into `FILLED`. A connector binds a submitted `client_order_id` to a venue order only when its own evidence — an echoed venue order id, or exactly one order matching every attribute the venue echoes — identifies exactly one order. When zero or several match, the state is `UNKNOWN` and `cancel` raises `ORDER_UNKNOWN` whose `details.candidates` lists every `client_order_id` the venue cannot tell apart. A command whose target is not proven is never sent. **The service, for every connector, hands one `client_order_id` to the connector at most once** (CCR-33-5, section 5.6): it records the id in the account's send journal, on disk, before `connector.submit`; a later repeat is answered from the audit without a venue call (`duplicate: true`), `ORDER_UNKNOWN` when the first send has no recorded acknowledgement, or `ORDER_DUPLICATE` for another order. Its reach is one home and one `<connector>:<account>` name. |
| D10 | **Constraints are normalized and enforced locally.** Each `Instrument` carries `tick_size`, `step_size`, `min_qty`, `max_qty`, `min_notional`. A violating request fails as `ORDER_CONSTRAINT` with `problems`, before any network call. A `MARKET` order has no limit price, so its `min_notional` is checked against `qty x` the trusted price of D8 (the touch side, or the caller's higher `reference_price`, a `Decimal`, never a float); without a trusted price the check is reported not-applicable, never silently satisfied, and the service refuses the order on check `valuation`. |
| D11 | **CLI first.** `vth connectors ...` is the agent surface; the API wraps the same service; the TUI, web and desktop clients read it; mobile is read-only. MCP may propose orders and cancels ([Spec 38](38_LIVE_EXPORT.md) section 7.4); only `vth export actions confirm`, in a terminal, sends them, through this service. |
| D12 | **Live trading stays a one-shot call per bar** (`vth live run`). The autonomous loop is a later card. Slicing and scheduling a parent order are D14 of [Spec 35](35_EXECUTION_MODEL.md): `vth live run` keeps its path and ids and becomes one executor among several. |

Contract deltas accepted with the plan: **C1** an entry point may resolve to a class or to a zero-argument
callable (or collection) returning classes, and `register_all` accepts either; **C2** `OrderAck.duplicate`;
**C3** the `FillsPage.cursor` resume token (section 5.4); **C4** the base class tracks the pending step;
**C5** `problems` is `list[{"field","message"}]`; **C6** exit code 5 for retryable errors; **C7** the
dry-run gate above; **C8** optional `refresh()`; **C9** hosts per environment and `resolve_base_url`;
**C10** API paths and status map; **C11** the carve-outs in Specs 19 and 25; **C12** `options` holds venue
knobs only; **C13** `hosts` and `sandbox_headers`: a venue whose sandbox runs on the production host
declares its marker header(s) there, every request is built through `request_headers()`, and the base
class refuses a missing sandbox marker or one on a live request (amends C9). **C14** to **C19** are
[Spec 34](34_SANDBOX_LIVE_SPLIT.md)'s deltas (halves, the `(id, environment)` key, the environment
error, `halves`, the contract revision and behaviours 27/28); **C20** to **C24** are
[Spec 35](35_EXECUTION_MODEL.md)'s (`Quote`, the service quote, behaviour 29, the `EXEC_*` errors and
D12's scope).

## 3. Models (`vector_trading/connectors/models.py`)

All models are frozen dataclasses with `to_dict()`. `Decimal` fields reject `float`; `to_dict()` writes
money as strings and datetimes as `YYYY-MM-DDTHH:MM:SSZ`.

```
FieldKind   = text | password | secret | otp | select
AuthKind    = credentials | challenge | complete
Environment = SANDBOX | LIVE
Side        = BUY | SELL
OrderType   = MARKET | LIMIT
TimeInForce = DAY | IOC | FOK | GTC
OrderStatus = PENDING | NEW | PARTIALLY_FILLED | FILLED | CANCELED | REJECTED | EXPIRED | UNKNOWN

FieldSpec(name, label, kind, required=True, secret, pattern, help, placeholder, default, options)
AuthStep(id, kind, title, description, fields, expires_at, hint)
Capabilities(markets, order_types, tifs, environments, supports_cancel,
             supports_partial_fill, supports_stream, instrument_source, notes,
             supports_orders=True)  # false: it takes no orders (section 14.11)
Instrument(symbol, base, quote, kind, market, tick_size, step_size, min_qty, max_qty, min_notional)
Constraints            # from Instrument; ok(request, market_price?); not_applicable(...)
Position(symbol, qty, avg_price, market_price?, market_value?)  # null when the venue has no mark
AccountSnapshot(account_id, environment, currency, cash, equity, buying_power, positions, at)
OrderRequest(client_order_id, symbol, side, type, qty, limit_price, tif, reduce_only, note)
OrderAck(client_order_id, venue_order_id, status, submitted_at, warnings, duplicate=False)
OrderState(client_order_id, venue_order_id, symbol, side, type, qty, filled_qty,
           avg_fill_price, limit_price, status, updated_at, reject_reason)
Fill(fill_id, client_order_id, symbol, side, qty, price, fee, fee_currency, at)
FillsPage(fills, cursor)
Check(name, ok, detail, fix)
ConnectorConfig(connector_id, account, environment, fields, options, base_url)
TradingRules(symbol, floor?, ceiling?, halted=False)      # the price band of a symbol, to show
StreamEvent = OrdersChanged | AccountChanged | QuoteChanged(quote) | RulesChanged(rules)
StreamAnswer(signed_in=False, reply=(), events=(), fault=None)  # section 14.12
```

Rules:

- `FieldKind.select` needs a non-empty `options` tuple (for example a second-factor method); no other kind
  may carry `options`. `password`, `secret` and `otp` fields are always `secret`.
- `ConnectorConfig.fields` holds credential values and is never serialized: `to_dict()` writes a mask and
  `repr` lists names only. `options` is for **venue knobs only**; the live guard is not an option (C12).
- `open_orders` returns `PENDING`, `NEW`, `PARTIALLY_FILLED` and `UNKNOWN` orders, so an unresolved order
  stays visible for reconciliation.
- `Position.market_price` and `Position.market_value` are `null` when the venue has no mark for the base
  asset; `null` never becomes `0` and never a float. `AccountSnapshot.equity` stays required: a venue that
  cannot value the account says so with a warning, not a zero.

## 4. The `Connector` class (`base.py`)

```python
class Connector(ABC):
    id, name, version, description          # id matches [a-z0-9-]+
    fields: tuple[FieldSpec, ...]
    auth_steps: tuple[AuthStep, ...]        # auth_steps[0].kind == credentials
    capabilities: Capabilities
    hosts: Mapping[Environment, tuple[str, ...]] = {}  # hosts per environment (C9, C13)
    sandbox_headers: Mapping[str, str] = {}            # markers of a shared sandbox host (C13)
    stream_hosts: Mapping[Environment, tuple[str, ...]] = {}  # WebSocket hosts (section 14.12)
    def __init__(config, http=None, clock=None)

    connected / authenticated               # read-only properties
    def resolve_base_url(environment) -> str | None
    def request_headers(extra=None) -> dict[str, str]  # the one request-header builder (C13)
    def next_step() -> AuthStep | None      # the pending step, None once authenticated (C4)
    def set_pending(step) / reset_pending() # tracked by the base class, called by auth()

    async def connect() / close()           # idempotent
    async def auth(inputs) -> AuthStep | None
    async def refresh() -> bool             # optional, default False (C8)
    async def instruments() / constraints(symbol) / account()
    async def instrument(symbol) -> Instrument  # optional; default: the symbol in instruments() (D8)
    async def submit(order) -> OrderAck
    async def cancel(client_order_id) -> None
    async def open_orders() -> list[OrderState]
    async def fills_since(cursor) -> FillsPage
    async def doctor() -> list[Check]       # credentials, permissions, clock_skew, ip_allowlist
```

- Every method is `async`. Venue-specific methods are abstract.
- `_mark_connected`, `_mark_disconnected` and `_mark_authenticated` are protected: only the subclass
  records state; callers read `connected` and `authenticated`.
- **Pending step (C4).** The base class starts with `auth_steps[0]` pending. A subclass calls
  `set_pending(step)` when it issues a challenge and `_mark_authenticated()` when the plan ends;
  `reset_pending()` restarts at the first step (an expired challenge). An unauthenticated operation
  raises `AuthRequired` whose `details.step` is `next_step()`, the real pending step, never a fallback.
- **Hosts, base URL and sandbox markers (C9, C13).** `resolve_base_url(environment)` returns the
  config's `base_url` or the venue default from `base_urls`. Core normalizes `base_url`: trailing
  slashes are removed, so a config that ends in `/` still joins single-slash request paths. The
  constructor refuses a URL whose host is not in `hosts[environment]` when that tuple is non-empty
  (`CONNECTOR_CONFIG`, `field: "base_url"`).
  A host listed for both `LIVE` and `SANDBOX` is a **shared host**: the venue runs its demo trading on the
  production host. A `SANDBOX` account on a shared host must have a connector that declares non-empty
  `sandbox_headers`; the constructor refuses the account when the connector declares none, and when
  `request_headers()` would not carry every declared marker. A `LIVE` account must never carry a declared
  marker: any such header in the live header set is `CONNECTOR_CONFIG`. Every request the connector
  sends — auth, instruments, account, submit, cancel, open orders, fills — is built with
  `request_headers(extra)`, which merges `extra` (auth and per-request headers) and then writes the
  markers last, so no endpoint can forget them and no endpoint can override them.
  Example: OKX runs demo trading at `https://openapi.okx.com`, the production host, and separates it with
  `x-simulated-trading: 1`; it declares
  `hosts={LIVE: ("openapi.okx.com",), SANDBOX: ("openapi.okx.com",)}` and
  `sandbox_headers={"x-simulated-trading": "1"}`. Binance declares distinct hosts
  (`api.binance.com` / `testnet.binance.vision`, and `demo-api.binance.com` for `binance-demo`) and an
  empty `sandbox_headers`.
- `check_constraints(instrument, request, reference_price=None)` raises `ConstraintViolation` for off-step
  quantity, below `min_qty`, above `max_qty`, off-tick limit price and a notional below `min_notional`.
  A `MARKET` order is valued at `qty x reference_price` (`Decimal` or `None`; a float is refused). Without
  a reference price the notional check is not applicable, and the returned tuple names it
  (`("min_notional",)`) instead of reporting a pass. It is the only local order check in a connector.

## 5. Behaviour

A position whose venue mark is unavailable carries `market_price` and `market_value` as `null`;
`account()` never substitutes `0`.

### 5.1 Authentication

`auth(inputs)` completes the pending step and returns the next `AuthStep` (a challenge carries
`expires_at`) or `None` when authenticated. A missing required field, an extra key or a `select` value
outside `options` is `CONNECTOR_CONFIG` naming the field, and changes no state. A wrong secret or code is
`CONNECTOR_AUTH_FAILED`. An expired challenge is `CONNECTOR_CHALLENGE_EXPIRED` and restarts the plan at
the first step. `refresh()` renews a stored session without a human; it never replays an interactive step.

**The stored session** (D7). A connector whose sign-in gives a token may implement `export_session()`,
`restore_session(values, expires_at)` and `drop_session()` (the `KeptSession` protocol of `auth.py`;
DNSE does). The service then stores the token as `session.values`, with `session.expires_at`, in the
account document, so it is encrypted like the credentials, and gives it to the connector of every later
process: the next command, and the server. No view, log, event, audit row or error holds it, and it is
one of the values every venue string is masked for.

- It is used until `expires_at` and refused from then on: the call is `CONNECTOR_AUTH_REQUIRED` with
  the step to complete. The connector also refuses a token of other credentials.
- `auth` with no input on an account whose token is live signs in nobody: it answers
  `authenticated: true`. To sign in again earlier, send the credentials step again.
- A token the venue refuses is deleted at once. Sending the credentials step again or removing the
  account deletes it too; `remove` holds the account lock, and a sign-in that ends after a removal does
  not bring the account back. There is no separate sign-out command.
- An account document that is damaged or was changed does not decrypt: every call is refused, and no
  token is used.
- A one-time code is never stored and never filled in.

**A sign-in that needs a person.** `vth connectors auth` exits 6 when it leaves a step waiting, with the
step in the usual `vt.connectors.auth.v1` document. Run by a schedule (`VT_RUN_ID` is set, no input, no
terminal), it calls the venue only to start the sign-in, never to ask for a code to be sent, and when
the step has a code field it records one alert for that run, "<venue> needs your code", whose link
opens the account ([Spec 30](30_MOBILE_REMOTE.md) section 14.5).

### 5.2 Submit

`submit` checks constraints first, then sends. Same id and same content: the stored ack with
`duplicate: true` and **no** second venue write. Same id, different content: `ORDER_DUPLICATE`, nothing
sent. A first submit returns `duplicate: false` and echoes `client_order_id`. A connector still
answers repeats this way; through the service a repeat never reaches it (section 5.6).

**The checks before a send (`ChecksBeforeSending`, CCR-33-20).** Two optional methods of a connector, a
protocol of `service.py`: `async check_order(order)` and `async check_cancel(client_order_id)`. They return
when the connector would send, and raise the refusal of `submit` or `cancel` when it would not. A connector has
both or neither, and they send `GET` only. The service holds them to it: while one runs, the HTTP client of the
account refuses every other request before it leaves (`CONNECTOR_HALTED`, reason `check_only_reads`),
whatever the order right is, also in a task that the check started. A check that asked for more than `GET` is
refused even when it hides that. When they run is section 5.6.

### 5.3 Cancel and open orders

`cancel` of an open order removes it from `open_orders()`. A cancel of a terminal or unknown id is
`ORDER_UNKNOWN`. A cancel whose target the connector cannot prove is also `ORDER_UNKNOWN`, with
`details.candidates` naming the `client_order_id`s that share every attribute the venue echoes, and it
sends nothing to the venue. `open_orders()` order is deterministic.

A venue that keeps no client id knows an order only by its own id. Before `cancel`, `open_orders` and
`fills_since` the service gives such a connector (`remember_orders`, DNSE) the orders this home sent,
read from the order audit: `client_order_id`, the venue's order id of the acknowledgement, and the
order. That id and an unchanged symbol, side, quantity and price are the proof of D9; when a venue id
was acknowledged twice, the last order owns it.

**The send times (CCR-33-21).** A venue may use an order number again on another day, so a connector may name
an order by its number, its day and its send time. One that has the optional method
`remember_send_times(times)`, the `RemembersSendTimes` protocol of `service.py`, gets the send times right
before each `remember_orders`: `client_order_id` and the time of the venue's acknowledgement
(`result.submitted_at`), aware and in UTC. They come from the same rows of the order audit: real submits with
an acknowledgement, in the environment of the account. The core reads no other file for them and sends nothing.

- Every acknowledged order has its time, also one whose number now belongs to a later order. An id with two
  such rows, which an older release could write, has the time of the last one.
- A time that is missing, has no zone or cannot be read is left out. The order is still given.
- The core compares no times: what a time means for a name or a cancel is the connector's rule.
- A connector without the method, and one with `names_by_client_id`, is called as before.

A cancel is audited with `sent: true` from the moment it is given to `connector.cancel`, whatever comes of
it. Before that the service gives the connector the order names, runs its `check_cancel` when it has one, and
reads the account and its order right again. What ends there is audited with `sent: false`: for example a
cancel of a filled order, which `check_cancel` refuses with `ORDER_UNKNOWN`.

**A shortened id (CCR-33-15).** Binance takes at most 36 characters and OKX 32 letters and digits, so an
id such as `binance-demo-main-1796774400-BTCUSDT-1` reaches them as another, shorter one, which does not
tell the core's id. A connector with `names_by_client_id = True` (`binance*`, `okx*`) works that id out of
the core's id again, with the same function as `submit`, `cancel` and `find_order`. `remember_orders`
gives it every order this home handed over, from the send journal and the order audit, also one without an
answer (its venue id is then empty). So a new process shows open orders and fills under the core's id.

- An id that this home does not know stays as the venue gives it, and one that is empty shows as the
  venue's number of the order. Its fill is never left out.
- Two orders of this home that share one id at the venue: no answer tells which of them it is, so that id
  stays as the venue gives it and the log says so.
- These are names only. Neither the account lock nor a request is needed for them, no symbol is asked for
  because of them, and a file that cannot be read is logged and stops neither a read nor a cancel. A
  journal line written back by hand with `"request": null` (section 5.6) gives no name.
- Bybit needs none of this: its short id holds the rest of the core's id, so it is read back from the id.

**What became of one order (`find_order`, CCR-33-14).** `async find_order(order, sent_at)` is an optional
read of a connector, the `FindsOrders` protocol of `service.py`: the `OrderState` in any state, or `None`
when the venue has no such order. It sends `GET` only. A venue error stays an error, and so does an
answer that cannot be read (a cut body, a number that is `NaN` or infinite, another order's id): neither
is ever `None`. When the answer does not settle it, it is `ORDER_UNKNOWN` with `details.reason`:

| `reason` | The venue's answer |
|---|---|
| `ambiguous` | two or more of its orders fit |
| `other_order` | the id names an order of other content |
| `archived` | the order was there, and its record is gone (Binance code -2026) |
| `day_over` | its order book lists today only, and the order is of an earlier day |

- Binance: one `GET /api/v3/order` with the client order id. Only the codes -2011 and -2013 are "no such
  order".
- DNSE: the whole order book of the day, by content (section 14.9). An order that this home
  knows by its venue id is left out. `createdDate` is compared with the time of the send, less what DNSE's
  clock is behind this one; clocks that differ by more than 5 minutes are `CONNECTOR_CONFIG`, field
  `clock`. A book with a page, a row or a count that does not fit is an error, because the order could be
  in the part that is missing.

`ConnectorService.find_order(target, client_order_id)` takes the order and its time from the send journal
(5.6) and asks the connector. It works on a halted account, writes no audit row and passes the checks of
every other read (14.7). It holds the account lock while it reads the journal, so a submit that is under
way is waited for, and not while it asks the venue. An id that is not in the journal is `ORDER_UNKNOWN`,
reason `not_in_journal`; one whose line lacks its order, reason `no_content`. A connector without the read
is `CONNECTOR_CONFIG`, field `find_order`, and nothing is requested.

### 5.4 Fills cursor (C3)

`fills_since(cursor)` returns the fills **strictly after** `cursor`; `None` starts at the oldest. The
page cursor is the resume token: a page with fills carries the position after its last fill and differs
from the input; a page with no fills returns the input cursor unchanged. A cursor never goes backwards.
A cursor the venue did not issue is `CONNECTOR_CONFIG` with `field: "cursor"`.

A fill the connector took from the order itself, because its venue lists no executions (DNSE's sandbox,
section 5.8), carries `source: "order"`; its `price` and `fee` are `null` when the venue gave no price.
Every other fill has no `source` and always has both.

### 5.5 Status mapping

Every venue status maps into the eight `OrderStatus` values. An unmapped or ambiguous status is
`UNKNOWN` and is never turned into `FILLED` or `CANCELED`.

### 5.6 One send per id: the send journal (D9, CCR-33-5)

**File names.** Every file of one account `<connector>:<account>` under `<home>/connectors` (the
credential document, the halt file, the send journal, the order audit, the checked-line list, the
account trail, the fill journal and its state, the execution journal of
[Spec 35](35_EXECUTION_MODEL.md) (`.exec.jsonl`), the `connectors doctor` record (`.health.json`),
the order book of the bundled fake venue (`.fake.json`), and the account and fill locks under
`locks/`) is named `<stem><suffix>` (`connectors/account_files.py`). The stem is the connector id and the
account id, each with every byte outside `a-z`, `0-9` and `_` written as `%XX` (upper-case hex),
joined by `-`; a stem longer than 180 characters keeps its first 100, then `%%` and the SHA-256 of
the whole stem. So two accounts never share a name, also on a case-insensitive file system, and a
name never leaves the folder. An account whose ids hold only `a-z`, `0-9` and `_` keeps the name
`<connector>-<account>`. Building `ConnectorService` moves the files an account had under
`<connector>-<account>` to its stem, under the account's earlier and current locks, keeping content
and mode and replacing no file; it moves nothing and refuses with `CONNECTOR_CONFIG` when two
accounts had one earlier name or a new name is already taken, and adding an account is refused while
files of no account carry its earlier name. Every other command keeps the refusal, but
`vth connectors halt` writes the account's halt file under its stem from the account key alone and
exits 0 with a warning that the move is pending, naming the refusal; the halt is recorded in the
account trail and raises its alert when the account document can be read, and a second warning
says when it cannot. `resume` keeps the refusal.

**The line is the point (CCR-33-20).** The line of the send journal is the one point at which an order counts
as sent. What ends before it is not sent: the audit row says `sent: false`, no request that writes has left,
no daily cap is used and the id stays free, so the same command gives the same answer. What ends after it
counts as sent, whatever `connector.submit` raises: a refusal, an error of an unknown class, a time limit or
an interruption. Where it is not certain on which side something happened, it counts as sent: a line that
was written in part, or whose sync failed. Nothing sets an order back to "not sent" after its line, and no
line is ever rewritten.

A connector that can say before the line that it would refuse the order has the two checks of section 5.2.
`check_order` runs after the caps and before the last look at the halt file and the limits, only for an id
that this home has not used. Its refusal is the failed check `venue_rules`; any error of it ends the submit
before the line. From the last look to `connector.submit` nothing waits. A connector without the checks
is called as before: what it refuses inside `submit` counts as sent.

**A dry run** says `would_submit: true` only when the same command with `--live` would, at that moment, give the
order to the connector. So it runs `check_order` too when the account is signed in, takes the last look and
asks whether the journal can take a line. A refusal is a failed check. A connection error ends the dry run,
as an error of its other reads does. A used id is the failed check `order_id` with the answer of `--live`: the
first acknowledgement (the result then has `duplicate: true`), `ORDER_DUPLICATE` or `ORDER_UNKNOWN`. A disk
that fails only while the line is written cannot be seen before.

`ConnectorService.submit` holds the account lock (D8) for the whole call. After every guard check
and the check right before the send, it reads `<home>/connectors/<stem>.sends.jsonl`
(0600) and, when the id is not in it, appends one line and `fsync`s the file, then the folder
(on POSIX), before `connector.submit` runs. A line is
`{"v": 1, "client_order_id", "at", "order_value", "request"}`: `v` is the integer 1, `at` the
service clock in UTC written `YYYY-MM-DDTHH:MM:SS.mmmZ` (for example `2026-11-24T09:00:00.000Z`),
whose date is the cap day, `order_value` the trusted value of D8 (a decimal string, never negative),
`request` the order document. The file is append-only: nothing rewrites, truncates or deletes it.
The changes of the account document (`enable`, `disable`, the `updated_at` stamp of `halt` and each
save of `auth`) hold the same account lock: each reads the stored document, applies its one change
and saves it as one step, never across a venue call; a wait over `lock_wait` is
`CONNECTOR_RATE_LIMITED` with `retry_after` 1 and changes nothing, a call that already holds the
lock (the sign-in inside `submit`) does not take it again, and `halt` writes its halt file first,
without waiting.

- **Repeat.** An id found in the journal, or in an intact audit `submit` row with `sent: true`
  written before the journal existed, is never handed to the connector again. An audit row that is
  damaged, or that was deleted, is no such record; see **Damaged audit** below for what the service
  then refuses and what it cannot see. The same order (every field but the id equal, decimals by
  value, so `0.010` is `0.01`) returns the venue's first acknowledgement from the audit with
  `duplicate: true` and writes an audit row with `sent: false`. With no recorded acknowledgement it
  is `ORDER_UNKNOWN`; another order under the id is `ORDER_DUPLICATE`. Neither sends anything, and
  both tell the person to reconcile at the venue with `open_orders` and `fills_since` first, and to
  send the intent under a new id only once the venue shows no order for this one. The stored
  acknowledgement is not refreshed: its `status` is the one the venue gave at the first send (a
  `NEW` may have filled since), so status comes from reconciliation. `binance` and `okx` used to
  look a repeated id up at the venue; they no longer see the repeat.
- **Known or unknown (CCR-33-23).** The result of an order is known when the audit has the venue's
  acknowledgement of it, or when every send of it ended in a definite refusal (`ORDER_CONSTRAINT`,
  `ORDER_REJECTED`). Every other order that was handed over is "result unknown", also one with an error code
  that vth does not know (`SEND-R9`). `send_journal.answered` is the one copy of this rule: the list of
  section 5.7 and the live session (14.9) use it. An unknown order counts as sent: its id stays used and the
  caps count it. What becomes of it is found out by reading only (5.7).
- **Daily caps.** `max_orders_per_day` and `max_notional_per_day` count sends, not ids: every
  journal line, and every audit `submit` row with `sent: true`, whose `at` falls on the current UTC
  day, each at its own recorded value, whatever its outcome: a send killed by `SIGKILL`, a timeout,
  an unknown answer and a venue refusal all count. A release from before the journal could send a
  rejected id again (CAP-04), so each of its rows is a send of its own, on its own day; an id that
  later enters the journal (a hand repair) keeps those rows. The one row not counted is the row this
  release writes for a journal line's own send: for an id the journal holds, the first such row
  whose `at` is not before the line's, whose `risk.order_value` equals the line's `order_value`
  (as decimals) and whose `request` is the line's order (every field, decimals by value). This
  release writes both from one request and one value on every outcome (acknowledged, rejected,
  timed out, unknown, cancelled), and never sends without a value. Any other row counts: an older
  release's resend after the line, larger, smaller or another order, and every row after a
  hand-written line (its `request` is null; a hand-repaired line whose own row exists counts
  twice). A clock stepped back between the line and its row makes the row count once more, never
  less. What stays unseen: when this release dies between its line and its row and an older
  release sharing the home resends the identical order, that resend is taken for the own row and
  not counted. An older release does not read the journal and keeps its own counting, so it can
  still resend and overshoot. `sent: false` rows (repeat answers, refusals, dry runs) and ids readable only in a
  damaged audit line do not count. The check and the reservation run under the one lock, so two
  processes cannot both take the last slot. A send without a value (`order_value: null`, only from
  a hand repair, or an older row without `risk.order_value`) makes `max_notional_per_day` refuse
  that day until it is repaired.
- **Uses up the id.** Every error `connector.submit` raises after the reservation uses up the id
  and counts toward the caps, also when the venue received nothing. The ones a connector can raise
  before its order request leaves, per core connector:
  - `fake`, `fake-otp`, `fake-shared`, `fake-no-echo`: `CONNECTOR_AUTH_REQUIRED` (not signed in),
    `CONNECTOR_CONFIG` (unknown symbol), `ORDER_CONSTRAINT` (instrument constraints),
    `ORDER_DUPLICATE` (an id already in its book, for example a book shared by two homes), and an
    injected test failure.
  - `binance`, `okx`: `CONNECTOR_AUTH_REQUIRED`, `ORDER_DUPLICATE` (in-memory record),
    `ORDER_CONSTRAINT` (`reduce_only`, a LIMIT without its price, instrument constraints), and any
    error of the venue reads before the order (instrument list, the open-order lookup of the id):
    `VENUE_UNAVAILABLE`, `CONNECTOR_RATE_LIMITED`, `CONNECTOR_AUTH_FAILED` and the other read errors
    of section 6.
  - `dnse`: `CONNECTOR_AUTH_REQUIRED` when the 8-hour trading token has expired (see below),
    `ORDER_DUPLICATE` (in-memory record), `ORDER_CONSTRAINT` (not a LIMIT DAY order, instrument
    constraints), `CONNECTOR_HALTED` (`symbol_halted`), `ORDER_REJECTED` (limit outside today's
    band) and any error of the venue reads before the order (instrument, price band, account,
    loan package). A 401 or 403 on the order request itself is also `CONNECTOR_AUTH_REQUIRED`, but
    that request reached the venue.
  The person reconciles at the venue first, and sends the intent again under a new id only once
  `open_orders` and `fills_since` show no order for the old one; that retry counts toward the daily
  caps a second time (accepted by the decision on #307). Every message of an error whose outcome
  may be unknown ends with this step (`connectors/reconcile_text.py`): "Reconcile at <venue> with
  open_orders and fills_since before using a new id." So do a timeout or a transport error of a
  `dnse` request, a 5xx answer to a `dnse` submit or cancel, a `dnse` refusal of the trading token
  (expired, or a 401 or 403 on the order request) and a failed venue call of the service after the
  send.
- **A normal DNSE flow uses up an id.** The trading token lives 8 hours in the process that
  entered the OTP. When it has expired, the service guard still sees a signed-in connector, so the
  first real submit after the expiry reserves its id and `dnse` refuses it with
  `CONNECTOR_AUTH_REQUIRED` before any request leaves (no order request, no OTP email). That
  refusal sets the `otp` step pending, so later submits are refused by the guard before any
  reservation. Its message says so: "the DNSE trading token expired after 8 hours. Complete the otp
  step, then reconcile at DNSE with open_orders and fills_since before using a new id." The person
  signs in again with a new OTP, reconciles at the venue, and only after confirming that no order
  exists for that id sends the intent under a new id, which counts toward the daily caps again. The same id is `ORDER_UNKNOWN` for ever. An execution run stops
  (`STOPPED`) at that child, and a rerun of the same parent stops on the same id with
  `ORDER_UNKNOWN`: that parent cannot continue, only a new parent id after reconciling. `live run`
  reports the refusal in `errors` and stops; a repeat on the same bar gets `ORDER_UNKNOWN` for that
  order.
- **Fails closed.** A journal that cannot be opened, read, written or synced, a line that is not a
  complete entry of this shape (an `at` that is not a real time in that format, a negative
  `order_value`), a version other than 1, or a last line without its newline stops
  every real submit of the account with `CONNECTOR_CONFIG`, `details.field = "send_journal"`, and
  nothing is sent; a dry run shows check `send_journal` false. When a byte of the new line may be in the
  file (a write that was cut, a sync that failed), the order never leaves and still counts as sent: its
  row says `sent: true`, and the message says that its id is never sent again.
- **Missing journal.** A journal is started only on an account whose audit shows no send. When the
  journal is missing or empty and the order audit of the same account holds a `submit` row with
  `sent: true`, a real submit is `CONNECTOR_SEND_JOURNAL_MISSING` (`SendJournalMissing`, a
  `CONNECTOR_CONFIG` subclass), `details.field = "send_journal"`, with `journal` and `audit` (the
  file names), `state` (`missing` or `empty`) and `sent_rows`. Nothing is created and nothing is
  sent: a new journal would not hold the ids and the daily counts of the lost lines. Halt the
  account, then restore the journal from a copy, or reconcile and write one line per sent order back
  by hand (**Recovery** below). Keep the audit as it is. An append happens only after a clean
  read under the lock and checks the last byte again, so it never joins a partial line. A lock held
  longer than `lock_wait` stays `CONNECTOR_RATE_LIMITED`; the operating system frees the lock of a
  crashed holder. Cancel, `open_orders`, `fills_since` and the other reads do not use the journal
  or the strict audit read and work as before.
- **Caller gone** (CAP-05, [D-104](24_DECISIONS_AND_OPEN_QUESTIONS.md)). `submit(..., abandoned=)`
  takes a predicate that turns true once the caller has left (the service's own `abandoned`
  default applies when the call passes none). The service reads it before and while it waits for
  the in-process lock and the file lock (every 50 ms; a waiter that leaves holds nothing and keeps
  no queue place), once both are held, and last right before the journal line. That last read is
  the point of no return: nothing awaits between it and `connector.submit`, and after it the send
  runs to its end with its usual row and journal line. A submit found gone is `CANCELLED`
  (`CallerGone`, `details.client_order_id`), one audit row with `sent: false`, no journal line, so
  the id stays free; a dry run found gone at the locks is refused the same way. A cancel never
  reads it: an order left open is the riskier side. The REST submit route and the gateway
  (`POST /api/v1/cli` and `/stream`, for `connectors submit` and `exec run`) pass a predicate set
  by the ASGI `http.disconnect` message; the terminal CLI and library callers pass none and behave
  as before. Not seen: a client that keeps its socket open without reading, a peer gone without
  FIN or RST until its operating system drops the connection, and a proxy that keeps its upstream
  connection open after its client left. uvicorn ends a half-closed connection, so its submit is
  refused.
- **Recovery** (by hand; never delete or empty the journal: it is what keeps an id from being sent
  twice). Halt the account (`vth connectors halt`), stop every process using it, keep a copy of the
  file, and reconcile with `open_orders` and `fills_since`. Then repair the damaged line in place:
  a cut-off last line becomes a complete line with the same `client_order_id`, `at` and
  `order_value` and `"request": null`; such a line holds its id (a repeat is `ORDER_UNKNOWN`) and
  counts toward the caps. When the value cannot be read either, write `"order_value": null`; the
  notional cap then refuses for that day. A line of an unknown version means a newer release wrote
  it: run that release. Resume the account when the file reads cleanly.
- **Damaged audit** (CAP-06). A home from before the journal holds its sent ids only in the audit,
  so the service reads `<stem>.orders.jsonl` strictly before a real send: a line is
  damaged when it is not one complete row (not UTF-8, not one JSON object, a duplicate key, `NaN`,
  an `action` other than `submit` or `cancel`, a `client_order_id` or `at` that is not a string, a
  `sent` or `dry_run` that is not a boolean); an empty line is neither. A complete row joined to the
  end of a cut row (the next write after a crash) is read as a row, and the damaged part is the line
  up to it. While the audit has a damaged line nobody has checked, a real submit of an id the
  journal does not hold is refused with `CONNECTOR_CONFIG`, `details.field = "order_audit"`,
  `details.damaged` = `[{line, sha256}]` (check `order_audit`; a dry run shows it false). The
  message says this call sent nothing, names each line by number and the SHA-256 of the exact bytes
  of its damaged part (without the `\n` or `\r\n`; the same before and after a row is joined to it),
  and tells the person to check at the venue. An audit that exists but cannot be read refuses every
  real submit the same way. Nothing is reserved, so the same id can be sent once the block is
  cleared. An id still readable in a damaged line (a complete `"client_order_id":"..."` in its
  damaged part) is held like a journal line without a request: a repeat is `ORDER_UNKNOWN`, also
  after the check. Ids the journal holds are answered as before, cancel and the reads (`orders`,
  drift, export) do not use this check, and `OrderAudit.read` still skips a damaged line for them.
  - **What it costs.** Every new order of that account is refused, with no time limit, until a
    person checks every damaged line; a cut last line refuses even on a home that has the journal (a
    crash in the middle of an audit row). A refused id stays free: retry it once the block is
    cleared.
  - **Clearing it, by hand.** Never edit, empty or delete an audit or journal line. Halt the
    account, reconcile with `open_orders` and `fills_since` (the orders a damaged line may hold,
    including any id still readable in it), then add one line per damaged line to
    `<home>/connectors/<stem>.audit-checked.jsonl`: `{"v": 1, "line": <number>,
    "sha256": "<64 lowercase hex>"}`, with an optional string `"note"`, and resume. Only a line with
    exactly these keys and types and a match on both the number and the hash stops that damaged line
    from blocking; any other line in the file (another shape, a duplicate key, other keys, a cut
    line) clears nothing, and a file that cannot be read clears nothing. No code writes this file.
    Any local process that can write the data folder can write it, as it could already edit the
    audit.
  - **What it cannot see.** A deleted audit line, or a row cut before its first byte, leaves no
    trace, so its id can be sent again. A damaged byte that leaves a complete row of the right shape
    (another id, `"sent": false` in place of `true`, another request) reads as that row. Once a
    person has checked a line, an id it held that is no longer readable in it is free. A row another
    process is writing when the scan runs (the refusal row of a lock that was not free is written
    without the lock) can look cut for that moment and refuse that one send. The audit has no
    rotated files to read.
- **Reach and what is not covered.** The journal and the caps belong to one home and one
  `<connector>:<account>` name: every process on that home, restarts, and a process killed at any
  point (before the reservation, after it and before the send, during the send, after the venue
  answered and before the audit row). Not covered: another home on the same machine, another
  machine or copy on the same venue account, a deleted home or an older restored one, and two
  account names with the same venue credentials. Each of those keeps its own ids and caps, so each
  can send the same id once, and `dnse` cannot refuse the repeat (its order request carries no
  client id). Holding them together needs a venue-account identity, a new design. "Several
  signed-in instances" is met only within this reach. On Windows the lock is `msvcrt` and the
  folder is not synced; that path is not tested.

### 5.7 Fill journal (DRIFT-03)

`ConnectorService.fills` keeps every fill a read gets from the venue (`connectors/fill_journal.py`).
It reads the clock, calls `fills_since`, stores the page, and returns the page exactly as before. It
makes no other venue call: the journal holds only what callers already read (the execution
runtime's reconciles, `vth connectors fills`, the HTTP route, the web panel). Nothing in the journal
is sent anywhere, and nothing reads it to decide an order.

- **Files**, in `<home>/connectors/`, mode 0600, folders 0700:
  - `<stem>.fills.jsonl`, append-only, one line per fill (**The key of a fill**, below):
    `{"v": 1, "fill_id", "client_order_id", "symbol", "side", "qty", "price", "fee",
    "fee_currency", "at", "read_at"}`. The line is built from these named fields of `Fill.to_dict()`,
    so money is the venue page's decimal string (never a float), `at` is the venue's fill time and
    `read_at` the service clock as `YYYY-MM-DDTHH:MM:SS.mmmZ`. A page's new fills are appended with
    one write and one `fsync` (and the folder's `fsync` when the file is new). A fill already in
    the file is not written again: the first line is kept. A journal that is a symbolic link or not
    a regular file is not written. So a fill that an earlier release stored under the venue's shortened
    id keeps that line when it is read again under the core's id (section 5.3): it is not booked twice,
    and the page that is returned carries the core's id (`LIV-R24`, [Spec 43](43_LOGIC_PROOF.md)
    section 3.9).
    A page that holds a fill with an unknown price (section 5.4) is not stored, and the service logs
    it; the position does not move, so the next read gets the page again. A stored line has no `source`.
  - `<stem>.fills.state.json`, replaced atomically after the lines are on disk:
    `{"v": 1, "cursor", "anchor", "since", "read_through", "bytes", "sha256", "excused"}`:
    `bytes` and `sha256` are the length and SHA-256 of the journal's first bytes when the state was
    written (whole lines), and `excused` the offsets of cut lines this code ended with a newline
    before an append (a write cut by a crash). A state that names a DNSE day in doubt (below) is
    `"v": 2` and has one more field, `doubted`: the start of that day.
  - `locks/<stem>.fills-lock`, apart from the account lock (section 5.6), so a read
    never waits for a submit. Its suffix is not `.lock`, so no account name can share it.
- **The key of a fill** (CCR-33-19). A fill is known by its `fill_id`. For `dnse`, `dnse-sandbox`,
  `dnse-lightspeed-api-v2` and `dnse-lightspeed-api-v2-sandbox` it is known by its `fill_id` and the DNSE
  day of its `at`, which starts at 00:00 UTC+7: a DNSE fill id is `<order number>-<cumulative quantity>`,
  and an order number may come again on another day. The page, the file and every reader use the same key
  (`_key`). No file changes for it: each line has its `at`, so a journal written before gives the same
  fills, and no line is rewritten. A fill of a second day that an earlier release left out, because it knew
  the id, is stored when a read lists it again. The key is no claim: what an account may claim comes from
  `registry.fill_venue` alone, and `dnse-lightspeed-api-v2` claims nothing. Assumed: DNSE does not move the
  time of a fill to another DNSE day.
- **A known DNSE fill with other content.** For the same four ids a known fill that comes again is
  compared with its first line: symbol, side, quantity and price, the amounts as decimals (25,000.0 is
  25,000). `client_order_id`, the fee and `read_at` are not compared: a fill may be read under two names of
  its order (`LIV-R24`). When the content differs, the first line stays and that read moves no state:
  `cursor`, `since`, `read_through` and `anchor` stay as they were. The read writes one warning to the
  local log, `event=known_fill_other_content connector=<connector id> fills=<count>`, and nothing else
  about the account or the fill.
- **A day in doubt** (CCR-33-26, `FIL-R7`, [Spec 43](43_LOGIC_PROOF.md) section 3.9). A day with a known fill
  that came with other content is not moved over: in doubt the day stays unread. The read that found the other
  content stores the DNSE day of the read as `doubted`, beside the position and the claim as they were. While
  the state names that day, an empty page of it claims nothing, in the same process or a new one: `since` and
  `read_through` stay. A page with fills moves `cursor` and `anchor` by the chain rule. The first state that is
  written on a later DNSE day is `"v": 1` again, without the field. A state without the field is read as before,
  and neither a line nor a state is rewritten only to add it or to remove it. A release that does not know
  `"v": 2` reads such a state as one of another version (**Damaged state**, below): it is empty, claims nothing
  and is left alone; the fills are still stored.
- **A page that names an order.** A connector with one of the same four ids may give a page the field
  `incomplete`: the ids of the orders whose fills are not all there yet. When it is not empty, the fills of
  the page are stored and that read moves no state, as above. It puts no day in doubt. The names are not
  stored. A page without the field, or with an empty one, is handled by the chain rule alone.
- **Reader.** A line that is not complete JSON of this shape (a cut last line, another version,
  a float, an unknown side) is skipped and counted as unreadable. Its fill is not known, so the next
  page that holds it stores it again. A cut last line gets a newline before the next append.
- **Chain rule.** A read is a chain link when its input cursor equals the stored `cursor` (no state
  file counts as `null`), or, for `fake`, `okx`, `bybit` and `dnse` only, when its page holds the
  `anchor` fill: the last fill of the page that set `cursor`. These four order a page's fills in one
  total order strictly after its input (the fake's count, okx `(ts, billId)`, bybit
  `(execTime, execId)`, dnse `(at, fill id)`), so a page holding the anchor holds every fill from the
  stored position to its own cursor. For an account with the claim rules of `dnse` the anchor counts only
  while `since` is the start of the DNSE day of the read, because a later day may use its fill id again. A
  fill that the page brings for the first time is not the anchor: the anchor is a fill that the journal
  already holds. A read from the stored `cursor` is a link on every day. A page that does not hold it moves nothing. `binance`, whose
  cursor is one position per symbol, and every other connector keep the first condition only. A link
  with fills moves `cursor` to the page's cursor and `anchor` to its last fill. Any other read stores
  its new fills and leaves the state alone.
- **Claim.** An empty page at the stored cursor is a claim: every fill the venue reports with `at` in
  [`since`, `read_through`] is in the journal. `read_through` is the clock read just before that
  call and never goes back. `since` is how far back the venue's reads reach. These reaches are
  assumptions about each venue, read from its connector and not verified on a real venue:

  | Connector | `since` | Kept while |
  |---|---|---|
  | `fake` | `null`: the whole history | always |
  | `okx` | read time - 80 days (OKX lists about 3 months of fills) | the last `read_through` is at most 80 days old |
  | `bybit` | read time - 7 days (a read from `null` covers the last 7 days) | the read is from a cursor (read forward), or the last `read_through` is at most 7 days old |
  | `dnse` | the start of the venue day (00:00 UTC+7) | the last `read_through` is on the same venue day |
  | `binance`, any other | no claim: `since` and `read_through` stay `null` | |

  When the condition does not hold, the claim restarts at this read's reach, so it never covers a
  span the venue may no longer list. On `dnse` a read from `null` on a later venue day than `since`
  restarts the chain (`cursor`, `anchor`, `since` that day, no claim until an empty page): a dnse
  read lists only today's orders. A `read_through` of `null`, or a state file that cannot be read,
  claims nothing; a fill with `at` before `since` is not covered.
- **Damaged state.** A state file that is not this exact shape reads as `{cursor: null}` with no
  claim, and the next read from `null` rebuilds it. A missing journal (deleted) makes the state
  read the same way: it starts over, and the next reads store and claim again. A state of another
  version, or a `"v": 2` with other fields than those above, is read as empty and left alone.
- **Damaged journal.** The state is judged against the journal before every append and in every
  `state()`: the journal must still hold `bytes` bytes, they must be whole lines with no
  unreadable line outside `excused`, and their SHA-256 must be `sha256`. When any of this fails
  (a cut, a line edited even into another valid line, a journal replaced by another file of any
  size, a journal restored from before the state), `state()` is empty (`cursor`, `anchor`,
  `since`, `read_through` all `null`) and no later read writes a state: the journal still gets
  every new fill, but that account claims nothing again until a person acts (see **Recovery**).
  A new state's `bytes` and `sha256` are only ever the old cover, checked on disk, extended over
  the whole lines after it; the process's tail cache never feeds the digest. An unreadable line
  after the old cover is taken into the new cover, so the state written over it claims nothing
  from then on. A cut line this code ended with a newline is excused only when it starts at or
  after the old cover: the append it belonged to wrote no state, so none of its fills was
  claimed, and they are stored again by the next page that holds them. A state file older than
  the journal (restored) still verifies its own first bytes and keeps its older claim. The check
  reads the covered journal once per state write and per `state()`.
- **Failure.** A fills lock not free within 2 s, a disk error (full, read-only, permission) or any
  other error in the journal gives one warning, `fills of <account> were returned but not stored:
  <exception class>`, and the page is returned unchanged; the state never moves past a fill that is
  not on disk. A failed append can leave a cut line: it is skipped and its fills are stored at the
  next read. The write runs in a worker thread that releases the lock itself, so a caller that
  leaves meanwhile does not cut it.
- **Recovery.** If a venue refuses the stored cursor (another venue account under the same name, a
  removed and re-added account), delete the state file; the journal stays. After a damaged
  journal, move the journal and the state file away (the next reads start over); deleting only
  the state file accepts the journal as it is, edits included, and an unreadable line in it ends
  the new claim again. Removing an account keeps both files.
- **Reach and what is not covered.** One home and one `<connector>:<account>` name, like section
  5.6. Not covered: fills no caller read (an account used only by `vth live run` has none); fills
  the venue no longer lists (older than the reaches above, a dnse day nobody read, a binance symbol
  the read does not poll); a venue that rewrites a fill under the same id (the first line stays);
  a DNSE fill whose time moves to another DNSE day (it is a second fill); a day in doubt whose state could
  not be written, or a read of that day that is stored after the state has moved to a later one; on DNSE, a
  fill with the anchor's id from a later day that another reader stored first, while `since` has moved to that day;
  two venue accounts that reuse one fill id under one account name; a fill whose line was edited
  into another valid line keeps the edited line (its id is known, so it is not stored again), and
  the claim ends for good as above; a line damaged while a process runs is not stored again by
  that process (its tail cache checks only the file, its size and its last 64 bytes); a reader that
  reads while a page is being appended can see the last line cut for that moment. Nothing rotates or trims the journal (about 250 bytes
  per fill). The reaches have not been checked against a real venue.
- **Windows.** The journal is read with `lseek` and `read` only (no `pread`), `fchmod` and the
  folder `fsync` are used on POSIX only, and `O_NOFOLLOW` is not available there, so a symbolic
  link in place of the journal is followed. The lock is `msvcrt` (section 5.6). Not run on
  Windows; a test runs the journal with `os.pread` and `os.fchmod` removed.

**Orders without a result (CCR-33-16, CCR-33-23).** The send journal (section 5.6) gets an order's line before
the venue does, and the order audit its row after the venue answered. A process that ends between the two
leaves a line without a row, and a connection that ends leaves a row with an error that says nothing about the
order. `vth connectors orders` lists each order whose result is not known (5.6, `SEND-R9`) under `unknown`,
oldest first: the time of its line, the id, symbol, side, type, quantity, limit price and value the journal
holds, and its `state`:

- `result unknown`, with a note that names the look-up below, the open orders and `vth connectors fills`; on
  an account that is not looked up it names `vth live status` instead of the look-up;
- the `result` of its `settled` line (`at_venue`, `not_at_venue`, `day_over` or `by_person`) when the
  session journal has one (section 14.9), with `settled_at` and the venue's order id.

Only a row of the send itself says something about it: a dry run, a refusal before the send or a cancel of the
same id does not hide the order. An order that another process is sending at that moment is listed too, until
its answer is written. The journal is read before the audit, so an order that ends between the two reads is not
listed. An order that only the audit holds is listed from its row. `history`, its order, the counts and the
caps stay as they were. When the send journal is missing or damaged, the list is that of the audit alone and
`notes` says that the journal could not be read; an account that never sent an order has no journal and gets no
such note. With `--open`, `unknown` and `notes` are empty, and nothing is looked up.

**The look-up (CCR-33-23).** `vth connectors orders` asks the venue what became of such an order
(`live_settle.look_up`), once for each order in each call, with `find_order` (5.3). It asks when all of this
holds:

- the account is a proved demo account (`require_demo_account`, 14.8); a live account is never asked;
- its send journal line is at least 90 s and at most 24 hours old;
- it has no `settled` line, and its id does not have the form of a session's order
  (`<connector>-<account>-<bar>-...`): a session settles its own (14.9). The orders of `vth live run` have that
  form too, and the note says to look at the venue's own order list;
- it is one of the 5 newest such orders. One question takes at most 10 s, and the command never waits or sleeps.

| The venue's answer | What follows |
|---|---|
| the order, in any state | `at_venue` with the venue's order id |
| `day_over` | `day_over` |
| "no such order", any other `reason`, an error, no answer | nothing: the order stays "result unknown" |

- It only reads (`SEND-R10`): `GET`, to the host that the account already uses. No order, cancel or repeat follows
  from an answer. The same id is still refused, and the order counts as sent (`SEND-R11`).
- One answer never says that an order was not sent, so the look-up never gives `not_at_venue`.
- A venue order gets the name of at most one id (`SEND-R12`): one that answers for two ids, or that an
  acknowledgement or a `settled` line of another id has, settles none of them. In doubt an order stays "result
  unknown".
- The answer is one `settled` line of the session journal, as a live session writes it. The files are read again and
  the line is written under the runner lock, which is taken for that only. While a session holds the lock
  nothing is written, and this call shows the answer with `settled_at` null.
- `_remember_orders` also takes the orders that were settled as `at_venue`, with the time of their send journal
  line, so the fills, the open orders and `cancel` use vth's own id from the next command on. A venue id that
  an acknowledgement has stays with that one. A file that cannot be read is logged and changes nothing.
  `find_order` is not told them, so `settle` (14.9) gets the answers it always got.

### 5.8 A sandbox without market data (CCR-33-9)

A venue's sandbox may serve no market data. A connector says so for a symbol with
`market_gap(symbol)` (the `MayLackMarketData` protocol of `service.py`), which returns the reason and
whether the price band is known. It returns `None` on `LIVE`, always and without a read: there a
missing rule refuses the order as before.

For DNSE's sandbox the evidence is a 404 of `GET /market/instruments` or `GET /price/{symbol}/secdef`
and nothing else. A 404 of another read, a 5xx, a 429 or a timeout keeps its error. The rule reads the
account's environment, never a header or a setting. Then:

- tick and lot come from the shipped Vietnamese stock profiles;
- without a band, the order check lists `price_band` as passed with the detail
  `price band not checked: the sandbox has no market data`; the row is absent otherwise;
- a LIMIT order is valued at its own price and the caps apply to that value; a MARKET order is refused
  on `valuation` with `details.reason: "no_market_data"`;
- `ConnectorService.quote` returns `None` and does not read the touch, so `vth exec run` goes on without one
  ([Spec 35](35_EXECUTION_MODEL.md) section 9). A gap that cannot be read keeps its error there too.

Such a venue may also have no list of its instruments. `ConnectorService.instrument(target, symbol)` asks the
connector for one instrument: as `instruments` it needs no sign-in and writes no audit row, an unknown symbol
keeps the connector's error, and an answer that is not the `Instrument` of the symbol is `CONNECTOR_CONFIG`
with `details.field: "instrument"`. `ConnectorService.order_forms(target)` returns the order types and the
times in force that the connector declares, without a session and without a request.

## 6. Errors (`errors.py`)

All subclass `ConnectorError`, which subclasses `VectorTradingError`. `details` is JSON-native. The CLI
and API report `error.code`, not the class name.

| Class | `error.code` | Exit | API status | `details` |
|---|---|---|---|---|
| `ConnectorNotFound` | `CONNECTOR_NOT_FOUND` | 1 | 404 | `connector_id`, `known` |
| `ConnectorEnvironmentUnavailable` | `CONNECTOR_ENVIRONMENT_UNAVAILABLE` | 1 | 422 | `connector_id`, `environment`, `served`, `install` ([Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 5) |
| `ConnectorConfigError` | `CONNECTOR_CONFIG` | 1 | 422 | `field` |
| `SendJournalMissing` (a `ConnectorConfigError`) | `CONNECTOR_SEND_JOURNAL_MISSING` | 1 | 422 | `field` (`send_journal`), `journal`, `audit`, `state` (`missing` or `empty`), `sent_rows` (section 5.6) |
| `AuthRequired` | `CONNECTOR_AUTH_REQUIRED` | 1 | 401 | `step` = the pending `AuthStep` |
| `AuthFailed` | `CONNECTOR_AUTH_FAILED` | 1 | 422 | secret-free message |
| `ChallengeExpired` | `CONNECTOR_CHALLENGE_EXPIRED` | 1 | 401 | - |
| `ResendUnsupported` (`auth.py`) | `RESEND_UNSUPPORTED` | 1 | 422 | `step`; `connectors auth --resend` on a step whose venue sends no code on request |
| `RateLimited` | `CONNECTOR_RATE_LIMITED` | 5 | 429 + `Retry-After` | `retry_after` seconds. The venue answered HTTP 429, or DNSE answered HTTP 403 with code `OA-401` (its quota is used up). An order or a cancel that gets it is never sent again by itself |
| `OrderRejected` | `ORDER_REJECTED` | 1 | 422 | `venue_code`, `retryable` |
| `DuplicateOrder` | `ORDER_DUPLICATE` | 1 | 422 | `client_order_id` |
| `ConstraintViolation` | `ORDER_CONSTRAINT` | 1 | 422 | `problems`: `[{"field","message"}]` |
| `AccountHalted` | `CONNECTOR_HALTED` | 1 | 422 | `reason` (`halt`, `demo_only`, or `orders_refused` with `guard` = `order_right`, section 14.11) |
| `VenueUnavailable` | `VENUE_UNAVAILABLE` | 5 | 503 | `retry_after` |
| `UnknownOrderState` | `ORDER_UNKNOWN` | 5 | 422 | `client_order_id`, `candidates` on a cancel the venue cannot attribute (D9), and `reason` of a `find_order` (section 5.3); reconcile with `open_orders` / `fills_since` before using a new id (section 5.6) |
| `CallerGone` | `CANCELLED` | 4 | 422 (no caller is left to read it) | `client_order_id`; nothing was sent and the id is free (section 5.6) |
| `SessionRefused` (`services/live_session_base.py`) | `LIVE_SESSION_*`, the codes of section 14.8 | 1 | no route | `reason` and `guard` of a demo refusal, `account` |

`ConnectorError` itself (`CONNECTOR_ERROR`, exit 1, 422) is the base class; no connector raises it
directly.

Exit code 6 is not an error: `connectors auth` left a step that waits for a person (section 5.1).
Exit code 5 means "retryable": exit 3 keeps meaning "a check failed" and 4 "cancelled"
([docs/cli/01_conventions.md](../docs/cli/01_conventions.md) section 5). A message says what is wrong and
what to do, and never contains a credential value.

For a venue's own ids the message of `CONNECTOR_ENVIRONMENT_UNAVAILABLE` names the connector to use or
the distribution to install ([Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 5). A `LIVE` account added over
a name that holds a sandbox's records is `CONNECTOR_CONFIG` with `details.field = "account"` (Spec 34
section 12). A sandbox connector's request to any other host is `CONNECTOR_CONFIG` with
`details.field = "base_url"`, before a socket opens (Spec 34 section 12.5).

## 7. Registry (`registry.py`)

| Function | Rule |
|---|---|
| `register(cls)` | Decorator; validates the class (id, descriptors, non-abstract) and writes one key `(cls.id, env)` per entry of `capabilities.environments` (C15, [Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 4). The same class again is a no-op; a different class on one of those keys is `CONNECTOR_CONFIG` naming both modules. |
| `register_all(obj)` | `obj` is a class, a zero-argument callable returning classes, or a collection of classes (C1). |
| `discover()` | Built-ins, then entry points of group `vector_trading.connectors`, then `VT_CONNECTORS` (comma list of `module:Class` or `module:factory`); returns `dict[tuple[str, Environment], type[Connector]]`. Idempotent. Each entry point loads alone (`discovery.py`): one that raises, names no connector or claims an id it may not serve is left out and listed with its error, and the others load. An id with a row in the order table (section 14.11) belongs to the package of its row; an id without a row that two packages claim is served by neither. A `VT_CONNECTORS` entry with an id of the order table is `CONNECTOR_CONFIG` naming the id and the package to install, whether or not that package is installed, and nothing of the entry is registered; a test uses an id of its own. |
| `broken()` | The entry points that the last `discover()` left out, each with its package and error. |
| `resolve(id, environment)` | The class on that key; a missing key raises `ConnectorEnvironmentUnavailable` with `served` and `install` (section 6, C16). |
| `get(id, config)` | Resolves `(config.connector_id, config.environment)` and builds it; an unknown id raises `ConnectorNotFound` listing the known ids. |
| `describe_all()` | JSON-ready descriptors sorted by id, with `fields`, `auth_steps` and the additive `halves` list (C17, [Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 2.2); drives `vth connectors list`. A plugin that was left out has a row `<package>:<entry point>` with `installed: false` and `error`. No value appears. |

### 7.1 An account whose plugin was removed

A stored account is an **orphan** when no installed class serves its connector id and environment:
its connector plugin was removed. The state is computed on each read and is not stored; installing
the plugin again ends it.

| Call | Answer for an orphan |
|---|---|
| `connectors accounts`, `GET /connectors/accounts` | Listed with the other accounts. Every row has `unavailable`: `null`, or `{"reason", "plugin"}` for an orphan, where `plugin` is the package to install or `null` when it is not known. Its stored fields all read as secret, so none has a fingerprint |
| `connectors positions` | The other accounts are answered; the orphan is named under `errors` with its reason, by account and by symbol, so a sum says which account it leaves out |
| `connectors venues`, `GET /connectors/venues` | A venue counts its orphans; its row is `not_installed` and names the package |
| `connectors remove`, `DELETE /connectors/accounts/<id>/<account>` | The credential document is deleted, once, under the account lock. No connector is built and no venue is called. The order audit and a halt file stay |
| Every other call on the account (an order, a cancel, a sign-in, a read, the live guard) | `CONNECTOR_ENVIRONMENT_UNAVAILABLE` with `details.install` = the plugin, before any connector is built. `CONNECTOR_NOT_FOUND` stays the answer for an id that no plugin and no account has |

`<home>/connectors/plugins.json` (`0600`) maps each connector id that an installed plugin ships to
its distribution, `{"demo-venue": "equitysi.demo-connector"}`. It is written when an account is added
and before `vth plugins remove`, holds nothing of an account, and is read only to name the plugin; a
missing or damaged file means the name is not known. A venue of section 15.1 takes the name from its
own table.

`vth plugins remove <connector package>` first names the accounts it makes unavailable, then asks.
Without a terminal to ask on it needs `--yes`. A package that no account uses is not asked about, and
one that does not load is removed after a notice that its accounts could not be read.

## 8. Fake connectors (`fake.py`)

`fake` has one `credentials` step (`api_key`, `api_secret`). `fake-otp` runs `credentials`, then a
`challenge` step `otp` (the fixed code `123456`, five-minute expiry), then `complete`. Both keep an
account, orders and fills in memory, make no network call, sleep only with `asyncio.sleep(0)`, and expose
a `FakeTransport` (writes, hosts, headers, failure and status hooks) and `fail_next(error)` for
error-mapping tests. They do **not** enforce the live guard. A `SANDBOX` account resolves to
`sandbox.fake.invalid`, `LIVE` to `production.fake.invalid`.
`fake-shared` is the shared-host shape of C13: both environments resolve to `production.fake.invalid`,
and every sandbox request carries `x-fake-sandbox: 1`. The contract suite uses it to prove the marker
mechanism without a venue; it never appears in a production account.
`FakeNoIdEchoConnector` (`fake-no-echo`) is the venue shape D9 must survive: it never echoes its own
order id and binds an order only by the attributes it repeats back. Two orders that tie on every one of
those attributes stay `UNKNOWN`, and a cancel for either is `ORDER_UNKNOWN` with `details.candidates`.
It is the contract suite's attribution fixture and is deliberately not registered.

Every fake also accepts an `echo_secret` constructor keyword. With it on, the venue behaves like the
venues of D7: its rejection `message`, its error `code`, every venue order id, the ack `warnings`,
the free-text order note (`reject_reason`) and every fill id echo one fixed marker
(`ECHO_SECRET_MARKER`, a constant, not a credential or session token). The fake's parse boundary masks
the marker before anything is stored, logged or raised, and the contract suite's behaviour 26 proves it
(section 9).

Every fake has the words of an event stream too (section 14.12), at `stream.sandbox.fake.invalid` and
`stream.production.fake.invalid`. Nothing answers there: a test gives the core a socket of its own.

## 9. The contract suite (`contract.py`)

`ConnectorContract` is a pytest base class. A connector's test module subclasses it, provides the
`config`, `connector` and `transport` fixtures and the hooks for its venue. `CONTRACT_HOOKS` in
`contract.py` lists every member that a suite may define:

| Member | What it gives |
|---|---|
| `config`, `connector`, `transport` | the three fixtures |
| `make_connector` | a second connector for behaviour 22, with a mock venue of its own |
| `credentials`, `bad_credentials`, `answers` | the inputs of the auth steps |
| `foreign_cursor`, `unknown_symbol`, `echo_marker` | values of the venue that a behaviour probes with |
| `sample_order`, `_fill_orders` | a valid order, and orders that fill |

An override of any other member would replace a check: the check of a connector package refuses it
([Spec 43](43_LOGIC_PROOF.md) section 5.6, `PKG-CON-R1`). A suite may add fixtures and tests under names of its
own. It asserts 33 behaviours:

1. Descriptor completeness (id pattern, names, tuples, first step `credentials`, capabilities).
2. A `select` field has options; a `pattern` compiles; every field has a label and kind.
3. Descriptors, `to_dict()` and `repr` hold no field value.
4. `connect()` twice is a no-op; an operation before it is `VENUE_UNAVAILABLE`; `close()` twice is a no-op.
5. An unauthenticated operation is `AUTH_REQUIRED` with `details.step` equal to the pending step.
6. Step input validation (missing, extra, out-of-options) is `CONNECTOR_CONFIG` naming the field.
7. An expired challenge raises `CHALLENGE_EXPIRED` and the plan restarts.
8. A wrong secret is `AUTH_FAILED`; no marker string in `str`, `repr`, `details` or logs.
9. `instruments()`: unique symbols, `Decimal` fields, `step_size > 0`, `tick_size > 0`.
10. `constraints(symbol)` matches the instrument; an unknown symbol is `CONNECTOR_CONFIG`, `field: symbol`.
    A `MARKET` order below `min_notional` at its reference price is `ORDER_CONSTRAINT` with zero writes;
    without a reference price the notional check is reported not-applicable. A position with a null mark
    serializes to `null`, never to `0` or a float.
11. Constraint violations raise `ORDER_CONSTRAINT` with `problems` and **zero venue writes**.
12. Same id and content: equal ack, `duplicate is True`, one write.
13. Same id, different content: `ORDER_DUPLICATE`, nothing sent.
14. A first submit has `duplicate is False` and echoes the id.
15. `open_orders()` holds only open statuses, deterministically ordered.
16. `cancel` removes an open order; a terminal or unknown id is `ORDER_UNKNOWN`; an unattributable id
    is `ORDER_UNKNOWN` (25).
17. Fills paging: strictly after the cursor, advancing, echo on an empty page, foreign cursor refused.
18. Status mapping into the eight statuses; `UNKNOWN` stays `UNKNOWN`.
19. `RATE_LIMITED`, `VENUE_UNAVAILABLE`, `ORDER_REJECTED` and `ACCOUNT_HALTED` are reachable with code and exit code.
20. No `float` in any `to_dict()`; every datetime ends in `Z`.
21. Every `to_dict()` survives `json.dumps(..., allow_nan=False)`.
22. Hosts and sandbox markers (C13), in three probes. (a) A `SANDBOX` on a **distinct** host resolves
    to `hosts[SANDBOX]`, a config pointed outside that set is `CONNECTOR_CONFIG`, and no recorded request
    carries a declared marker or reaches a `LIVE` host. (b) A `SANDBOX` on a **shared** host (the same
    entry in `hosts[LIVE]`) passes only when `sandbox_headers` is non-empty and every recorded request —
    auth, instruments, account, submit, cancel, open orders, fills — carries every declared marker and
    reaches that host; a shared-host connector that declares no marker, or whose `request_headers()`
    drops one, is `CONNECTOR_CONFIG` at construction, before any request. (c) A `LIVE` config whose
    `request_headers()` adds a declared sandbox marker is `CONNECTOR_CONFIG` at construction.
23. `doctor()` returns `credentials`, `permissions`, `clock_skew`, `ip_allowlist` as `{name, ok, detail, fix}`.
24. `discover()` is idempotent; a broken entry point names its package; an entry point returning several
    classes registers all of them (`tests/python/test_connector_contract.py`, `TestRegistry`).
25. Attribution (D9). Two orders identical in every attribute the venue echoes are submitted with
    different `client_order_id`s and the transport fills one (`fill_one`). A connector that echoes a venue
    order id (`venue_order_id` in the ack or the open order, distinct for the two) binds that fill to the
    order the venue filled, keeps the other open and cancelable, and refuses the filled one as
    `ORDER_UNKNOWN`. A connector that echoes no id reports both orders `UNKNOWN` and visible, and
    `cancel` of either is `ORDER_UNKNOWN` with `details.candidates` naming both and **zero venue
    writes**. A connector that guesses fails the probe. Every connector runs behaviour 25; no connector
    may skip it.
26. Venue strings are sanitized (D7). When the connector's venue-echo fixture returns a marker
    (`echo_marker`), the suite checks it after `submit`, `cancel`, `open_orders` and `fills_since`: it
    appears in no raised exception (`str`, `repr`, `details`), in no `OrderState`, `Fill` or `OrderAck`
    field or `to_dict()`, and in no captured log record. A connector that never echoes a secret has no
    marker and passes trivially — that is the point, not an opt-out. The fake's `echo_secret` mode
    exercises every sink, and a local class that forwards the venue `code` raw fails the probe
    (`tests/python/test_connector_contract.py`).
27. Single source of the mapping (D13). `sign`, every `parse_*`, `map_status`, `map_error` /
    `ERROR_TABLE` and the fills-cursor rule are defined in exactly one module of the connector's import
    graph; a second definition in a half, a subclass or a sibling module fails the probe.
    `contract.assert_single_source(cls)` runs the same AST check for an external package's suite. A half
    may override the flow (`submit`, `cancel`, `request_headers`, ...) and must still pass every
    behaviour; it may not redefine the mapping ([Spec 34](34_SANDBOX_LIVE_SPLIT.md) sections 6 and 10).
28. Environment fence (D13). `resolve(id, env)` returns only a class whose `capabilities.environments`
    contains `env`; a sandbox-only class built with a `LIVE` config raises
    `CONNECTOR_ENVIRONMENT_UNAVAILABLE` with `served` naming what it serves; a live document never
    reaches a sandbox class through the service. All three probes use zero network
    ([Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 10).

[Spec 35](35_EXECUTION_MODEL.md) C22 adds behaviour 29 for `Quote`; it runs for every connector whose
`supports_quote` is true, and the others assert the flag is `False` and that `quote` returns `None`
(the runtime then refuses with `EXEC_NO_QUOTE`).

Behaviour 30 (D8, CCR-33-6) runs for every connector: `instrument(symbol)` returns an `Instrument`
whose `symbol` and `quote` equal the entry of `instruments()` for up to three listed symbols, an
unknown symbol is `CONNECTOR_CONFIG`, and the reads count no venue write. `instrument` is optional:
the base class default looks the symbol up in `instruments()`, and the fake, binance, okx, dnse and
bybit override it with their per-symbol read (cached on binance, okx and bybit; one signed
`GET /market/instruments?symbol=` on dnse). `CONTRACT_REVISION` stays 2, as for `quote` (C18).

Behaviour 31 (CCR-33-13) runs for a connector whose `supports_orders` is false: `submit` and `cancel`
raise `CONNECTOR_HALTED` with reason `orders_refused` and send nothing. The behaviours that need an
order (11 to 18, 25 and 26) are skipped for it, and the others leave their order part out.

Behaviour 32 (CCR-33-17) runs for a connector whose `supports_stream` is true: it has the four methods of
section 14.12, its `stream_url` is one the core accepts, `stream_hello` differs from one call to the next,
every message is a string, a text of no venue signs nobody in and is no event, and none of the four sends a
request.

Behaviour 33 (CCR-33-20) runs for a connector that has `check_order` or `check_cancel`: it has both. What
`check_order` refuses, `submit` refuses with the same code and zero venue writes; what it lets through reaches
the venue. `check_cancel` and `cancel` agree on an open order, a cancelled one and an unknown one. Neither check
counts a venue write. `CONTRACT_REVISION` stays 2.

## 10. CLI and API surfaces (built)

```
vth connectors list | show <id> | add | remove | accounts | auth | enable | disable | halt | resume
vth connectors doctor | account | positions | instruments | submit | cancel | orders | fills | log | watch
vth connectors venues | test <id>
vth live run --connector <id>:<account> --alpha NAME --dataset ID --max-order-value N [--max-orders-per-bar N] [--bar ISO8601] [--dry-run|--live]
```

Schemas: `vt.connectors.list.v1`, `.show.v1`, `.accounts.v1`, `.auth.v1`, `.account.v1`,
`.instruments.v1`, `.order.v1`, `.orders.v1`, `.fills.v1`, `.doctor.v1`, `.change.v1`,
`.positions.v1`, `.log.v1`, `.venues.v1`, `.test.v1`, `.watch.v1`, `vt.live.run.v1`, `vt.live.session.v1` (section 14.8).
The list, show and doctor documents carry the additive `halves` field (C17,
[Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 2.2); no existing key changes. `vth connectors show <id>`
prints one line per half, and `doctor` gains a `half` check naming the module that answered.
Secret steps read their fields from a file or stdin (`--fields-file`), never from `ps`-visible flags.
API paths live under `/api/v1/connectors/...` and use the status map of section 6. Mobile is read-only.

`vth connectors watch <id>:<account>` follows an account through its event stream until it is stopped
(section 14.12). It streams (`--ndjson`, `POST /api/v1/cli/stream`; no route of its own), only reads, works on
a halted account and never asks for a one-time code. It is refused to the `mobile` scope and to every bot.

The callers of `ConnectorService.submit` and `cancel`: `connectors submit` and `cancel` (in a
terminal, and through the gateway `POST /api/v1/cli`, which the web order ticket uses), the
deprecated REST routes (local mode only), `live run` (submit only), `exec run`, and
`vth export actions confirm` ([Spec 38](38_LIVE_EXPORT.md) section 7.4.3; a terminal command, not
on the gateway).

### 10.1 `vth live run` (one shot, D12)

`vth live run --connector <id>:<account> --alpha NAME --dataset ID --max-order-value N [--max-orders-per-bar N] [--bar ISO8601] [--profile ID] [--dry-run|--live]` decides exactly one closed bar through the same `signal_bar` path as `vth signal`, seeds `_core.Simulator` with the connector's `account()` cash and positions, lets that simulator apply `max_order_value`/`max_orders_per_bar` (section 7 of [Spec 15](15_PAPER_TRADING.md)), re-checks every `pending()` intent against the connector's normalized instrument constraints (D10) and submits it through `ConnectorService.submit` with `dry_run` unless `--live` is given. The decision bar, including the default newest one, must be within `2 x interval` of `clock()`; the run's own sizing and local notional checks use that bar's close as the reference price, which the report records on every intent and order. The close reaches `ConnectorService.submit` as `reference_price`, a floor only: the service values each MARKET order at the venue touch (D8), `orders[].order_value` is that value, an order without a usable touch is refused and stops a real run, and a venue fill may differ from either. There is no loop and no scheduler; `client_order_id` is `<connector>-<account>-<bar_epoch>-<symbol>-<n>`, so a repeat on the same bar returns `duplicate: true` (D9). It refuses a missing account, an account that follows an execution profile ([Spec 44](44_EXECUTION_PROFILES.md) section 12), an unauthenticated session, a missing or non-finite/not-positive `--max-order-value`, and a decision bar older than `2 x interval`; the connector service remains the only live guard (D8, C7), so a refused halt, `live_enabled` or account cap is reported in `errors` at submit, never by a second command check. It writes `vt.live.run.v1` with `{bar, alpha, account, dry_run, limits, intents, accepted, rejected, orders, errors, at}`.

**The run's own cap at the order's price** (CCR-33-27, `CAP-R5`, `CAP-R6`, `caller_limits.py`, `live_cut.py`,
`live_orders.hand_over`). The simulator applies `--max-order-value` at the close, and the venue's price can be higher.
So the run hands its cap to `submit` with every order, and the service compares it at the trusted price (D8).

- **A MARKET order that only the run's cap refuses** is cut to the largest whole number of steps whose value at that
  trusted price is within the cap, in exact decimal arithmetic, and handed over once more under the same
  `client_order_id`. The first try ended before the send journal line, so nothing of it was sent (`SEND-R4`).
- **It is `rejected`**, a row with `status: "rejected"` and the reason, when the cut quantity is below the smallest
  order of the instrument, when the run's cap refuses the second try at the price of that moment, or when the
  instrument's smallest quantity or value refuses it there. A LIMIT order above the run's cap is `rejected` and not cut
  (`LIV-R21`). The other orders of the bar go on, `errors` stays empty, and the bar does not count towards the three
  failed bars of a session.
- **Everything else stops the run as before:** the account's cap when it is the smaller one, and any guard that refuses
  the same try beside the run's cap. The guard says which it was in `details.refused_by`, which it sets only for a
  caller with limits and only before the journal line. An error after the line, or one of the connector or the venue,
  has no `refused_by`, whatever field or text it names. So nothing that may have reached the venue is tried again, and
  there is never a third try.
- **The report** has per order `reference_price` (the close), `trusted_price`, `order_value` and `reduced`
  (`ORDER_REDUCED` with the quantity asked for and the price of the cut, else null). A dry run cuts and refuses the
  same way (`SEND-R6`). The order audit holds a row for each try.

**Order style** (CCR-33-24). `run_live` has the parameter `order_style`. `market` is the default and what `vth live
run` sends, on every account and venue: a connector that takes no MARKET orders refuses them, as before. Only the
runner of a live session passes `limit_at_close` (14.9, `LIV-R21` to `LIV-R23`). The command has no option for it.

**Strategy versions** (built, [Spec 40](40_STRATEGIES.md) section 10): `--strategy NAME@V`, in
place of `--alpha`, decides with a saved version. On an account with an assigned version, `live run`
decides with that version and refuses `--alpha`, and with `--live` it refuses a `--strategy` that is
not the active one. `vt.live.run.v1` gains `strategy`, `members` (each member's weighted targets),
`switch_deferred` and `run_mode` (`paper`, `live`, or null without an assignment), and each decision is a row of `strategy_decisions`.
While the row in force at the bar is on paper, `--live` sends nothing: the report has `dry_run: true` (14.13). The guard stays in `ConnectorService` (14.4, rule
3).

### 10.2 `vth live drift` (read only)

`vth live drift <connector>:<account> [--threshold-bps N] [--since ISO8601] [--limit N] [--db PATH]`
compares the decision price of each real order with the venue touch at submit and writes
`vt.live.drift.v1` with `{account, since, threshold_bps, audit_found, paper_found, alert, summary,
outcomes, fills, symbols, orders, notes, at}`. It reads three stores and changes none: the order audit
`<home>/connectors/<stem>.orders.jsonl` (D8), the fill journal of section 5.7 (read
without its lock, through `FillJournal.read` and `state`) and the paper state (`paper.sqlite3`,
opened with SQLite `mode=ro`, never through the paper engine's connection, which creates the schema).
It builds no `ConnectorService`, reads no credential and calls no venue. A missing audit or paper file
is reported in `notes` and is not created. `--db` names a file, so only a person at the terminal may
pass it; the gateway, a bot and the phone cannot. Access is that of `connectors fills`: gateway, the
phone's rule (one target, no `--db`), the Father (not `--db`), not a bot's platform read rules.
`GET /api/v1/live/drift?account=<connector>:<account>[&threshold_bps=N&since=ISO&limit=N]` returns the
same data in local mode only and takes no file path.

| Metric | Definition |
|---|---|
| order | One `client_order_id` of an audit `submit` row with `dry_run: false`; its first row with `sent: true` (else its first row) is measured. A dry-run row is only counted in `outcomes.dry_run`. |
| decision price | The close of the decision bar for the order's symbol. The bar is the epoch in a `live run` id `<connector>-<account>-<bar_epoch>-<symbol>-<n>`; the close is read from the paper `bars` table. Without that bar, the audit's `risk.price` when `risk.price_source` is `reference_price` (the run's decision close). Otherwise unknown. |
| arrival price | The venue touch the service read at submit, `risk.quote`: the ask for a BUY, the bid for a SELL. |
| arrival slippage (bps) | `side x (arrival - decision) / decision x 10000`, side +1 for a BUY and -1 for a SELL; positive is a cost. Unknown (`null`, with `unknown_reason`) when the order was not sent or either price is unknown or not positive; nothing is divided by zero. |
| mean, weighted, worst (bps) | Over the measured orders: the plain mean, the mean weighted by `qty x decision price`, and the largest value. `null` when no order was measured. |
| latency (ms) | The audit's `latency_ms` of the submits with `sent: true`: the guard, the touch read and the venue write until the acknowledgement. Median, p95 (nearest rank) and max. It is not time to fill. |
| alert | A symbol alerts when its weighted slippage is above `threshold_bps` (default 25). The report is `alert` when any symbol alerts, `unknown` when no order was measured, else `ok`. |
| fills of an order | The fill journal's lines with its `client_order_id` (Spec 33 section 5.7), one per `fill_id` (the first line is kept). `filled qty` is their summed qty and `fill price` is `sum(qty x price) / filled qty`, rounded half-even to 12 places. Arithmetic is `Decimal` (50 digits, half-even); bps and rates are rounded to 4 places. |
| claim | Read only through `FillJournal.state()`, before and after the fills; when the two differ the read is retried, and after 3 tries the claim is void. `fake`, `okx`, `bybit` and `dnse` claim every fill with `at` in [`since`, `read_through`]; `since: null` is the whole history on `fake` only. `binance` and other connectors never claim. A damaged, cut or edited journal empties the state: it claims nothing and none of its fills is used, so every sent order is `not_read`. A journal over 64 MiB is not read. |
| fill state | Per sent order (`null` when not sent): `filled` when the filled qty equals the order qty; else `partial` (filled qty above 0) or `unfilled` when the claim covers the order and is settled; else `not_read` with `fill_unknown_reason`. Covered: the order and all its fills are at or after `since`. Settled: `read_through` is at least 60 s after the order's audit time. An order whose fills exceed its qty, have another symbol or side, or whose id was sent more than once (not counting `duplicate: true` answers) is `not_read`. A resting order can still fill after it shows `partial` or `unfilled`. |
| implementation shortfall (bps) | `side x (fill price - decision) / decision x 10000` over the filled part; positive is a cost. The summary and each symbol take the mean weighted by `filled qty x decision`. |
| fill rate | `sum(min(filled qty, qty)) / sum(qty)` over the sent orders. |
| fee delta (bps) | `sum(fee) / sum(qty x price) x 10000` minus the expected rate of the newest paper session's profile (`taker_fee_bps` for `MARKET`, `maker_fee_bps` for `LIMIT`); the summary is weighted by fill notional. A fee counts in the profile's `currency`, as `fee x price` when paid in the symbol's base asset, or as 0 when it is 0; any other currency is `fee paid in <currency>`, never converted. Only a profile id is resolved; a path stored in a session is not opened. |
| tracking error (bps) | The sample standard deviation (n - 1) across decision bars of each bar's weighted shortfall; `null` below 2 bars. |
| unknown | A summary or symbol value is `null`, with its reason in `fills.reasons`, when any of its sent orders is `not_read` (counted in `fills.orders_not_read`) or any filled order lacks the value: never a mean over the rest, never `0`. Per-order values stay for the orders that are read. `fills.state` is `unknown` with no journal (the v1 block of six keys), `read` when the claim holds, is settled for the newest sent order and leaves no sent order `not_read`, else `stale` with `reason` and, when a read can help, `next`: the `vth connectors fills` command that reads on from the stored cursor. |

### 10.3 Profit and loss of an account (read only)

`connectors account` and `connectors positions` say what a position gained, and `connectors account KEY
--day` what the trading day brought (`services/connector_figures.py`, `services/connector_positions.py`).
Each figure comes from the account's snapshot or its fill journal (section 5.7). One that cannot be known
is `null`, and `unknown` beside it has `{field: reason}`. Nothing is stored or converted between
currencies, and no percentage is made. The rules are `PNL-R1` to `PNL-R11`
([Spec 43](43_LOGIC_PROOF.md) section 3.18). `--day` is refused to the phone: its `connectors account` has no option.

**Numbers.** `Decimal` with 50 digits, half-even, written as strings. A sum is made first and rounded
last, to 12 decimals, without an exponent and without `-0`.

**A position** (each of `connectors account`, each row of `positions --by account`) also has:

| Field | Value |
|---|---|
| `notional` | The size of `market_value` |
| `unrealized_pnl` | `qty` x (`market_price` - `avg_price`) |
| `mark_at` | The time of the read: a venue gives a mark no time of its own. It has whole seconds, as the snapshot's `at` |
| `mark_source`, `average_source` | `venue`, or `null` without a mark and without a cost |

`connectors account` also has `totals: {notional, unrealized_pnl, unknown}` in the account's currency: `null`
when one part is, `"0"` without a position. `positions --by symbol` has `notional`, `unrealized_pnl`,
`market_price`, `mark_at` and `unknown` for each symbol and currency; the mark is the newest usable one of its accounts.

The average is trusted for the fill venues `fake` and `dnse` (`registry.fill_venue`), when it is above
0. Every other venue has `average_source` and `unrealized_pnl` `null`; `avg_price` stays as the venue's
connector gives it. Another venue joins in an issue of its own, with a recorded answer that has a cost.

| Reason | When |
|---|---|
| `no_mark` | The venue gave no price |
| `bad_mark` | The price is NaN, infinite, zero or negative (`REC-R3`) |
| `stale_mark` | The read is more than `QUOTE_MAX_AGE` (5 seconds) from the clock right after it, in either direction |
| `no_average_price` | The venue gives no cost |
| `other_value` | `market_value` is not `qty` x `market_price`: a multiplier is in it that the core does not know |
| `fills_not_complete` | The journal does not claim every fill from the start of the day to the read |
| `older_position` | The realized figure needs the cost of a position from before the claim |
| `open_at_day_start` | The symbol was held at the start of the day, and no price of that moment is stored |
| `fee_in_asset` | A fee was paid in the asset itself, so the quantity and the fills differ |
| `other_currency` | The amount is not known to be in the account's currency |
| `moving` | A fill came during the read, twice |
| `different_venues` | By symbol only: the accounts are of more than one venue |

**The day** (`day`): `date`, `timezone` and `start` (from 00:00 `Asia/Ho_Chi_Minh` for `dnse`, else 00:00
`UTC`, on the day of the snapshot), `read_through` (the end of the claim), `realized_pnl`, `fees`, `fees_included` and
`total_pnl`, each the sum over `symbols`, and one row in `symbols` for each symbol held or traded that day.

- **Reads.** A venue that cannot claim its fills is not asked for them. Else: the fills from the journal's
  cursor to an empty page, at most 50 pages; the snapshot; one more page, which must be empty. A fill in that
  page, one that another process stored meanwhile, or one that is newer than the snapshot repeats
  the whole read once; then the figures are `null` with `moving`. A failed fill read leaves them `null` with
  `fills_not_complete`, and the positions are shown. These are the reads of `connectors fills` and
  `connectors account`, with the same rights, and none writes to a venue.
- **Realized.** Average cost, less the fees. The fills since the start of the claim are replayed by `at`, then
  `fill_id`, from the quantity now less all of them. The cost is known from the first moment the quantity is 0 or
  the position turns over. When it is not, but the day only made the position smaller and some of it is
  still held, the cost is the venue's average. A day without a fill realized `"0"`. A `null` with
  `other_value` hides the realized figure of a day with fills too.
- **Fees.** A fee in another currency is not taken off and never counted as zero: `fees` is `null` and
  `fees_included` false, and the two profits are before fees.
- **Total.** `qty` x mark - buys + sells - fees, only when nothing was held at the start of the day.
- **Pairs.** A venue other than `fake` and `dnse` may name a position by its coin (`BTC`, in USD) and its fills
  by their pair (`BTC-USDT`, in USDT). Then neither has a figure on a day with such a fill: `other_currency`.

## 11. Waves, review rule

| Wave | Cards | Gate |
|---|---|---|
| 1 | CON-01 | Contract and fakes green |
| 2 | CON-02 (credentials, auth machine, service), venue package scaffolding | `fake` authenticates through the service |
| 3 | CON-03 (CLI), CON-04 (API) | `vth connectors list/add/auth` work on `fake` |
| 4 | CON-05 web, CON-06 TUI, CON-07 mobile (read-only), venue packages | Clients render descriptors; venues pass the suite |
| 5 | CON-08 (one-shot live run), docs and release | Sandbox run and its duplicate re-run |

Review rule: the author never merges. `hard` cards (CON-02, CON-03, CON-08 and the venues that can reach
`LIVE`) need an independent PASS at the full commit; `medium` and `simple` cards merge on green checks and
the done-when command. A connector that can reach a `LIVE` venue is reviewed whatever its size, with a
money-path checklist: dry run default, live guard, cap, halt file, audit row, idempotency, no secret in
output.

## 12. CCR record

| CCR | Change | Where |
|---|---|---|
| CCR-33-1 | [Spec 15](15_PAPER_TRADING.md) section 10: the "custom broker" protocol is the `Connector` protocol of this spec; the planned `register_broker` registry is the connector registry (section 7). | Spec 15 section 10 |
| CCR-33-2 | [Spec 19](19_CODING_RULES.md) section 3 and [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 7: `vector_trading/connectors/` is the one Python package that holds logic (D2). | Specs 19 and 25 |
| CCR-33-3 | D8, D10 and section 10.1: the service values every order at a trusted price (its limit, or the touch it reads itself); the caller's `reference_price` is only a floor and the position mark is dropped. [Spec 35](35_EXECUTION_MODEL.md) sections 8 and 9: the executor's `reference_price` is a floor, and the guard reads the touch itself. Check `reference_price` becomes `valuation`; the audit `risk` gains `price`, `price_source` and `quote`. | Specs 33 and 35 |
| CCR-33-4 | D8, D11 and section 10: MCP proposes orders and cancels, and only `vth export actions confirm`, in a terminal, sends them through this service ([Spec 38](38_LIVE_EXPORT.md) section 7.4, [D-92](24_DECISIONS_AND_OPEN_QUESTIONS.md)). D8 states the cross-process account lock and that the MCP bound relies on the BUY LIMIT value. | Specs 33 and 38 |
| CCR-33-5 | D9 and section 5.6 (#307): the service hands one `client_order_id` to the connector at most once, through a per-account send journal written before the send, and the daily caps count every reserved id. A repeat is answered without a venue call for every connector. Reach: one home and one account name. | Spec 33 |
| CCR-33-6 | D8, sections 4 and 9 (#314): the caps state their currency. Each account stores `caps_currency` (account document version 2; version 1 reads as none), a real order is sent only for a symbol whose `Connector.instrument(symbol).quote` equals it, a missing currency is `CONNECTOR_CONFIG` and another currency `ORDER_CONSTRAINT`, both on field `caps_currency`; no conversion. `Connector.instrument` is an optional method with a default, proved by behaviour 30; no contract revision bump. | Spec 33 |
| CCR-33-7 | Section 14.6 ([D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md), issue #583; built, issue #619): the account trail. `ConnectorService` appends every halt, resume, enable, disable and successful sign-in to `<home>/connectors/<connector>-<account>.events.jsonl` (`0600`) under the account's file lock, with its actor and no secret (D7); every order audit row gains `actor` (`user`, `bot:<id>`, `device:<id>`, `live` or `export`; a row written before reads as `null`); `vth connectors log <key>` reads the two files and changes nothing. What an order does, the caps, the guard, the send journal and the halt file do not change; no contract revision bump. | Spec 33 |
| CCR-33-9 | D8, sections 5.1, 5.3, 5.4 and 5.8 (#1149): DNSE on its sandbox. The trading token is stored encrypted until it expires (D7); on `SANDBOX` a venue may have no market data, and then a LIMIT order is valued at its own price and check `price_band` says that the band was not checked; `Fill` may carry `source: "order"` with a `null` price and fee; a new process names and cancels the orders this home sent; `vth connectors auth` exits 6 while a step waits. `LIVE` checks do not change. The connector methods are optional protocols; no contract revision bump. | Specs 13, 30 and 33 |
| CCR-33-10 | Sections 14.6 and 14.8 ([D-110](24_DECISIONS_AND_OPEN_QUESTIONS.md), #998): the live session runner for demo accounts only. New schema `vt.live.session.v1`, the answer of `live start`, `live status` and `live stop`; new error codes `LIVE_SESSION_*`; new files `<stem>.live.json` and `<stem>.live.stop`, and the lock `locks/<stem>.live.lock`; the trail actor `live` is written. `live run`, the guard, the caps, the send journal and the halt file do not change; no contract revision bump. | Spec 33 |
| CCR-33-11 | Sections 14.6 and 14.10 ([D-145](24_DECISIONS_AND_OPEN_QUESTIONS.md), #1176): agents trade demo accounts by themselves. A row of the order audit, a line of the events file and an item of `vt.connectors.log.v1` carry two optional keys, `schedule` and `run`, only when a bot caused them in a run of its schedule; a submit or a cancel of a bot has the check `agent_demo_account`. A person's calls, the guard, the caps, the send journal and the halt file do not change; no contract revision bump. | Spec 33 |
| CCR-33-12 | Section 14.9 ([D-146](24_DECISIONS_AND_OPEN_QUESTIONS.md), #1205): the state of a live session that runs around the clock, for demo accounts only. `vt.live.session.v1` gains the keys `wanted`, `wait` and `back` and the state `waiting`; new codes `LIVE_SESSION_CRASHING` and `LIVE_SESSION_UNSETTLED`; new files `<stem>.live.want.json` and `<stem>.live.jsonl`, and the lock `locks/<stem>.live.want.lock`. The runner, the guard, the caps, the send journal and the halt file do not change; no contract revision bump. | Spec 33 |
| CCR-33-13 | Sections 6, 7, 9, 14.7 and the new 14.11 ([D-148](24_DECISIONS_AND_OPEN_QUESTIONS.md), #1189): the core decides who may order. A fixed table names the connectors that may submit, cancel or be enabled and the package of each, proved by its install; any other connector reads. New reason `orders_refused` and check `order_right`; `okx-sandbox` and `bybit-sandbox` need `live_enabled`; the core creates every connector's HTTP client; `Capabilities.supports_orders` (default true, written only when false) and behaviour 31; a plugin that cannot load is listed with `error`. The caps, the valuation, the send journal and the signatures do not change; no contract revision bump. | Spec 33 |
| CCR-33-14 | Sections 5.3, 6 and 14.9 ([D-146](24_DECISIONS_AND_OPEN_QUESTIONS.md), #1206): an order without a known result is settled with the venue by reading. A connector gains the optional read `find_order` (the `FindsOrders` protocol), the service `ConnectorService.find_order`, and `ORDER_UNKNOWN` the detail `reason`; `services/live_settle.py` writes the `settled` lines of the session journal and is the first to give `LIVE_SESSION_UNSETTLED`. `submit`, `cancel`, the guard, the caps, the send journal and the audit do not change; no contract revision bump. | Spec 33 |
| CCR-33-15 | Sections 5.3 and 5.7 (#1268): an order keeps the core's id when its venue got a shorter one. A connector may set `names_by_client_id = True`; `remember_orders` then gives it every order this home handed over, also one without an answer, whose venue id is empty. Binance and OKX do. The ids that are sent, `submit`, `cancel`, the send journal, the caps and the stored fills do not change; no new request and no contract revision bump. | Spec 33 |
| CCR-33-16 | Section 5.7 (#1216): `vt.connectors.orders.v1` gains the keys `unknown`, the orders with a line in the send journal and no row of their send in the order audit, and `notes`. The other keys, `submit`, `cancel`, the audit, the caps, the duplicate check and both journals do not change; no new request and no contract revision bump. | Spec 33 |
| CCR-33-17 | Sections 1, 3, 4, 8, 9, 14.7 and the new 14.12 ([D-152](24_DECISIONS_AND_OPEN_QUESTIONS.md), #1190): the event stream of an account. `supports_stream` gets its meaning: the four methods of `StreamsEvents`; `Connector.stream_hosts`; `StreamAnswer`, four events and `TradingRules`; `ConnectorService.watch`; contract behaviour 32. An event starts a read that exists today and books nothing. `submit`, `cancel`, `enable`, the caps, the send journal and both other journals do not change; a connector without a stream works as before and no contract revision bump. | Spec 33 |
| CCR-33-18 | Sections 1, 7, 13, 14.1, 14.7, 14.11 and 15.6 ([D-153](24_DECISIONS_AND_OPEN_QUESTIONS.md), #1192): the sandbox connectors leave the core. An id of the order table is served by the package of its row or by nobody, and `VT_CONNECTORS` takes none; core's own classes are the fakes. The order table, the demo hosts, the protocol, `submit`, `cancel`, the caps, the halt file, the three journals and every account file do not change; no contract revision bump. | Spec 33 |
| CCR-33-19 | Section 5.7 (#1322): a DNSE fill is identified by its `fill_id` and the DNSE day of its `at`, for the four connector ids of DNSE; every other connector keeps `fill_id`. A known DNSE fill that comes with another symbol, side, quantity or price keeps its first line, gives one warning and moves no state; so does a page that names an order in its optional field `incomplete`, without a warning. The anchor of a DNSE chain counts on the DNSE day of `since` only, and only when the journal held its fill before the page. The line and the state keep their format and version, no line is rewritten, and what an account may claim (`registry.fill_venue`) does not change; no new request and no contract revision bump. | Spec 33 |
| CCR-33-20 | Sections 5.2, 5.3, 5.6 and 9 (#1326): the line of the send journal is the one point at which an order counts as sent. A connector may say before the line that it would refuse an order or a cancel: the optional protocol `ChecksBeforeSending` (`check_order`, `check_cancel`), which only reads. New checks `venue_rules` and `order_id`; a dry run says what `--live` would do; contract behaviour 33. A line whose write ended in doubt is audited with `sent: true`. A connector without the methods works as before; the send journal, the caps, the halt file and the order right do not change, no stored line is rewritten, and no contract revision bump. | Spec 33 |
| CCR-33-21 | Section 5.3 (#1323): a connector may ask for the time at which each order was sent. The optional method `remember_send_times` (the `RemembersSendTimes` protocol) gets, right before `remember_orders`, the time of the acknowledgement of each order in the order audit; a time that cannot be read is left out. A connector without the method, and one with `names_by_client_id`, is called as before. The audit, the send journal, the caps, `submit` and `cancel` do not change; no new request and no contract revision bump. | Spec 33 |
| CCR-33-22 | Sections 10 and 14.12 (#1327): the command `vth connectors watch` (`vt.connectors.watch.v1`, the events `state` and `changed`) runs `ConnectorService.watch` through the existing stream route; an event names a part and holds no figure. A connection without a message for 300 seconds is asked with an empty ping frame and stays when a pong comes within 20 seconds; before, it was closed. The watch ends when the account is removed, and a close waits at most 3 seconds for the venue. `watch`, `WatchUpdate`, the four methods of `StreamsEvents`, the reads, the journals and every plugin do not change; no new route and no contract revision bump. | Spec 33 |
| CCR-33-23 | Sections 5.6, 5.7 and 14.9 (#1342): an order without an answer is "result unknown", and `vth connectors orders` looks it up on a proved demo account by reading only: from 90 s to 24 hours after its line, 5 orders in one call, 10 s each. `unknown` of `vt.connectors.orders.v1` also lists an order whose audit row has no answer of the venue. What is found is a `settled` line of the session journal, in its present form, and gives the order its name in `remember_orders`. No key, command or code is new. `submit`, `cancel`, `settle`, the send journal, the audit, the caps and the halt file do not change; at most 5 more `GET` look-ups in one call, to the same host, and no contract revision bump. | Spec 33 |
| CCR-33-24 | Sections 10.1 and 14.9 ([D-154](24_DECISIONS_AND_OPEN_QUESTIONS.md), #1212): a live session on a venue without MARKET orders. `run_live` gets the parameter `order_style`, by default `market`; the session runner passes `limit_at_close` when the connector declares no `MARKET`, and a service that is not in demo-only mode is refused it. The state file gets the key `cancels`; a file without it reads as none. `bar.reason` gets the text `an earlier order is still open`, and `problems[].field` of a rejected intent the value `max_order_value`. `live run`, `submit`, `cancel`, the guard, the caps, the send journal, the demo check and the halt file do not change; no contract revision bump. | Spec 33 |
| CCR-33-25 | Sections 10.1 and 14.13 (#1308): an assignment on paper or live. `vt.live.run.v1` gains `run_mode`; while the row in force at the bar is on paper `live run` sends nothing, also with `--live`, and `live start` runs as a dry run. The `plan` of the standing request may hold `params.slot`; a request without it reads as before. A session ends at the first bar whose row differs from the one it was started with. `submit`, `cancel`, the guard, the caps, the send journal, the demo check and the halt file do not change; no contract revision bump. | Spec 33 |
| CCR-33-26 | Section 5.7 (#1330): the state of the fill journal remembers the DNSE day on which a known fill came with other content. It is then `"v": 2` with the field `doubted`, and no read moves `read_through` over that day; the first state of a later day is `"v": 1` without it. A state without the field, the lines, the key of a fill and what an account may claim (`registry.fill_venue`) do not change. An older release reads a `"v": 2` state as empty, claims nothing and leaves it alone. No new request and no contract revision bump. | Spec 33 |
| CCR-33-27 | D8 and sections 10.1 and 14.9 ([D-156](24_DECISIONS_AND_OPEN_QUESTIONS.md), #1399): the cap of a run holds at the trusted price. `ConnectorService.submit` gets the optional parameter `limits` (`CallerLimits`), which can only tighten; without it nothing changes. A problem of the field `max_order_value` gains `of`, `price` and `value`; with limits a refusal before the journal line has `details.refused_by`, and a dry run `refused_by`. `vt.live.run.v1` gains `orders[].trusted_price`, `orders[].reduced` and, for an order that the run's cap refused, `rejected[].status`. The contract of a connector, the send journal, the trusted price and the age of a touch do not change. | Spec 33 |
| CCR-33-28 | D8 and sections 5.6 and 10.1 ([D-161](24_DECISIONS_AND_OPEN_QUESTIONS.md), #1407): a run by an execution profile. `CallerLimits` gets `max_quote_age`, which can only shorten the 5 s of D8. `ConnectorService.cancel` gets the optional parameter `abandoned`, read right before the cancel goes out, for a caller that must write nothing after a halt; without it a cancel never asks. `sent_today` and `finds_orders` are new reads of what the service already knows and ask no venue. The dry run of a single order gets the passing check `execution_profile` when the account follows one, and `live run` and a live session refuse such an account with `CONFIG_ERROR`. Without these nothing changes: the caps, the demo check, the halt file, the send journal and the contract of a connector stay. | Spec 33 |
| CCR-33-29 | Sections 10.1, 14.8, 14.9 and 14.14 ([D-162](24_DECISIONS_AND_OPEN_QUESTIONS.md), #1408): a live session and `live run` work orders by the execution profile in force. The refusal of CCR-33-28 is gone. The state gets `execution_profile` and `runs`, the plan `params["@execution_profile"]`, and there is the lock `.live.cancel.lock`. A `live run` with a profile says its runs in `.live.run.json`, which counts only while it holds the lock `.live.run.lock`, and `live status` shows it as `running`. A file from before reads as without a profile. A session with a profile takes back its open orders when it ends (a narrowing of `LIV-R2`), and a start without a profile is refused while an order that a profile run left may still trade (`LIVE_SESSION_UNSETTLED`). The connector contract, the send journal, the caps, the demo check and the halt file do not change. | Specs 33, 40, 44 |

## 13. Checklist

- [ ] `pytest tests/python/test_connector_contract.py -q` passes for `fake`, `fake-otp`,
  `fake-shared` and `fake-no-echo`. The suite of a venue's connector runs in its plugin.
- [ ] With only core installed, `describe_all()` ids are exactly `binance`, `bybit`, `dnse`, `fake`,
  `fake-otp`, `fake-shared`, `okx` and `ssi`: the three fakes are `kind: "test"` and serve both
  environments (`side: "core"` for each half), and each `<venue>` is `installed: false` with its
  `install` until the package is installed
  (`tests/python/test_connector_contract.py::test_describe_all_lists_the_fakes_and_the_live_ids`).
  With their plugins, `binance-demo` and each `<venue>-sandbox` are listed too and are `SANDBOX` only
  (`tests/python/test_venue_halves.py::test_describe_all_lists_the_fakes_the_plugins_and_the_live_ids`
  and `::test_each_plugin_is_registered_for_sandbox_only`).
- [ ] An account made before the sandbox connectors keeps its files, and a repeated
  `client_order_id` answers `duplicate: true` with no order request
  (`tests/python/test_connector_service.py::test_an_account_made_before_the_split_never_sends_an_id_twice`);
  a sandbox connector's request to any other host is refused before a socket opens
  (`tests/python/test_venue_halves.py::test_a_request_to_any_other_host_is_refused_before_a_socket_opens`).
- [ ] `resolve(id, env)` never returns a class that does not serve `env`; two classes on one
  `(id, env)` key fail `discover()` naming both modules (C15).
- [ ] Behaviour 27: a half that redefines `sign` fails, and a half that overrides `submit` passes all
  28; behaviour 28: a `LIVE` config never reaches a sandbox class, with zero network.
- [ ] Behaviour 25 fails a connector that binds an ambiguous order: `fake` proves the echoed-id happy
  path, `fake-no-echo` proves `UNKNOWN` and `ORDER_UNKNOWN` with `details.candidates`, and a local
  guessing class fails the probe.
- [ ] Behaviour 26: the `echo_secret` fake leaks its marker nowhere, and a local class forwarding the
  venue `code` raw fails the probe.
- [ ] No `float` in a model; no value of a credential field in any output.
- [ ] `pytest tests/python/test_connector_one_send.py tests/python/test_connector_one_send_replay.py
  tests/cli/test_live_run_one_send.py -q`: one id reaches the venue double once from several
  processes, after a restart and after a kill at each point, the caps count it, and an unusable
  journal sends nothing (section 5.6).
- [ ] A `SANDBOX` config resolves inside `hosts[SANDBOX]`; a shared host carries every declared marker
  on every request, and a `LIVE` request carries none.

## 14. Live trading: what is missing and what to build (planned, issue #583)

> Planned ([D-110](24_DECISIONS_AND_OPEN_QUESTIONS.md)), not built, except sections 14.6, 14.7 and
> 14.8. The live session runner of 14.8 exists for demo accounts only. Sections 1 to 13 stay the contract;
> this section changes none of it. Each step below is built by its own card under the review rule of
> section 11, and a step that changes a contract carries its CCR (section 12).

### 14.1 What exists (checked on 2026-12-06)

The contract, the registry, the fakes, the contract suite, the guard in `ConnectorService`, the
send journal, `vth live run` (one shot per bar, D12), `vth exec run` and `vth live drift` are built.
Five venues have a live half; none has been proven against a real venue.

| Venue (`id`) | Market | Sandbox half (core) | Live half (`vector-trading-connectors`) | Authentication | Proof |
|---|---|---|---|---|---|
| Binance Spot (`binance`) | crypto spot | the spot testnet host; Demo Trading's host as `binance-demo` | yes | API key and secret (HMAC-SHA256) | recorded fixtures only |
| OKX Spot (`okx`) | crypto spot | the production host with the demo marker | yes | API key, secret and passphrase | recorded fixtures only |
| Bybit v5 Spot (`bybit`) | crypto spot | the demo trading host | yes | API key and secret (HMAC-SHA256) | recorded fixtures only |
| DNSE OpenAPI (`dnse`) | Vietnam equities | DNSE's sandbox host, `sb-openapi.dnse.com.vn` | yes | API key and secret, then an email or Smart OTP that mints an 8-hour trading token | recorded fixtures only |
| SSI FastConnect (`ssi`) | Vietnam equities | none: the venue publishes no test host | yes, LIVE only | consumer id, secret and RSA key, then a second factor that issues an 8-hour token | recorded fixtures only |

Sources: `KNOWN_LIVE` in `vector_trading/connectors/venues/__init__.py`, the plugins of the sandbox
connectors, and the venue table of the connector package, which states that
no venue has run against a real account and that its suites replay recorded responses through a mock
transport with no network test.

[D-115](24_DECISIONS_AND_OPEN_QUESTIONS.md) is built ([Spec 34](34_SANDBOX_LIVE_SPLIT.md) section
12): each sandbox half is its own connector, `<venue>-sandbox` (`binance-sandbox`, `okx-sandbox`,
`bybit-sandbox`, `dnse-sandbox`), and the venue id names the live connector only. Binance has a second
one, `binance-demo` ([Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 12.8). Step 1 of 14.3
runs on the sandbox connectors, and step 2 adds new accounts on the live connectors: no sandbox
account is ever turned into a live one.

### 14.2 What is missing

| Gap | Why it matters |
|---|---|
| No venue has answered a real request | Recorded fixtures prove the mapping of what was recorded, not what a venue sends today |
| No supervised first live order | Nobody has watched an order go from the guard to a venue fill and back through `fills_since` |
| No continuous session on a live account | `vth live run` decides one bar; the runner of 14.8 runs every bar on a demo account only (D12) |
| No live state on the screens | The workspace and the phone show accounts but not a running live session; the phone cannot stop an account |
| No trail of account events (built: 14.6) | The order audit records each order sent, dry-run, refused or cancelled, but nothing recorded who halted, resumed, enabled or disabled an account, or when it signed in, so the Logs view of [Spec 16](16_WEB_UI.md) section 18.43 cannot show them (14.6) |
| No derivatives | Vietnam futures and crypto perpetuals need margin, leverage and funding in the contract |

### 14.3 Order of work

Each step starts only when the step before it passed its gate.

| Step | What | Repository | Gate |
|---|---|---|---|
| 1. Sandbox proof | For `binance`, `okx`, `bybit` and `dnse`: an opt-in test module marked `network` runs authentication, account, instruments, quote, one LIMIT order priced where it cannot fill, its cancel, open orders and `fills_since` against the venue's sandbox, with sandbox keys from the environment; it is skipped without them and never runs in CI. Differences from the recorded fixtures become new sanitized fixtures and fixes in the sandbox half or `wire.py` | the plugin of the connector | each of the four venues passes the module by hand, and the contract suite passes on the new fixtures |
| 2. Supervised live proof, one venue at a time | A person at the terminal follows the first-live-order runbook (14.5) on a real account with the smallest caps: `binance`, then `okx`, `bybit`, `dnse`, and `ssi` last because it has no sandbox | the connector package for a live-half fix; this repository for the service and the runbook | the runbook passes for the venue, and the person records the sanitized result in the venue notes |
| 3. Live session (built for demo accounts only: 14.8; a live account still waits for steps 1 and 2) | `vth live start`, `status` and `stop`: the one-shot run of section 10.1 called each bar by one runner per account, with the same guard, journal and halt file; it stops on the first error it cannot classify; it refuses to start without the paper evidence of rule 4 (14.4). This is the later card of D12; its status schema is part of its CCR | this repository | a fake-connector session runs, halts and resumes in tests; a sandbox session runs one day by hand |
| 4. Live on the screens | The live state in the top bar and on Home; the Live trading section of [D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md) with its PC views Live, Orders, Positions and Logs, each account read on its own, and the account trail of 14.6 for Logs; the account detail with halt on every platform (the phone's halt is [Spec 30](30_MOBILE_REMOTE.md) section 13.2), the drift alert, and the desktop notification ([Spec 16](16_WEB_UI.md) sections 12.4, 18.18 to 18.20 and 18.40 to 18.43) | this repository | the screens' checklist of [Spec 16](16_WEB_UI.md) section 20 for these screens; CCR-33-7 (14.6) accepted before the trail is built |
| 5. Derivatives | Vietnam index futures, then crypto perpetuals, on venues already proven | both | a CCR on models and the guard (margin, leverage, funding) accepted before any code |

No new spot venue is added before step 2 has passed for the five venues; a new venue then follows
the template of [Spec 34](34_SANDBOX_LIVE_SPLIT.md) (one plugin per environment).

### 14.4 Safety rules

1. **No real money in tests.** Every automated test uses the fakes or recorded fixtures through a mock
   transport; `make check` opens no socket. A `network` test talks only to a sandbox host with sandbox
   keys from the environment, is skipped without them and never runs in CI. A `LIVE` config never
   reaches a sandbox class, and a test never builds a `LIVE` account (behaviour 28).
2. **Real money only by hand at first.** Until a venue has passed step 2, only a person at the terminal
   sends `LIVE` orders to it; no bot, agent, schedule or MCP client does. MCP orders still need
   `vth export actions confirm` in a terminal (D11).
3. **The guard stays where it is.** Dry run by default; `live_enabled`, `max_order_value` and
   `caps_currency` for `LIVE`; the daily caps; the halt file; the audit row; one send per id; the
   trusted price (D8, D9). No step moves a check out of `ConnectorService` or weakens one, and a venue
   half never decides whether an order is allowed.
4. **Paper first.** An alpha goes live only with the parameters and profile it ran with in paper
   trading, after at least 100 decided bars there, and after a person read its paper report; a venue
   goes live only after its sandbox proof (step 1). The live session of step 3 checks the paper
   evidence itself and refuses to start without it. For a strategy version (built,
   [Spec 40](40_STRATEGIES.md) section 10.3) the gates of the assignment apply this rule, with one
   departure: a refit of a version that passed it needs a shadow stage of 5 matching dry-run decisions
   instead of a new paper stage, because 100 daily bars would keep an account on weights older than
   the next refit is due ([D-126](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
5. **Small first.** During a venue's first live week, `max_order_value` is at most twice the venue's
   smallest valid order (crypto spot: its `min_notional`; Vietnam equities: one lot), with
   `max_orders_per_day` at most 5.
6. **Stopping wins.** Halt is one action on every platform, the phone included
   ([D-111](24_DECISIONS_AND_OPEN_QUESTIONS.md)); resume, enable and caps stay at the PC.
7. **Secrets stay on the PC.** Keys are entered only at the PC and stored encrypted (D7); never in a
   spec, issue, log, fixture, test or chat.
8. **Review.** A change that can reach `LIVE` gets the independent review and the money-path checklist
   of section 11.

### 14.5 The first-live-order runbook (step 2)

Run by a person, at the PC, during the venue's trading hours, one venue at a time:

1. `vth connectors add <id> --account <account> --env live`, then `vth connectors auth <id>:<account>`.
2. `vth connectors enable <id>:<account> --live --i-understand-live-risk --max-order-value <N>
   --max-orders-per-day 5 --caps-currency <CUR>` with the caps of rule 5.
3. `vth connectors doctor <id>:<account>`: every check passes.
4. `vth connectors account <id>:<account>`: the cash and positions match the venue's own page.
5. A LIMIT BUY priced at least 10 % below the touch, with `vth connectors submit <id>:<account>
   --order <file>`: first without `--live` (a dry run), then with `--live`. The order shows in
   `vth connectors orders <id>:<account> --open` and on the venue's page.
6. `vth connectors cancel <id>:<account> --client-order-id <id>`: it leaves the open orders on both
   sides.
7. The smallest MARKET BUY with `--live`, then the matching SELL: both fill; `vth connectors fills`
   shows the fills with fees, and the venue's page agrees.
8. Repeat step 7's BUY with the same `client_order_id`: the answer is `duplicate: true` and the venue
   shows no second order.
9. `vth connectors halt <id>:<account>`: a further submit is refused with `CONNECTOR_HALTED`; then
   `vth connectors resume <id>:<account>`.
10. `vth live drift <id>:<account>`: the report reads both orders.

The person records the date, the venue, the caps and each step's outcome, with no key, account number
or order id of the venue, in the venue notes of the connector package.

### 14.6 The account trail (built, CCR-33-7)

> Built ([D-128](24_DECISIONS_AND_OPEN_QUESTIONS.md), issue #619). It adds a file and a command and
> a field to the audit row of sections 1 to 13: CCR-33-7, recorded in section 12 before the code.

The Logs view ([Spec 16](16_WEB_UI.md) section 18.43) shows what happened to an account and who did
it. The order audit already holds the orders; the account events have no record today
(`ConnectorService.halt`, `resume`, `enable_live` and `disable` only log).

- **Events file.** `<home>/connectors/<stem>.events.jsonl`, `0600`, one JSON object a
  line, appended by `ConnectorService` under the account's file lock: `{"v": 1, "at": "<UTC>",
  "kind": "halt" | "resume" | "enable" | "disable" | "sign_in", "actor": "<actor>", "reason": "<text>"
  | null}`. `halt` carries its reason; `enable` adds `"caps": {"max_order_value", "max_orders_per_day",
  "max_notional_per_day", "caps_currency"}`; `sign_in` is a successful `vth connectors auth`. No
  secret, token, venue account number or venue message is written (D7).
- **Actor.** `user` (the person at the PC or a terminal), `bot:<id>` (`VT_BOT_ID` is set),
  `device:<device id>` (the remote gateway, [Spec 30](30_MOBILE_REMOTE.md)), `live` (a live session of
  step 3) or `export` (`vth export actions confirm`). Audit rows gain the same `actor` key; a row
  written before CCR-33-7 reads as `actor: null`. The runner decides it once for a call: the call's
  own actor (`device:<id>` for a paired device), else `bot:<VT_BOT_ID>`, else `user`; a
  `VT_BOT_ID` that is not a bot id reads `bot:unknown`. `ConnectorService` is built with it and
  refuses any other text; a live session (14.8) writes `live`, whoever started it.
- **Writing.** Each event is appended after the change it records, under the account lock of D8,
  which the append waits for at most 5 s: a lock still held does not stop the line, and a trail
  that cannot be written is logged and never undoes or refuses a halt, a resume, an enable, a
  disable or a sign-in. `reason` is one line of at most 500 characters with every secret value of
  the account masked (`***`); a `halt` with no reason has `null`. A `sign_in` is the end of a
  successful `vth connectors auth`, not a session restored or refreshed by a later call.
- **Command.** `vth connectors log <key> [--limit N]` (`vt.connectors.log.v1`, gateway yes, phone
  no): `{"key", "items": [...], "total"}`, newest first, `--limit` 1 to 500 (default 100). An item is
  `{"at", "kind", "actor", "client_order_id", "symbol", "side", "order_value", "currency",
  "price_source", "error", "reason"}`, where the audit gives `kind` `sent` (a `submit` row with
  `dry_run` false and `sent` true), `dry_run`, `refused` (an `error` and nothing sent) or `cancel`, and
  the events file gives the five event kinds; fields an item lacks are null. An item of a bot's
  scheduled run has two more keys, `schedule` and `run` (14.10). It reads the two files
  and changes nothing. A `submit` row that sent nothing is `refused` when it has an `error` and
  also when it is a repeat of a sent id; a dry run the guard refused is `refused` too. `error` is
  the error code of the row, never its message. `total` counts every item, whatever `--limit`;
  items of one instant keep the file order, the later line first and an event before an order; a
  line of either file that is not a complete row or event is skipped.
- **Not in the trail.** A strategy switch is read from `strategies history <key>`, whose items carry
  `by` and `at` ([Spec 40](40_STRATEGIES.md) section 11); the view merges them. A raw file or line number is never
  shown.

### 14.7 Demo-only mode (built, issue #1083)

> Built (FINAL-11). It adds a mode that only refuses; with the mode off, nothing in sections 1 to
> 14.6 changes.

`VT_DEMO_ONLY=1` (`Settings.demo_only`, shown by `vth config show`) turns on demo-only mode: every
venue call goes to a demo endpoint or none. Unset, empty, `0`, `false`, `no` and `off` leave it
off (the default); any other value turns it on. `ConnectorService(demo_only=True)` turns it on
too, and `demo_only=False` cannot turn off what `VT_DEMO_ONLY` turned on.

- **The allowlist** (REST) is the constant `DEMO_ENDPOINTS` of `vector_trading/connectors/demo_guard.py`:
  `binance-demo` at `demo-api.binance.com`, `binance-sandbox` at `testnet.binance.vision`, and
  `dnse-sandbox` and `dnse-lightspeed-api-v2-sandbox` at `sb-openapi.dnse.com.vn`. `api.binance.com` and
  its other names are not on it. The constant `DEMO_STREAM_ENDPOINTS` holds the only WebSocket host:
  the two DNSE connectors at `ws-sb-openapi.dnse.com.vn`. `require_demo_stream_url` checks it by rule (4) below with `wss` for
  `https`; neither host stands in for the other. The core asks it before every connection of a stream
  (section 14.12).
  No environment variable, account field, option or base URL adds to either; the environment only
  turns the mode on.
- **The proof** (`require_demo_endpoint(connector_id, environment, cls, base_url)`): (1) the
  account is `SANDBOX` and its connector id is in the allowlist; (2) the class declares only
  `SANDBOX`; (3) the class is the one of the id's package in the order table, proved by its install
  (section 14.11). A class in a module of core or of another package is refused whatever its
  `__module__` says, and `VT_CONNECTORS` registers no id of the table (section 7); (4) the URL is `https`, carries no user
  information, uses port 443 or none, and its host, lower case, equals the allowlisted host (a
  trailing dot, another port, an IP address, `localhost`, an IDN look-alike or a longer name is
  another host). `httpx` and `urllib` must both read the URL that way.
- **The refusal** is `CONNECTOR_HALTED` (exit 1) with `details.reason = "demo_only"` and
  `details.guard = "demo_endpoint"`, raised before any socket opens; nothing is sent, no send journal
  line is written, and a `submit` or `cancel` still writes its audit row.
- **The seams** in `ConnectorService`: before a connector is built and again before `connect()`
  (on the class's default URL, then on the URL the built connector resolves); the connector's HTTP
  client, whose transport refuses every request, redirects included, that is not `https` to the
  allowlisted host on port 443; `submit`, whose risk check `demo_endpoint` follows `order_right`
  (section 14.11) and, for a bot, `agent_demo_account` (section 14.10) (a dry run that
  fails it returns `would_submit: false` without building a connector); right before the send, on
  the stored account and the open connector as they are then; `cancel` (a `demo_endpoint` check in
  the row); `add_account`, which refuses a `LIVE` account as `CONNECTOR_CONFIG` with field
  `environment` and any other connector with field `connector`; `enable_live`, which refuses an
  account that fails the proof (a `LIVE` account's `--live`). The fake connectors are refused too.
  `live run`, `exec run`, the order route of the API and every read reach a venue only through these
  seams.
- **Not covered.** `vth connectors test`, which signs in once to check a set of credentials and sends
  no order, does not read the mode; its connector gets the core's HTTP client (section 14.11). The
  contract suite runs on mock transports.

### 14.8 The live session runner (built for demo accounts only, CCR-33-10)

> Built (BACK-49, #998). It is step 3 of 14.3 for demo accounts only. A live account needs steps 1
> and 2 first, and a new decision on who may start a session on one
> ([D-110](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

`vth live start <key> --max-order-value N [--alpha NAME --dataset ID] [--max-orders-per-bar N]
[--poll S] [--foreground] [--orders-checked]` runs the one-shot run of section 10.1 on every bar that closes after the start,
in its own process, until it is stopped. `vth live status <key>` and `vth live stop <key>` read and end it. Code:
`services/live_session.py` (the runner), `services/live_wait.py` (what it does between two bars),
`services/live_session_base.py` and `services/live_process.py` (its
process). The dataset is kept current by `vth data follow`; the runner opens no connection of its own.

- **Demo accounts only.** `require_demo_account(document)` is the one check: it proves the stored
  account with `require_demo_endpoint` (14.7), from its connector, environment, class and that class's
  URL as they are now. The runner calls it at the start, at every poll and twice before each send: before the
  send journal line, and at the transport when the order leaves, with no wait after it. Its `ConnectorService` is always in demo-only mode, which proves
  the URL of the open connector and refuses every other host. `VT_DEMO_ONLY`, an option or a setting turns none
  of it off. A missing or unreadable account is refused too.
- **Paper evidence.** An account with a strategy version needs the paper stage that an assignment to a
  sandbox account needs ([Spec 40](40_STRATEGIES.md) section 10.3). An alpha needs a paper session on a
  followed feed of the same dataset with at least 100 decided bars (14.4 rule 4), and the live session runs with
  the parameters, profile and risk settings of the newest one. That a person read the paper report cannot
  be checked by code. A paper database that is locked or damaged is never counted as 0 bars: when no other one
  holds enough, the start is refused with a message that says the paper stage could not be read.
- **One bar at most once.** The bars that exist at the start are history. A new bar is written to the state
  file before it is decided, and a bar at or before the last one written is never decided, by this
  session or a later one. A bar is skipped when a newer one is there, when it is older than two intervals, or
  when the send journal holds an id of it.
- **One runner per account.** The process holds `locks/<stem>.live.lock`; the operating system frees it when
  the process ends.
- **A process of its own.** `live start` makes every check, writes the standing request of 14.9 and starts
  `python -m vector_trading.services.live_process <key>` without a terminal, in a session (Windows: a process
  group) of its own. It returns once that process runs the session, or clears the request and refuses: with
  the code of the process, or `LIVE_SESSION_TIMEOUT` after 15 s. `locks/<stem>.live.start.lock` is held
  meanwhile, so one of two starts at once is refused. The process reads all it runs from the request, so its
  arguments name the account only, and before each bar and each send it asks whether that request still says
  `running`. A final end clears the request; a signal and a crash leave it. Its log, `<stem>.live.log`, holds
  codes and times, no message of a venue; 1 MiB and one older file, mode 0600. `--foreground` runs the session in the
  command, streams its events and clears the request at its end, also after `Ctrl-C`; a bot is refused it.
- **Stopping.** `live stop` clears the request and writes `<stem>.live.stop`, which the runner looks for at every poll and with
  the two checks before each send, then waits up to 10 s. An order that is already on its way is finished and recorded; no
  other follows. The halt file, a cancel and a caller that left end the session the same way.
- **Errors.** The table of 14.9 says what each error means: the session goes on, waits, settles or ends. A bar
  that failed is over: the orders it did not send are dropped, and nothing of it is repeated. Three bars in a
  row with `ORDER_CONSTRAINT`, `ORDER_REJECTED` or more than 300 s (`LIVE_SESSION_TIMEOUT`) end the session with
  `LIVE_SESSION_FAILING`. A read that fails, in a decision or before one, does not count towards them: the
  session waits, and ends with the same code when no read was good for 24 hours. No order is
  sent again. `stop.message` speaks of an order only when one of the bar was handed to the venue (the send
  journal says so). Otherwise it says that no order was sent and why the bar failed: the code, and the text of a
  check that vth made itself, without the account. The text of a venue is not copied.
  A failed bar says why beside its code (`bar.message`), and the stop after three of them says why the last one
  failed: only the part of the text that `own_reason` knows as the words of vth's own connectors, or the
  names of the limits that an order did not pass. Any other text leaves the code alone.
- **Restart.** When the process of a session is gone, after a crash or a restart of the PC, `vth serve` starts it
  again (14.9). Until then `live status` says `waiting` with the reason `RESTART`, and names the bar it was
  deciding, if any. A session with `--foreground` does not come back: `live status` says `stopped` with
  `needs_restart: true` and code `LIVE_SESSION_INTERRUPTED`.
- **Sign-in.** A start needs a live sign-in, else it is refused with `LIVE_SESSION_SIGN_IN`. When the sign-in of
  an account that needs a person ends later (DNSE's 8-hour trading token), nothing is sent and the session
  waits, without a limit of time and without a request to the venue. It reads the account file at every poll
  and goes on after `vth connectors auth`. A bar that closed meanwhile is skipped.
- **Who.** The user and every bot, with no confirmation, because no live account can be reached; a paired phone is refused. `live run`
  has the scope of 14.10. The trail and the audit rows carry the actor `live` (14.6).

`vt.live.session.v1`, the answer of the three commands:

| Key | Value |
|---|---|
| `account` | `<connector>:<account>` |
| `state` | `none`, `starting`, `running`, `waiting` (14.9), `stopping` or `stopped` |
| `needs_restart` | true when the process ended without stopping the session and nothing that runs now starts it again |
| `session`, `started_at`, `started_by`, `stopped_at` | the session's id, times and actor; null when there is none |
| `stop` | null, or `{code, message, cause}`; `cause` is the code or the kind of the error behind it |
| `alpha`, `strategy`, `dataset`, `profile`, `max_order_value`, `max_orders_per_bar`, `evidence` | what runs, and its paper evidence in words |
| `bar` | null, or the last bar `{at, state, reason}`, and `message` for a failed bar whose reason vth can say; `state` is `deciding`, `done`, `skipped`, `failed` or `unsettled` (check the orders) |
| `counts` | `{decided, skipped, failed, orders, errors}` of this session |
| `checked_at`, `at` | the last look at the dataset (at most about 30 s old), and now |

`live start` exits 0 once the session runs and 1 when it is refused. With `--foreground` it exits 0 after a
stop that was asked for and 1 after any other end, and with `--ndjson` it then writes the events `session`,
`bar` and `stopped`. The codes, each an error of `live start` or the `stop.code` of a session:

| Code | When |
|---|---|
| `LIVE_SESSION_DEMO_ONLY` | the account is not proved to be a demo account |
| `LIVE_SESSION_RUNNING` | the account has a session |
| `LIVE_SESSION_NO_EVIDENCE` | the paper evidence is missing or too short, or could not be read |
| `LIVE_SESSION_STATE` | the account is not configured, or it or the state file cannot be read |
| `LIVE_SESSION_SIGN_IN` | a start without a live sign-in |
| `LIVE_SESSION_HALTED` | the account is halted |
| `LIVE_SESSION_STOPPED` | a stop was asked for |
| `LIVE_SESSION_INTERRUPTED` | the process ended without stopping the session |
| `LIVE_SESSION_TIMEOUT` | the process of a start did not run the session in time; as `cause` and `bar.reason`: a bar took too long |
| `LIVE_SESSION_CLOCK` | the clock went back, or a bar is later than it or too old at the send |
| `LIVE_SESSION_FAILING` | three bars in a row failed, or the venue gave no good answer for 24 hours |
| `LIVE_SESSION_ERROR` | an error the runner cannot classify |

The rules `LIV-R1` to `LIV-R5` (one bar at most once; nothing after a stop; nothing when the check
refuses; one runner; stop on the unknown) are named in `services/live_session.py`, each with a test in
`tests/cli/test_live_session.py`. A session with an execution profile narrows the second one (14.14).

### 14.9 A session that runs around the clock (demo accounts only, CCR-33-12)

> Built: the files, the error table, the pauses and what `live status` shows (FINAL-5701, #1205), the
> settling of an order without an answer (FINAL-5702, #1206, CCR-33-14), the process of its own and its
> standing request (FINAL-5703, #1207), the waiting and the comeback of the runner (FINAL-5704, #1208), the
> alerts (FINAL-5705, #1209), the supervisor that starts a session again (FINAL-5706, #1210) and the orders of a
> venue without MARKET orders (FINAL-5708, #1212, CCR-33-24). Demo accounts only, as in 14.8; no limit is
> loosened ([D-146](24_DECISIONS_AND_OPEN_QUESTIONS.md), [D-154](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

A session that a person started once keeps trading through the end of a chat, a crash, a
restart and a network fault. It never sends an order twice, and it tells the person when it waits,
returns or stops.

**The files** of an account, in the connectors folder:

| File | Written by | Holds |
|---|---|---|
| `<stem>.live.want.json` | a start, a stop, a final end, the supervisor; under `locks/<stem>.live.want.lock` | the standing request (`services/live_want.py`) |
| `<stem>.live.json` | the runner | the state of 14.8, with `wait` and `back`, and `execution_profile` and `runs` (14.14) |
| `locks/<stem>.live.cancel.lock` | a cancel of a run at the end of a session, and `live stop` before it answers | nothing; it is only locked (14.14) |
| `<stem>.live.run.json` | a `live run` with a profile, which removes it at its end | `execution_profile` and `runs` of it; read only while `locks/<stem>.live.run.lock` is held (14.14) |
| `locks/<stem>.live.run.lock` | that `live run` | nothing; it is only locked (14.14) |
| `<stem>.live.jsonl` | the process that holds the runner lock | the session journal (`services/live_journal.py`) |
| `<stem>.live.comeback.json` | the supervisor | `{rev, crash, process}`: its last start, the crash that start followed, and `[pid, start time]` of the process, or null |
| `live-supervisor.lock` | nobody; it is only locked | which server supervises this home |

The request and the state are written to a temporary file, synced and renamed, and then the folder is
synced: after a power cut the file cannot go back to the one before.

**The standing request:**

| Key | Value |
|---|---|
| `v` | 1 |
| `wanted` | `running` or `stopped` |
| `rev` | rises by 1 with each start or stop |
| `options` | `alpha`, `dataset`, `max_order_value`, `max_orders_per_bar`, `poll` |
| `plan` | the plan of the start: dataset, evidence, strategy version or alpha, profile, parameters, risk settings. A comeback runs exactly this plan |
| `by`, `at` | actor and time of the last start or stop |
| `crashes` | the times of the crashes of the last 60 minutes |
| `ended` | null, or `{code, message, at}` of a final end |
| `foreground` | true for a session with `--foreground`, which does not come back; else the key is absent |

- A final end or a crash that names an old `rev`, or a request that is stopped already, changes nothing.
- A stop always wins, also when it names an old `rev`. When the file is gone, the stop writes one with a
  `rev` above the one it names; `options` and `plan` are then null.
- A start begins with no crashes and no end.
- A file that cannot be read, or that lacks a limit, is `LIVE_SESSION_STATE`. It starts nothing, and no
  call replaces it.

**The journal** only grows, and each line is synced before the call returns. A line is
`{v, seq, at, session, event}`; `event` is `started`, `waiting`, `resumed`, `back`, `stopped` or
`settled`. A `settled` line also has `client_order_id`, `result` (`at_venue`, `not_at_venue`, `day_over`,
`by_person`) and `venue_order_id` (or null); the first one of an id counts. `seq` counts from 1 without a
gap. A process that dies while it writes leaves a cut line. The next append ends it with a newline and
takes its `seq`, and readers leave it out. Any other damaged line, and a gap in `seq`, is
`LIVE_SESSION_STATE`. A line that lacks only its newline counts. The bars stay in `<stem>.live.json`.

**Orders without a known result** are worked out from the files each time and never stored. An id of the
runner (`<connector>-<account>-<bar>-...`) that is in the send journal (5.6) is unanswered until the order
audit holds the venue's acknowledgement, or a definite refusal (`ORDER_REJECTED`, `ORDER_CONSTRAINT`)
of every send of it, or the session journal holds a `settled` line. The first two are the rule of 5.6
(`SEND-R9`).

**Settling them** (`services/live_settle.py`). `settle(service, key, ids, journal, clock)` asks the venue
of a proved demo account what became of each id, by `find_order` (5.3) and by reading only:

| The venue's answer | Journal line |
|---|---|
| the order, in any state | `at_venue` with the venue's id. One that can still trade is in `open`, with its status |
| "no such order", twice (`LIV-R11`) | `not_at_venue` |
| the order is of an earlier day at DNSE (UTC+7), whose book lists today only and whose orders are day orders | `day_over` |
| an error, or no answer within 60 s | none. The error is in `errors`; wait and call again |
| `ambiguous`, `other_order`, `archived`; an id that is not in the send journal; a connector without the read | none. `LIVE_SESSION_UNSETTLED`, `details.orders` with the reason of each id |

- The first question is asked 90 s after the send journal line, for every order: before that an order can
  still be on its way. A call waits for that itself, then once 10 s for all orders that got "no such
  order", so it lasts about 100 s and the reads.
- The first "no such order" is kept in the call only, not in a file. **An error between the two answers
  drops the first**: the next call asks twice again. So does a process that ends in between.
- The 10 s are really slept and are also checked on the clock, so a clock that jumps ahead does not
  shorten them. A clock set back so far that a wait would last over a minute longer than planned is
  `LIVE_SESSION_CLOCK` in `errors`.
- An order of the venue is the answer for one id only. When two ids find the same one, now or in an
  earlier `settled` line, the new ones are `ambiguous`.
- What is known is written before `LIVE_SESSION_UNSETTLED` is raised. An id that has its line is not asked
  for again, so a second call changes nothing.
- The account's cash and positions are read after the last question and only when no order is in `errors`.
  They are never worked out from what was settled. When that read fails its error is raised, the lines
  stay, and the next call reads the account again.
- What this cannot tell: whether an equal order at DNSE that another program sent after ours is ours, when
  ours never arrived (it is taken for ours); and whether a venue shows an order later than 100 s after the
  send. Binance refuses a request that is over 60 s old; for DNSE the wait is an assumption.

`look_up` of the same file is for the orders of a person or a bot. It asks once, never waits and never says
`not_at_venue`; `vth connectors orders` runs it (section 5.7). Its `settled` lines have this form too, and an account
that never had a session can have them: `live status` then still says `none`.

**What each error means** (`services/live_errors.py`). The first row that names the code counts:

| Code | Nothing of the bar handed over | An order handed over without an answer |
|---|---|---|
| `VENUE_UNAVAILABLE`, `CONNECTOR_RATE_LIMITED` | wait, `VENUE` | settle |
| `CONNECTOR_AUTH_REQUIRED`, `CONNECTOR_AUTH_FAILED`, `CONNECTOR_CHALLENGE_EXPIRED` | wait, `SIGN_IN` | wait, `SIGN_IN`, then settle |
| `ORDER_UNKNOWN`, `LIVE_SESSION_TIMEOUT` (a bar over its time) | settle; three bars over their time in a row end the session | the same |
| `ORDER_CONSTRAINT`, `ORDER_REJECTED` | go on; three such bars in a row end the session, as in 14.8 | the same |
| `CONNECTOR_HALTED`, `ORDER_DUPLICATE`, `CONNECTOR_CONFIG`, every other `LIVE_SESSION_*`, every other code or exception | end | end |

**Between two bars** (`services/live_wait.py`). The runner makes its reads before it claims a bar, and
only these are repeated (`LIV-R15`):

1. **The sign-in**, from the account file. Without a live one it waits, reason `SIGN_IN`: nothing is asked of
   the venue. A sign-in that the venue refused counts as ended until a newer one is stored.
2. **The orders without a known result.** While there is one, the reason is `SETTLING` and `settle` asks for it.
   That is so at every start, after every order without an answer and after every bar that was cut off. The
   rest of that bar's orders is dropped.
3. **The account**, one signed read. When it fails the reason is `VENUE`, and it is read again after the pauses
   of `LIV-R9`. An amount that is no number is no good read.

Then the bar is claimed and decided once, when it is still the newest and at most two intervals old; the
next decision starts from the account's real positions. Else it is skipped. After the claim nothing is
repeated: a read that fails inside the decision makes the bar `failed`, and the runner waits.

- **A late answer.** The session goes on when a question passes its deadline, and the request stays open. A refusal
  of the sign-in that comes late counts, for the sign-in that the request used: it is noted before the next question
  to the venue, and the session waits with `SIGN_IN`. Every other late answer is dropped. The late request writes
  nothing into the journal, sends nothing and is followed by no other question of its call. The next question, the next
  look for a bar, a newer sign-in, a lost runner lock and the end of the session, as by a stop or a halt, cut it off
  at once. When the next question has already left, the refusal of the one before it is not heard: the answer to that
  next question decides.
- **No feed.** When no bar came for three intervals and `vth data follow --list` does not show the feed of
  the dataset as `running`, the reason is `FEED`. A feed is `running` only while its source answers
  ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 4.2). So a network that is away is one wait, however often
  the feed is started again: it keeps its `since`, and ends when a bar comes or the source answers. A list that cannot
  be read counts as no feed. A night or a weekend with a feed that answers stays `running`. `wait.message` says
  why no bar comes, and changes in place when the cause does (`services/live_feed.py`): nothing follows the dataset;
  no `vth serve` runs; the feed gets no data now; or the follow list cannot be read. It never holds the words of the
  source.
- **24 hours.** A good read starts the count again. The count is kept in the process, so a comeback starts
  it again too.
- **An answer that is not clear** ends the session with `LIVE_SESSION_UNSETTLED`. A person looks at the venue and
  starts it with `--orders-checked`, which writes a `settled` line, `by_person`, for each open id, under the
  runner lock. Only a person at a terminal has this option: a script, a bot and a child process are refused
  with `BOT_FORBIDDEN`. No terminal can be proved on Windows, so the option is refused there.
- **Halt** ends the session and clears the request, also while it waits. After `connectors resume` a person or
  a bot starts it again.
- While it waits, the stop file, the halt file, the clock and the demo check are looked at every 5 s or
  oftener.

**A venue without MARKET orders** (CCR-33-24, `services/live_orders.py`). A connector whose
`Capabilities.order_types` has no `MARKET` gets LIMIT day orders at the close of the decision bar: the runner
passes `order_style="limit_at_close"` to the run of section 10.1. What the connector declares decides this alone.
No option, setting or key of a file turns it on, and `run_live` refuses it for a service that is not in demo-only
mode (`LIV-R23`).

- **Price.** The close of the bar on the instrument's tick: a BUY is rounded up, a SELL down. A dataset holds the
  close as a float, so it is read with 12 significant digits. No other price is asked for, and none is made up.
- **Limits.** The value at that price must be within `--max-order-value`. An order above it is `rejected` with field
  `max_order_value`, and nothing is sent for it. The rules of the instrument (lot, tick, smallest and largest
  quantity) are checked as before, and the service checks the caps of the account for each order. It also compares
  the run's cap with the trusted price, which for a SELL can be a bid above the limit; such an order is `rejected` too
  and never cut (10.1).
- **Instruments.** `ConnectorService.instrument` is asked for each symbol of the bar's orders, once, and never for
  the whole list. An order of a symbol that the connector does not know is `rejected`.
- **Orders that rest.** A LIMIT order can stay open. After the three things above and before a bar is claimed the
  runner reads the open orders. Each of its own that is still open is cancelled, and the orders are read again.
  Only when none is open the account is read and the bar is decided (`LIV-R22`). Else the bar is `skipped` with
  the reason `an earlier order is still open`, which `live status` shows in `bar.reason` for each such bar.
- **One cancel.** The session cancels an order once in its life, over every crash and comeback. The key `cancels` of
  the state file holds the id before the cancel leaves. It is taken out only when the order audit says that this
  cancel was not sent; then the next bar may try it. In doubt no cancel is sent and the bar is skipped. A cancel
  by a person and the halt file work as always, whatever `cancels` holds.
- An order is never sent again, also not one that was cancelled. The next bar decides from the real positions.

**A comeback.** `live_session.start(..., comeback=True)` goes on with the standing request. It takes the
runner lock, removes an old stop file, and only then reads the request; it leaves when that does not say
`running`. It runs the stored plan and options, not those of its caller, and checks the demo account, the caps,
the halt file and the paper evidence again. The bar on disk and every bar that exists stay history. The
session keeps its id, its start and its counts, and `back.count` rises. A sign-in may be missing: it then
waits for it.

**The bars that nobody saw** (`LIV-R33`). At a comeback, the bars that are in the dataset by then and later than the
start of the session, its last `bar` and the last bar counted this way were not seen. `counts.skipped` rises
by their number, and the log of the process gets one line after the one that says the session runs:

```text
bar 2026-12-30T19:10:00Z skipped it closed while the process of the session was away
bars 2026-12-30T19:10:00Z to 2026-12-30T19:12:00Z skipped 3 bars closed while the process of the session was away
```

The state file gets the count and, in the same write, the key `unseen_to`: the last bar counted this way, or null. It
is private, as `cancels` is, and `live status` does not show it. The line comes before that write. A process that dies
between the two names the bars again when it is back, and counts them once. `bar` does not move, and none of these bars
is decided. A bar that comes into the dataset later goes the usual way: it is decided when it is the newest and at
most two intervals old. A new `live start` begins at 0 and names nothing.

**The supervisor** (`services/live_supervisor.py`) runs in `vth serve`, not on a worker. One server supervises a
home: it holds `live-supervisor.lock`, and another one takes over when it is gone. Every 5 s it reads the standing
requests. For one that says `running` while the runner lock is free it starts the process of 14.8, which makes the
comeback above. It decides no bar, asks no venue and sends nothing.

- **Crashes.** Each end of the process that nobody asked for counts, also a signal and a restart of the PC. After
  the first, second, third and fourth crash of the last 60 minutes it waits 15, 30, 60 and 120 s. The fifth ends
  the session with `LIVE_SESSION_CRASHING`. The count is on disk, so it holds over a restart of the server.
- **One start at a time.** It holds `locks/<stem>.live.start.lock` while its process comes up, as `live start`
  does. A process that does not hold the runner lock after 60 s is killed, and counts as a crash. One whose
  start time the system does not tell is left alone.
- **What does not come back.** A session that a person, a halt or a final end stopped; one whose stop file is
  there; and one with `--foreground`, whose request it ends with `LIVE_SESSION_INTERRUPTED`.
- **A file it cannot read.** It starts nothing. For the state, the session journal or the send journal it ends
  the request with `LIVE_SESSION_STATE`. A request that cannot be read stays as it is, `live status` refuses it,
  and the server logs one line. The other sessions come back all the same.
- **Alerts.** `LIVE_SESSION_CRASHING`, and the ends above with `LIVE_SESSION_INTERRUPTED` and
  `LIVE_SESSION_STATE`, raise `live_session_stopped` once.
- **A server that stops** leaves the processes alone. A container that stops takes them along; they come back
  with the next one.

**What `live status` shows.** `vt.live.session.v1` has three more keys and one more state:

| Key | Value |
|---|---|
| `wanted` | true while the standing request says `running`; false without a request |
| `wait` | null unless the state is `waiting`, then `{reason, since, next_try, message}`; `reason` is `VENUE`, `SIGN_IN`, `SETTLING`, `FEED` or `RESTART` |
| `back` | `{count, last_at}`: how often the session came back by itself, and when it last did |

A state file from before this section reads with `wait` null and `back` `{count: 0, last_at: null}`. The
state is worked out from the files and the lock:

| Runner lock | Request | State in the file | Shown |
|---|---|---|---|
| held | `stopped` | any | `stopping` |
| held | `running` or none | none or `stopped` | `starting` |
| held | `running` or none | `running` | `stopping` after a stop was asked for; else `waiting` with a `wait`; else `running` |
| free | `running` | any | `waiting`, reason `RESTART`; with `foreground` `stopped` and `needs_restart` |
| free | `stopped` | any | `stopped` |
| free | none | none, `running`, `stopped` | `none`, `stopped` with `needs_restart`, `stopped` |

A `live run` with a profile holds the runner lock and has no request and no state of its own. While it holds
`.live.run.lock` as well, it is shown as `running`, or `stopping` after a stop was asked for.

`wait.message` of `RESTART` depends on whether a server holds `live-supervisor.lock`. With one: "The process of the
session is gone. It is started again by itself." Without one `needs_restart` is true and the message is: "The
process of the session is gone. It comes back when vth serve runs. Start vth serve, or run: vth live start
binance-demo:main ...", with the options of the request. The plain text shows it as `reason`.

There are two more codes:

| Code | When |
|---|---|
| `LIVE_SESSION_CRASHING` | the session crashed 5 times in 60 minutes and does not come back |
| `LIVE_SESSION_UNSETTLED` | the venue's answer about an order without an answer is not clear; `--orders-checked` |

A session tells its caller of each change with one value: `Change(kind, account, at, message, code,
reason)`, where `kind` is `waiting`, `back` or `stopped`. `start(..., on_change=...)` hands them over in order,
from a thread of its own: a callback that fails or hangs does not touch the session. A longer wait for the
same reason is one change. The runner hands each change to `services/live_alerts.py`, which tells the person
once ([Spec 30](30_MOBILE_REMOTE.md) section 14).

**The rules.** `LIV-R1` to `LIV-R5` (14.8) stay as they are. "Table" is a test over every case, "property"
one over drawn cases, their number from `LOGIC_CASES`. The tests of `LIV-R7` to `LIV-R9` are in
`tests/python/test_live_state.py`, those of `LIV-R6` and `LIV-R16` in `tests/cli/test_live_process.py`, those of
`LIV-R11` and `LIV-R12` in `tests/logic/test_live_settle_rules.py`, those of `LIV-R21` to `LIV-R23` in
`tests/logic/test_live_limit_rules.py`, and those of `LIV-R10`, `LIV-R14`, `LIV-R15` and
`LIV-R19` in `tests/logic/test_live_session_rules.py`, those of `LIV-R17` and `LIV-R18` in
`tests/logic/test_live_comeback_rules.py`, that of `LIV-R20` in `tests/python/test_live_alerts.py`, and those of
`LIV-R32` and `LIV-R33` in `tests/logic/test_live_feed_rules.py`
([Spec 43](43_LOGIC_PROOF.md) sections 3.8, 3.11 and 3.17).

| ID | Rule | Allowed | Refused | Check | State |
|---|---|---|---|---|---|
| `LIV-R6` | A signal, a crash or a reboot never changes the standing request. Only `live start`, `live stop` and a final end do. | running, SIGTERM at 10:00: `wanted` stays `running`, 0 orders after the signal | SIGTERM writes `wanted: stopped`; or a final end `LIVE_SESSION_HALTED` leaves `running` | `test_liv_r6_only_a_person_or_a_final_end_clears_the_request` | built, FINAL-5703 (#1207) |
| `LIV-R7` | Every combination of request, runner state, lock and supervisor gives exactly one shown state. | request `running`, lock free, supervisor alive: `waiting`, reason `RESTART` | the same files shown as `running`; or a combination without an answer | table: `test_liv_r7_every_combination_has_one_state` | built, FINAL-5701 (#1205) |
| `LIV-R8` | Every error code gives one action: go on, wait, settle or end. A code that is not in the table ends the session. | `VENUE_UNAVAILABLE`, nothing handed over: wait. The same code with 1 order handed over: settle | `SOMETHING_NEW`: wait or go on | table and property: `test_liv_r8_an_unknown_code_ends` | built, FINAL-5701 (#1205) |
| `LIV-R9` | Pauses between failed reads are 5, 10, 20, 40, 80, 160, 300, 300 ... s, or the venue's `retry_after` when it is longer, at most 900 s. 24 h after the first failed read the session ends. | 4th failure in a row: 40 s; `retry_after` 120: 120 s; a good read at 23 h 59 min: the count starts again | a pause of 0 s; `retry_after` 5,000: 5,000 s; still trying after 24 h | property: `test_liv_r9_the_pauses_and_the_end` | built, FINAL-5701 (#1205) |
| `LIV-R10` | No bar is decided while an order of the runner has no known result. | 5 orders sent, 5 known: the next bar is decided | 4 known, 1 `ORDER_UNKNOWN`: the next bar is decided | property with crashes, TLA+: `test_liv_r10_nothing_new_before_every_answer` | built, FINAL-5704 (#1208) |
| `LIV-R11` | `not_at_venue` needs two answers "no such order", the first at least 90 s after the send journal line and the second at least 10 s after the first. An error is not an answer. | sent 10:00:00, "no such order" at 10:01:30 and 10:01:40: settled | answers at 10:00:20 and 10:00:30; or one answer and one timeout: settled | property: `test_liv_r11_absence_needs_two_late_answers` | built, FINAL-5702 (#1206) |
| `LIV-R12` | Settling sends GET requests only. | 1 unknown order: 2 GET, 0 other requests | 1 POST or DELETE | property: `test_liv_r12_settling_only_reads` | built, FINAL-5702 (#1206) |
| `LIV-R14` | A `client_order_id` is handed to the venue at most once, over every wait, crash and comeback. | crash after order 3 of 5, comeback: ids 1 to 3 once each, ids 4 and 5 never, the next bar gets new ids | id 3 or id 4 is sent by the comeback | property with crashes, TLA+: `test_liv_r14_an_id_goes_out_once` | built, FINAL-5704 (#1208) |
| `LIV-R15` | Only reads are repeated, and only before the bar is claimed. After a wait a bar is decided only when it is the newest and at most two intervals old. | bars of 1 h, bar 10:00, venue back at 10:25: decided once | venue back at 11:01 with bar 11:00 there: bar 10:00 decided; or a claimed bar decided again | property: `test_liv_r15_a_wait_never_decides_a_bar_late` | built, FINAL-5704 (#1208) |
| `LIV-R16` | One account has one runner, however it was started, and the runner outlives the process that started it. | the starter's process group is killed: the runner decides the next bar | two starts at once: 2 runners; or the runner dies with the starter | two processes: `test_liv_r16_the_runner_outlives_its_starter` | built, FINAL-5703 (#1207) |
| `LIV-R17` | A session comes back only while its request says `running` and it crashed fewer than 5 times in 60 minutes. | 4 crashes in 60 min: it comes back | the 5th crash in 60 min: it comes back; or a request `stopped`: it comes back | property with crashes, TLA+: `test_liv_r17_when_a_session_comes_back` | built, FINAL-5706 (#1210) |
| `LIV-R18` | After `live stop` has answered, no runner of that request sends anything, also when a comeback was under way. | stop at 10:00:00.000, comeback begins at 10:00:00.001: 0 orders | the comeback takes the lock and decides a bar | property with crashes, TLA+: `test_liv_r18_stop_wins_over_a_comeback` | built, FINAL-5706 (#1210) |
| `LIV-R19` | Without a live sign-in nothing is sent. The session waits, and goes on after the person signed in. | token ends 16:30, code entered 16:45: waiting 15 min, 0 orders, then the next bar is decided; or refusal at 6,506 after a deadline at 6,500: the session waits for a sign-in | an order at 16:31; or the session is over at 16:30; or the refusal at 6,506, and the next question goes to the venue | property: `test_liv_r19_no_sign_in_no_order` | built, FINAL-5704 (#1208), FINAL-7408 (#1360) |
| `LIV-R20` | Each change to waiting, back or stopped tells the person once. A feed that is tried again and gets no answer is no change. | venue away 10:00 to 10:12: one waiting alert at 10:05, one back alert; bars of 1 minute, network away 00:05 to 00:25: one wait from 00:07:20, one waiting alert at 00:12:20, one back alert at 00:27:10 | 12 minutes with 8 failed reads: 8 alerts; or a stop without an alert; or 5 waits and 5 returns in these 20 minutes | property: `test_liv_r20_one_alert_for_each_change`; `test_liv_r20_an_outage_is_one_wait` with drawn outages | built, FINAL-5705 (#1209), FINAL-7506 (#1393) |
| `LIV-R21` | On a venue without MARKET orders the session sends LIMIT at the bar's close, a BUY rounded up to the tick and a SELL down. The value at that price is within every cap. | close 25,040, tick 100, qty 100, cap 2,510,000: BUY LIMIT 25,100, value 2,510,000: sent | the same with cap 2,509,999: sent; or BUY at 25,000 | property: `test_liv_r21_the_price_and_the_cap` | built, FINAL-5708 (#1212) |
| `LIV-R22` | A new bar is decided only when every earlier order of the runner is final. An open one is cancelled once, and the bar is skipped when it is still open. | open BUY 100, cancel, `CANCELED`: position 0 is read, the bar is decided | cancel sent, order still `NEW`: the bar is decided | property: `test_liv_r22_no_order_rests_under_a_new_decision` | built, FINAL-5708 (#1212) |
| `LIV-R23` | Only a live session on a proved demo account uses this price. `live run` keeps its orders. | session on `dnse-sandbox`: LIMIT | `live run` on any account sends a LIMIT; or a live account does | table: `test_liv_r23_live_run_is_unchanged` | built, FINAL-5708 (#1212) |
| `LIV-R32` | A feed is shown as `running` only while the last question to its source was answered. | started again at 00:06:54, no answer until 00:27:10: `starting` or `waiting` all the time | `running` at 00:06:54 | property over polls, failures, ends and restarts: `test_liv_r32_a_feed_without_an_answer_is_not_at_work` | built, FINAL-7506 (#1393) |
| `LIV-R33` | A bar that closed while the process of a session was away is named in the log and counted once in `counts.skipped`, over every crash, and is never decided. | killed 00:03:01, back 00:06:01, bars 00:03 to 00:05 in the dataset: skipped 3, one line, 0 orders for them | skipped 0; or 6 after a second death; or an order for bar 00:05 | property with crashes: `test_liv_r33_a_bar_that_was_not_seen_is_counted_once` | built, FINAL-7506 (#1393) |

`LIV-R13` was the rule for a venue that keeps no client id. It holds for the connector, which is a plugin:
such a venue is asked by content (symbol, side, quantity, price, not older than the send), one match is the
order, none is "no such order", and two or more is `unclear`.

### 14.10 Agents trade demo accounts by themselves (built, D-145)

> Built (FINAL-54, issue #1176). It adds a permission for accounts that are proved demo accounts, and a
> second check of every order an agent sends. For any other account no answer of a scope changes.
> FINAL-58 (issue #1256) adds the help, the reads and the instructions below ([D-147](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

Every bot, the chief of staff too, runs `connectors submit`, `connectors cancel`, `connectors halt`,
`live run` and `exec run` on a **demo account** with nobody asked, in a chat at the PC and in a
scheduled turn. No option, setting or environment variable widens this.

- **The demo check** is the one of 14.8: `require_demo_account` proves the stored account by rules (1)
  to (4) of 14.7, whether `VT_DEMO_ONLY` is on or off. It runs twice.
- **First, in the scope** (`services/bots/demo_trade.py`), before the command starts. The account is
  read with the command's own parser, from the home the command uses, so it is the account the
  command uses. A doubt leaves the answer as it is for any other account: a line the parser refuses, a
  word left over, an option given twice (`--dry-run --live` too), `--home`, `--strategy` (a bot chooses
  no strategy version, [Spec 40](40_STRATEGIES.md) section 10.4), an account not written exactly
  `<connector>:<account>`, one that is not stored, cannot be read or fails the check, and on Windows a
  character the shell library expands (`*?[~$%`).
- **Then in `ConnectorService`**, for a caller `bot:<id>`: at the start of a `submit` or `cancel` and
  again at the last check before the send, on the account as it is stored then and on the open
  connector. The risk check is `agent_demo_account`, the refusal `LIVE_SESSION_DEMO_ONLY` (or
  `CONNECTOR_HALTED` with reason `demo_only` for the connector); nothing is sent and no send journal
  line is written. A dry run that fails it returns `would_submit: false` without a venue call. A
  person's calls are not asked this. An agent's connector on a demo account uses the demo guard's HTTP
  client of 14.7 in every mode, and the client reads the stored account once more for each request that
  is not a `GET`: a connector may look an order up after the service's last check, and a change in that
  moment stops the write too. Such an order has used its id, and its row says `sent` with an error.
- **The help of an order command** is for every bot, with or without an account: a line of one of the
  five commands in which the command's own parser reads `--help` prints the help and ends. It runs
  nothing and opens no account, no connector and no network. `--help` as the value of another option,
  or after `--`, is no such line. The phone, a bot with `platform_access: "none"`, a line the parser
  refuses and, on Windows, one with a character the shell library expands keep their answer.
- **What became of an order**: `connectors orders`, `connectors fills`, `connectors account` and
  `connectors log` run when the line names one account that passes the check in the scope, under the
  same rules as an order. For any other account, and for a line without one, the answer stays as it
  was, for the chief of staff too. `connectors positions` reads every account and takes none, so its
  answer stays; `connectors account` shows the positions of one account. A read is checked in the
  scope only.
- **A refused order command without an account** says so: the `BOT_FORBIDDEN` message ends with
  `: the line must name a demo account as <connector>:<account>`, and its `Fix:` names the command's
  `--help`. It does so only where naming a demo account would help: not on the phone and not for a bot
  with `platform_access: "none"`.
- **Everything else holds**: the halt file, the caps, the send journal and demo-only mode refuse an
  agent as they refuse a person. `connectors add`, `auth`, `enable`, `disable`, `resume` and `remove`
  keep their scope: a bot can stop an account and cannot start it again.
- **The trail** names the agent (`bot:<id>`) and, in a run of one of its schedules, `schedule` and `run`:
  two keys of the audit row, of the event and of the `connectors log` item. They come from the bot's
  own `running` line in the run history, not from what the agent says. A row of any other call has
  neither key.
- **A refused order in a scheduled turn** fails the run and raises one alert
  ([Spec 32](32_BOT_ORGANIZATION_AND_SCHEDULES.md) section 8.7).

**The instructions of a bot** (`services/bots/instructions.py`) end their platform text with the lines
below while the home holds an account that passes the check and has a cap (`max_order_value`), without
which no order goes out. They are written anew before every turn. They name no account, no balance and
no key. A bot with `platform_access: "none"` does not get them, and one stored account that cannot be
read leaves them out for every bot. They permit nothing: the scope decides each line.

`PLATFORM_DEMO` (exact):

```text
- You may trade a demo account without asking the user, in a chat at the PC and in a turn started by a schedule. The user or the task names it, as `<connector>:<account>`; vth proves that it is a demo account and refuses every other one.
- Order: `echo '{"client_order_id": "<new id>", "symbol": "<symbol>", "side": "BUY", "type": "MARKET", "qty": "<quantity>"}' | vth connectors submit <connector>:<account> --order - --live`. A LIMIT order also has "limit_price" and "tif" ("GTC" or "DAY"). Without `--live` nothing is sent. Give each order its own id.
- Cancel: `vth connectors cancel <connector>:<account> --client-order-id <id>`.
- What became of it: `vth connectors orders <connector>:<account>`, `vth connectors fills <connector>:<account>`, `vth connectors account <connector>:<account>` (cash and positions) and `vth connectors log <connector>:<account>`. An order answered with PENDING may fill a moment later: read, do not send it again.
- Every option: `vth connectors submit --help`; `connectors cancel`, `connectors halt`, `live run` and `exec run` have `--help` too.
```

The rules `AGT-R1` to `AGT-R3` are in `logic.json`, with tests in
`tests/logic/test_agent_trade_rules.py`. **D-110:** a live account still waits for steps 1 and 2 of
14.3, and the owner decides again before an agent may trade one.

### 14.11 Who may order (built, CCR-33-13, D-148)

> Built (FINAL-5501, issue #1189). The core decides which connector may place an order, and proves the
> package that ships it. What a plugin says of itself can only take the right away.

The constant `ORDER_ROWS` of `vector_trading/connectors/demo_guard.py` names every connector that may
submit, cancel or be enabled, and the package that ships it:

| Connector id | Package | Right |
|---|---|---|
| `binance-demo`, `binance-sandbox` | `equitysi.binance-demo` | demo |
| `dnse-sandbox` | `equitysi.dnse-sandbox` | demo |
| `dnse-lightspeed-api-v2-sandbox` | `kimnt93.dnse-lightspeed-api-v2` | demo |
| `okx-sandbox`, `bybit-sandbox` | `equitysi.okx-sandbox`, `equitysi.bybit-sandbox` | after enable |
| `binance`, `okx`, `bybit`, `dnse`, `ssi` | `vector-trading-connectors` | after enable |
| `equitysi-demo-connector` | `equitysi.demo-connector` | after enable |
| `fake`, `fake-otp`, `fake-shared` | the core's own classes, compared by identity | in memory |
| every other id | any | never: it reads the account |

No setting, environment variable, account field, option or plugin adds a row or skips the check. An
account from before the split (Spec 34 section 12.4) has the right of its venue's sandbox connector.

**The check** is `require_order_right(connector_id, environment, cls, base_url)`. It returns the right or
raises `CONNECTOR_HALTED` (exit 1) with `details.reason = "orders_refused"` and
`details.guard = "order_right"`; it reads this machine only.

1. The id has a row, and the class does not set `supports_orders` false. The capability is true when it
   is left out, and true gives no right.
2. The class is proved to be the package's. Only a fake is served by a class of core, compared by identity.
3. "demo": `require_demo_endpoint` (14.7) holds too, with demo-only mode on and off, and raises its own
   refusal. "after enable": the class serves the row's one environment, its URL is `https`, port 443, on
   a host the class declares, and a real order also needs `live_enabled` and a value within
   `max_order_value` (D8). This is new for `okx-sandbox` and `bybit-sandbox`.

**The proof of an install** (`install_proof.py`) holds when all of these do:

- the class came from the entry point of the row's package, and the package has not changed since;
- `direct_url.json` names the official plugin repository (the list that the core ships,
  `data/plugin_sources.default.json`) and a commit that the catalog copy on this machine lists for the
  package, or the core's bundle record names the package at this version;
- every file of `RECORD` has its SHA-256, no module lies beside them that `RECORD` does not name, and the
  class and its bases outside the core come from those files.

A package from a folder, an editable install and a changed file read the account and place no order. The
bundle record `vector_trading/bundled_plugins.json` is a list of `package`, `version`, `commit` and
`files` (`name`, `sha256`); a missing file is an empty list.

**Who asks.** In this order:

| Call | Checks |
|---|---|
| `submit` | `order_right` before the account lock, the credentials and the connector's code; under the lock `order_right`, `agent_demo_account` (a bot), `demo_endpoint` (demo-only mode), `halt`, `live_enabled`, `max_order_value`, `caps_currency`, the sign-in, the price and the caps; right before the send `order_right`, on the stored account and the open connector, then the agent, the mode, the halt file, `live_enabled` and the cap again |
| `cancel` | `order_right` before the lock, under it, and right before the cancel. It does not ask for `live_enabled` |
| `enable` | `order_right` before the arguments are read, before the lock and under it |

A dry run on a refused account answers `would_submit: false` with the check `order_right` false and builds
no connector. A refused call writes its audit row; that of an enable is a `submit` row that sent nothing
and whose detail begins with `enable:`.

**The HTTP client.** The core creates it for every connector it builds: an account, `connectors test`,
`connectors add --verify` and the instrument list. A class that is given none raises
`CONNECTOR_CONFIG`. The client sends `https`, port 443, to the row's demo host or the hosts the class
declares, `GET` only for an account without the right, and follows no redirect.

The rules `ORD-R1` to `ORD-R11` are in `logic.json`, with tests in
`tests/logic/test_order_right_rules.py`.

### 14.12 The event stream of an account (built, CCR-33-17, CCR-33-22, D-152)

> Built (FINAL-5502, issue #1190). A connector may say that something changed; the core then reads it
> now and not at the next poll. Without a stream, or when it is lost, everything works through polling as
> before.

**Who does what.** The connector owns the words: the first messages and the meaning of an answer. The
core (`vector_trading/connectors/stream.py`) owns the connection: it checks the host, opens the socket,
answers a ping, holds the limits, connects again and closes.

A connector whose `capabilities.supports_stream` is true has the four methods of the protocol
`StreamsEvents`. None does I/O. A connector whose flag is false is never asked for them, and
`contract_revision` stays 2.

| Method | Answer |
|---|---|
| `stream_url()` | the `wss` address |
| `stream_hello(now)` | the first messages, the sign-in: made anew for each connection, with a nonce that is used once |
| `stream_subscribe(symbols)` | the messages that ask for the events, sent once the sign-in was accepted |
| `stream_read(message)` | a `StreamAnswer`: `signed_in`, `reply` (texts to send, such as a pong), `events`, or a `fault` (`SIGN_IN_REFUSED`, `VENUE_ERROR`). An exception says that the message cannot be read |

**Four events** (`models.py`). None has a field for a fill or a filled quantity.

| Event | What the core does |
|---|---|
| `OrdersChanged` | one read of `open_orders`, then of `fills` to the end: the service calls and the fill journal (section 5.7) that a poll uses |
| `AccountChanged` | one read of `account_snapshot` |
| `QuoteChanged(quote)`, `RulesChanged(rules)` | handed to the caller to show. They value and check no order: the service still reads its own touch before a send (D8) |

An event books, changes and removes no fill, order, position or profit. A read starts one second after
the first event it covers, so the events of one second are one read; an event during a read is one more
read after it.

**The call.** `ConnectorService.watch(target, on_change, *symbols)` runs until the service is closed or
the caller cancels it. `on_change` gets a `WatchUpdate`: the state (`connecting`, `live`, `waiting` with
`retry_in`, `signed_out`) and what was read or is to be shown. An error of `on_change` is logged by its
class and stops nothing. `watch` signs in through the normal steps (section 5.1), never asks for a one-time
code, and never holds the account lock. It ends with `CONNECTOR_CONFIG`, field `account`, when the account is
removed: it looks at the store of this PC, and asks no venue, every 30 seconds.

**The command.** `vth connectors watch <connector>:<account>` runs `watch` until the caller stops it, and tells
two events:

| Event | Fields |
|---|---|
| `state` | `state`: `connecting`, `live`, `waiting` (with `retry_in`, seconds) or `signed_out` |
| `changed` | `parts`: a list of `orders` (the open orders and the fills) and `account`, sent after the core has read that part to its end |

An event holds no amount, symbol, order id or account number. The client reads the part again with
`connectors orders`, `fills` or `account`. The first `changed` of each part follows the sign-in. A quote and
the trading rules give no event. When the caller leaves, cancels the call or presses Ctrl-C, the connection
is closed within 5 seconds, of which the venue has 3 to answer the close, and the command ends as `CANCELLED`.
A connector without a stream answers `CONNECTOR_CONFIG`, field `supports_stream`; the client then goes on with its
timed reads. The document `vt.connectors.watch.v1` is `{key, state}`, for a watch that ends without an error
because its service was closed.

**The address** is checked before every connection:

- an id of `DEMO_STREAM_ENDPOINTS`, and every id in demo-only mode, by `require_demo_stream_url`
  (section 14.7): the fixed host of the table and no other;
- every other id: `wss`, port 443, no user name, on a host that its class names in `stream_hosts` for the
  environment **and** that the manifest of its package names in `hosts` (Spec 41 section 5.1). The manifest is
  the `pyproject.toml` that the package ships beside its metadata, with the SHA-256 of its `RECORD`; a
  package that ships none has no stream, and is polled. A class that no package gave has only its own table.

No redirect is followed and no proxy of the environment is used. A refused address ends `watch` with
`CONNECTOR_CONFIG`, field `stream_url` (`CONNECTOR_HALTED` for a demo id), and no socket was opened.

**The limits.**

| What | Limit |
|---|---|
| Connections | one for each account and process; a second `watch` is `CONNECTOR_CONFIG`, field `account` |
| A message | 1,000,000 bytes; a larger one ends the connection |
| Silence | after 300 seconds without a message the core sends an empty WebSocket ping frame. A pong within 20 seconds counts as heard and the connection stays; without one it is lost, also when a message came meanwhile. A sign-in without an answer has 30 seconds |
| A dead line | the WebSocket library's own ping, of 4 random bytes every 20 seconds, ends a connection that does not answer within 20 seconds |
| Closing | the venue has 3 seconds to answer, then the connection is dropped |
| Pause before the next connection | 1, 2, 4, 8 ... 60 seconds; 1 again after a connection was signed in for 60 seconds |
| Age of a connection | 7 hours 50 minutes, then a new one at once |

After each sign-in the core reads the orders, the fills and the account once, because an event may have
been missed.

**Errors.** A refused sign-in stops the stream with the state `signed_out`. Nothing is tried until the
person signs in again (`vth connectors auth`, with the credentials); polling is not touched. A read that
the venue slows down or does not answer is made again, after a pause. A message that cannot be read is
counted (`WatchUpdate.skipped`) and skipped. No text of a message, and no key, signature, nonce or account
number, is in a log or an error.

The rules `EVT-R1` to `EVT-R6` are in `logic.json`, with tests in `tests/logic/test_stream_rules.py`. What a
venue does with two connections of one account from two processes is not covered: each process has its own.

### 14.13 A session on paper or live (built, CCR-33-25)

> Built (FINAL-64, #1308), `services/live_choice.py`. What a person chooses, and its gates, are in
> [Spec 40](40_STRATEGIES.md) section 10.6. The rules are `LIV-R25`, `LIV-R28` and `LIV-R30`
> ([Spec 43](43_LOGIC_PROOF.md) section 3.19).

`vth live start` works for a slot on paper too, on the same demo accounts. Such a session needs a version that is
reproduced and no paper stage. It decides every bar as a dry run and sends no order; its report is taken only
with `run_mode: "paper"`, and its orders are not counted under `orders`.

- **What it was started with.** The plan of the standing request (14.9) holds the mode and the symbols under
  `params.slot`. The parameters of a version are pinned, so its plan has no other ones. A version that runs live on
  all its symbols has no `slot`, as every request of before.
- **A change** of the version, the mode or the symbols ends the session at the first bar whose row differs,
  with `LIVE_SESSION_ERROR`. Nothing is sent on that bar, and the person starts the session again. So a session that
  was started on paper never sends. A row that says `live` in place of nothing is no change.
- **Where it looks**: before it decides a bar, after a bar it leaves out, right before each order leaves, and at a
  comeback, which starts nothing when the account runs something else.
- **An order that an earlier session left open** is still cancelled once at the next bar (`LIV-R22`), also on
  paper: it is the only write of such a session.

### 14.14 A session by an execution profile (built, CCR-33-29)

> Built (FINAL-7615, #1408): `services/live_profile.py`, `services/live_profile_runs.py` and
> `services/live_profile_session.py`. Which profile counts and what a run does are in
> [Spec 44](44_EXECUTION_PROFILES.md) sections 12 and 15, the choice of a strategy in
> [Spec 40](40_STRATEGIES.md) section 10.7. The rules are `EXP-R13` and `EXP-R17`
> ([Spec 43](43_LOGIC_PROOF.md) section 3.25).

A session whose account or strategy version has an execution profile works each order of a bar by it, on the demo
accounts of 14.8. The profile, its version and its SHA-256 are in the plan of the standing request, under
`params["@execution_profile"]`, and in the state as `execution_profile`. `state.runs` lists the runs that work or
wait (`vt.live.session.v1`).

- **Writes.** Every order and cancel of a run goes through the connector service, with the checks of 14.8 right
  before it: the demo check, the stop, the halt file, the sign-in and the profile. A newer bar than the decided
  one, or a decided bar more than two intervals old, holds the runs: nothing goes out, and their clock goes on. A
  changed profile, version, mode or symbols ends the session with `LIVE_SESSION_ERROR`.
- **The orders are `LIMIT` orders** that the profile prices, so the price rule of `LIV-R21` is not used. Before a
  bar is decided every run takes back its open order and reads its result; then what is left of an earlier process
  is cancelled as in `LIV-R22`. Each order is cancelled at most once, noted in `cancels` before it leaves.
- **The end takes back.** When a session with a profile ends while an order of a run is open (a stop, a signal, a
  changed choice, a time or an error), it takes that order back with one cancel and sends no new order. This
  narrows `LIV-R2`, which stops every write after a stop, cancels included; only sessions with a profile change.
  No cancel goes out after a Halt, a refusal of the demo check, an ended sign-in, or once `live stop` has answered
  (`LIV-R18`): the lock `.live.cancel.lock` puts a cancel that is on its way before that answer. `stop.message`
  names the orders that may still rest.
- **No start beside an order that a profile left.** A session without a profile, and `live run` without one, answer
  `LIVE_SESSION_UNSETTLED` while an order that a run by a profile of the account, of a session or of `live run`,
  may still trade: it is listed as open, or not found to be over. A venue that cannot say counts as open; a session
  that comes back waits for it. An account that never had such a run is asked nothing more. Orders of a
  `vth exec run` that a person started are not looked at, as before. Nothing cancels such an order by itself: a
  person does, or settles one without a result with `--orders-checked`.
- **`vth live run`** by a profile decides one bar and works its runs to their end, smaller first, holding the
  runner lock, so a session or a second `live run` answers `LIVE_SESSION_RUNNING`. It does not start while an
  order of an earlier session or `live run` may still rest or has no known result. While it works, `live status`
  shows it with its `execution_profile` and `runs` and no session.

## 15. More brokers and exchanges (planned, issue #583)

> Planned ([D-116](24_DECISIONS_AND_OPEN_QUESTIONS.md)), not built. Every venue here follows the split of
> [Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 12: a sandbox connector in vth when the venue has a test
> environment, and the live connector in the connector package. The venue facts below come from each venue's
> public documentation, read on 2026-12-06. Each venue's sandbox proof (step 1 of 14.3) checks them
> again before any code depends on them.

### 15.1 The venues and their groups

The account center ([Spec 16](16_WEB_UI.md) section 18.18) shows every venue in one of two groups.

| Group | Venue | Live connector | Sandbox connector | Region | State on 2026-12-06 |
|---|---|---|---|---|---|
| Stock brokers | DNSE | `dnse` | `dnse-sandbox` | Vietnam | built (14.1) |
| Stock brokers | SSI | `ssi` | none: no test host | Vietnam | built, live only |
| Stock brokers | Alpaca Markets | `alpaca` | `alpaca-sandbox` | United States | planned |
| Stock brokers | Interactive Brokers | `ibkr` | `ibkr-sandbox` | many markets | planned |
| Crypto exchanges | Binance | `binance` | `binance-sandbox`; also `binance-demo` ([Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 12.8) | global | built |
| Crypto exchanges | OKX | `okx` | `okx-sandbox` | global | built |
| Crypto exchanges | Bybit | `bybit` | `bybit-sandbox` | global | built, spot |
| Crypto exchanges | Bitget | `bitget` | `bitget-sandbox` | global | planned |
| Crypto exchanges | Gate.io | `gate` | `gate-sandbox` | global | planned |
| Crypto exchanges | HTX | `htx` | none: no test environment | global | planned |

Bybit spot is already built (14.1). What this section adds for Bybit is its perpetuals and margin, after the derivatives CCR (15.3).

### 15.2 Each venue

**Test environment.** The sandbox connector reaches only the hosts in the last column ([Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 12.5, rule 2).

| Venue | Test environment | How vth reaches it | Sandbox connector's only hosts |
|---|---|---|---|
| `alpaca` | Paper trading: simulated fills with virtual money, its own host and its own paper keys | REST; live is `api.alpaca.markets` | `paper-api.alpaca.markets` |
| `ibkr` | The paper account, with its own login, opened in IB Gateway or Trader Workstation on the PC | The TWS API socket on loopback: IB Gateway port 4002 or Workstation port 7497 for paper (live: 4001 and 7496) | loopback (`127.0.0.1`, `::1`), and the paper account check of 15.4 |
| `bybit` | Demo trading: virtual funds on the production system, with keys made in demo mode on the main site (built, 14.1). Bybit's separate testnet is not used | REST | `api-demo.bybit.com` |
| `bitget` | Demo trading: a demo API key, with the header `paptrading: 1` on every request | REST on the production host, a host shared by both environments, like OKX | `api.bitget.com`, only with the marker |
| `gate` | The testnet of API v4, with keys issued for the testnet | REST; live is `api.gateio.ws` | `api-testnet.gateapi.io` |
| `htx` | none published | - | no sandbox connector, like `ssi` |

**Account and credential fields.** These are the `FieldSpec` rows that `vth connectors add` asks for (section 3).
Secrets are stored encrypted (D7) and never shown again.

| Venue | Fields (`name`: `kind`) | Notes |
|---|---|---|
| `alpaca` | `api_key`: text, label "API key ID"; `api_secret`: secret | Paper keys and live keys differ, and each works only on its own host |
| `ibkr` | `host`: text, loopback only; `port`: text, digits; `client_id`: text, digits; `account_id`: text | No secret. vth never sees the IBKR user name, password or second factor: the person logs in to the gateway, which stays on the PC |
| `bybit` | `api_key`: text; `api_secret`: secret | Built (14.1) |
| `bitget` | `api_key`: text; `api_secret`: secret; `passphrase`: secret | A demo key works only with the demo marker |
| `gate` | `api_key`: text; `api_secret`: secret | Requests are signed with HMAC-SHA512 |
| `htx` | `api_key`: text, label "Access key"; `api_secret`: secret, label "Secret key" | Requests are signed with HMAC-SHA256 |

The fields of `ibkr-sandbox`, as `vth connectors show ibkr-sandbox` returns them:

```json
{"fields": [
  {"name": "host", "label": "Gateway host", "kind": "text", "required": true, "secret": false,
   "pattern": "^(127\\.0\\.0\\.1|::1)$", "help": "This PC, where IB Gateway or Trader Workstation runs.", "placeholder": "127.0.0.1"},
  {"name": "port", "label": "Gateway port", "kind": "text", "required": true, "secret": false,
   "pattern": "^[0-9]{2,5}$", "help": "4002 for IB Gateway or 7497 for Trader Workstation, logged in to the paper account.", "placeholder": "4002"},
  {"name": "client_id", "label": "Client id", "kind": "text", "required": true, "secret": false,
   "pattern": "^[0-9]{1,9}$", "help": "A number no other program uses on this gateway.", "placeholder": "17"},
  {"name": "account_id", "label": "Paper account id", "kind": "text", "required": true, "secret": false,
   "pattern": "^[A-Z0-9]{4,16}$", "help": "The paper account the gateway is logged in to.", "placeholder": ""}]}
```

**Capabilities.** Each cell is one of four values:
- **Built:** a built connector supports it today (14.1).
- **v1:** the first connector supports it, with MARKET and LIMIT orders (section 3).
- **Later:** the venue offers it; vth adds it only after the derivatives CCR (step 5 of 14.3).
- **No:** the venue does not offer it.

The four built venues are listed too, because the account center shows every venue.

| Venue | Spot or cash stocks | Perpetuals | Margin | Short |
|---|---|---|---|---|
| `dnse` | Built: Vietnamese stocks | No (VN30 futures are dated: later) | Later | Later (by selling VN30 futures) |
| `ssi` | Built: Vietnamese stocks | No (VN30 futures are dated: later) | Later | Later (by selling VN30 futures) |
| `alpaca` | v1: US stocks and ETFs | No | Later (a margin account) | Later (a margin account, easy-to-borrow stocks) |
| `ibkr` | v1: stocks and ETFs of the markets the account may trade | No (dated futures and options: later) | Later | Later |
| `binance` | Built | Later (USDT-margined) | Later | Later |
| `okx` | Built | Later (USDT-margined swaps) | Later | Later |
| `bybit` | Built | Later (USDT linear) | Later | Later |
| `bitget` | v1 | Later (USDT-margined) | Later | Later |
| `gate` | v1 | Later (USDT-settled) | Later | Later |
| `htx` | v1 | Later (USDT-margined) | Later | Later |

**Public market data.** A source follows Spec 27 sections 3 and 6c and the one format of its section 10.

| Venue | Public bars | Source in vth |
|---|---|---|
| `dnse` | Public charts, no key | Built: `dnse` (section 6b of Spec 27) |
| `ssi` | Public charts of its price board, no key | Built: `vietnam` |
| `alpaca` | Historical crypto bars without a key; stock bars need the account's keys (the free plan serves the IEX feed) | None. vth's sources send no key ([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 6c); stock data is [Q-28](24_DECISIONS_AND_OPEN_QUESTIONS.md) |
| `ibkr` | None: data comes only through a logged-in gateway with market data subscriptions | None |
| `binance` | Public klines, no key | Built: `binance` |
| `okx` | Public candles, no key | Built: `okx` |
| `bybit` | Public klines, no key | Built: `bybit` (`spot-usdt`, `perp-usdt`) |
| `bitget` | Public candles, no key (`/api/v2/spot/market/candles`, `/api/v2/mix/market/candles`) | Planned: `bitget` |
| `gate` | The public candlesticks of API v4, no key | Planned: `gate` |
| `htx` | Public klines, no key (`/market/history/kline` on `api.huobi.pro`) | Planned: `htx` |

Each new source has the markets `spot-usdt` and `perp-usdt`, serves `1m` and `1d`, and adds `.PERP` where the venue's ids do not
mark a perpetual. Its card writes its hosts, requests and what it sends into Spec 27 section 6c, with
recorded fixtures.

### 15.3 Order of work

This starts after step 2 of 14.3 has passed for the five built venues (the rule at the end of 14.3).
Every step of 14.3 applies to each new venue in turn: sandbox proof, supervised first live order, live
session, screens.

| Order | Venue | Why here |
|---|---|---|
| A | `bitget`, then `gate` (spot) | The same shape as the built crypto venues: signed REST, a sandbox the connector reaches alone, and public data, so research, paper and live trading use the venue's own prices ([D-117](24_DECISIONS_AND_OPEN_QUESTIONS.md)) |
| B | `alpaca` (stocks) | The cleanest sandbox: its own host and its own keys. It adds US sessions and a US stock profile |
| C | `ibkr` (stocks) | The broadest venue but the hardest to run: a gateway the person keeps logged in on the PC, a socket protocol, a client library ([Q-27](24_DECISIONS_AND_OPEN_QUESTIONS.md)) and no public data |
| D | `htx` (spot) | No sandbox: like `ssi`, it is proven last, with reads before orders (15.4) |
| E | Perpetuals and margin: `bybit` first, then the venues already proven | Only after the derivatives CCR (step 5 of 14.3) |

### 15.4 Safety for these venues

Rules 1 to 8 of 14.4 apply to every venue. In addition:

1. **Hosts by connector.** Each sandbox connector reaches only the hosts of 15.2. `bitget-sandbox` sends
   `paptrading: 1` on every request, and its base refuses a request without it. A live connector never
   sends a sandbox marker (C13).
2. **The IBKR paper account.** `ibkr-sandbox` connects only to loopback. It sends nothing unless the
   gateway's list of managed accounts is exactly the `account_id` the person entered, and that id has the
   form of a paper account. In practice IBKR paper ids start with `DU`; the sandbox proof confirms this
   before code depends on it. Otherwise the connector refuses with `CONNECTOR_CONFIG` before any order,
   and `ibkr` (live) refuses an id of the paper form.
3. **No sandbox: reads first.** `htx`, like `ssi`, is first run with live keys whose trading permission is
   off: account, instruments, quotes, open orders and fills. Only then does the runbook of 14.5 run, with
   the caps of rule 5 of 14.4.
4. **Keys per environment.** Alpaca, Bybit, Bitget and Gate issue separate keys for their test
   environment. A connector stores only its own environment's keys. When a venue rejects a key, `vth
   connectors doctor` reports it for that connector; the key is never tried on another host.
5. **No IBKR password in vth.** vth stores no IBKR user name, password or second factor.
6. **Derivatives wait for their CCR.** Until the CCR of step 5 of 14.3 is accepted, a connector lists spot
   or cash instruments only, and no perpetual, margin or short order is built.

### 15.5 The venue table

Built (`connectors/venues/table.py`). `venues.VENUES`, data in vth, has one row per venue, with these
fields:
- `venue`, `name`, `group` (`stock_brokers` or `crypto_exchanges`) and `region`;
- `sandbox`: the sandbox connector id, or `null`;
- `live`: the live connector id;
- `state`: `built` or `planned`;
- `capabilities`: `spot`, `perpetual`, `margin` and `short`, each `yes` (Built or v1 in 15.2), `later` or `no`;
- `market_data`: the vth source id or `null`, and `public`.

It holds all ten rows, the planned venues with `state: planned`; each venue's card sets its own row
to `built`. `vth connectors list` returns the table as an additive
`venues` array of `vt.connectors.list.v1`. The account center and the phone read it with commands they
may already call ([Spec 30](30_MOBILE_REMOTE.md) section 4.1), so no new command reaches the phone.

```json
{"venues": [
  {"venue": "alpaca", "name": "Alpaca Markets", "group": "stock_brokers", "region": "United States",
   "sandbox": "alpaca-sandbox", "live": "alpaca", "state": "planned",
   "capabilities": {"spot": "yes", "perpetual": "no", "margin": "later", "short": "later"},
   "market_data": {"source": null, "public": false}},
  {"venue": "htx", "name": "HTX", "group": "crypto_exchanges", "region": "global",
   "sandbox": null, "live": "htx", "state": "planned",
   "capabilities": {"spot": "yes", "perpetual": "later", "margin": "later", "short": "later"},
   "market_data": {"source": "htx", "public": true}}]}
```

### 15.6 What each venue's card builds

- **In vth:**
  - its row of `venues.VENUES` set to `built`, and its live id in `KNOWN_LIVE` once the live connector ships;
  - a row of the order table (14.11), reviewed on its own, before one of its connectors may order;
  - a source in `vector_trading/services/sources/<venue>.py` when the venue has public data;
  - a profile when no built profile fits (a US stock profile for `alpaca` and `ibkr`).
- **In the plugin of the sandbox connector:** `wire.py`, the base class, the connector and recorded fixtures.
- **In the connector package:** the live connector, which subclasses the same base, its fixtures and its venue notes.

### 15.7 Tests

- `tests/python/test_venue_halves.py`: every row of `venues.VENUES` has a group; its sandbox id ends with
  `-sandbox` or is `null`; its live id is in `KNOWN_LIVE`.
- `tests/cli/test_connectors.py`: the `venues` array of `connectors list`.
- Per venue:
  - the contract suite (section 9) on recorded fixtures;
  - a request aimed at the live host is refused with no socket;
  - for `ibkr-sandbox`, a fake gateway that reports another account, or two accounts, gets no order.
