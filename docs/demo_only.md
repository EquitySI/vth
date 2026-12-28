# Demo-only mode

`VT_DEMO_ONLY=1` makes `vth` talk only to these demo endpoints, and refuse everything else before a
connection opens:

| Connector | Host | Plugin |
|---|---|---|
| `binance-demo` | `demo-api.binance.com` (Binance Demo Trading, spot) | `equitysi/binance-demo` |
| `binance-sandbox` | `testnet.binance.vision` (the Binance spot testnet) | `equitysi/binance-demo` |
| `dnse-sandbox` | `sb-openapi.dnse.com.vn` (the [DNSE sandbox](https://developers.dnse.com.vn/docs/guide/sandbox/)); its WebSocket host is `ws-sb-openapi.dnse.com.vn` | `equitysi/dnse-sandbox` |
| `dnse-lightspeed-api-v2-sandbox` | the same two hosts | `kimnt93.dnse-lightspeed-api-v2` |

Each connector is served by the plugin of its row, or by nobody. The Docker image and the desktop app
include the first two plugins; elsewhere install them, for example with
`vth plugins install equitysi/dnse-sandbox`.

The WebSocket host is for the events of an account ([Spec 33](../specs/33_LIVE_CONNECTORS.md) section 14.12). `vth`
opens one only for an account you added, and only when its connector offers a stream. The address is checked before every connection: `wss`, port 443, that exact host. A WebSocket
to any other host is refused.

Binance Demo Trading and the Spot Testnet are separate systems with separate keys. A key made on the
[Demo Trading API page](https://demo.binance.com/en/my/settings/api-management) works only with
`binance-demo`, and a key made at [testnet.binance.vision](https://testnet.binance.vision) only with
`binance-sandbox`; the wrong one fails to sign in with `-2015`.

The list is fixed in the code (`vector_trading/connectors/demo_guard.py`). No setting, account
field or environment variable adds a host to it; the variable only turns the mode on. Spec 33
section 14.7 is the full rule.

## Turn it on

```bash
export VT_DEMO_ONLY=1
vth config show            # demo_only  True
vth config show --json     # "demo_only": true
```

Unset, empty, `0`, `false`, `no` and `off` leave the mode off, which is the default and changes
nothing. Any other value turns it on, so a typo never leaves it off by mistake. A
[live session](cli/15_live_session.md) runs on the connectors above only, with or without it. The variable is
read when a command, the server or a live session starts: set it before you start them.

## What it refuses

Every refusal is `CONNECTOR_HALTED` (exit code 1, HTTP 422 from the API) with
`details.reason = "demo_only"` and `details.guard = "demo_endpoint"`. Nothing is sent.

- **Any account that is not one of the connectors above**, in `SANDBOX`: a `LIVE` account, the
  other sandboxes (`okx-sandbox`, `bybit-sandbox`) and the `fake` connectors. Orders, cancels, sign-in
  and every read are refused.
- **Any other URL**, even for those connectors: `http://`, a port other than 443, a user name in
  the URL, a trailing dot, an IP address, `localhost`, a longer or look-alike name, and a redirect to
  another host.
- **A connector class that is not the one of the plugin in the table**, proved by its install.
  `VT_CONNECTORS` cannot name a class with an id of the table at all: that is `CONNECTOR_CONFIG`.
- **`vth connectors add` of a `LIVE` account** (`CONNECTOR_CONFIG`, field `environment`) or of
  another connector (field `connector`).
- **`vth connectors enable ... --live`** on a `LIVE` account.

`vth connectors submit`, `vth live run --live`, `vth exec run --live` and the API's order route all
send through the same checks. A dry run on a refused account answers `would_submit: false` with the
check `demo_endpoint` false, and builds no connector.

With the mode on or off, `vth` first asks whether the connector may order at all
([Connectors, section 4.1](cli/11_connectors.md#41-who-may-order)). A connector that only reads is refused
there, with `details.reason = "orders_refused"` and `details.guard = "order_right"`.

## Example

```bash
VT_DEMO_ONLY=1 vth connectors submit binance:main --order order.json --live --json
# exit 1: {"error": {"code": "CONNECTOR_HALTED", "details": {"reason": "demo_only",
#          "guard": "demo_endpoint"}, ...}}
```

The order audit (`vth connectors log binance:main`) shows the refusal as `refused`.

## Not covered

`vth connectors test CONNECTOR`, which checks a set of credentials on a connector built outside the
connector service, does not read the mode. Run it only with sandbox keys.
