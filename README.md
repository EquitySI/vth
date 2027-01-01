# Vector Trading Harness

Vector Trading Harness is a bar-based framework to research and backtest trading strategies. You
write an alpha as a Python function that returns a target weight per symbol and bar; the
`Series` and `DataFrame` API, the technical analysis operators, the simulated broker, the risk
pipeline and the metrics are Rust on the Polars crate, shipped in one Python wheel.
The command line `vth` runs every feature; the web UI, the terminal UI, the desktop app and the
mobile app are clients of it.

## Quick start

`setup.sh` needs Python 3.11 or newer and a Rust toolchain (the extension is built from source).
It creates `.venv`, installs the package in editable mode, creates `data/`, `alphas/`, `profiles/`
and `experiments/`, writes the sample panel `data/sample_panel.parquet` and runs a smoke test. It
changes nothing outside the repository unless you pass `--link-cli` or `--link-skill DIR`.

```bash
bash setup.sh
source .venv/bin/activate
```

Then, from the repository root:

```bash
vth check -a sample_momentum -d sample_panel                              # prefix test and lookback (Spec 06)
vth backtest -a sample_momentum -d sample_panel                           # text summary; the run is stored
vth optimize -a sample_momentum -d sample_panel -g 'lookback=[15,20,25]'  # grid search, train and test periods
```

`vth backtest` stores each run and reuses a stored run with identical inputs (`--rerun` runs it
again). Add `--json` to a command for one JSON document instead of text. `vth --help` lists the whole
command tree.

## Chat, examples and the web UI

```bash
vth plugins install --starter chat   # the chat harnesses whose program is on this computer
vth examples setup                   # example alphas, runs, agents and demo accounts, with their plugins
vth serve                            # the web UI on http://127.0.0.1:8000
```

The first two commands show what they install and ask once. A chat harness is the program of a coding agent,
such as Claude Code, Codex or Antigravity; vth has none of its own, and you install and sign in to the program
yourself.

The account `fake:demo` is there at once and needs no key. Like every account it sends an order only after its
sign-in and with a cap: `vth connectors auth fake:demo` and
`vth connectors enable fake:demo --max-order-value 1000 --caps-currency USDT`. The Binance demo account needs its
demo key once: `vth examples list` shows the command for it, `vth connectors add binance-demo --account demo`.

## A small alpha

An alpha is a file in `alphas/` with a function registered by `@register_alpha`. It reads the
panel and returns one weight per row; the engine turns weights into orders.

```python
# alphas/readme_trend.py
from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(name="readme_trend", description="Long while the close is above its EMA")
def readme_trend(df: DataFrame, span: int = 20) -> Series:
    above = df["close"] > ta.ts_ema(df["close"], span=span)
    return above * 1.0
```

```bash
vth alphas lint alphas/readme_trend.py
vth check -a readme_trend -d sample_panel
vth backtest -a readme_trend -d sample_panel -P span=30
```

## Market profiles

A profile holds a venue's trading rules: sessions, lot size, shorting, leverage and fees.
`vth profiles list` prints them, and `vth profiles show <id>` prints one. A YAML file in
`profiles/` adds a custom profile ([Spec 07](specs/07_MARKET_PROFILES.md)).

| Profile | Market | Currency | Short | Max leverage | Lot size |
|---|---|---|---|---|---|
| `binance_spot` | Binance spot | USDT | no | 1 | 0.00001 |

```bash
vth profiles list
vth profiles show binance_spot
```

The profiles of other markets are plugins. `vth plugins install <plugin>` puts one into the
`profiles/` folder of your home, and a command that needs a missing one names it:

| Plugin | Profile | Market |
|---|---|---|
| `equitysi/binance-perp` | `binance_perp` | Binance USDT-margined perpetual futures, shorts, leverage 3 |
| `equitysi/vn-stock-hose` | `vn_stock_hose` | Vietnam, HOSE stocks and ETFs |
| `equitysi/vn-stock-hnx` | `vn_stock_hnx` | Vietnam, HNX stocks |
| `equitysi/vn-stock-upcom` | `vn_stock_upcom` | Vietnam, UPCOM stocks |
| `equitysi/vn-futures-vn30` | `vn_futures_vn30` | Vietnam, VN30 index futures, shorts, leverage 5 |

## Specifications

The full plan, the contracts and the reading order are in [`specs/00_INDEX.md`](specs/00_INDEX.md).

## Limits and non-goals

- Bars only: no tick or order-book strategies and no sub-second latency.
- A simulator: no taxes, funding, borrow cost, margin calls or price limits are modelled.
- Futures and perpetuals trade as plain instruments, without margin or daily settlement.
- The alpha import check catches mistakes; it is not a sandbox, so run untrusted code in a container.
- One person on one machine: no multi-tenant service, user accounts or investor accounts.

## License

MIT, see [`LICENSE`](LICENSE).

---

## Clients

| Client | Start | Notes |
|---|---|---|
| Web UI | `vth ui` (or `vth serve`) | Vite + React; talks to the gateway `POST /api/v1/cli`; `cd web && npm run dev` for development |
| Desktop app | `cd apps/desktop && npm install && npm run dev` | Tauri 2 around the same UI; runs the CLI as a child process ([apps/desktop/README.md](apps/desktop/README.md)) |
| Terminal UI | `cd apps/tui && cargo install --path . && vth tui` | Rust, `ratatui`; one binary `vth-tui` |
| Mobile app | `cd apps/mobile && npm ci && npm start` | Expo (iOS and Android) as a remote for the PC ([apps/mobile/README.md](apps/mobile/README.md)) |

The web UI and the server bind `127.0.0.1` by default and run your alpha code with no login
([server access](docs/server_access.md)).

## Mobile app

The mobile app (iOS and Android) is a **remote** for the PC: it watches runs, alphas, datasets and
paper trading, controls paper trading, and chats with the agent CLIs installed on the PC. All work
stays on the PC. The app holds one revocable device token and can do only what the server-side
`mobile` scope allows. See [apps/mobile/README.md](apps/mobile/README.md).

**Start the server and pair.** `vth serve --remote` binds a private address; `--host auto` prefers
a VPN address, then the LAN address, then loopback.

```bash
vth serve --remote                      # prints a pairing code while no device is paired
vth remote pair                         # a fresh code and link for a running server
vth remote status                       # is it running, and how many devices are paired
vth remote devices                      # paired devices
vth remote revoke --all                 # revoke every active device
```

The default port with `--remote` is `8765`. Each code is single use and expires after 300 seconds
by default (`vth remote pair --ttl SECONDS`, 60 to 900). Public addresses are refused without
`--allow-public`. `--tls` serves HTTPS with a self-signed pinned certificate; without it, use a VPN
when the phone is not on a trusted network.

**A laptop, the desktop app and compute workers.** The same server serves the web UI to a laptop
paired with `vth remote pair --scope operator`, and the desktop app pairs with that code too. Other
machines can run backtests, optimizations and downloads for this one as compute workers
(`vth serve --node`, `vth nodes`, `--on WORKER`); live trading, accounts and keys stay on this
machine. See [distributed mode](docs/distributed_mode.md).

## Bots

A bot is a named agent with its own directory under `<home>/bots/<id>/`: instructions
(`AGENT.md`), skills, memory notes and files. The bot `father` is the chief of staff; a department
may have a head that manages its own bots. See [`docs/bots.md`](docs/bots.md).

```bash
vth plugins install equitysi/claude-code                                     # the harness of this bot
vth departments create research
vth bots create analyst --name "Analyst" --department research --harness claude
vth departments edit research --head analyst
vth bots memory append analyst "Reviewed VN30F trend signals"
vth bots list
vth chat send --bot analyst --new "What do the latest run metrics indicate?"
vth bots schedules daemon
```

Schedules run a stored prompt as a chat turn at set times. They fire while `vth serve`,
`vth bots schedules daemon` or `vth bots schedules run-due` holds the home's scheduler lock.
Mutations, guarded commands, refusals and scheduled runs are recorded in `<home>/bots/audit.log`.

## Development

```bash
make check                                          # Rust fmt, clippy, tests, cargo deny; ruff, mypy, pytest
pytest tests/test_readme_commands.py                # runs every vth command of this README
```

`make check` needs cargo-deny 0.20.2 (`cargo install --locked --version 0.20.2 cargo-deny`);
without it the check fails with that install command. `AGENTS.md` lists the reading order and the
review rules.
