# Spec 43: Logic Proof: Rules That Are Proved, Tested and Gated

| | |
|---|---|
| **Status** | Ready, built: the gate, the execution plan rules and the check of an execution package (PROOF-00a), the market data append rule (PROOF-00h), the execution run rules (PROOF-00e, PROOF-00o, PROOF-00p), the rules of an agent's orders and its scheduled turns (FINAL-54, FINAL-58, FINAL-59, FINAL-60), the rules of who may order (FINAL-5501), the rules of settling an order without an answer (FINAL-5702), the rule of a fill's id (FINAL-61), the rules of a live session that waits (FINAL-5703, FINAL-5704) and of its LIMIT orders (FINAL-5708), the money rules of the simulator (PROOF-00d), the limits of a live account and the send of an order (PROOF-00b, PROOF-00c), the checks of a connector package and of a profile package (PROOF-00f, PROOF-00g), the rules of a home whose connectors became plugins (FINAL-5506), the rules of a venue that lacks an order type, a time in force or market data (FINAL-7301), the rules of the period of a read (FINAL-7505), the rules of a slot on paper or live (FINAL-64), the rules of a chat harness and the check of its package (FINAL-7602), the rule of a kind that a vth does not know (FINAL-7603), the rules of the file of an execution profile and its versions (FINAL-7610), the rules of a run by an execution profile and of a step of an algorithm (FINAL-7611), the rules of a whole run by one (FINAL-7612), the rules of what an update asks for in addition (FINAL-7623) |
| **Code** | `logic.json`, `crates/vt-core/logic.json`, `crates/vt-core/tests/logic_*.rs`, `proofs/lean/`, `proofs/tla/`, `tests/logic/`, `vector_trading/extensions/logic/`, `scripts/logic_changed.py` |
| **Related** | [08 The Simulated Account and the Reconciler](08_SIMULATED_ACCOUNT_AND_RECONCILER.md) sections 3 and 4, [09 Risk Controls and the Weight Pipeline](09_RISK_AND_WEIGHT_PIPELINE.md) section 3, [35 Execution model](35_EXECUTION_MODEL.md) sections 4, 6 to 8 and 10 to 12, [41 Extension interfaces](41_EXTENSION_INTERFACES.md) section 2.2, [33 Live connectors](33_LIVE_CONNECTORS.md) decision D8 and sections 5.6 and 5.8, [20 Testing and quality](20_TESTING_AND_QUALITY.md) |

---

## 1. Purpose

A test that somebody thought of checks one case. Where a wrong result loses money or repeats an order,
that is not enough: such logic has **rules**, each with an ID, and each rule is checked in ways that
look for the case nobody thought of.

| Check | What it shows | Where |
|---|---|---|
| Property test | the real code keeps the rule on many drawn cases: 1,000 in `pytest`, 100,000 in the gate | `tests/logic/test_*_rules.py` |
| Lean 4 proof | a model of the code keeps the rule for **every** input | `proofs/lean/Exec/`, `Caps/`, `Limit/` |
| Shared cases | the model and the real code give the same answer to 200,000 fresh cases, so the proof is about this code | `tests/logic/exec_cases.py`, `exec_adapter.py`, `caps_cases.py`, `limit_cases.py`, `proofs/lean/Main.lean` |
| Saved answers | 500 cases of each kind with the answers of the proved model, compared with the code in every `pytest` run, without Lean | `tests/logic/saved/exec.jsonl`, `caps.jsonl`, `run_cap.jsonl`, `tight.jsonl`, `limit.jsonl` |
| TLA+ model | a model of the run keeps the rule in **every** order of its steps, crashes, refusals and reruns, in a small and a larger world | `proofs/tla/Exec.tla`, `ExecRules.tla`; `LiveSession.tla`; `LiveComeback.tla`; `LiveLimit.tla`; `Send.tla`; `ExecProfile.tla` |
| Recorded runs | the model accepts what the real code did, 49 runs of the execution runtime, 37 of the live session, 31 of its comeback, 32 of its LIMIT orders, 99 of a run by an execution profile and 40 of the send of an order, whose processes are really killed, and refuses each damaged copy, so the model is about this code | `tests/logic/exec_record.py`, `proofs/tla/ExecRun.tla`; `tests/logic/live_world.py`, `proofs/tla/LiveSessionRun.tla`; `tests/logic/comeback_world.py`, `proofs/tla/LiveComebackRun.tla`; `tests/logic/resting_world.py`, `proofs/tla/LiveLimitRun.tla`; `tests/logic/send_record.py`, `proofs/tla/SendRun.tla`; `tests/logic/profile_world.py`, `proofs/tla/ExecProfileRun.tla` |
| Saved runs | these runs, compared with the code in every `pytest` run, without a TLA+ checker | `tests/logic/saved/exec_run/`, `live_session/`, `live_comeback/`, `live_limit/`, `send/`, `exec_profile_run/` |
| Property test in Rust | the same for the money rules of the core, over the numbers of one file | `crates/vt-core/tests/logic_*.rs`, `vector_trading/extensions/logic/ranges.json` |
| Planted faults | a deliberate mistake in the code is noticed, at least one per rule that holds | `faults` in both manifests |

`logic.json` is the manifest of the Python code, and `crates/vt-core/logic.json` that of the Rust core:
every rule word for word with its source, an allowed and a refused case, its tests and its proof, and
the files it covers. A rule about floats and files, such as `DATA-R1`,
has property tests and planted faults but no Lean proof.

## 2. What the proofs cover

- The model counts a quantity and a price in whole units of the smallest decimal place of the case, a
  notional in units of both, and a time in whole seconds; for the limits of section 3.12 in milliseconds. The rules
  of section 3.22 are worked out in exact fractions, so no digit is lost there.
- The code calculates with `Decimal`, whose context keeps 28 digits. A result of the proof holds for the
  code while a quantity and a price have at most 12 decimal places and a quantity times a price has at
  most 28 digits. The shared cases stay in that range. Outside it nothing is claimed. The limits of section
  3.12 are worked out with 60 digits, and a result that would have to be rounded there is refused.
- A Lean statement names the input and the answer in its own words (`Exec/Spec.lean`, `Caps/Spec.lean`,
  `Limit/Spec.lean`, `Profile/Spec.lean`),
  never through a helper of the model (`Exec/Model.lean`, `Caps/Model.lean`, `Limit/Model.lean`, `Profile/Model.lean`): a mistake there would
  change the promise together with the model.
- Not covered by the Lean proofs: whether a venue fills an order, the journal and the run after the
  plan row (section 3.2), and constraints that change between the plan and a decision.

## 3. The rules

Every rule holds. Section 3.7 says what happens to one that the code breaks.

### 3.1 The execution plan

| ID | Rule |
|---|---|
| `EXE-R3` | A sent child is the plan's next unsent slice (index, qty, price rule, planned price), and a LIMIT price is never worse than the parent limit. Anything else is `EXEC_PLUGIN` before the submit |
| `EXE-R4` | A parent whose qty is off the step is refused with `EXEC_PARAM` before the plan row, whatever the algorithm. An accepted plan sums to qty exactly, is indexed 0..n−1, falls due in [start, end) and has every slice > 0 |
| `EXE-R5` | `EXEC_SLICE_TOO_SMALL` names the largest workable n |
| `EXE-R6` | EXE-R4 for every parent a built-in algorithm plans. `standard_slices` gives `floor_to_step(qty/n)` per slice with the remainder on the last |
| `EXE-R7` | EXE-R5 when the walk down from the bound takes at most 1,024 steps |
| `EXE-R8` | EXE-R7 when `min_qty` is above 0 |

EXE-R4, EXE-R5 and EXE-R7 were known broken until #1140. The case that broke each one is now a fixed
case of its test:

- **EXE-R4:** qty 1.05 at step 0.1 through an installed algorithm that never looks at the step is
  refused, not planned as 0.5 + 0.55.
- **EXE-R5:** qty 30,000, step 1, `min_qty` 1.5 over 20,000 slices names 15,000.
- **EXE-R7:** qty 2, step 1, `min_qty` 0 over 3 slices names 2: a slice is always one step at least.

### 3.2 The execution run

| ID | Rule |
|---|---|
| `EXE-R1` | The plan row is on disk before any child is sent. A rerun with the same hash sends each child under its same id `<parent>-<index:04d>`, and a sent child answers `duplicate: true`. A different hash or a torn plan line is `EXEC_PARENT_CONFLICT` with 0 sends |
| `EXE-R9` | EXE-R1 for the built-in algorithms whose child price the plan fixes (`market`, `limit`, `twap`, `vwap`) |
| `EXE-R2` | DONE, EXPIRED and STOPPED are never left. After `CONNECTOR_HALTED` the parent makes 0 venue writes, cancels included. A venue error stops it with no retry. A cap refusal skips one slice and never rolls its qty forward |
| `EXE-R10` | At the moment a child is handed to the connector service, the clock is before the window end. From the window end on, the parent sends no order; it only cancels its own open children and reconciles. |
| `EXE-R11` | Whatever attempt reports it, filled quantity is the sum of the fills of all children of the parent, and a run that ends after the window with no halt or venue error leaves none of them resting. |

EXE-R1 was known broken until #1201 for an algorithm that prices from the market: `best-bid-ask`
priced a child again on a rerun, the sent child got `ORDER_DUPLICATE`, and the children after it were
never sent. Now the priced child is in the journal before it is handed over, and a rerun repeats it.
EXE-R9 is the same rule for the prices that the plan fixes; its tests also hold for `best-bid-ask` that
nothing is sent before the plan row, and nothing twice. The cases of #1201 are tests of their own, and
the runtime is really killed after every journal row and every send, for each of these algorithms.
`twap`, `vwap` and `best-bid-ask` are in plugins now (section 3.2.2): here the test algorithms of
`tests/exec_algos.py` run under these names, on the helpers that the core kept.

**The world.** `tests/logic/exec_world.py` runs the real `ExecutionRuntime` with a real journal
file. The connector service, the market source, the algorithm and the sleeper are ports that work,
fail, refuse, hang until somebody cancels the call, or see the process die before or after them. A
journal row can be cut in the middle, be taken by the disk in two parts, take its time, or find the
disk full. Between and during the calls an order fills, the account is halted or resumed, or the
window ends.

**The model.** One action of `proofs/tla/Exec.tla` is one journal row or one call of a port, so the
process can die between any two. The small world has 2 slices and 2 bad things (a death, a refusal, an
error, a halt), the larger one 3 and 3. Each protection of the code is a switch; the gate turns one
off per rule and expects the rule to break.

What the rules mean here:

- EXE-R2 holds **per attempt**, as Spec 35 section 6 words it: a rerun is a new attempt and begins at
  `PLANNED`.
- `ORDER_UNKNOWN` as the answer to a **cancel** is no venue error when no such order rests, as after a
  fill a moment before: the run goes on. When the venue still lists the order at the end, it is one,
  and the run ends `STOPPED`.
- A rerun cannot send what is missing when the window is over, when a line of the journal is torn, or
  when nobody knows whether an order reached the venue (`ORDER_UNKNOWN` for that id for ever). After
  a cap refusal, or when the algorithm finishes early, the attempt first waits for its own orders.
- EXE-R10 is about the hand-over: the runtime reads the clock after its last wait, directly before
  `ConnectorService.submit`. The time inside the connector service after the hand-over is outside the
  rule, so an order handed over a second before the end can reach the venue after it. A child held
  back is `not_sent`, and the run ends as any other whose window is over. The row of the priced child is
  written before that reading, so the time of the disk is not outside the rule. "Its own open children"
  are those of the parent, whichever attempt sent them.
- EXE-R11 counts what the venue says at the report's reads. When they fail after a stop, nobody knows
  the sum, and the report says so in `errors` (Spec 35 section 10). A run ends when its last decision
  falls: an algorithm that refuses a second before the window end stops the run, and its children rest
  until a rerun after the window cancels them. After a halt they are listed, not cancelled.

What no rule covers:

| Case | Issue |
|---|---|
| A journal from before the row of the priced child: a rerun of `best-bid-ask` stops with `ORDER_DUPLICATE` when the touch has moved, and sends nothing twice. A test holds it to that | none |
| An algorithm's exception, or a read that fails while a run takes up or ends its children: the command ends with the error and no report, and a rerun goes on | none |
| A dry run: it reports a plan and reads no fills | none |
| An order that reaches the venue after the end of the window because the connector service, to which it was handed before the end, took its time | none |
| Two processes that run the same parent at the same time, and a journal that somebody edits, moves or loses with the disk | none |

The proof relies on the connector service handing an order id to the connector once. A test compares
the scripted service with the real one.

### 3.2.1 Which algorithm runs

| ID | Rule |
|---|---|
| `EXE-R20` | A broken package stops only a run of a name it claims. |
| `EXE-R21` | A name that two packages declare runs from neither. |
| `EXE-R22` | A run of `market` or `limit` loads no package. |
| `EXE-R12` | `twap`, `vwap` and `best-bid-ask` run from the core while it has them, else only from their official package. |
| `EXE-R13` | An algorithm with `needs_touch` sends no child without a usable touch that is young enough. |
| `EXE-R14` | A plan with a touch price rule is accepted only from an algorithm with `needs_touch`. |
| `EXE-R15` | The five built-ins plan and decide as before this change. |
| `EXE-R16` | 1,000 random orders per algorithm give the same plan and the same child orders from the core class (base commit) and the released plugin (head). |
| `EXE-R17` | A run of a moved name without its plugin sends nothing and plans nothing. |
| `EXE-R18` | A run that the core's algorithm began is finished by the plugin with each child sent once. |
| `EXE-R19` | `market` and `limit` send one child with the whole quantity; `limit` never at a price worse than the limit. |

These rules are property tests on the real discovery and the real runtime
(`tests/logic/test_exec_plugin_rules.py`, `tests/logic/test_exec_builtin_rules.py`). A case installs up to
five packages, healthy or broken in one of three ways, in any order, and runs one name through a journal on
disk; the venue counts the orders. Each case is a whole run, so the full gate draws 4,000 cases of a rule.

- A **package** is one installed distribution. When one of its entry points fails, the package is broken:
  it claims the names of its entry points and every algorithm name that it got to declare, and none of its
  algorithms runs.
- "Stops only a run of a name it claims" is about names that a healthy package has. A name that nobody has
  is `EXEC_PLUGIN` while a package is broken, because the broken one may be the one that was meant, and
  `EXEC_PARAM` otherwise. For a name of an official package, only that package can have been meant: beside
  any other broken package the name is still `EXEC_PARAM`, with the command that installs it.
- EXE-R12: a package of another owner that declares `twap` is refused and claims nothing against
  `equitysi.twap`. "Official" compares the name of the distribution, as pip compares two names. It does
  not prove who made the package; the install does that ([Spec 37](37_PLUGIN_PACKAGES.md)).
- EXE-R13: "young enough" is measured at the reading of the clock that the decision belongs to.
- EXE-R15 compares a run with answers that the code of commit `2e1e7605` gave, before the first change:
  the plan, each decision, both reports, what was handed to the connector service and the journal with its
  plan hash. The file is never made again to get a pass. For `market` and `limit` the core answers. For
  `twap`, `vwap` and `best-bid-ask` the test algorithms answer, so the rule holds the helpers of the core
  to the old answers; EXE-R16 holds the plugins to them.
- Not covered: a package whose code hangs, ends the process or changes the core from inside. It runs in the
  process of the command, and `lint_algo` is a review gate, not a wall (Spec 35 section 12).

### 3.2.2 The algorithms that moved to plugins

EXE-R16 to EXE-R19 are tests of `tests/python/test_exec_moved_algos.py`, on the real runtime, discovery and
journal. CI installs no plugin: there a test algorithm of `tests/exec_algos.py` stands in for each one.

- EXE-R16 was shown with the real plugins, by hand, when the algorithms left the core:
  `python scripts/compare_algos.py twap --count 1000 --seed 5517`, once where the core had the class and
  once with the plugin installed, wrote two files that are equal byte for byte; the same for `vwap` and
  `best-bid-ask`. A line has the plan, its hash, every decision, every order, every cancel and the journal.
  In CI the same comparison runs between a test algorithm in the core and the same one installed as the
  package. Run the command again before a plugin release that must not change an order.
- EXE-R17 is a table: three names, a dry run and a live run, with no package, with a healthy or broken one
  of another name, and with a broken or foreign one that claims the name.
- EXE-R18 stops a run after each child, before and after the journal has it, and lets the package go on. It
  compares every order at the venue with those of a run that nobody stopped. The service of the test
  refuses to send an id twice, as the real one does.
- EXE-R19 draws orders for `market` and `limit` and works out by itself which of them can be sent.

### 3.2.3 What a venue does not have

| ID | Rule |
|---|---|
| `EXE-R23` | A LIMIT child keeps its time in force when the venue has it. GTC or IOC that the venue lacks becomes DAY when the venue has DAY. Anything else is not sent. |
| `EXE-R24` | A replaced child that is still open is cancelled before the next slice and at the window end. The sum handed over, over all attempts, is at most the order's quantity. |
| `EXE-R25` | A plan with a MARKET slice on a venue without MARKET ends before the plan row. `market` with a price runs there as `limit`, and only there. |
| `EXE-R26` | Only a reported gap of a sandbox is "no touch". A failed read of the touch stops the run. |

They are tests of `tests/logic/test_exec_venue_rules.py` on the real runtime. EXE-R23, EXE-R25 and EXE-R26 are
tables: every set of times in force that a venue can declare, every algorithm with and without a price on both
kinds of venue, and every mix of an environment, a gap and an error, each in a dry run and a live one.
EXE-R26 also runs on the real connector service and market source. EXE-R24 draws stories: orders that fill in
part at any call, cancels that come late, fail or are lost, halts, refusals of the caps, crashes and up to
three reruns.

- A **replaced** child is a DAY order in place of the GTC or IOC that the algorithm asked for.
- EXE-R24: when the venue still lists a replaced child after its cancel, or the account was halted, the next
  slice is not sent and the run is `STOPPED`. "The next slice" is the next one that goes out: a rerun may send
  a slice that the caps refused before while a later one is open, and then it cancels that one first.
- EXE-R24: a run that is `STOPPED` cancels nothing (Spec 35 section 6), so there a replaced child may rest until
  a rerun.
- Not covered: a MARKET child on a venue that has MARKET but not its DAY. It goes out as before.

### 3.3 The market data append and the period of a read

| ID | Rule |
|---|---|
| `DATA-R1` | `append_bars` upserts on (symbol, datetime), so the same batch twice writes once. It writes only bars with end ≤ now, and never before that symbol's first bar. It returns the number of rows that are new or changed; a row identical to the stored one is not counted |
| `DATA-R2` | A start or an end without an offset is UTC. The time zone of the computer never changes which bars are read |
| `DATA-R3` | An end that is only a date keeps every bar stamped up to and including 00:00:00 UTC of the next day, and no later one |
| `DATA-R4` | A bound with an offset is that instant; the bar stamped exactly there is kept |
| `DATA-R5` | A stored run is given back only for a request whose end is the same instant, and no stored row changes |

The test of DATA-R1 writes real datasets and works out each bar on its own: the last update that may be written,
else the stored bar. It sends a batch, the same batch again, another batch, and the first one
backwards, with `now` exactly at a bar's end and one second beside it. A symbol that is new in the
dataset starts at the first bar of the dataset. The number `append_bars` returns is compared with the
rows that differ from the stored ones. Not covered: what a source sends, a price of 0 or less, and two
writers at a time.

The tests of DATA-R2 to DATA-R4 (`tests/logic/test_period_rules.py`) set the time zone of the process to
UTC, Asia/Ho_Chi_Minh or America/New_York and read one dataset, with bars at midnight, at 07:45 UTC, on each hour
and a second around each midnight, through `load_panel`, `read_frame` and the cut of `data query`. They
work out in whole nanoseconds which bars are due. The test of DATA-R5 stores a run for each of many ends,
under the text an earlier version put into the key, and asks with a drawn end for a stored run: only one
whose end was written `...Z` at the same instant is given back. Not covered: a system without
`time.tzset` (Windows), where these tests skip, and a fraction of a second finer than a microsecond.

### 3.4 An agent's orders

| ID | Rule |
|---|---|
| `AGT-R1` | An agent's order or cancel reaches a venue only if the stored account is proved to be a demo account when the scope decides and again when the write leaves, with `VT_DEMO_ONLY` on, off or unset |
| `AGT-R2` | For an account that is not proved to be a demo account the scope's answer to `connectors submit`, `connectors cancel`, `connectors halt`, `live run` and `exec run`, and to `connectors orders`, `connectors fills`, `connectors positions`, `connectors account` and `connectors log`, is the one without the demo rule, for every caller and origin; an answer that differs lets the command run on the demo account it names and on no other, or prints the help of one of the first five, which opens no account. A line that names the account twice keeps the earlier answer too. The instructions of a bot offer trading only while a proved demo account with a cap is stored |
| `AGT-R3` | A scheduled turn in which an order command was refused or failed raises exactly one alert, whatever the number of commands, and its run is not `ok`. A turn without one raises none and keeps its status. A line that asks for the help of an order command is no order command |
| `AGT-R4` | A scheduled turn that began is never started again. A run starts a second or third child only after one that ended with `BOT_BUSY`, wrote nothing but the name of its command and that error, and stored no message in a chat session of the schedule; any doubt means no second start, and a run has at most 3 starts and one record |
| `AGT-R5` | One due time of a schedule gives at most one turn, also when vth stops, or a busy lock or another error meets any step of the scheduler: a turn is handed over only after its due time was moved on. After a tick, when no turn runs, the claim of the bot and its slot are free. A due time that gets no turn in the end raises exactly one alert, one that gets its turn at a later tick raises none, and a stop in between raises at most one |

The states of AGT-R1, AGT-R3, AGT-R4 and AGT-R5 are few, so their tests run every one: each way an account
stops being a demo account, before the call and during each request of it; each kind of line, exit and stored
message a child can leave, as the first, second and third start of a run; and a busy lock, an error and a stop
at each step of the scheduler, with each answer of its pool. The command lines of AGT-R2 are drawn, and
the command's own parser says what each of them would do. Not covered: a venue's own behaviour, a change
while the write is on its way, and a change between the scope's check and a read.

### 3.5 A used-up limit of DNSE

`DNS-R1` to `DNS-R3` were rules of the DNSE connector. It is a plugin
([Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 13), so core holds neither the code nor the rules.

### 3.6 Who may order

| ID | Rule |
|---|---|
| `ORD-R1` | Submit reaches a venue only for an id of the table. |
| `ORD-R2` | Cancel reaches a venue only for an id of the table. |
| `ORD-R3` | Enable succeeds only for an id of the table. |
| `ORD-R4` | An id with the right "demo" also passes `require_demo_endpoint`, with `VT_DEMO_ONLY` on and off. |
| `ORD-R5` | An id with the right "after enable" sends an order only while `live_enabled` is true and the order value is at most `max_order_value`. |
| `ORD-R6` | Only the package of the row serves an id of the table, proved by its install. |
| `ORD-R7` | With the right "never" the client sends GET only, to the hosts of the manifest. |
| `ORD-R8` | With the rights "demo" and "after enable" every request goes to a host of the row or the class, over https, port 443, and no redirect is followed. |
| `ORD-R9` | The right is checked again right before the send. |
| `ORD-R10` | `supports_orders` can only take a right away. |
| `ORD-R11` | A plugin that cannot be loaded or proved changes nothing for the others. |

The table is the one of [Spec 33](33_LIVE_CONNECTORS.md) section 14.11. The table and the callers are
finite, so every pair runs; account documents, URLs, order values, installs and sets of plugins are
drawn. A finite table needs no Lean proof. An install does not carry its manifest, so ORD-R7 reads the
hosts that the class declares, which the checker compares with the manifest. Not covered: a venue's own
behaviour, and a change while the write is on its way.

### 3.7 A known broken rule

A rule that the code is known to break keeps its text and is **known broken**. Its bug is in the
model too, where the rule has one: Lean refutes the rule with the case that breaks it, and the TLA+
checker finds the story that does.
`known_broken` in `logic.json` holds the link of the open issue. An ordinary `pytest` run skips the
rule's test and prints the link; the gate runs the test and expects it to fail. Because one failure
says nothing about the rest, a second rule states the same for every case in which the bug plays no
part, as EXE-R9 did for EXE-R1, EXE-R6 for EXE-R4, and EXE-R8 for EXE-R5 and EXE-R7.

Whoever fixes the bug changes the model with the code, proves the rule in place of its refutation,
removes both marks (`known_broken` in `logic.json` and on the test) and runs `make logic-save`. Until
then the saved answers or runs fail, on purpose. Cases marked `xfail` lose their marks with the fix too.

### 3.8 What became of an order without an answer

| ID | Rule |
|---|---|
| `LIV-R11` | `not_at_venue` needs two answers "no such order", the first at least 90 s after the send journal line and the second at least 10 s after the first. An error is not an answer. |
| `LIV-R12` | Settling sends GET requests only. |

The code is that of [Spec 33](33_LIVE_CONNECTORS.md) sections 5.3 and 14.9; the tests are in
`tests/logic/test_live_settle_rules.py`. LIV-R11 runs drawn stories: orders of any age, answers and errors
in any order, reads that take time, and a clock that jumps ahead or back, over up to three calls. The
time that really passed is kept beside the clock, and the 10 s must hold for both. LIV-R12 runs the real
service and the a connector of a made-up venue over its mock, with every request
recorded: each kind of wrong answer, for an order that is there and one that is not. How a connector finds
an order at a venue that keeps no client id is the matter of its plugin. Not covered: a real venue, and
whether 90 s are enough for one.

### 3.9 A fill, the id of its order and its day

| ID | Rule |
|---|---|
| `LIV-R24` | A fill is booked once, whatever id its order is read under: the core's or the venue's, in the process that sent it or a new one, in any order of the reads, on pages that repeat or turn round their rows. |

The code is that of [Spec 33](33_LIVE_CONNECTORS.md) sections 5.3 and 5.7; the test is in
`tests/logic/test_fill_id_rules.py`. It runs the real connectors of Binance, OKX and Bybit and the real
fill journal over drawn stories: up to three orders with ids of 36, 37 and 38 characters or of another
program, up to four fills, and up to four reads. Each read is by the same process or a new one, which was
told the orders of this home or was not, from the start or from the cursor of an earlier read. After each
read the journal holds one line for each fill that was ever read, with the amounts of the venue, and a
last read from the start misses none. Not covered: a real venue, and a venue that gives one fill two ids.

DNSE numbers a fill `<order number>-<cumulative quantity>` and may use an order number again on another day:

| ID | Rule |
|---|---|
| `FIL-R1` | A DNSE fill is identified by its fill id and the DNSE day of its time. |
| `FIL-R2` | A fill that is read again, on its DNSE day or on a later one, is one line, also in a journal written before this change. |
| `FIL-R3` | A known key that comes with another symbol, side, quantity or price keeps its first line, gives one warning and moves no state. |
| `FIL-R4` | The key gives no completeness claim: the claim follows `registry.fill_venue` alone. |
| `FIL-R5` | A page continues a DNSE chain by its anchor only on the DNSE day that the chain started on. |
| `FIL-R6` | A page that names an order in `incomplete` is stored and moves no state. |
| `FIL-R7` | While a known fill came with other content on a DNSE day, no read moves `read_through` over that day, in the same process or a new one. The next DNSE day starts without it. |

The code is that of [Spec 33](33_LIVE_CONNECTORS.md) section 5.7; the tests are in
`tests/logic/test_fill_key_rules.py`. They call the real fill journal for the four connector ids of DNSE.
FIL-R1, FIL-R2, FIL-R3, FIL-R5 and FIL-R6 draw fills of up to three days, with times at the first and last
seconds of a DNSE day and of a UTC day, pages that repeat, journals written before the change, processes
that start anew, and pages with and without `incomplete`; FIL-R4 is a table over the four ids and
`binance`, `okx`, `bybit` and `fake`. "The day that the chain started on" is the day of the stored `since`.
FIL-R7 draws up to seven reads on one or more days, each by the same process or a new one, from the stored
cursor or from the start. Their pages are empty, have new fills, have a known fill with other content or one
fill with two contents, or name an order. After each read the whole state is compared with the one worked out
from the case.
Not covered: a real account; a fill whose time DNSE moves to another day; a read whose state could not be
written; a read that is stored after the state has moved to a later DNSE day; and a fill with the anchor's
id from a later day that another reader stored first, while the stored `since` has moved to that day.

A connector may ask the core when each order was sent, to name an order by its number, its day and its send time:

| ID | Rule |
|---|---|
| `SNT-R1` | A connector that asks gets, for each acknowledged order of this home, the time of its acknowledgement, in the process that sent it and in a new one. |
| `SNT-R2` | A time that cannot be read is left out, and nothing else changes. A connector without the method sees the calls of today. |

The code is `_remember_orders` of `service.py` ([Spec 33](33_LIVE_CONNECTORS.md) section 5.3); the tests are in
`tests/logic/test_send_time_rules.py`. They run the real service with its real files over a connector in memory.
SNT-R1 draws up to five submits: acknowledged, a dry run, refused, rejected, without an answer, or sent again. After
each one the process that sent it or a new one lists the orders, reads the fills or cancels, seconds or days later.
SNT-R2 draws audits of up to six rows with times of 18 forms, rows of another environment and rows that are no order,
and gives each audit to a connector with and without the method, and with and without `names_by_client_id`.
Not covered: a real venue, and what a connector does with a time.

### 3.10 The money of the simulator

| ID | Rule |
|---|---|
| `REC-R1` | Every intent is a whole number of lots, within the tolerance of Spec 08 §4.3. A reduction never exceeds the position, and a target of 0 closes every whole lot without being blocked |
| `REC-R2` | An increase is cut to buying power, and `NO_CASH` is recorded only when at least one lot was cut. With `allow_short` false and leverage 1, cash and positions never go below 0 |
| `REC-R3` | A held symbol without a usable price on the decision bar (none, or one that is NaN, infinite, zero or negative) gets exactly one `NO_PRICE` record, wanted −position and allowed 0, and no order. Without a position it gets neither, and a symbol with a usable price never gets `NO_PRICE` |
| `REC-R4` | A decision with a price that is NaN, infinite, zero or negative gives the same orders as the decision without that price |
| `ACC-R1` | equity − initial cash = realized + unrealized − fees within 1e−6 relative. A reduce books −dq·(p − a0), and a flip books q0·(p − a0) and resets the average to p |
| `ACC-R2` | After a buy, gross ≤ equity × L, with the fee counted at max(1, L) |
| `WGT-R1` | After the weight pipeline every enabled limit holds within 1e−12 relative, no step scales a weight up, and halted weights are 0 |

These rules are in the second manifest, `crates/vt-core/logic.json`. The simulator calculates with f64
([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) section 5), so they have property tests with the tolerances of
the specs and no Lean proof.

**The numbers.** `vector_trading/extensions/logic/ranges.json` holds the ranges that REC-R1 to ACC-R2 are
proved over: each number of a profile from the smallest value that a profile may have to the largest one
of the six profiles of vth, which are the built-in one and the five of the official plugins
([Spec 07](07_MARKET_PROFILES.md) section 5), with at most 12 decimal places, and the cash buffer, the
price in ticks and the lots of an order. `max_leverage` is the one exception: it ends at 20, a margin of
5 %, because a package may have more than the 5 of these six. The generators read the file.
`logic_ranges.rs` fails when they draw anything else, when one of the six lies outside, or when another
range ends elsewhere than at their largest value. Outside these ranges nothing is claimed.

What the rules mean here:

- REC-R1 and REC-R2 run stories of up to three decisions for up to three symbols, with price moves between
  them and holdings on and off the lot grid. The 50 left of 150 held at a lot of 100 are recorded
  `BELOW_MIN_QTY` by the next decision (Spec 08, E12).
- A quantity is compared as an exact decimal, not with a tolerance. The tolerance of Spec 08 section 4.3
  only says when a holding a little short of a whole lot counts as one.
- Buying power is worked out again from cash and positions. The rounding to lots may pass it by its
  tolerance, so with a cash buffer below 0.0001 % cash may fall below 0 by that much and no more.
- "1e−6 relative" is relative to the larger one of equity and initial cash.
- In balanced mode "every enabled limit" includes a net weight of 0. The steps of the pipeline are compared
  by switching on one limit after the other.

- REC-R3 plays the same stories, but a decision may get no price of a symbol, or one that is NaN, infinite,
  zero or negative. It says what is recorded and that the symbol itself is not traded.
- REC-R4 makes each decision of REC-R3's stories once more without its bad prices, and compares every order
  and every record bit for bit. The stories run on `SimAccount`; a unit test of `sim_account.rs` shows that
  the stock and the future account, long and short, answer a bad price as they answer none.

Not covered: how far the last good price of a held symbol, which values it meanwhile, is from its true one;
the pause after a daily loss, which also sets every weight to 0; fills at another price than that
of the decision; infinite weights and weights above a million.

### 3.11 A live session that waits

| ID | Rule |
|---|---|
| `LIV-R6` | A signal, a crash or a reboot never changes the standing request. Only `live start`, `live stop` and a final end do. |
| `LIV-R10` | No bar is decided while an order of the runner has no known result. |
| `LIV-R14` | A `client_order_id` is handed to the venue at most once, over every wait, crash and comeback. |
| `LIV-R15` | Only reads are repeated, and only before the bar is claimed. After a wait a bar is decided only when it is the newest and at most two intervals old. |
| `LIV-R16` | One account has one runner, however it was started, and the runner outlives the process that started it. |
| `LIV-R17` | A session comes back only while its request says `running` and it crashed fewer than 5 times in 60 minutes. |
| `LIV-R18` | After `live stop` has answered, no runner of that request sends anything, also when a comeback was under way. |
| `LIV-R19` | Without a live sign-in nothing is sent. The session waits, and goes on after the person signed in. |
| `LIV-R20` | Each change to waiting, back or stopped tells the person once. A feed that is tried again and gets no answer is no change. |
| `LIV-R32` | A feed is shown as `running` only while the last question to its source was answered. |
| `LIV-R33` | A bar that closed while the process of a session was away is named in the log and counted once in `counts.skipped`, over every crash, and is never decided. |

The code is that of [Spec 33](33_LIVE_CONNECTORS.md) sections 14.8 and 14.9. The tests of LIV-R6 and LIV-R16 are in
`tests/cli/test_live_process.py`, those of LIV-R17 and LIV-R18 in `tests/logic/test_live_comeback_rules.py`, that of
LIV-R20 in `tests/python/test_live_alerts.py`, those of LIV-R32 and LIV-R33 in
`tests/logic/test_live_feed_rules.py`, the others in `tests/logic/test_live_session_rules.py`.

LIV-R20 draws the story of one session: waits of every reason and length, returns, restarts and an end, asked for or
not, with a look at the clock at any moment between them. The real alert store then holds exactly the alerts that the
table of [Spec 30](30_MOBILE_REMOTE.md) section 14.2 allows for that story, in its order. A second test of LIV-R20 draws
up to three outages of the network and runs a whole session of 45 minutes through them, on bars of one minute.

**The feed.** The class `Feeds` in `live_world.py` runs the real supervisor of the follow list, the real job of a feed
and the real loop of `run_live` on the clock of the test, second by second. Only the source is scripted: it answers,
fails at once or after a dead line, or ends the job with an error that nobody knows. What LIV-R20 and LIV-R32 expect is
worked out from the questions that this source got. LIV-R33 draws up to four deaths in the world below, for seconds or
for bars: at the end each bar since the start was dealt with or named, and `counts.skipped` holds each of those once.
The line of the log comes before the count. So a process that dies between the two names its bars twice, and never
leaves one without a name.

- A case of LIV-R32 is up to 1,800 looks and one of the outages is 2,700 seconds of a session, so they take one case
  for 20 and for 40 of `LOGIC_CASES`.
- Not covered: a push connection that hangs without an error. Its last question was answered, so its feed stays
  `running`, as in a quiet market.

**The world.** `tests/logic/live_world.py` runs the real runner with its real state file, session journal, standing
request and lock. The connector service, the decision, the dataset, the clock and the feed list are ports. A story
says at which call of a port the process dies, before or after it or in the middle of a journal line; which request
gets no answer, is refused, hangs, or is lost; when the venue is away and when the sign-in ends and returns; and how
late the PC wakes from a sleep. A process that died comes back with `comeback=True`. The rules are judged by what
the venue saw and what was on disk, never by what the session says of itself, and after the trouble each later bar
must be decided with every order known: a session that does nothing breaks no "never". An answer can also come
6 s after the session gave its question up: a refusal of the sign-in then counts for LIV-R19, and any other one
settles nothing and shows nothing. Besides the drawn stories,
five of them die at every single step, once and twice.

**The model.** `proofs/tla/LiveSession.tla` holds LIV-R10 and LIV-R14: one action is one write of a file or one
request, so the process can die between any two. The small world has 2 bars of 2 orders and 2 bad things, the larger
one 3 of each. The sign-in, the feed and the age of a bar are not part of it.

- `ClaimFirst` and `LookSent` protect LIV-R14 together: with one of them off the other still holds, so the gate turns
  off both.
- The service of the stories is scripted, and would hand an id to the venue as often as it is told. A test compares
  its answers with those of the real one, and another shows that the real decision drops the rest of its bar.
- LIV-R6 runs real sessions in threads, with real time: a case takes about 0.4 s, so the gate draws 500 cases for it
  and not 100,000. LIV-R16 is one story with real processes.

**The comeback.** `tests/logic/comeback_world.py` runs the real supervisor for LIV-R17 and LIV-R18 with the real
request, its note of the last start, the locks and the alert store. A case of LIV-R17 is a long history: processes
that die, hang or come up late, servers that are killed at any write and followed by another one, stops, starts,
final ends and damaged files. After each step the starts are compared with the deaths that really happened, and at
the end a session that is still wanted must be back. A case of LIV-R18 puts the real process of a session on the
world above: it dies, the supervisor starts it again, and a person asks for a stop at a drawn call of a port. One
more test puts that stop before every line of code that a comeback runs. An order whose last look came before the
stop is on its way, as in LIV-R2, and is the only one allowed after it.

`proofs/tla/LiveComeback.tla` holds both rules over every order of the steps of a server, the processes and a
person, with deaths of both: 6 processes and 3 bad things, then 7 and 4. It found that a server killed between
the start of a process and the note of it left that process out of the count; the next server now writes the note.
The pauses are not in the model: there a start may come at any moment after its crash, and the property test
checks the time.

- `LOGIC_CASES` is 20,000 for these two, not 100,000: a case is a whole history on real files.
- Real processes that are killed, and a real server, are in `tests/api/test_live_supervisor.py`, outside the gate.

Not covered: a runner that holds its lock and hangs, which nobody kills; a server killed between a start and its
note while that process and the next one both take longer than a pause to come up, where one death is not
counted; a real venue; a wait of hours in real time; a power cut, after which a disk can lack what was synced; a
PC that sleeps in the middle of a request; and a change of the account file between the last look and the send.

### 3.12 The limits of a live account

| ID | Rule |
|---|---|
| `CAP-R1` | A new id is sent only when the sends counted today + 1 ≤ `max_orders_per_day`. Every send of the UTC day counts (killed, timed out, unknown or refused); a repeat counts 0 more |
| `CAP-R2` | Value sent today + this order's trusted value ≤ `max_notional_per_day`, exact at precision 60 (a rounding result is refused `inexact`). An earlier send with no value blocks the cap |
| `CAP-R3` | Order value = qty × trusted price ≤ `max_order_value`. Trusted price: BUY LIMIT = limit; SELL LIMIT = max(limit, bid); BUY MARKET = max(ask, ref); SELL MARKET = max(bid, ref). The reference never lowers it. One exception, on `SANDBOX` only: where the venue has no market data there is no touch, a LIMIT order of either side is valued at its `limit_price`, and a MARKET order is refused with reason `no_market_data` |
| `CAP-R4` | An order is sent only when the instrument's quote currency equals `caps_currency` exactly. It is read again right before the send |
| `CAP-R5` | An order of a live run is sent only when quantity x trusted price is within the smaller of the run's cap and the account's cap. It is read again right before the send. |
| `CAP-R6` | A MARKET order that only the run's cap refuses is cut to the largest whole number of steps that fits and goes out at most once. The other orders of the bar go on, and the bar is not a failed one. |
| `VAL-R1` | Every order but a BUY LIMIT needs a touch: the same symbol, finite positive bid < ask, at most 5 s from the service clock either way. Otherwise it is `CONNECTOR_CONFIG` `valuation` and nothing is sent. One exception, on `SANDBOX` only: where the venue has no market data there is no touch, a LIMIT order of either side is valued at its `limit_price`, and a MARKET order is refused with reason `no_market_data` |

The limits that an execution profile gives for an order are `EXP-R12`, section 3.24; it is checked with the same model.

They are the promises of [Spec 33](33_LIVE_CONNECTORS.md) decision D8 and sections 5.6 and 5.8, in `_submit_locked`
and `_check_caps` of `vector_trading/connectors/service.py` and in `valuation.py`. Each shared case is one real submit
over the core's fake venue: the order, the touch, the clock, the caps, the environment and the lines of the send
journal. A limit, a day's end and an age of five seconds are drawn at the limit and one unit beside it.

CAP-R5 and CAP-R6 are about an order that `live run` or a live session hands over with its own cap
([Spec 33](33_LIVE_CONNECTORS.md) section 10.1). Lean proves both for every price, cap and step, and for whatever touch
the second try finds. The shared cases `run_cap` ask the model and the real `live_orders.hand_over` the same question,
judged by what the venue is handed. The property tests (`tests/logic/test_run_cap_rules.py`) add what a model of one
order cannot show: every place where a try can end, the count of tries and venue writes, the orders of one bar, and a
dry run beside each real one.

What the rules mean here:

- "Read again" of CAP-R5 is about the two caps. They are compared with the order value of the first check; the touch is
  read once in a try.
- "Only the run's cap refuses" of CAP-R6: every other guard passes the same try. When the account's cap is the smaller
  one, it is the one that refuses. When both are equal, the run's cap refuses.
- "At most once" of CAP-R6 is about the venue: a second try follows only a first one that the service itself refused
  before the send journal line, and there is no third.
- "Today" of CAP-R1 and CAP-R2 is the UTC day of the clock reading taken for that count.
- The five seconds of VAL-R1 are measured with the clock reading taken for this touch, after the venue answered.
- The exception of CAP-R3 and VAL-R1 is for a `SANDBOX` account only. The service does not ask a `LIVE` account
  whether its venue has market data, so a connector that says so there changes nothing. A test of its own shows both.

Not covered:

- A call of `quote` that itself takes long: a touch without a time of its own can be older than the age that is
  measured.
- A clock that steps back over midnight within one submit, so that the count and the journal line fall on two days.
- What an order costs in the end: a fill beyond the touch, and fees.
- A price that moves between the check of CAP-R5 and the match at the venue.

### 3.13 The send of an order

| ID | Rule |
|---|---|
| `SEND-R1` | An id the send journal holds is never handed to the connector again. The same order gets the first ack with `duplicate: true`; with no ack it is `ORDER_UNKNOWN`. A torn journal, or a missing one while the audit shows a send, sends nothing |
| `SEND-R2` | A submit whose last halt read, right before the send, finds the halt file sends nothing (`CONNECTOR_HALTED`). Because `halt` does not wait for the lock, at most the one submit already past that read reaches the venue after `halt` returns |
| `SEND-R3` | `submit` holds the per-account file lock across processes for the whole call; a lock wait over 30 s sends nothing |
| `SEND-R4` | What ends before the journal line is not sent: audit `sent: false`, 0 requests that write, 0 of the daily caps, the id stays free |
| `SEND-R5` | What ends after the journal line counts as sent, whatever the connector raises, and the id is not sent again |
| `SEND-R6` | A dry run says `would_submit: true` only when the same command with `--live` would, at that moment, give the order to the connector |
| `SEND-R7` | A cancel counts as sent only after its check has passed; from there on always |
| `SEND-R8` | While a check runs, only `GET` leaves the PC |
| `SEND-R9` | A handed-over order without an acknowledgement, and without a definite refusal of every send, is "result unknown". |
| `SEND-R10` | The look-up sends `GET` only, and no order, cancel or repeat follows from its answer. |
| `SEND-R11` | Only "found" and `day_over` settle an order here. In doubt it stays unknown and counts as sent. |
| `SEND-R12` | A venue order gets the name of at most one id, and an acknowledgement goes first. |

The code is `_hold`, `_account_lock`, `_recheck_at_send`, `_check_venue_rules`, `_foresee_line`, `_reserve` and
`cancel` of `service.py`, `check_reads.py`, the transports of `demo_guard.py`, `send_journal.py` and the
file lock (`document_lock.py`, `services/bots/_lock.py`). SEND-R9 to SEND-R12 are `answered` and `acknowledged` of
`send_journal.py`, `unknown_orders` of `trail.py`, `look_up` of `services/live_settle.py` and `_remember_orders` of
`service.py`. What a live session does with an id that answers `ORDER_UNKNOWN` is LIV-R11 and LIV-R12 (section
3.8); that a session hands an id over once is LIV-R14 (section 3.11).

What the rules mean here:

- The 30 s of SEND-R3 are the `lock_wait` of the service. They count from the start of the wait and cover the queue of
  the process and the file lock together. They hold for a submit; a cancel keeps its place, because an order that is
  left open is the riskier side.
- A new id leaves only when its journal line, the file and the name of the file are on disk: `fsync` of the file and
  then of its folder, before every send.

- The "journal line" of SEND-R4 and SEND-R5 begins with its first byte. A write that ends with no byte of it in the
  file is before the line. A cut line, a failed sync or an interruption of the write is after it, although
  that order never leaves.
- SEND-R6 speaks of the moment of the dry run. A disk that fails only while the line is written is not foreseen.

**Before and after the line.** `tests/logic/test_before_send_rules.py` holds SEND-R4 to SEND-R8, on the real service
over a connector that has both checks. The connector raises every class of the error table, one that the core does
not know, plain Python errors, time limits and interruptions: in its check, and in `submit` and `cancel`, before and
after their request. The write of the line ends at each of its steps. SEND-R4 and SEND-R5 are stories of 25 orders
under a drawn cap. SEND-R6 plays a dry run and a real run from the same files and compares them.

**After an answer that never came.** `tests/logic/test_unknown_order_rules.py` holds SEND-R9 to SEND-R12
([Spec 33](33_LIVE_CONNECTORS.md) sections 5.6 and 5.7). SEND-R9 draws the audit rows of up to four orders, with
codes that vth does not know, and cuts both files where a crash would. SEND-R10 runs the real service over the
made-up venues of section 3.8: the order arrived or not, the venue answers, fails or is cut off, and every request is
counted. SEND-R11 draws up to eight orders of any age around 90 s and 24 hours, every answer and error, a clock that
jumps between two questions, a live account and a runner lock that is held. SEND-R12 draws up to five orders that
are acknowledged, settled or unknown and share three venue ids, and reads the names that a connector is told.
`LOGIC_CASES` is 20,000 for these four, not 100,000: a case runs the real service on real files.

**The world.** `tests/logic/send_world.py` runs the real `submit` in two processes on one home, with the real journal,
audit, halt file and lock. A process stops before each step that others can see: the lock, each look at the halt file,
each read of the journal, its line, both syncs, the venue, the audit row and the end of the lock. A story lets one of
them take a step, kills it, also in the middle of the line, cuts the power, fails a sync, halts or resumes the
account, deletes the journal or lets time pass. The rules are judged by what is on disk and what the venue got, never
by the answer alone, and after the trouble each process must get a new order through: a service that refuses
everything breaks no "never".

- In the drawn stories a process is a thread and its death is raised. In the recorded runs it is a real process that
  SIGKILL ends. A test compares the two, step by step.
- Two real processes submit one id over the core's fake venue with its book on disk, and one of them is killed before
  each step and started again: the venue gets one request at most.

**The model.** `proofs/tla/Send.tla` has one action for each of these steps. The small world has 2 ids, 2 processes, 2
bad things and 1 halt, the larger one 3 bad things and 2 halts. A bad thing is a death, a power cut, a sync that
fails, an error of the venue or a deleted journal. The caps are not part of it; they only refuse. `FolderAlways` is a
second protection of SEND-R1 beside `JournalFirst`: a planted fault turns it off in the code.

Not covered:

- A death between the send and its audit row, and after it a journal that somebody deletes: the audit does not show
  the send then, so nothing tells a missing journal from a new account. Spec 33 section 5.6 forbids to delete it.
- A line of the audit that is damaged. The code refuses new ids then; the model has no such line.
- A disk that loses what it reported as synced, and a folder on Windows, which is not synced.
- The steps before the line are not in the model, which starts there: SEND-R4 to SEND-R8 are held by the tests alone.
  So are SEND-R9 to SEND-R12, which come after the answer. A failed sync leaves an audit row in the code and none in
  the model, so the recorded runs leave that row out.
- A connector whose check says yes and whose `submit` then refuses. The order counts as sent; contract behaviour 33 asks
  the connector's own suite to agree.
- A real venue. That one submit call of a connector is one venue write at most (A-CON-1) is an assumption with a guard
  on the core's fake.

### 3.14 Who serves a source, and the id of a built-in

| ID | Rule |
|---|---|
| `SRC-R1` | While core has a class for a source id, an installed package serves the id only when it is the package of the id's row in `MOVED` and its install is proved; an id that core has no class for is served by the package of its row however it was installed, and an id of core without a row (`synthetic`) by core alone. A package that is refused is listed by its name and core goes on |
| `SRC-R2` | A source's socket is opened only over `wss`, with no user name in the address, to a host that the class names in `hosts`; every other address is refused and nothing is dialled |
| `SRC-R3` | An installed source counts as one without a login only when the manifest it ships, with the SHA-256 its `RECORD` states, parses as a dataset with `credentials = []`; a source that is not installed, ships no manifest or ships one that cannot be read counts as one that needs a login |
| `PRF-R1` | A catalog profile takes the id of a built-in only when it is official and the id is its name with `-` read as `_`, and no install writes over a file of the profiles folder that vth did not install from that item |

The code is `_claim_problem`, `_read_group` and `needs_login` of `services/sources/__init__.py`, `services/sources/ws.py` and
`services/plugin_profiles.py`. `MOVED` is the table of the sources that are plugins now
([Spec 27](27_DATA_SOURCES_AND_DATASET_TOOLS.md) section 3.1). The rules are tested in
`tests/logic/test_source_rules.py`.

### 3.15 The stream of an account

| ID | Rule |
|---|---|
| `EVT-R1` | An event of an account's stream books no fill and changes no order, whatever running total it names: the fill journal holds each fill of the venue at most once, in the venue's order, and holds every fill the venue had when the last order event came or the last new connection was made |
| `EVT-R2` | A read starts one second after the first order event that no read has seen, or one second after the end of the read during which it came, and it covers every event until its start: the events of one second are one read, an event during a read is one more, and none is left without a read after it |
| `EVT-R3` | A stream's socket opens only to a `wss` address on port 443, with no user name in it, on a host that the connector's class names in `stream_hosts` for the environment and that the manifest of its package, when a package ships it, names in `hosts`; every other address ends the watch and nothing is dialled |
| `EVT-R4` | After a lost connection the next one is tried after 1, 2, 4 ... and at most 60 seconds, and after 1 second again once a connection was signed in for 60 seconds; after a refused sign-in none is tried until the person has signed in |
| `EVT-R5` | A signed-in connection is not closed for silence while the venue answers a ping within 20 seconds; without an answer it is lost |
| `EVT-R6` | An event of the command names a part and no figure, and each part that the core read again gives one event after that read |

The code is `connectors/stream.py` with `connectors/stream_types.py` and the reads it asks for
([Spec 33](33_LIVE_CONNECTORS.md) section 14.12). The rules are tested in `tests/logic/test_stream_rules.py`.

- "The command" of EVT-R6 is `vth connectors watch`; its events are those of `watch_event`. A read counts when it
  came to its end: one that the venue turned down half-way is made again and gives one event.
- For EVT-R5 the clock is drawn. That `websockets` sends the frame and gives back its pong is shown by a test
  against a server on this machine, not by the rule.

### 3.16 A home whose connectors became plugins

| ID | Rule |
|---|---|
| `REM-R1` | Without its plugin a connector sends nothing |
| `REM-R2` | The change writes nothing into an existing home |
| `REM-R3` | A `client_order_id` that was sent before the change is not sent after it |
| `REM-R4` | A halted account stays halted |
| `REM-R5` | A fill that was read before the change is counted once after it |
| `REM-R6` | An id of the order table is served by the package of its row or by nobody |
| `REM-R7` | The limits of a day count the orders sent before the change on the same day |

"The change" is the version in which the venue connectors left the core
([Spec 34](34_SANDBOX_LIVE_SPLIT.md) section 13). The rules are tested in
`tests/logic/test_connector_move_rules.py` with the real service, journals and halt file, and a made-up
venue whose requests are counted. Before the change its class is served as the core's, after it as the
plugin's. REM-R3, REM-R5 and REM-R7 draw their orders, fills, times and limits; REM-R6 is a table of every id
of the order table and every kind of owner of a class, one named by `VT_CONNECTORS` included. A home that the last version with venue code really
wrote is opened by `tests/python/test_core_without_venues.py`. Not covered: a real venue, and what a plugin
itself does with an order.

### 3.17 The LIMIT orders of a live session

| ID | Rule |
|---|---|
| `LIV-R21` | On a venue without MARKET orders the session sends LIMIT at the bar's close, a BUY rounded up to the tick and a SELL down. The value at that price is within every cap. |
| `LIV-R22` | A new bar is decided only when every earlier order of the runner is final. An open one is cancelled once, and the bar is skipped when it is still open. |
| `LIV-R23` | Only a live session on a proved demo account uses this price. `live run` keeps its orders. |

The code is `vector_trading/services/live_orders.py`, that of [Spec 33](33_LIVE_CONNECTORS.md) section 14.9; the tests
are in `tests/logic/test_live_limit_rules.py`.

**The price.** `proofs/lean/Limit/` proves LIV-R21 for every close, tick, lot, quantity and limit: an order that is
sent has the price on the tick, whole lots and a value within `--max-order-value`, and an order that is all of this is
sent. The shared cases ask `at_the_close` the same questions, with values at the limit and one unit beside it. The
caps of the account are those of section 3.12, checked by the service for every order.

**The open orders.** `tests/logic/resting_world.py` is the world of section 3.11 with a venue where an order rests
until it is filled or cancelled. A cancel can be refused, get no answer or change nothing, an order can fill between
two reads, and the process can die at every step. LIV-R22 is judged by what the venue saw: when a bar is decided no
order of the session is open there, and no order got two cancels of the session. One story in four plans a doubt, and
about 12 of 100 meet one: no cancel is sent then and the bar is skipped. The log of the gate shows how many cases of
each kind the tests of LIV-R21 and LIV-R22 ran, in the lines that begin with `DRAWN`.

**The model.** `proofs/tla/LiveLimit.tla` adds the open orders to `LiveSession.tla`: 2 bars of 1 order and 3 bad
things, then 2 orders. The gate turns off the look before a claim and the mark before a cancel, one at a time, and
LIV-R22 breaks each time. The price is not part of the model.

LIV-R23 is a table of every order style, kind of account and connector. It also shows that no option of `live start`,
no setting and no key of a file turns the price on.

Not covered: a real venue, its own price limits, and whether an order at the close is filled.

### 3.18 The profit and loss of an account

| ID | Rule |
|---|---|
| `PNL-R1` | Unrealized is `qty` x (mark - average), with the sign of `qty`; a quantity of 0 gives 0. |
| `PNL-R2` | No figure is made from a mark that is missing, unusable or more than 5 seconds old, or from an average the venue does not give. |
| `PNL-R3` | For a symbol not held at the start of the day, the total is the cash flow of its fills plus the value of what is held, and it equals realized plus unrealized at the replayed average. |
| `PNL-R4` | A position that turns over realizes only what it closed; the rest starts at the price of that fill. |
| `PNL-R5` | The same fills in another order, or read twice, give the same figures. |
| `PNL-R6` | A sum has one currency and all of its parts, or it is null. |
| `PNL-R7` | A day figure needs a claim that holds the start of the day and the snapshot, and an empty page after the snapshot. |
| `PNL-R8` | A fee that is not in the currency of the account is never counted as zero. |
| `PNL-R9` | The quantity at the start of a day decides the total: held then, the total is null. |
| `PNL-R10` | Sums are rounded once, at the end, half-even to 12 decimals. |
| `PNL-R11` | Reading the figures sends nothing that writes to a venue. |

The code is `vector_trading/services/connector_figures.py` and `connector_positions.py`
([Spec 33](33_LIVE_CONNECTORS.md) section 10.3); the tests are in `tests/logic/test_pnl_rules.py`. Each works the
figure out again in sums of `fractions.Fraction`. An average needs a division, so what is realized is compared within
half of the last written decimal; everything else is compared exactly. There is no Lean or TLA+ model:
nothing here decides an order.

PNL-R5 stores the fills in the real fill journal, on pages that repeat and turn round. PNL-R7 and PNL-R11 read an account whose
fills arrive before, between and after the calls, in the same second or later, while another process may store one more
and the venue may answer with an older snapshot. Whatever is said then is the truth at the moment of the snapshot.

Not covered: a real venue, one whose positions show a fill that its list of fills does not have yet, two fills of one second
whose ids are not in their order, and a mark that is up to one second more than 5 ahead of the clock, because
a snapshot has whole seconds.

### 3.19 An account on paper or live

| ID | Rule |
|---|---|
| `LIV-R25` | While the row in force at the bar is on paper, no order reaches a venue: not from `live run --live`, not from a session, not after a crash or a change during the bar. |
| `LIV-R26` | A change to live is stored only with every gate of today passed at its confirm, also when it comes from paper; a rollback never turns a paper row to live. |
| `LIV-R27` | `--mode live` is refused on an account that is not proved to be a demo account. |
| `LIV-R28` | A row without a mode and symbols gives the same decision, the same orders and the same `preview_id` as before the change. |
| `LIV-R29` | With chosen symbols every other target is 0 and the chosen weight stays. |
| `LIV-R30` | A session ends at the first bar whose row has another version, mode or symbols than it was started with, and sends nothing on that bar. |
| `LIV-R31` | The time of a paper row, or of a row without the chosen symbols, is no sandbox evidence. |

The code is that of [Spec 40](40_STRATEGIES.md) section 10.6 and [Spec 33](33_LIVE_CONNECTORS.md) section 14.13; the
tests are in `tests/logic/test_slot_choice_rules.py`.

**One home, a counted venue.** LIV-R25 to LIV-R29 and LIV-R31 run on one real home: two saved versions of two symbols, a demo
account and a made-up venue behind the connector. An order counts when the venue got it, below every layer of
vth. LIV-R25 draws the assignments of a few bars, how each bar is run (`--live`, a dry run, with `--strategy`) and a
death before or after each step of the send. LIV-R26 draws which gates pass, the account and the change; LIV-R27 the
connector, its environment and its host, against the list of demo endpoints. LIV-R29 draws weights, holdings and the
chosen symbols, LIV-R31 the rows of an account and their times.

**The answers of before.** LIV-R28 has no generator of its own answer: `OLD_PREVIEWS` and `OLD_RUNS` are digests of 40
previews and 160 runs that the code of before this change gave, for five histories of assignments. The same code of
the test must get the same answers today.

**The session.** LIV-R25 and LIV-R30 also run the real session in the world of section 3.11, which now has a
store of assignments that changes at any bar. The decision below it does not look at the assignment, so only the
session itself keeps an order back. It dies before and after every file write and every request, comes back, and
may die there again. Three tests reach one layer alone: a row that is stored after the bar was looked at (the last look
before an order leaves), a comeback to an account that runs something else, and a newer bar that the feed writes while
`live run` is under way.

Not covered: a real venue; a clock of the PC that goes back between a confirm and a bar; and a store that somebody
edits by hand.

### 3.20 A chat harness, and a kind that this vth does not know

| ID | Rule |
|---|---|
| `HAR-R1` | The key of a custom provider is in one variable of the child process and nowhere else: not in the words, another variable, an event, an error, a log line or a file. A plugin never gets it. |
| `HAR-R2` | One package serves a harness name. A name with a row belongs to the package of its row, with a proved install while the core has a driver of that name. A missing or refused plugin is named, and no other harness takes the turn. |
| `HAR-R3` | A turn has the person's own provider, its name, address and key, only when it runs on a model of that provider. |
| `REL-R7` | A catalog line of a kind this vth does not know is left out and counted; every other line passes the checks of today, and a fault in a line of a known kind refuses as today. |

The code of the first three is that of [Spec 29](29_CHAT_HARNESSES.md) section 10; the tests are in
`tests/logic/test_harness_rules.py`. The code of the last is `extensions/catalog_v4.py`
([Spec 41](41_EXTENSION_INTERFACES.md) section 15.7), and its test stands with the other rules of a release, which
[Spec 37](37_PLUGIN_PACKAGES.md) section 4.1 words, in `tests/logic/test_release_rules.py`.

**HAR-R1** draws a turn, one of three keys, one with a backslash and repeated parts, and a program that prints
the key: whole, cut across reads and lines, in a word that only contains it, with colour codes, as JSON, in its
output and in its error output. The plugin of the test says all it reads again, in the place the case
names: a text, a tool, a sentence, an exception, the conversation of its answer. What the plugin was given, every event, the error, the
stored message and the log are read, and none may show the key. A second test runs one turn with a real process, a
real home and a stored key, and reads every file of that home.

**HAR-R2** has a small table of names, with and without a row, and draws which packages are installed, what each
offers and whether its class is broken. The test works out by itself who may serve a name, and asks for the
driver of every name. The core has no driver since FINAL-7607, so its words on a proved install apply to no name.

**HAR-R3** draws the provider of a chat, with a key or without, and the model of a turn: none, one of the provider, one
of another whose name begins alike or has another capital letter, an empty id, an id with a variant, and one that the
program lists. The class accepts a provider or does not, and takes its default from the program's list or does
not. The test works out by itself whether the turn is on a model of the provider, and reads what the plugin got, the
variables of the program and whether the model was looked up.

**REL-R7** draws catalogs of good lines, lines of kinds that nobody knows and lines of known kinds with a fault, in
any order. A document with a fault in a known kind must refuse, however many of its lines are left out.

Not covered: what the program itself does with the key it is given; a plugin's code that leaves the contract on
purpose, because Python is not isolated (Spec 29 section 10.6).

### 3.21 The file of an execution profile and its versions

| ID | Rule |
|---|---|
| `EXP-R1` | A profile that is incomplete, contradicts itself or was changed after it was stored is refused when it is saved, installed and used. Nothing is filled in, and no other profile takes its place. |
| `EXP-R11` | A published or saved version never changes. A new version stands beside the old one. |

The code is `services/execution/profiles/` ([Spec 44](44_EXECUTION_PROFILES.md)) with `extensions/execution_profile_file.py`
and `services/plugin_exec_profiles.py`, the tests are in `tests/logic/test_exec_profile_file_rules.py`.

**EXP-R1** draws whole files, with sessions or around the clock, many of them at the edge of a bound, and moves one or two
of their numbers by a step or changes a word. The test works out by itself, in whole seconds and parts of
10^12, which fields break a rule. A file that breaks none must be saved, installed and read with exactly the
values written in it; any other must be refused by all three, by the name of one of those fields. A second test leaves
one field out, at any depth. A third changes a stored file: one byte other, less or more, the file or its record gone,
the version beside it copied over it, with or without its record. No use may then give an execution profile, and the
version beside it must still be read.

**EXP-R11** draws up to nine steps for an own and an installed execution profile in three versions with two contents each:
a save, an install, a removal, a pin, a damaged file, and a change that ends at one of its writes. After each
step the test compares the bytes of every stored file and record with what it worked out itself. Other content for a stored
version must be refused, and a change that ended must leave the old state or the new one.

Not covered: a loss of power in which the disk loses a write it had confirmed; a person who changes a stored file and the
hash in its record together; whether an algorithm knows the options that a file gives it, which is checked when an order uses
them.

### 3.22 The rules of a run by an execution profile

| ID | Rule |
|---|---|
| `EXP-R4` | Filled + open + unknown + the new order is never more than the order. |
| `EXP-R5` | In one interval of the pace all orders together are at most the largest slice, by share and by value. An order that was taken back counts with what it filled. |
| `EXP-R6` | What the run filled in the last `over` of trading time + open + unknown + the new order is at most the share x the volume of the closed 1-minute bars of that time. A minute without a bar counts 0. |
| `EXP-R7` | No order goes out outside the hours, in a pause, or at or after the latest end; own resting orders are taken back before each of them. |
| `EXP-R8` | What is due is worked out from trading time and the real position. It never falls while the order stays the same, it is the whole order at the last slice, and a break or a time without data never ends in more than the largest slice at once. |
| `EXP-R9` | An order goes out only on a quote that is at most `max_quote_age` old, and never on one that the service would refuse. |

The code is `trading_clock.py`, `rules.py`, `step_check.py` and `algos/pace.py` in `services/execution/`
([Spec 44](44_EXECUTION_PROFILES.md) sections 9 to 11), the tests are in `tests/logic/test_exec_profile_rules.py`. They judge
the functions. Section 3.24 checks the same six rules on whole runs, which hand over their orders, fills and bars.

**The proofs.** `proofs/lean/Profile/` proves EXP-R4, EXP-R5 and EXP-R6 for every list of orders, fills and bars, and the due
amounts of EXP-R8 for every order, step and number of slices. The model counts in whole units, a share in units of its own
scale and a time in seconds, and its hours are `always`. The shared cases ask `largest` and `due_qty` the same questions, with
orders, fills and bars at the edges of an interval and of a minute; the log of the gate counts which rule set the
answer.

**The property tests** work the answer out by themselves, in whole numbers, and never from the code they test.

* EXP-R4, EXP-R5 and EXP-R6 draw orders in every state. A second test of EXP-R5 follows whole runs and
  adds up what each interval of the pace held at any moment. A second test of EXP-R6 goes back over breaks, nights and weekends.
* EXP-R7 draws hours in several time zones, pauses and days, also those of a clock change, and looks a second before, at and after each
  edge. It works out from the clock on the wall whether the hours are open.
* EXP-R8 also looks at the even pace after a break, after a time without data and with any position.
* EXP-R9 draws ages to a microsecond on both sides of `max_quote_age` and of the limit of the service.

Not covered: the holidays, which the file does not know; whether a venue fills an order.

### 3.23 What an update asks for in addition, and the second yes

| ID | Rule |
|---|---|
| `WID-R1` | All that a new version asks for and the installed one does not is named, as a person reads it: permissions, hosts and credentials, and of a chat harness also programs, variables, each file with its field, and other words on what is sent. |
| `WID-R2` | Nothing else is named. Less, another order, or only other white space in the words on what is sent is not new. |
| `WID-R3` | A manifest of the installed version that cannot be read, or is that of another version or commit, is never taken as compared: `compared` is false and all is listed. |
| `WID-R4` | Over an installed version of a chat harness the terminal builds and installs nothing while there is something to name or nothing to compare with, unless `--accept-changes` is given. A first install, a dry run, less or the same, and every other kind go on. |

The code is `widened` in `services/plugin_change_rules.py`, `needs_of_installed` in `services/plugin_readme_store.py`,
`refuse_more` in `services/plugin_review_facts.py` and the stop in `services/plugin_manager.py`
([Spec 41](41_EXTENSION_INTERFACES.md) section 16.1, [Spec 37](37_PLUGIN_PACKAGES.md) section 4.1). The tests are in
`tests/logic/test_widened_rules.py`.

**WID-R1 and WID-R2** draw the manifests of two versions of a harness, a page or a package, from names that are easily taken for
each other: a part of another one, another capital letter, the same field in another file. The test makes a set
of what each version asks for, with a list and a name for each thing, and the answer must hold exactly the difference. One
draw in four, and every draw of a second test, makes the new version from the old one with things left out, in another
order, with the two files exchanged or with other white space: nothing may be named.

**WID-R3** writes the manifest of the installed version to a file, whole or in one of nine states that leave nothing to
compare with (no file, an empty one, cut, no text, without the table, of another kind, version or commit, no copy at
all), and reads the review that the page gets.

**WID-R4** draws the change itself: an update or an install, over nothing, a harness or another kind, with or without the yes,
as a dry run, from the same place or another. It runs the real steps of the install with git and pip replaced,
and looks whether the stage was reached. A refusal must name each new thing, and the command that takes it only when
that command reads the same place.

Not covered: whether a program does what its manifest says; a change of what a program itself sends; the box on the page, which the page's
own tests cover.

### 3.24 The rules of a whole run by an execution profile

| ID | Rule |
|---|---|
| `EXP-R2` | The profile of the order counts, else that of the strategy, else that of the account. The report names it with its version and where it came from. A chosen one that is missing refuses the order; no other takes its place. |
| `EXP-R3` | Without a profile a run is what it was: the same plan, ids, requests and journal rows; the report has only the new key, null. |
| `EXP-R10` | A run ends only when the result of each of its orders is known, or shows the quantity as unknown. The last order is sized after the open one is settled. |
| `EXP-R12` | A profile only tightens: the service uses the smallest of the caps of the account, the caller and the profile, and the shorter of its own quote age and that of the profile. |
| `EXP-R15` | A stop by a person sends at most one cancel for each open order of the run and nothing else. After Halt the run sends 0 writes. |
| `EXP-R16` | A run keeps the version, the values and the algorithm it started with, also after a crash and an update of a plugin. |
| `EXP-R18` | Of commands without `--parent-id` for the same order and execution profile, its version named or not, that overlap in time, each from its first look or lock to its end, at most one makes an order; every other sends nothing. |
| `EXP-R19` | A command without `--parent-id` never goes on with a run that has ended. |
| `EXP-R20` | A lock of an execution run holds back only another command for the same order and profile or with the same parent id, and only while its command lives. |
| `EXP-R21` | A command without `--parent-id` that is given while one with it starts, for the same order and execution profile, sends nothing. A command starts from its first look or lock until its run has its first row. A command with `--parent-id` is turned away only by a command that works the run of that id, never because another one starts. |
| `EXP-R22` | A run goes on until all of the order is filled while trading time is left and nothing else is wrong: also after its process died and the same command goes on with it, and while the list of fills is behind and only a look-up says what an order filled. What a row of the journal says an order filled counts at a time that is not before those fills. |

The code is `profile_choice.py`, `profile_run.py`, `profile_journal.py` and, in `profiles/`, `starting.py`, `order_desk.py` and
`own_orders.py` ([Spec 44](44_EXECUTION_PROFILES.md) sections 12 and 13), and `caller_limits.py` of the connector service for
EXP-R12. The tests are in `tests/logic/test_exec_profile_run_rules.py` and, for EXP-R12, `tests/logic/test_caps_rules.py`.

**Whole runs.** `tests/logic/profile_world.py` is a venue of its own behind the fake connector: it fills in part, answers late,
loses an answer, shows an order later, tells a fill twice, and its clock is that of the run. Each test draws 1,000 runs with a
profile, an order, a market, deaths of the process, a halt and a stop. What reached the venue is judged by what the venue
wrote down, not by what the run says. On these runs EXP-R4 to EXP-R9 are checked again for every order that reached it,
and in the runs over a break that each open order is asked back a second before a break, a pause and the latest end.

* **EXP-R2** draws every combination of the three choices, with profiles that are missing, changed or without an algorithm.
* **EXP-R3** compares the saved runs and answers of before, byte for byte.
* **EXP-R10** ends each run and adds up what the venue filled and what it can still fill. The last order is looked at by itself: it
  goes out only when no other result is missing. In half of the drawn runs the list of fills is behind that of the open orders.
  Every order that crosses then fills whole and is answered as filled, and nothing of it goes out again, also after a restart.
* **EXP-R12** is proved in Lean (`proofs/lean/Caps/`) for every price, cap, age and order. The shared cases `tight` ask the model and
  a real submit with the limits of a profile the same question.
* **EXP-R15** counts the writes at the venue after the moment of the halt or the stop.
* **EXP-R16** kills the process at every step, installs another version and starts the command again, also with another
  profile. A second test takes the profile away or stores other content: the rerun takes its orders back and sends nothing new.
* **EXP-R18 to EXP-R21** run two or three commands at once in one world, each in a thread of its own, with and without an id. A
  command waits before every call of a port, every wait, every look for its run and every lock it takes, and the test draws
  which one goes on, which one is killed or stopped, and how much time passes.
* **EXP-R22** kills the process of runs in which nothing else is wrong and what rests fills, some reads of the fills slow and,
  where the connector looks orders up, the list of fills behind, with ten minutes of trading time to spare: the run fills all of
  the order, and no row of it is dated before a fill it tells of.

**The model** `proofs/tla/ExecProfile.tla` has one action for each journal row and each call, so a process can die between any two of
them. Its algorithm may ask for anything, and a run may end or give up at any moment. It counts no time, and quantities are
whole units. It takes it that the list of fills is complete for an order that is not open, except for one that was answered
as filled: of that one the list may be behind at any read. The recorded runs of `profile_world.py` are 101 stories of the real
code, with a death at every step.

`StartSpec` of the same file is the start of several commands at once: a command takes the lock of its order, or is starting
because it has an id, looks for a run, takes the lock of the run, reads again and sends, while runs end, processes die and
the second changes. Two commands and three keep EXP-R18, EXP-R19 and EXP-R21; without the lock of the order, without the check
under the lock of the run, or without the look at the starts, one of the three rules breaks. Thirteen stories of real commands
are recorded for it.

What the rules mean here:

* "After Halt" of EXP-R15 begins when the halt file is there as the run reads it, right before each write. A write that the service
  has begun by then is not taken back.
* "Shows the quantity as unknown" of EXP-R10: the last row and the report have what may still be filled, and the code
  `ORDER_UNKNOWN`.
* "The smallest of the caps" of EXP-R12: the value that the largest slice still leaves in the interval is the cap of the profile for one
  order.

Not covered:

* A halt that is set between the last look at the venue and the end of a run that had nothing to write any more: the run then ends
  by its own reason, and nothing is written after it.
* A venue that shows an order as final and fills it later.
* A venue whose list of fills does not yet have a fill of an order that has left the list of open orders, but for an order
  that was answered as filled. What can go out too much then is in [Spec 44](44_EXECUTION_PROFILES.md) section 13.
* A person who sends, changes or cancels an order of the run at the venue.
* A command that has taken no lock and looked for no run before another of its order ended: it counts as given after it, and
  sends the order once more.

### 3.25 The rules of a live session by an execution profile

| ID | Rule |
|---|---|
| `EXP-R13` | In a live session a run follows the newest decision. Nothing of it is open while a bar is decided. The same side goes on by the same clock with what is still wanted, any other decision ends the run, and a run that opens or enlarges a position waits for those that make one smaller. |
| `EXP-R17` | A session never works by a profile that was not in force when it started, and a session without a profile sends what it sends today. One exception: a session and `vth live run` without a profile refuse to start (`LIVE_SESSION_UNSETTLED`) while an order that a profile session left is still resting, or the venue cannot say that it ended, until a person takes it back. Orders of a profile `live run` count as those of a session; those of a `vth exec run` started by hand are not looked at, as today. |

The code is `live_profile.py`, `live_profile_runs.py` and `live_profile_session.py`, and the choice in `profile_choice.py`,
`live_choice.py` and `strategies/` ([Spec 44](44_EXECUTION_PROFILES.md) section 15,
[Spec 33](33_LIVE_CONNECTORS.md) section 14.14). The tests are in `tests/logic/test_live_profile_rules.py`, with the cases of
`tests/python/test_live_profile.py` and `tests/cli/test_live_session.py`.

* **Many bars.** The runs of one account are worked bar by bar on the venue of `profile_world.py`: up to nine bars of one
  minute, two symbols, quantities that grow, shrink, turn and end, bars that do not come, a venue that fills in part, answers
  late or not at all, a death of the process and a restart, a halt and a stop. What is due and what may go out is worked out
  by the test itself from what the venue got. `EXP-R4` to `EXP-R9` are checked again for every order, with the orders of
  earlier runs counted.
* **`EXP-R2`** draws the choice of a strategy, of an account and `none`, and roll backs, and looks at which profile a bar
  takes.
* **Whole sessions.** A real session on the venue of `venue_double.py`: the choice changes, or `live stop` answers, at a
  drawn request of the venue, with a run that works. After the end nothing more is sent, and after the answer of `live
  stop` nothing is cancelled either (`LIV-R18`).

**The model.** `BarSpec` of `proofs/tla/ExecProfile.tla` holds the runs of a session over bars: two symbols, a decision, a
settle, a fill, a lapse, an end, a crash and a restart, a halt and a stop between any two steps. Eight properties, each of
which breaks when the protection it is about is switched off. The recorded runs of the real code are nine stories of
`test_live_profile_rules.py`, with a crash, a halt, a stop, a lost answer to a cancel and a send without an answer.

What the rules mean here:

* "Nothing of it is open while a bar is decided" means no order of a run that still works: each is taken back and its result
  read first. An order whose result cannot be read keeps the bar from being decided.
* "Goes on by the same clock" means the start, the slices and the latest end stay; the quantity of the order is what was
  filled and what is still wanted.

Not covered:

* A person who sends, changes or cancels an order of a run at the venue.
* A venue that shows an order as final and fills it later. An acknowledgement that says `CANCELED` or `EXPIRED` is believed, as
  in section 3.24.
* `vth exec run` orders that a person started on an account with a session.

## 4. The gate

The gate is the script `logic_gate.py`. It is not part of this repository, so that a change cannot
change its own judge. The environment variable `LOGIC_GATE` names it; the message of a missing gate says
where to get it and which commit was tested. It needs Lean and the TLA+ checkers once per machine
(`logic_gate.py setup`). Every run checks TLA+ with everystate; the full set also asks TLC, the
reference, which needs Java.

| Command | What runs |
|---|---|
| `make logic`, also the last step of `make check` | the quick set of each manifest: property tests, proofs, shared cases, the small model, recorded runs |
| `make logic-full`, also in `make check-all` | the same, the larger model, TLC's word on both models and each recorded run, every planted fault and a second check of the proofs |
| `make logic-save` | writes the saved answers and runs of `logic.json` again, after a change on purpose; the Rust manifest has none |
| `python3 "$LOGIC_GATE" run --manifest crates/vt-core/logic.json` | the quick set of the Rust manifest alone; with `--full` every planted fault too |
| `python3 scripts/logic_changed.py` | only says whether a proved file changed, and of which manifest |

1. The gate runs only when the branch changed a **proved file** since the merge base with
   `origin/main`, uncommitted files included, and only for the manifest whose file it is: a file that its
   `covered` names, the manifest itself, and
   - for `logic.json` a file of `proofs/` or `tests/logic/`,
   - for `crates/vt-core/logic.json` a file `crates/vt-core/tests/logic_*.rs`, or `ranges.json`, which
     belongs to both.

   `covered` lists the files that hold the proved functions and those they call. When both run, a broken
   rule in either one fails the step.
2. Otherwise the step prints `logic: not run, no proved file changed since <sha>` and passes. It needs no
   tool.
3. When a proved file changed and the gate, Lean, Java (full set) or a checker is missing, the step fails. It fails too
   when there is no `origin/main` to compare with. The Rust manifest needs `cargo` and none of the others.
4. Exit 0 of the gate: every rule holds or is known broken, and every safeguard passed. Exit 1: a rule
   or a safeguard broke. Exit 2: something was not shown. Only 0 passes.
5. The gate works in a copy of the checkout. `logic.json` builds no Rust: its copy uses the extension that
   is installed in the active environment, as `pytest` does (`tests/logic/core.py`), so run
   `maturin develop` first after a Rust change. The Rust manifest builds `vt-core` in a copy of its own;
   the first time takes minutes.
6. A rule, a generator, a time limit or an outcome count is never weakened to get a pass. A rule that
   the code breaks is a bug: fix it, or mark it `known_broken` with the link of an open issue.
7. Each pytest suite of a manifest has the option `-o faulthandler_timeout=0`. Every other pytest run
   prints all stacks when a test takes over 300 s; with Python 3.11 to 3.13 that print can crash the
   worker, and the gate would call the rule broken. The time limits of the gate stay as they are.
8. The gate runs up to six suites at once, and a suite ends with its slowest worker. A pytest-xdist worker
   holds the test it runs and the next one, and no other worker takes that one over. So the suites of
   `ORD`, `SEND` and `LIV-R10` to `LIV-R19`, those of the comeback too, where a few tests take nearly all the time, have
   `--maxschedchunk=1`, which hands out one test at a time, and their files keep short tests between two
   long ones.
   A test that writes a home for each case keeps it in memory (`/dev/shm`), because the store waits for
   the disk at every commit, and on a shared computer the disk is busy. A suite whose tests ask only for a
   temporary folder gets that from its command: `TMPDIR=/dev/shm` for `tests/cli/test_live_process.py`.
   Where there is no `/dev/shm`, Python takes its usual temporary folder.
   Each file of `tests/logic` runs in exactly one suite of `logic.json`: `tests/test_logic_changed.py` checks it. The
   first suite names the folder and leaves out every file that another suite names, so a new file runs there until it
   gets a place. The first three suites have `--maxschedchunk=1`, too. None of them takes more than half of its time
   limit alone on the build computer, so that a busy one still ends with a result. One that grows beyond that is split
   again, and its limit stays.
9. A test that is too long for one worker runs in parts (`@every(..., parts=2)`), as those of LIV-R10,
   LIV-R14, LIV-R15, LIV-R17 to LIV-R19 and LIV-R22 do. Each part draws from a seed of its own, and together they are all the
   cases of the rule. A part that fails prints the command that repeats it, with its `LOGIC_SEED`. A part that
   holds passes only when every other part is in the run too; else it is skipped, and the gate says that the
   rule is not proved.

A pull request that changes a proved file holds the `## Logic proof` section that `make logic-full`
prints, unchanged.

## 5. The check of a package

```bash
python -m vector_trading.extensions.logic --type <kind> --entry <folder>
```

`<kind>` is `execution` (sections 5.1 to 5.5), `connector` (5.6), `profile` (5.7) or `harness` (5.8). `<folder>` is a package folder with a
`pyproject.toml`, or a folder of version folders; then every version is checked. The exit codes of section
5.4 are those of every kind.

### 5.1 The rules

| ID | Rule |
|---|---|
| `PKG-EXE-R1` | Pure: the same (parent, constraints) gives the same plan and the same (snapshot, state) the same decision, in two fresh processes |
| `PKG-EXE-R2` | A package's `validate` refuses a parent off the step with `EXEC_PARAM`, and each plan it returns passes `validate_plan` |
| `PKG-EXE-R3` | In every state the runtime can present (constraints unchanged since the plan), `decide` returns one Decision and never raises. A Send passes `_decided` and `_check_child`; `Wait(until)` has until > `snapshot.at` |
| `PKG-EXE-R4` | `next_step` gives exactly one legal step for every view the run can present, never raises, asks for no more than may go out, and gives the same answer in two fresh processes. |
| `PKG-EXE-R5` | A run comes to an end: when every order fills at once, the whole order is placed inside the window. |

The last two are asked of an algorithm of contract revision 2 only. One of revision 1 is asked exactly what it was asked
before, and its result does not name them.

An error of `validate` or `plan` that is not an `EXEC_*` error breaks PKG-EXE-R2: the runtime has no
refusal for it. A refusal with an `EXEC_*` code is always allowed for a parent on the step.

### 5.2 The cases

- 1,000 parents per algorithm (`--cases`, or a higher `LOGIC_CASES`), from a fresh seed that is printed;
  `--seed` repeats a run.
- Every accepted parent comes back with a part of a step more, and must then be refused.
- Options are drawn from `options_schema`. A `str` or `enum` option is left out, because only the author
  knows its values: an algorithm that requires one is not proved.
- A plan is walked as the runtime walks it, a `Wait` followed to its time. Then `decide` is asked about
  states the walk does not reach: a dry run, a second attempt with fills, a reading before and after a
  due time, and the end of the plan.
- An algorithm of revision 2 is also walked through runs by an execution profile, the examples of the two rules first:
  100 in which anything may happen to an order and to the quote (PKG-EXE-R4), and 100 in which every order fills at once and
  nothing but the pace holds the order back (PKG-EXE-R5). With more cases it is a tenth of them for each kind.
  The property tests walk an even pace through runs of both kinds. One run asks about 22 views, or 7 when every order fills
  at once, so it is counted as five cases: 20,000 runs of each kind in the gate.

### 5.3 How it runs

- The package's code runs in a child process with an empty home and no variable of the user. It only
  answers; the check draws the cases and judges the answers.
- The judges are the core's own `check_parent`, `validate_plan`, `_decided` and `_check_child`, and the
  walk is `run_algo`. A step is judged by `step_check.ask`. No rule is written twice.
- For PKG-EXE-R1 a second fresh process with another `PYTHONHASHSEED` gets every question again, the
  last one first. The text of an error is not compared. A step that differs breaks PKG-EXE-R4.
- Like `lint_algo` this is a review gate, not isolation (Spec 35 section 12).

### 5.4 The result

One line per finding, `RULE-ID path:line message`, then a summary with the number of cases and the seed.

| Exit | Meaning |
|---|---|
| 0 | every rule holds |
| 1 | a rule is broken |
| 2 | a rule is **not proved**: no entry point, a failed import, no answer within 10 s, too few accepted parents (under 1 in 20), `--static`; or the arguments are wrong |

"Not proved" is never a pass.

### 5.5 Fixtures

`vector_trading/extensions/logic/fixtures/execution/` holds one package per outcome: `good` keeps every
rule, `not-pure` breaks PKG-EXE-R1, `off-step` and `short-plan` break PKG-EXE-R2, `wait-past` and
`send-other-slice` break PKG-EXE-R3. Five are of contract revision 2: `steps` keeps every rule, `steps-too-much`,
`steps-wait-past` and `steps-not-pure` break PKG-EXE-R4, and `steps-short` breaks PKG-EXE-R5. They ship in the wheel, so an installed core can run its check on
them.

### 5.6 A connector package

| ID | Rule |
|---|---|
| `PKG-CON-R1` | The core runs every behaviour of `ConnectorContract` against the package's connector and its own transport. Nothing is overridden or skipped in the package's code; a skip raised by core code for a reason the core names counts as not applicable |
| `PKG-CON-R2` | Whatever the transport injects, one `submit` call makes at most 1 venue write, and a repeated id makes 0 (the guard of A-CON-1) |

- The package brings a subclass of `ConnectorContract` ([Spec 33](33_LIVE_CONNECTORS.md) section 9), in `src`
  or in its tests, for each connector class of its entry point. The check finds them by itself. A connector
  that none of them builds is not proved; a subclass that a test makes of it does not count.
- The core's own behaviours run, whatever the package defines. A package may define the hooks that
  `CONTRACT_HOOKS` in `contract.py` lists, and other names of its own, such as a fixture for its mock venue.
  A definition of any other member of the contract breaks PKG-CON-R1, in a class that is mixed in too; so do
  a `skip` or `xfail` mark, a skip raised outside the core, a `conftest.py` and a pytest plugin.
- The package's code runs in one child process, as in section 5.3. A connection is refused there, and asking
  for one breaks PKG-CON-R1: all traffic of a behaviour goes through the transport of the suite.
- For PKG-CON-R2 the check submits 1,000 orders per suite (`--cases`), 20 on each fresh connector, and reads
  `transport.writes` before and after each call. The first 20 send an id under each failure that the transport
  can inject, `rate_limited`, `unavailable`, `rejected` and `halted`, and repeat it; the others are drawn from
  the seed, and about half of them repeat an id.
- "A repeated id makes 0" is about an id that was acknowledged, or that reached the venue and whose outcome is
  unknown. After a clear refusal (`ORDER_REJECTED`, `ACCOUNT_HALTED`), or when the first call never reached
  the venue, the id is free, and its repeat makes at most 1.
- A transport that counts no write at all shows nothing, so PKG-CON-R2 is then not proved. A connector that
  takes no orders keeps it. A behaviour or a submit may take 60 s.

`fixtures/connector/` holds `good` and `live-only`, a connector of a venue with no test environment, which
keep both rules; `override` and `skip`, which break PKG-CON-R1; and `double-write`, which sends an order
again when no answer comes and breaks PKG-CON-R2.

Not covered: a real venue, whether the package's mock answers as the venue does, and a mock that miscounts its
writes.

### 5.7 A profile package

| ID | Rule |
|---|---|
| `PKG-PRO-R1` | Every number of a profile (lot, tick, `min_notional`, fees, leverage) lies in `ranges.json`, the ranges REC-R1 to ACC-R2 are proved over |

- A profile has no code, so nothing runs, and `--static` changes nothing. The core's loader reads the file: the
  `src/profile.yaml` of a release, the `profile.yaml` of a version folder, or a profile alone. A folder with
  neither, named like a built-in profile, only lists it, and the core's file is judged. A profile the loader
  refuses is not proved.
- `lot_size`, `min_qty`, `min_notional`, `tick_size`, the two fees and `max_leverage` are compared as exact
  decimals with the range and the 12 decimal places of section 3.10. A finding names the field, its value and
  the allowed range. The summary counts the numbers compared.
- A number that only the book engine uses breaks nothing: `contract_multiplier`, `fee_per_contract`,
  `initial_margin_pct`, `maintenance_margin_pct`, `sell_tax_bps` and `settlement_days`. Each one that is set
  gets a line `not claimed: ...: no rule covers it yet`.
- A number that no list knows, such as a new field of [Spec 07](07_MARKET_PROFILES.md), is not proved.

`fixtures/profile/` holds `good` and `thirteen-places`, whose lot of 0.0000000000001 breaks the rule.

### 5.8 A harness package

| ID | Rule |
|---|---|
| `PKG-HAR-R1` | Pure: the same turn gives the same words, and the same lines give the same events, in two fresh processes. |
| `PKG-HAR-R2` | Whatever the program prints, cut anywhere, the reader never raises, and the turn ends with exactly one answer or one error. |
| `PKG-HAR-R3` | The class asks for nothing that its manifest does not state: program names, environment names, files and fields. |

- The check needs the saved answers of the package, `tests/harness_answers.json`
  ([Spec 29](29_CHAT_HARNESSES.md) section 10.7). Its cases are 1,000 turns (`--cases`) drawn around them: the saved
  output with lines that are repeated, left out, changed, cut anywhere or of another program, and ends of several exit codes.
  A package without saved answers is not proved.
- The package's code runs in a child process, as in section 5.3, and for PKG-HAR-R1 a second one with another
  `PYTHONHASHSEED` gets every question again, the last one first. **No program is started**: the output is a list of lines.
- PKG-HAR-R3 compares the class with the table `[tool.vth.harness]` ([Spec 41](41_EXTENSION_INTERFACES.md)
  section 5.4): the programs, the variables, and folder, file and fields of `settings` and of `models_file`.

`fixtures/harness/` holds `good`; `set-order`, whose words come in the order of a set and break PKG-HAR-R1; `raises` and
`no-end`, which break PKG-HAR-R2; and `asks-more`, whose class names a program that its manifest does not,
which breaks PKG-HAR-R3.

Not covered: whether the saved output is what the real program prints today.

## 6. Acceptance checklist

- [x] `make logic` with no proved file changed prints the not-run line and passes without a gate.
- [x] A change of only the Rust files runs only the Rust manifest, one of only the Python files only
      `logic.json`.
- [x] Each generator of the money rules draws exactly the ranges of `ranges.json`, which hold the
      built-in profile and the five of the official plugins.
- [x] `market` closes a position on the fake connector while three installed packages are broken, and imports
      none of them.
- [x] A changed proved file without `LOGIC_GATE` fails and names the gate's source and commit.
- [x] The full set exits 0, notices every planted fault and shows no broken rule.
- [x] The model accepts every recorded run of the real runtime and refuses each damaged copy; the
      processes die after the plan row, after each send and after each other journal row.
- [x] An order just inside each limit is sent once; one just outside sends nothing and names the limit.
- [x] Two processes that submit one id, one of them killed at any step and started again, give the venue one
      write at most.
- [x] The same batch of bars sent twice is written once; an open bar and a bar before its symbol's
      first one are never written.
- [x] Each bad fixture exits 1 with its own rule; the good one exits 0.
- [x] A wheel installed in an empty environment runs the check on its own `off-step` fixture, exits 1
      and prints PKG-EXE-R2.
- [x] A connector made from the venue template passes the check of a connector package.
- [x] The built-in profile and the five of the official plugins pass the check of a profile package.
