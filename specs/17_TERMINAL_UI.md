# Spec 17: Terminal UI

| | |
|---|---|
| **Status** | **Superseded by [Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 5.1** ([D-72](24_DECISIONS_AND_OPEN_QUESTIONS.md); status meanings in [Spec 00](00_INDEX.md) section 3): the terminal UI is built as `apps/tui` (Rust, `ratatui` and `crossterm`), a client of the CLI outside the core workspace, started by `vth tui`. The rows below and the rest of this spec describe the first plan and are kept as a record. |
| **Milestone** | M6 |
| **Owner lane** | TUI |
| **Code** | `apps/tui/` (Rust, the `vth-tui` program, outside the core workspace; [Spec 28](28_CLI_CORE_AND_CLIENTS.md) section 5.1) |
| **Depends on** | [12 Snapshot store](12_OPTIMIZATION_AND_SNAPSHOTS.md), [15 Paper trading](15_PAPER_TRADING.md) |
| **Install** | `cargo install --path apps/tui`; without it, `vth tui` prints a hint |

---

## 1. Why it is deferred

The CLI already prints tables, and the web UI covers charts. A terminal UI only adds value for one
case: watching a paper trading session over SSH. It therefore waits until that session exists.

## 2. Scope when it is built

Two screens, switched with number keys. Built with `ratatui` (Rust). It runs in-process and reads the
snapshot store and the paper trading state database directly through their Python classes. It opens no
network port.

### 2.1 Screen 1: Runs

| Pane | Content | Source |
|---|---|---|
| Left | List of runs, filter by typing | `SnapshotStore.list_runs` |
| Right top | Selected run: metadata, overfitting block | `SnapshotStore.get_run` |
| Right bottom | Steps table with train and test columns, sortable | `SnapshotStore.list_steps` |
| Footer | Keys: `/` filter, `s` sort, `e` export, `q` quit | |

### 2.2 Screen 2: Session monitor

Read-only view of one paper trading session.

| Pane | Content | Source (`paper.sqlite3`) |
|---|---|---|
| Header | Session id, alpha, profile, mode, control state, last bar time, age of last bar | `sessions`, `control` |
| Positions | Symbol, quantity, average price, market value, unrealized PnL | latest `account` and `equity` rows |
| Risk | Drawdown against its limit, daily loss against its limit, gross exposure against its limit | `risk_state` |
| Orders | Last 20 orders with status | `orders` |
| Decisions | Latest target weights and rule codes | `decisions` |
| Events | Last 50 events | `events` |
| Footer | Keys: `p` pause, `r` resume, `S` stop (asks for confirmation, then writes the control row) | `control` |

The monitor refreshes once a second by reading the database. It never talks to the feed or the broker.

## 3. Non-goals

- No order entry.
- No charts drawn with text characters beyond a one-line sparkline of equity.
- No market scanner. That is an alpha plus `vth signal`.

## 4. Rules

- `ratatui` is used only inside `apps/tui/`, a crate outside the core workspace. The wheel does not include it.
- All data access goes through `SnapshotStore` and `StateStore`. No SQL in the UI code.
- `vth tui` prints a clear hint when the `vth-tui` program is not installed.

## 5. Acceptance checklist

- [ ] `vth tui` starts with only the snapshot store present and shows screen 1.
- [ ] With a running `vth paper` session, screen 2 updates within two seconds of a new bar.
- [ ] `S` then confirm sets the control state to `stopped`, and the session ends.
- [ ] Textual snapshot tests exist for both screens.

## 6. Tasks

`TUI-01` to `TUI-03` on the [task board](23_TASK_BOARD.md).
