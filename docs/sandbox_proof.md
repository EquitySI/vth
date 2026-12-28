# The sandbox proof

Step 1 of Spec 33 section 14.3 (D-110): a venue is proven against its sandbox before any
supervised live order. The proof belongs to the plugin of the connector: `tests/test_sandbox_proof.py`
in the folder of `equitysi/binance-demo`, `equitysi/okx-sandbox`, `equitysi/bybit-sandbox` and
`equitysi/dnse-sandbox`, each with one scenario for its `<venue>-sandbox` connector and a page
`docs/SANDBOX_PROOF.md` of its own. It runs offline on recorded answers in every test run of the plugin.
Only a person runs it against a sandbox. This page says what every one of them does.

`binance-demo` (Binance Demo Trading, `demo-api.binance.com`) and `dnse-lightspeed-api-v2-sandbox` (DNSE
LightSpeed, `sb-openapi.dnse.com.vn`) have no scenario. A person checks them by hand, as the end of this page
shows for [the first](#binance-demo-trading) and [the second](#dnse-lightspeed-sandbox).

## What a sandbox run does

In a temporary home, through `ConnectorService`:

1. adds an account `<venue>-sandbox:proof` with a cap of 100 USDT (DNSE: 20,000,000 VND), one
   order a day;
2. signs in, reads the account, the instruments and the quote;
3. sends **one BUY LIMIT order** that cannot fill: 20 % below the bid (DNSE: 10 %), sized about
   10 USDT (DNSE: one lot of 100 shares);
4. reads the open orders, cancels the order by `client_order_id`, reads them again;
5. repeats the same id, which must answer `duplicate: true` with no order request;
6. reads `fills_since` twice, the second time from the cursor of the first.

If a step fails after the order left, it still cancels. Ctrl+C pressed once does the same; a
second press stops the cleanup too. The temporary home, with its journals, is removed at the end,
so a halt set in your own `vth` home does not reach this run.

Every request is also checked by the test itself before it leaves: https to the venue's one
sandbox host (OKX shares its host with production, so each request must carry
`x-simulated-trading: 1`), at most one order, that order exactly the planned BUY LIMIT, and no
other write but its cancel and DNSE's two sign-in calls.

| Connector | Host the run talks to |
|---|---|
| `binance-sandbox` | `testnet.binance.vision` |
| `okx-sandbox` | `openapi.okx.com`, demo trading |
| `bybit-sandbox` | `api-demo.bybit.com` |
| `dnse-sandbox` | `sb-openapi.dnse.com.vn` |

Each request carries the sandbox API key and its signature (OKX also the passphrase; DNSE sends
`X-API-Key`, `X-Aux-Date`, `X-Signature` and `version`, and the trading token with its order and
cancel).

## The keys

Use keys made for the sandbox (Binance spot testnet, OKX demo trading, Bybit demo trading, DNSE
sandbox). The proof takes keys from these variables only, and never writes their values to disk.

| Connector | Variables |
|---|---|
| `binance-sandbox` | `VT_CONNECTORS_BINANCE_SANDBOX_API_KEY`, `VT_CONNECTORS_BINANCE_SANDBOX_API_SECRET` |
| `okx-sandbox` | `VT_CONNECTORS_OKX_SANDBOX_API_KEY`, `VT_CONNECTORS_OKX_SANDBOX_API_SECRET`, `VT_CONNECTORS_OKX_SANDBOX_PASSPHRASE` |
| `bybit-sandbox` | `VT_CONNECTORS_BYBIT_SANDBOX_API_KEY`, `VT_CONNECTORS_BYBIT_SANDBOX_API_SECRET` |
| `dnse-sandbox` | `VT_CONNECTORS_DNSE_SANDBOX_API_KEY`, `VT_CONNECTORS_DNSE_SANDBOX_API_SECRET` |

Set them in the one terminal you run the proof in, without putting a value into the shell history
(bash: `read -rs NAME && export NAME`), and close the terminal afterwards.

## Running it

In the folder of the plugin, `connector/equitysi/<plugin>` of the community repository, with `vth`
installed in the environment:

```bash
pytest -m "network and live" tests/test_sandbox_proof.py -rs -s
```

Without every variable of the venue its scenario is skipped with `no sandbox keys`. No other marker
selection runs it, and it is skipped when `CI` is set, so no automatic run reaches a sandbox. Do not add
`-n`, `-l` or `--full-trace`.

| Optional variable | Meaning | Default |
|---|---|---|
| `VT_SANDBOX_PROOF_<VENUE>_SYMBOL` | the symbol to order, `<VENUE>` upper case | `BTCUSDT`, `BTC-USDT` (OKX), `BTCUSDT`, `VGI` (DNSE) |
| `VT_SANDBOX_PROOF_DNSE_OTP_TYPE` | `email_otp` or `smart_otp` | `email_otp` |

### DNSE

- Run it in a terminal, during trading hours. The run asks for the 6-digit code at a hidden
  prompt. The [DNSE sandbox](https://developers.dnse.com.vn/docs/guide/sandbox/) simulates it: no
  email or app code arrives, and the code to type is in that guide. The code mints an 8-hour
  trading token that stays in memory. While the prompt waits, pytest may print a stack dump after
  120 s; it holds no value.
- The order must lie inside the day's price band. HOSE stocks (7 %) leave no room for a 10 %
  distance, so use a UPCoM stock (15 %). With no room the run stops with `ORDER_REJECTED` and its
  floor and ceiling, and nothing is sent. Pick another symbol; the distance is not reduced.
- The quote must be at most 5 s old, the service's own rule for a usable price. A quiet stock
  stops the run with `no usable touch ... stale`.
- By the guide a sandbox order fills by itself; it does not say that a price far from the bid
  prevents it. A cancel that comes after the fill fails with `ORDER_UNKNOWN` (`is FILLED at DNSE, not
  cancelable`, or DNSE's own refusal). That is the sandbox's normal answer: record it as it is.

## If it names an order

`AN ORDER MAY STILL BE OPEN`, or `The cancel was not confirmed`, comes with the side, quantity,
symbol, price and `client_order_id`. Look for that order in the venue's sandbox screen and cancel
it if it is there. DNSE's order carries no client id, so after a lost answer the run cannot tell
which order is its own and touches none.

## What to record

In the pull request or issue: the venue, the date, the commit, and `passed` or the failing step
with its error code and the printed request lines. For a difference from the recorded answers,
add a sanitized answer to the recorded ones of the plugin (`_<venue>/fixtures/`) and the fix in its
connector class or `wire.py`.

**Never record a key, a secret, a passphrase, a one-time code, a trading token, an account number
or an order id of the venue**: not in a fixture, a log, a screenshot, the pull request or a chat
(Spec 33 section 14.4, rule 7). Replace each with a placeholder, as the notes of each venue do.
The proof's own output leaves them out; a venue's screen or a raw request log does not.

## Binance Demo Trading

`binance-demo` is not part of the proof. A person checks it by hand, on their own terminal, with a key
made on the [Demo Trading API page](https://demo.binance.com/en/my/settings/api-management) in a `0600`
file that sets `BINANCE_API_KEY` and `BINANCE_API_SECRET`:

```bash
vth plugins install equitysi/binance-demo
export VT_DEMO_ONLY=1
vth connectors add binance-demo --account demo --env sandbox --fields-env-file sandbox.env
vth connectors auth binance-demo:demo
vth connectors doctor binance-demo:demo
vth connectors enable binance-demo:demo --max-order-value 20 --caps-currency USDT
vth connectors submit binance-demo:demo --order order.json          # the plan; nothing is sent
vth connectors submit binance-demo:demo --order order.json --live   # a simulated order
vth connectors cancel binance-demo:demo --client-order-id ID
```

`order.json` holds a BUY LIMIT about 20 % below the bid, so it rests until the cancel. Every request goes
to `https://demo-api.binance.com`. The rules of [What to record](#what-to-record) hold here too.

## DNSE LightSpeed sandbox

`dnse-lightspeed-api-v2-sandbox` is not part of the proof either. A person checks it by hand, on their own
terminal, with a key of the [DNSE sandbox](https://developers.dnse.com.vn/docs/guide/sandbox/) in a `0600` file
that sets `DNSE_API_KEY` and `DNSE_API_SECRET`:

```bash
vth plugins install kimnt93/dnse-lightspeed-api-v2
export VT_DEMO_ONLY=1
vth connectors add dnse-lightspeed-api-v2-sandbox --account demo --env sandbox --fields-env-file sandbox.env
vth connectors auth dnse-lightspeed-api-v2-sandbox:demo      # type the OTP method and the code at the prompt
vth connectors doctor dnse-lightspeed-api-v2-sandbox:demo
vth connectors enable dnse-lightspeed-api-v2-sandbox:demo --max-order-value 20000000 --caps-currency VND
vth connectors submit dnse-lightspeed-api-v2-sandbox:demo --order order.json          # the plan; nothing is sent
vth connectors submit dnse-lightspeed-api-v2-sandbox:demo --order order.json --live   # a test order
vth connectors cancel dnse-lightspeed-api-v2-sandbox:demo --client-order-id ID
```

The live connector `dnse-lightspeed-api-v2` refuses `--fields-env-file` and does not open the file. The one-time
code is never read from the file; the sandbox guide says which code to type. Every request goes to
`https://sb-openapi.dnse.com.vn`. An order there fills by itself, so a cancel may come too late, as
[DNSE](#dnse) above says. The rules of [What to record](#what-to-record) hold here too.
