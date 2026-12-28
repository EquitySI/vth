# Release Notes: Venue Connectors Are Plugins

Applies to `vector-trading` 0.1.0.

## After installing: install the plugins of your accounts

`vector-trading` ships no connector of a venue any more. Every venue connector is a plugin, the sandbox
connectors included. On the PC's own terminal, run

```bash
vth plugins install --missing
```

It reads this home, shows the plugins that your accounts, datasets, strategies and schedules use and that
are not installed, and asks once before it installs them. `--dry-run` only shows the list. Then stop and
start every `vth` process: the server (`vth serve`), the bots, the schedules and every open terminal that
runs `vth`.

| Your account is on | Its plugin |
|---|---|
| `binance-demo`, `binance-sandbox` | `equitysi/binance-demo` |
| `okx-sandbox` | `equitysi/okx-sandbox` |
| `bybit-sandbox` | `equitysi/bybit-sandbox` |
| `dnse-sandbox` | `equitysi/dnse-sandbox` |
| `binance`, `okx`, `bybit`, `dnse`, `ssi` | `equitysi/connectors` |

## If you have the live connector package

This version needs version 0.2.0 or later of `equitysi/connectors`. An installed 0.1.x stays installed and
is listed with an error that names the command:

```bash
vth plugins update equitysi/connectors
```

Every other plugin loads as before.

## Until a plugin is installed

The account stays in every list, marked as not available with the name of its plugin. An order, a cancel, a
sign-in and every read of the account end with the same message and send nothing:

```text
The connector 'dnse-sandbox' is in the plugin 'equitysi/dnse-sandbox'. Run: vth plugins install equitysi/dnse-sandbox
```

A halt works without the plugin.

## What stays

Nothing in your home is changed by the upgrade or by the install. Accounts, credentials, limits, halts,
journals and schedules stay as they are:

- an account works after the install with no new sign-in while its stored session is valid;
- a `client_order_id` that was sent before is not sent again;
- a halted account stays halted until you resume it;
- the limits of the day count the orders sent before the upgrade on the same day;
- a fill that was read before is counted once.
