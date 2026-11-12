# Spec 17: Terminal UI

| | |
|---|---|
| **Status** | Deferred. Optional. Do not start before M5 is accepted. |
| **Milestone** | M6 |
| **Owner lane** | TUI |
| **Code** | `vector_trading/tui/` |
| **Depends on** | [12 Snapshot store](12_OPTIMIZATION_AND_SNAPSHOTS.md), [15 Live](15_LIVE_AND_PAPER_TRADING.md) |
| **Install** | `pip install -e ".[tui]"` |

---

## 1. Why it is deferred

The CLI already prints tables, and the web UI covers charts. A terminal UI only adds value for one
case: watching a paper or live session over SSH. It therefore waits until that session exists.

## 2. Scope when it is built

Two screens, switched with number keys. Built with `textual`. It runs in-process and reads the
snapshot store and the live state database directly through their Python classes. It opens no
network port.

### 2.1 Screen 1: Runs

| Pane | Content | Source |
|---|---|---|
| Left | List of runs, filter by typing | `SnapshotStore.list_runs` |
| Right top | Selected run: metadata, overfitting block | `SnapshotStore.get_run` |
| Right bottom | Steps table with train and test columns, sortable | `SnapshotStore.list_steps` |
| Footer | Keys: `/` filter, `s` sort, `e` export, `q` quit | |

### 2.2 Screen 2: Session monitor

Read-only view of one live or paper session.

| Pane | Content | Source (`live.sqlite3`) |
|---|---|---|
| Header | Session id, alpha, profile, mode, control state, last bar time, age of last bar | `sessions`, `control` |
| Positions | Symbol, quantity, sellable quantity, average price, market value, unrealized PnL | latest `equity` and broker snapshot rows |
| Risk | Drawdown against its limit, daily loss against its limit, gross exposure against its limit | `risk_state` |
| Orders | Last 20 orders with status | `orders` |
| Decisions | Latest target weights and rule codes | `decisions` |
| Events | Last 50 events | `events` |
| Footer | Keys: `p` pause, `r` resume, `K` kill (asks for confirmation, then writes the control row) | `control` |

The monitor refreshes once a second by reading the database. It never talks to the broker.

## 3. Non-goals

- No order entry.
- No charts drawn with text characters beyond a one-line sparkline of equity.
- No market scanner. That is an alpha plus `pbt signal`.

## 4. Rules

- The package imports `textual` only inside `vector_trading/tui/`. The core install does not need it.
- All data access goes through `SnapshotStore` and `StateStore`. No SQL in the UI code.
- `pbt tui` prints a clear install hint when the extra is missing.

## 5. Acceptance checklist

- [ ] `pbt tui` starts with only the snapshot store present and shows screen 1.
- [ ] With a running `pbt paper` session, screen 2 updates within two seconds of a new bar.
- [ ] `K` then confirm sets the control state to `killed`, and the session stops.
- [ ] Textual snapshot tests exist for both screens.

## 6. Tasks

`TUI-01` to `TUI-03` on the [task board](23_TASK_BOARD.md).
