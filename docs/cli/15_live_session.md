# 15. Live session: `vth live start`, `live status`, `live stop`

Sources: [Spec 33](../../specs/33_LIVE_CONNECTORS.md) sections 14.8 and 14.9; conventions in
[01_conventions.md](01_conventions.md). One bar by hand is [`vth live run`](12_live.md).

A **live session** decides every new bar of one dataset and sends the orders to one account, with no
question in between. It runs on **demo accounts only**: `binance-demo`, `binance-sandbox` and
`dnse-sandbox` ([demo_only.md](../demo_only.md)). Every other account is refused with
`LIVE_SESSION_DEMO_ONLY`, at the start and before each order. No option, setting or variable changes
this.

A session works each order of a bar by the **execution profile** that is chosen for the account or for its
strategy ([16_exec_profiles.md](16_exec_profiles.md), section 2.1 below). Without one it sends the orders as
they are.

```text
vth live start <connector>:<account> --max-order-value N [--alpha NAME --dataset ID]
               [--max-orders-per-bar N] [--poll S] [--foreground] [--orders-checked]
               [--json|--ndjson]
vth live status <connector>:<account> [--json]
vth live stop <connector>:<account> [--json]
```

You can try each `bash` block below on an empty home. The comment behind a command is its exit code and
what it prints there: without an account most of them refuse, and nothing is sent. The `text` blocks need
your keys or the network.

```bash
vth live status binance-demo:main   # exit 0: state none
```

## 1. Before the first start

**1. The account.** Add it with a demo key and sign in. The keys are read from a file that only you can
read ([11_connectors.md](11_connectors.md) section 2.1).

```text
vth connectors add binance-demo --account main --env sandbox --fields-env-file sandbox.env
vth connectors auth binance-demo:main
```

`dnse-sandbox` also asks for a one-time code: type the code at the prompt. Then set the caps of the
account. They hold for every order, also for those of a session:

```bash
vth connectors enable binance-demo:main --max-order-value 1000 --caps-currency USDT   # exit 1: CONNECTOR_CONFIG
```

**2. The dataset.** Install the plugin of its source, download it, then follow it, so that new bars
arrive:

```text
vth plugins install equitysi/binance-market-data
vth data download --id btc_1h --source binance --market spot-usdt --symbols BTCUSDT --interval 1h
```

```bash
vth data follow btc_1h   # exit 1: DATA_ERROR
```

A followed dataset grows only while `vth serve` runs. `vth data live btc_1h` in a terminal does the same
without a server ([05_data.md](05_data.md)). The session itself fetches no bars.

**3. The paper evidence.** The alpha must have run in a paper session on the same followed dataset for
at least 100 decided bars:

```bash
vth paper start --alpha steady --feed dataset:btc_1h:follow --max-order-value 1000   # exit 1: DATA_ERROR
```

The live session takes its parameters, market profile and risk settings from the newest such paper
session. An account that runs a strategy version ([Spec 40](../../specs/40_STRATEGIES.md) section 10.3)
needs the paper stage of that version instead. A version that was assigned with `--mode paper` needs none: it must
only be reproduced (`vth strategies reproduce NAME@V`), and its session sends no order. When the paper database is locked by another program or
damaged, the start says that the paper stage could not be read. No bars are missing then: try again.

**4. The execution profile, only when you want one.** Choose it for the account, or with the strategy version:

```text
vth exec profiles use binance-demo:main local/careful
vth strategies assign binance-demo:main NAME@V --execution-profile local/careful
```

The second command shows the change and does nothing; `--confirm` with its `preview_id` records it.

## 2. `vth live start`

```bash
vth live start binance-demo:main --alpha steady --dataset btc_1h --max-order-value 1000   # exit 1: LIVE_SESSION_STATE
vth live start binance-demo:main --alpha steady --dataset btc_1h   # exit 1: --max-order-value
```

| Option | Default | Meaning |
|---|---|---|
| `--max-order-value N` | required | The largest value of one order at the venue's price, above 0. A MARKET order above it is cut to what fits ([12_live.md](12_live.md) section 3). The caps of the account hold too. |
| `--alpha NAME`, `-a` | the account's strategy version | What decides. Needs `--dataset`. Refused on an account that runs a strategy version. |
| `--dataset ID`, `-d` | the version's own | Needed with `--alpha`: the dataset its paper session followed. |
| `--max-orders-per-bar N` | `50` | The most orders of one bar. |
| `--poll S` | `5` | Seconds between two looks for a new bar, more than 0 and at most 3600. |
| `--foreground` | off | The command itself is the session, until it ends. |
| `--orders-checked` | off | You looked at the venue: each order without a known result counts as settled. Only for you at a terminal (section 7). |
| `--json` | off | One JSON document: once the session runs or, with `--foreground`, when it is over. |
| `--ndjson` | off | One JSON line for each event of the command. |

**The session runs in a process of its own.** The command makes every check, writes down that the
session is wanted and starts the process. It returns with the status once the session runs, after at most
about 15 s. Then the session goes on without the command: a closed terminal, a chat that ends or a server
that stops does not end it. After a crash of its process or a restart of the PC it comes back by itself while
`vth serve` runs (section 7). One account has one session, however it was started.

When nothing follows the dataset, the command says so: `No feed keeps 'btc_1h' current. Run: vth data
follow btc_1h`. The session runs and waits for bars.

- **On paper** (`vth strategies assign ACCOUNT NAME@V --mode paper`) the session decides every bar and sends no
  order; `counts.orders` stays 0. Such a session does not count as paper evidence: `vth paper start` does.
- **After a change** of the version, the mode or the symbols the session ends at the first bar of the change with
  `LIVE_SESSION_ERROR`, and sends nothing on it. Start it again: it then runs the new one.
- The bars that exist at the start are never decided. The first decision comes with the next bar.
- A bar is decided once. It is skipped when a newer one is there already, when it is older than two
  intervals, or when an order of it was sent before.
- An order is never sent a second time.

### 2.1 With an execution profile

The profile that counts is that of the strategy's assignment, else that of the account. The session keeps its id,
version and SHA-256 for as long as it runs, and `live status` shows them in `execution_profile`. A start is refused
with the code of the profile when it cannot be followed: `EXEC_PROFILE_MISSING`, `EXEC_PROFILE_INVALID`,
`EXEC_PROFILE_ALGO`, or `EXEC_PROFILE_BAR` when no bar of the dataset closes while trading time of the profile
is left. When the choice becomes another one, the session ends at the next step of a run or the next bar with
`LIVE_SESSION_ERROR`, as for a changed version: its runs take back their open orders and nothing new is sent.
Start it again: it then runs the new one.

**One order, one run.** Each order that a bar decides is a **run** of the profile: its slices, its price, its
times and its sizes come from the file. The close of the bar is the price of the decision. Every order of a run is
a `LIMIT` order, is held to `--max-order-value` and to the caps of the account, and counts in the account's
`max_orders_per_day`. For `--max-orders-per-bar` a run counts once. An order of a run is named by the id of the
order of its bar, with `-0000`, `-0001` and so on.

**At the next bar** every run takes back its open order and reads its result before the bar is decided. So on
bars of one minute a passive order rests for at most one bar. Then the run follows the new decision:

| The new bar | The run |
|---|---|
| wants the same side | goes on: its start, slices and latest end stay. Its order is now what it has filled and what is still wanted |
| wants the other side | ends, and a new run starts for the other side |
| wants nothing of the symbol, or a rule refuses it | ends |
| does not come, or the session waits | nothing of it goes out once the newest decided bar is more than two bars old. Its clock goes on |

* **Smaller first.** A run that makes a position smaller starts at once. One that opens or enlarges a position
  starts when those of the first kind that were there at the time have ended, and its start and latest end count
  from then.
* **No new room.** The volume share counts every fill of the session on the symbol, and the largest slice every
  order it sent there on the same side in the last pace of trading time, also of runs that are over. A changed side,
  a restart or a new run changes nothing in these two limits.
* What a rule refuses is left out, and `bar.reason` names it: `rejected: BTCUSDT EXEC_RULE_SLICE`. A rest that a
  run leaves is no error; the next bar decides from the position that you have.
* Each single step of a run may take at most 300 s; how long a run works is not limited by it. An error of a
  step counts as an error of a bar does (section 7).
* On paper (`--mode paper`) nothing is sent, and `bar.schedule` shows the slices of each order.

**With `--foreground`** the command is the session: it streams what happens until the session ends, and
`Ctrl-C` or a closed terminal ends it. Such a session never comes back by itself. Use it to watch a session or
under a service manager of your own. A bot cannot use it.

**The log.** A session in a process of its own writes `<connector>.<account>.live.log` in the `connectors`
folder of the vth home, readable by you only: when it started, its bars, the bars that closed while its
process was away (section 7), and why it ended. It is at most 1 MB, with one older file beside it. The
process gets the variables that say where the vth home is, those that restrict the venues (`VT_DEMO_ONLY`)
and `VT_CONNECTORS_*`, and no other `VT_` variable of your shell.

With `--ndjson` the events are `start` and `result` with the document of section 5. With `--foreground`
there are more between them: `session` when it waits for its first bar, `bar` twice for a decided bar
(`deciding`, then its result) and `stopped`. A start that is refused gives `start` and `error`. `session`, `bar` and `stopped` hold `account`, `session`, `bar`,
`counts` and `stop`:

```json
{"event": "bar", "account": "binance-demo:main", "session": "l_0a1b2c3d", "bar": {"at": "2026-01-01T10:00:00Z", "state": "done", "reason": null}, "counts": {"decided": 1, "skipped": 0, "failed": 0, "orders": 1, "errors": 0}, "stop": null}
```

| Exit code | When |
|---|---|
| 0 | the session runs. With `--foreground`: it ended because somebody asked, with `live stop` or `Ctrl-C` |
| 1 | the start was refused. With `--foreground` also: the session ended for any other reason |

## 3. `vth live status`

Shows the session of the account from the files of this PC. It asks no venue and exits 0, also when
nothing runs; 1 when a file cannot be read.

```bash
vth live status binance-demo:main --json   # exit 0: vt.live.session.v1
```

| `state` | Meaning |
|---|---|
| `none` | The account never had a session, and nobody asked to stop one. |
| `starting` | A start checks the account and the evidence. |
| `running` | It waits for a bar or decides one. Also while a `vth live run` with an execution profile works its runs. |
| `waiting` | It is wanted but decides nothing now; `wait` says why (section 6). |
| `stopping` | A stop was asked for, and a call that is on its way finishes. |
| `stopped` | It is over; `stop` says why. |

## 4. `vth live stop`

```bash
vth live stop binance-demo:main   # exit 0: state stopped
```

Nothing more is sent from the moment the stop is on disk, also by a session that is only starting. An order that is already on its way is finished
and recorded. The command waits up to 10 s, prints the status and exits 0. When it still says `stopping`,
look again with `live status`.

A stop closes no position. A session without an execution profile cancels no order.

**A session with a profile takes back the open orders of its runs** when it ends, for a stop, a signal, a changed
choice, a long wait or an error: one cancel for each order, and no new order. Each run then ends. No cancel goes
out after a halt, after a refused demo check, after the sign-in ended, or once `live stop` has answered. When an
order can still rest after that, `stop.message` names it: look with `vth connectors orders`.

To refuse every order of the account, also those of other commands, use `vth connectors halt binance-demo:main`.
That ends the session too, and it writes nothing more to the venue, cancels included.

## 5. The keys of the answer

The three commands answer with `vt.live.session.v1` ([07_json_schemas.md](07_json_schemas.md) §4.54).

| Key | Value |
|---|---|
| `account` | `<connector>:<account>` |
| `state` | one of the states of section 3 |
| `needs_restart` | true when the process of the session is gone and nothing that runs now starts it again |
| `session` | the id of the session |
| `started_at`, `started_by`, `stopped_at` | when, and by whom: `user` or `bot:<id>` |
| `stop` | null, or `{code, message, cause}`; `cause` is the code of the error behind it |
| `alpha`, `strategy` | what decides; one of the two is null |
| `dataset`, `profile` | the followed dataset and the market profile |
| `execution_profile` | null, or `{id, version, sha256, from}`: the execution profile the session, or a `vth live run` that works its runs, goes by; `from` is `strategy` or `account` |
| `runs` | while it, or a `vth live run` with a profile, works, one item for each run that works or waits to begin: `{symbol, side, qty, filled_qty, latest_end, waits, waited_seconds}`; `[]` otherwise |
| `max_order_value`, `max_orders_per_bar` | the limits of the start |
| `evidence` | the paper evidence, in words |
| `bar` | null, or the last bar `{at, state, reason}`; a failed one also has `message`, why it failed, when vth can say it; with a profile on paper, `schedule`, the slices of each order |
| `counts` | `{decided, skipped, failed, orders, errors}` of this session |
| `checked_at` | the last look at the dataset, up to about 30 s old |
| `wanted` | whether the session is asked to run. `live start` sets it; `live stop` and an end that is not a crash clear it |
| `wait` | null, or `{reason, since, next_try, message}` while the state is `waiting` |
| `back` | `{count, last_at}`: how often the session came back after its process was gone, and when it last did |
| `at` | the time of this answer |

`waits` of a run is null, `smaller_first` (it waits for the orders that make a position smaller), `next_bar`
(the bar it was decided at is no longer the newest), or the limit of the profile that holds the next order back,
such as `size.volume_share`, `timing.pauses` or `max_order_value`.

| `bar.state` | Meaning |
|---|---|
| `deciding` | It is decided now. After a death of the process: it was cut and is not decided again. |
| `done` | Decided, and every order has an answer. |
| `skipped` | Left out; `reason` says why. |
| `failed` | An error, and no order of the bar is in doubt. `reason` is its code and `message` says why. |
| `unsettled` | An order may be at the venue without an answer. The session asks what became of it (section 6). |

## 6. When a session waits

A session that lost the venue, its sign-in or its process goes on by itself. Meanwhile it sends nothing.
`live status` shows the state `waiting` and says why; with `--json` the reason is in `wait`:

| `wait.reason` | What happened | What you do |
|---|---|---|
| `VENUE` | The venue does not answer, or answers with an amount that is no number. The account is read again after 5, 10, 20 s and so on, at most 300 s, or as long as the venue asks for, at most 900 s. | Nothing. After 24 hours without a good answer the session ends. |
| `SIGN_IN` | The sign-in ended, or the venue refused it. The venue is not asked for anything. | Run `vth connectors auth`. The session sees the new sign-in and goes on. It waits as long as it takes. |
| `SETTLING` | An order has no known result: the venue gave no answer, or the bar was cut off. The session asks the venue what became of it, by reading only. | Nothing. It takes about 100 s when the venue answers. |
| `FEED` | No bar came for three intervals, and the feed of the dataset gets no data. | The message says which: run `vth data follow`; start `vth serve`; or check the network of this PC, `vth data follow --list` shows the last error. A feed that lost the network goes on by itself. |
| `RESTART` | The process of the session is gone, after a crash or a restart of the PC. | Keep `vth serve` running: it starts the session again (section 7). The message says when no server runs, and names the command that starts the session by hand. |

- Only reads are repeated, and only before a bar is decided. **An order is never sent a second time.**
- After a wait only the newest bar is decided, and only when it is at most two intervals old. The bars before it
  are skipped, and so is a bar that closed without a sign-in.
- When an order got no answer, the rest of that bar's orders is dropped. The next bar starts from the positions
  that the account really has.
- With a profile, nothing of a run is sent or cancelled while the session waits: an open order rests at the venue
  until the session is back, and is taken back before the next bar is decided.
- A night or a weekend without bars is no wait while the dataset is followed and its source answers.
- A network that is away is one wait, however often the feed is tried again: one alert after 5 minutes, and one when it
  is back.

## 7. After a crash or a restart, and what ends a session

**`vth serve` brings a session back** when its process is gone. It looks every 5 s, and waits 15, 30, 60 and
120 s after the first, second, third and fourth crash within 60 minutes. The fifth ends the session with
`LIVE_SESSION_CRASHING`: read its log, check the orders, then start it again. A restart of the PC counts as one
crash. vth adds nothing to the start of your PC: start `vth serve` there yourself. The followed dataset needs it too.

- It is the same session: the same account, alpha, parameters and limits. Every check of a start is made again.
- An order without an answer is settled first (section 6). It is **never sent a second time**, and the rest of
  that bar's orders is dropped.
- A bar that closed meanwhile is not decided. The next one is. `counts.skipped` goes up by the number of these bars,
  and the log names them:

```text
bars 2026-12-30T19:10:00Z to 2026-12-30T19:12:00Z skipped 3 bars closed while the process of the session was away
```

- With a profile, the first bar after a crash takes back what the runs left open, reads it and decides anew. Those
  runs are over; their orders still count for the slice and the volume share. An order that is still open after its
  one cancel leaves the bar out (`an earlier order is still open`): cancel it yourself.
- `live stop` holds: a session that you stopped, that was halted or that ended for one of the reasons below
  does not come back. Neither does one with `--foreground`.
- Stopping `vth serve` leaves the sessions running.
- The process takes its variables, such as `VT_CONNECTORS_KEY`, from `vth serve`. Start the server with the ones
  that you start a session with.

**You are told** by an alert when a session waited for 5 minutes (at once for a sign-in), when it is back, and when it ended without
your asking, also after the fifth crash. Read them on the Alerts page or on a paired phone.

Each of these ends a session, and nothing starts it again by itself:

- `live stop`, `vth connectors halt`, or `Ctrl-C` in the terminal of a session with `--foreground`;
- an error it cannot classify;
- an order without an answer when the venue cannot say clearly what became of it;
- three failed bars in a row. An order that only `--max-order-value` refuses is left out and its bar is not a failed
  one. A bar counts when an order of it was refused for another reason or when it took too long, not when
  the venue could not be reached;
- 24 hours without a good answer of the venue;
- the fifth crash of its process within 60 minutes;
- a file of the session that cannot be read after a crash (`LIVE_SESSION_STATE`);
- with `--foreground`, the end of its process (`LIVE_SESSION_INTERRUPTED`).

**`LIVE_SESSION_UNSETTLED`** says that the venue's answer about an order is not clear, for example because two
equal orders are there. Nothing more is sent, and a new start ends the same way until you have looked. Compare what
`vth` sent with what the venue has:

```bash
vth connectors orders binance-demo:main   # exit 1: CONNECTOR_CONFIG
```

Then start the session with its options and `--orders-checked`. That is your word that you know what became of
these orders: vth asks no more about them, and names each one. Only a person who types the command in a terminal
can use this option. A script, a bot and a chat are refused with `BOT_FORBIDDEN`, and so is every start on
Windows, where vth cannot tell who types.

**Orders that a run by a profile left.** A session without a profile, and `vth live run` without one, do not start
while an order of such a run, of a session or of `live run`, may still trade: a MARKET order beside it could buy
more than you want. The message names the orders. Cancel an open one with `vth connectors cancel`; for one without
a known result, look at the venue and start with `--orders-checked`. An account with no such order starts as
always, without one more question to the venue. Orders of a `vth exec run` that you started by hand are not looked
at.

```bash
vth live start binance-demo:main --alpha steady --dataset btc_1h --max-order-value 1000 --orders-checked   # exit 1: BOT_FORBIDDEN
```

The code is in `error.code` when the start was refused and in `stop.code` when a session ended:

| Code | What happened | What you do |
|---|---|---|
| `LIVE_SESSION_DEMO_ONLY` | The account is not proved to be a demo account. | Use an account of one of the three demo connectors. |
| `LIVE_SESSION_RUNNING` | The account has a session. | See `live status`; stop it first to start another one. |
| `LIVE_SESSION_NO_EVIDENCE` | The paper evidence is missing or too short, or its database could not be read. | Let the paper session run until it has 100 decided bars. When it could not be read, try again. |
| `LIVE_SESSION_STATE` | The account does not exist, or it or a file of the session cannot be read. | Add the account. For a file: check the orders, move the file away, start again. |
| `LIVE_SESSION_SIGN_IN` | The account had no live sign-in at the start. | `vth connectors auth`, then start again. |
| `LIVE_SESSION_HALTED` | The account is halted. | `vth connectors resume` when you are sure, then start again. |
| `LIVE_SESSION_STOPPED` | Somebody asked for a stop. | Nothing. |
| `LIVE_SESSION_INTERRUPTED` | The process of a session with `--foreground` ended without stopping it. | Check the orders when the message names a bar, then start again. |
| `LIVE_SESSION_TIMEOUT` | The process of a start did not run the session within 15 s. As `cause` or `bar.reason`: a bar took more than 300 s. | Start again. |
| `LIVE_SESSION_CLOCK` | The clock of the PC went back, or a bar does not fit it. | Set the clock, then start again. |
| `LIVE_SESSION_FAILING` | Three bars in a row failed, or the venue gave no good answer for 24 hours; `cause` is the last code, and the message says which. | Remove the cause, then start again. |
| `LIVE_SESSION_ERROR` | An error the session does not go on after; `cause` names it, and the message says whether an order was sent. | Remove the cause; after an order also check the orders. Then start again. |

## 8. DNSE

DNSE's sandbox takes LIMIT day orders only and has no market data and no list of its instruments. A session on
`dnse-sandbox` therefore sends **LIMIT orders at the close of the bar** it decided. You set nothing for this, and
nothing turns it off or on: the connector says which orders the venue takes. `vth live run` does not do it.
With an execution profile the profile sets the price, and this rule is not used.

- **Price.** A BUY is rounded up to the tick and a SELL down. With a close of 25,040 and a tick of 100 a BUY goes out
  at 25,100 and a SELL at 25,000.
- **Limits.** The value at that price must be within `--max-order-value`, else nothing is sent for that order: 100
  shares at 25,100 are worth 2,510,000. A LIMIT order is never cut. The caps of the account hold as for every order, and so does the lot of the
  instrument.
- **An order that is not filled** stays open at the venue. Before the next bar the session cancels it, once, reads the
  orders and the account again, and decides from the position that you really have.
- **When it is still open after that**, or the cancel got no clear answer, the bar is skipped and nothing is sent.
  `live status` shows it in `bar.reason`: `an earlier order is still open`. The session does not cancel it a
  second time. Look at the order, and cancel it yourself when you want the session to go on:

```text
vth connectors orders dnse-sandbox:main --open
vth connectors cancel dnse-sandbox:main --client-order-id ID
```

A day order that nobody filled ends with the trading day, and the session goes on with the next bar after that.

The sign-in of DNSE lasts 8 hours and needs a person. When it ends, the session waits for the next one: run `vth connectors auth dnse-sandbox:main` and
type the code at the prompt. vth never stores a code and never fills one in.

## 9. Who may use them

You and your bots, without a confirmation, because no live account can be reached. A paired phone is
refused. The order audit and `vth connectors log` show the orders of a session with the actor `live`.
