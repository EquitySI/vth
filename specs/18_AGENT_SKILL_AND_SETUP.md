# Spec 18: Agent Skill and Setup Script

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | Setup script in M0. Skill in M3 (it documents commands that must exist first). |
| **Owner lane** | DOC |
| **Code** | `setup.sh`, `skills/vector-trading/SKILL.md`, `README.md` |
| **Depends on** | [13 CLI](13_CLI.md), [11 Alphas](11_ALPHA_REGISTRY_AND_PLAYBOOK.md) |

---

## 1. Purpose

Two things make the first hour with the project smooth:

1. **`setup.sh`**: one command that leaves a new machine with a working environment, a sample data
   file and a `vth` command.
2. **An agent skill**: a short instruction file that teaches an AI coding agent how to write a
   correct alpha and how to drive the CLI, so that an agent can do research without reading the
   whole spec set.

## 2. `setup.sh`

### 2.1 Behaviour

```bash
bash setup.sh                    # core + dev tools
bash setup.sh --no-dev           # core only
bash setup.sh --with reference   # extra dependency groups (dev, reference)
bash setup.sh --link-cli         # also link vth into ~/.local/bin
bash setup.sh --link-skill DIR   # also link the skill into an agent's skills directory
```

| Step | Action | Notes |
|---|---|---|
| 1 | Check Python `>= 3.11` and the Rust toolchain (`rustc`, `cargo`, `maturin`) | Clear message with the found version, and how to install Rust (`rustup`) and maturin, otherwise |
| 2 | Create `.venv` if no virtual environment is active | Uses `uv venv` when `uv` is installed, else `python -m venv` |
| 3 | Build and install the package in editable mode | `maturin develop` (compiles the Rust workspace into `vector_trading._core` and installs the `vth` launcher), or `pip install -e ".[dev]"` (maturin is the build backend); extra dependency groups per `--with` (`--with reference`) |
| 4 | Create working directories | `data/`, `alphas/`, `profiles/`, `experiments/` |
| 5 | Generate the sample panel if missing | `vth data sample sample_panel --seed 7` writes `data/sample_panel.parquet`; skipped when that file exists |
| 6 | Smoke test | `vth version`, `vth data validate sample_panel`, `vth backtest -a sample_momentum -d sample_panel --no-save --json` must exit 0 |
| 7 | Optional links | Only with the flags above |
| 8 | Print next steps | Three example commands |

### 2.2 Rules

- **Nothing is written outside the repository unless a `--link-*` flag is given.** The default run
  does not touch the home directory. Steps 5 and 6 run `vth` with `VT_HOME` set to the repository
  and without `VT_DATA_DIR`, `VT_ALPHAS_DIR`, `VT_PROFILES_DIR` and `VT_DB_PATH`, so the sample
  lands in `data/` and the smoke test uses the repository's `alphas/`.
- The script is idempotent: running it twice changes nothing the second time.
- Every step prints one line. A failing step prints the command that failed and stops with a
  non-zero exit code.
- `--link-skill DIR` creates `DIR/vector-trading` as a symbolic link to `skills/vector-trading`.
  The directory depends on the agent tool; the README lists the usual locations. The script does
  not guess.
- No network access is needed after the dependencies are installed.

## 3. The agent skill (`skills/vector-trading/SKILL.md`)

### 3.1 Format

A Markdown file with YAML front matter:

```markdown
---
name: vector-trading
description: Write, check, backtest and optimize trading alphas with the vth command of Vector
  Trading Harness. Use when asked to create a strategy, test an idea on historical bars, sweep
  parameters, or inspect stored runs.
---
```

Length target: under 250 lines. An agent reads it on every use, so it must be short and exact.

### 3.2 Required content

| Section | What it must say |
|---|---|
| Workflow | The five steps: inspect data, write the alpha, `vth check`, `vth backtest`, `vth optimize`, then read results with `vth runs show`. Read the default text output; add `--json` only when a program must parse it. Datasets: `vth data list`, `vth data show`, `vth data download`, `vth data refresh` (the last two use the network: the skill names them in prose and runs them only when the user asks). |
| Alpha rules | One alpha per file named after the alpha; allowed imports; signature with typed defaults; return a Series from `df`; no whole-column statistics; no loops |
| Semantics in three lines | Time-axis methods run per symbol; `ta.cs_*` runs per datetime; output is a raw weight and the platform scales it |
| Patterns | Short code for: selection (`cs_top_n`), filter with `where`, entry/exit with `ts_latch`, long/short with `cs_demean` + `cs_scale`, reading a benchmark with `ta.ref` |
| Mistakes to avoid | The table in [Spec 06](06_CAUSALITY_AND_PARITY.md), section 5 |
| Choosing a profile | One line per built-in profile: market, account model, whether shorts are possible |
| Reading results | Which fields matter in `vt.backtest.v1` and `vt.optimize.v1`; always report test metrics next to train metrics; quote the overfitting warning when present |
| Error handling | The exit codes and the `error.code` values of [Spec 13](13_CLI.md) section 3.4, and what to do for each (for example `LOOKAHEAD`: fix the alpha, never skip the check) |
| Honesty rules | Never present in-sample results as expected performance; state the assumptions block; say when a result rests on few trades |

### 3.3 Things the skill must not do

- Name a flag that skips a check or a confirmation: not even to forbid it. The test refuses
  `--no-check`, `--unsafe-imports`, `--i-understand-live-risk`, `--yes`, `--force` and `--live`.
- Teach a command that places an order, uses a live venue or an account, starts a server, or
  shows a credential or a token. The skill covers research on stored bars.
- Contain example performance numbers or other result-like numbers.
- Repeat the operator catalog. It points to `vth ta list` instead.
- Use the old command name.

### 3.4 Keeping it true

A test (`tests/python/test_skill.py`), run by `make check`, reads `SKILL.md` as it is:

- Every fenced `bash` block holds exactly one `vth` command: no prefix, continuation line, second
  command or shell operator. The test runs them in file order through the Typer app, in a
  temporary home with the sample panel (`vth data sample sample_panel --seed 7`) and the skill's
  strategy files, and each must exit 0. `RUN_ID` stands for the newest stored run.
- A `bash` block may hold only a local, short command from the test's list; a command the skill
  names in prose but the test never runs (`vth data download` and `vth data refresh`: they use
  the network) is listed in the test with its reason. Every inline `vth` command must name an
  existing command and its existing options.
- Every fenced `python` block is a strategy file whose first line is `# alphas/<name>.py`; it must
  import, register exactly the alpha `<name>`, lint without errors and pass `vth check` on the
  sample panel. No other fence language is allowed.
- It checks the front matter, the length, the sections of 3.2 in order, the built-in profiles and
  the error codes against the code, and the rules of 3.3.
- Any connection that is not loopback fails the test, and no command may write into the
  repository.

If the CLI changes and the skill is not updated, CI fails.

## 4. Example agent session (illustrative)

The profile `vn_stock_hose` comes from the plugin `equitysi/vn-stock-hose`, which the user installed.

```text
User: Test a mean-reversion idea on the sample stocks and find a reasonable window.

Agent:
  1. vth data show sample_vn30_panel                   -> symbols, interval, date range
  2. writes alphas/bollinger_reversion.py
  3. vth alphas lint - < alphas/bollinger_reversion.py
  4. vth check -a bollinger_reversion -d sample_vn30_panel        -> prefix PASS, lookback 64
  5. vth compare -a bollinger_reversion -d sample_vn30_panel -p vn_stock_hose
                                                       -> raw against risk-managed: metrics, assumptions
  6. vth optimize -a bollinger_reversion -d sample_vn30_panel -p vn_stock_hose \
       -g "window=[15,20,25,30]" -g "k=[1.5,2.0,2.5]"
  7. reports: best training parameters, their test-period metrics, the rank correlation,
     and the overfitting warning if the CLI printed one
```

An agent names datasets by id and gives a file on standard input (`-`): a command that reads a
path the caller names reads it only when a person typed it on their own terminal
(`common.local_file`), so `vth data inspect FILE` and `vth alphas lint FILE` are refused to an agent.

## 5. README requirements

The README is the entry point for people. It must contain, in this order:

1. One paragraph: what the project is.
2. Quick start: `bash setup.sh`, then three commands.
3. A complete small alpha file.
4. A table of built-in market profiles.
5. A link to `specs/00_INDEX.md`.
6. Limits and non-goals in five lines ([Spec 01](01_OVERVIEW_AND_SCOPE.md), section 4.3).
7. License.

It must not contain performance claims, comparisons with other products, or example results that
look like real performance.

## 6. Acceptance checklist

- [ ] On a clean machine with Python 3.11, `bash setup.sh` finishes with exit code 0 and `vth backtest -a sample_momentum` works.
- [ ] A second run of `setup.sh` reports every step as already done.
- [ ] Without `--link-*` flags, no file outside the repository is created or changed (test in a container with a read-only home directory).
- [ ] `SKILL.md` is under 250 lines and contains every section in 3.2.
- [ ] `tests/python/test_skill.py` passes.
- [ ] The README sections exist in the required order and every command in it runs.

## 7. Tasks

`DOC-01` to `DOC-06` on the [task board](23_TASK_BOARD.md).

## 8. Generate examples

> Built ([D-114](24_DECISIONS_AND_OPEN_QUESTIONS.md)): `vth examples generate` and `vth examples
> status` (`vector_trading/services/examples.py`). The container's first start runs
> `docker/seed_examples.py` (`vth-seed-examples`, docs `docs/docker.md`), which calls
> `vth examples generate` once, so the steps exist once.

### 8.1 Goal

A new user opens vth and has something to work with: example alphas with their data, runs, an
optimization and bots. The PC's empty state offers it as one action, **Generate examples**
([Spec 16](16_WEB_UI.md) section 18.32), and the container's first start runs the same command.

### 8.2 What it creates

| # | Step | Creates | Command it runs |
|---|---|---|---|
| 1 | Copy the demo alphas | `demo_momentum`, `demo_reversion`, `demo_trend`, `demo_blend` in `<home>/alphas`, and the profile `sim_perp_example` they run with in `<home>/profiles`; a file that exists stays as it is | (a file copy from the wheel) |
| 2 | Simulated data | dataset `example_sim`: source `synthetic`, market `factor-sim`, symbols `ALPHA` to `HOTEL` (8), `1d`, 2021-01-01 to 2024-12-31, generated on the PC | `data download --id example_sim -s synthetic -m factor-sim ...` |
| 3 to 6 | One backtest per demo alpha | four runs on `example_sim` with profile `sim_perp_example` | `backtest -a <alpha> -d example_sim -p sim_perp_example` |
| 7 | A comparison | `demo_trend` raw against risk-managed | `compare -a demo_trend ...` |
| 8 | A train and test optimization | `demo_momentum`, `lookback` in 10, 20, 40, 60 | `optimize -a demo_momentum ... -g lookback=[10,20,40,60]` |
| 9 | A walk-forward optimization | `demo_reversion`, `window` in 2, 3, 5, 10 | `optimize -a demo_reversion ... --walk-forward rolling ...` |
| 10 | A department | `research` | `departments create research ...` |
| 11 to 13 | Three bots from templates | `demo-researcher`, `demo-backtester`, `demo-risk` | `bots create <id> --department research --template <template>` |
| 14 | A two-leg example book | the profiles `sim_stock_example` (kind `stock`) and `sim_future_roll_example` (kind `future`) in `<home>/profiles`, the dataset `example_fut` (market `futures-sim`: one index future whose bars carry a `contract`, rolled each month), the file `<home>/example_book.yaml`, and one run of the book `example_hedged`: long stocks (`demo_momentum` on `example_sim`) hedged by a short future, with a `ROLL` event | `backtest --book-json <the book>` |
| 15 | A guide | `<home>/EXAMPLES.md`: what was made and how to open it | - |

Step 14 is the two-leg example book on two simulated profiles, one of kind `stock` and one of kind
`future`, so every kind has an example ([Spec 07](07_MARKET_PROFILES.md) section 10.1, rule 9;
[Spec 10](10_BACKTEST_ENGINE.md) section 13). It first copies the profiles and the book file, as step 1
copies the alphas (a file that exists stays as it is), and makes `example_fut` itself: a download
keeps no `contract` column yet. Its text is `vector_trading/examples/book.py`.

> Changed by CCR-18-1 (FINAL-5514). The runs of the demo alphas use `sim_perp_example`, a made-up
> profile of kind `spot` in the same file: USDT, shorts, leverage 3, lot 0.001, fees of 5 and 2 bps.
> These are the numbers the examples always had, so every result is as before, and the examples need
> no plugin. Step 1 copies it, before the first step that reads it, and so does the first run of
> `vth examples setup` (section 8.6).

### 8.3 Commands

`vth examples generate [--force]` runs the steps in order as one job: `--ndjson` streams one
`vt.examples.step.v1` line per step, and the last line is the result `vt.examples.generate.v1`.
`vth examples status` answers `vt.examples.status.v1`. Both are gateway commands in local mode and in
the desktop allow-list; the `mobile` scope and every bot scope refuse `generate` (it creates bots and
runs heavy work, which start at the PC). Who may read `status` is in section 8.9.

```json
{"schema": "vt.examples.step.v1", "index": 3, "total": 15, "label": "backtest demo_momentum",
 "state": "ok", "error": null, "created": {"runs": ["r_9c41d2a7"]}}
```

```json
{"ok": true, "schema": "vt.examples.generate.v1", "data": {
  "already": false, "started": "2026-12-06T10:00:00Z", "finished": "2026-12-06T10:03:12Z",
  "done": 13, "failed": 1, "skipped": 0,
  "steps": [{"index": 1, "label": "copy the demo alphas", "state": "ok", "error": null},
            {"index": 12, "label": "create the bot demo-backtester", "state": "failed",
             "error": {"code": "TEMPLATE_NOT_FOUND", "message": "no bot template 'backtester'"}}],
  "created": {"alphas": ["demo_momentum", "demo_reversion", "demo_trend", "demo_blend"],
              "datasets": ["example_sim"], "runs": ["r_9c41d2a7", "r_1b7e30f5", "r_5a2c9d18", "r_e07f4b62", "r_3d8a1c90"],
              "optimizations": ["o_72b1e4c3", "o_c95f2a07"], "departments": ["research"],
              "bots": ["demo-researcher", "demo-risk"]},
  "guide": "EXAMPLES.md"}}
```

```json
{"ok": true, "schema": "vt.examples.status.v1", "data": {
  "generated": true, "at": "2026-12-06T10:03:12Z", "done": 13, "failed": 1, "running": false,
  "guide": "EXAMPLES.md", "fund": {"phase": "not_set_up", "...": "section 8.8"}}}
```

| Field | Type | Meaning |
|---|---|---|
| `already` | bool | true when the examples were generated before and `--force` was not given: nothing ran, and the other fields repeat the last result |
| `started`, `finished`, `at` | string | UTC `YYYY-MM-DDTHH:MM:SSZ` |
| `done`, `failed`, `skipped` | int | steps by outcome; `skipped` counts a step whose input failed (a backtest after the data step failed) |
| `steps` | list | every step of 8.2 in order (the example shows two of the fifteen) |
| `steps[].state` | string | `ok`, `failed`, `skipped`; the stream also sends `running` |
| `steps[].error` | object or null | the step command's `error.code` and `message` |
| `created` | object | ids of what exists after the run, by kind; an item that existed before is listed too |
| `running` | bool | a generate holds the home's lock |
| `guide` | string | path of the guide, relative to the home |
| `fund` | object | `status` only: where the example fund is (section 8.8) |

### 8.4 Rules

- **Safe to repeat.** A demo alpha file that exists is not overwritten. A run with the same inputs is
  reused, not computed again. A department or bot that exists counts as done. Without `--force`, a
  second call does nothing and answers `already: true`.
- **One at a time.** A home lock (`<home>/.examples.lock`); a second call while one runs fails with
  `EXAMPLES_BUSY` (exit 1).
- **A failed step never stops the others** that do not need its output; each failure is listed with
  its error, and the command exits 0. It exits 1 only when it cannot start (the home is not writable,
  `EXAMPLES_BUSY`).
- **Nothing leaves the PC.** The synthetic source generates the data locally; no step uses the
  network, a harness or an API key. Bots are created, not started.
- **The marker** `<home>/.examples-seeded` and the log `<home>/examples.log` keep their meaning for the
  container: its first start runs `vth examples generate` once unless `VT_EXAMPLES=0`.

### 8.5 Tests

- `tests/cli/test_examples_cmd.py`: the fifteen steps against a temporary home; a second call is
  `already: true`; `--force` reuses the stored runs; a failing step is listed and the rest run;
  `EXAMPLES_BUSY`; the stream's lines and the final result match the schemas.
- `tests/python/test_remote_scopes.py`: every examples command is refused for the phone.
- `tests/test_seed_examples.py`: the container script calls the command and keeps the marker rule.

### 8.6 The example fund: the manifest

> Built (FINAL-13): `vth examples list`, `setup` and `undo` (`vector_trading/services/examples_fund.py`,
> `examples_manifest.py`, `examples_state.py`).

The example fund is a whole team to look at: the alphas, data and runs of 8.2 with one book, and
twelve agents in five departments. `vector_trading/examples/manifest.json`
(`vt.examples.manifest.v1`) lists every item, and nothing else is made or removed:

| Items | What |
|---|---|
| alphas, dataset | the four demo alphas; `example_sim` |
| runs | a backtest of each alpha, the comparison of `demo_trend`, the optimizations of `demo_momentum` and `demo_reversion`, a backtest of the book |
| strategy | `demo_book`: a book of two legs, `demo_momentum` and `demo_reversion`, half each, kept as `<home>/demo_book.yaml`. A saved strategy version can never be deleted ([Spec 40](40_STRATEGIES.md)), so the example saves none |
| departments | `investment` (head `demo-cio`), `research`, `risk`, `data`, `operations` |
| agents | `demo-cio`, `demo-pm`; `demo-researcher`, `demo-analyst`, `demo-backtester`, `demo-perf`; `demo-risk`, `demo-risk-manager`; `demo-data-engineer`, `demo-data-steward`; `demo-paper`, `demo-ops`, each from a template of the package |
| not available | `execution-trader` and `compliance`: shown with a reason and never hired, because orders and sign-off stay with the person |
| schedules | the morning brief, the dataset check and the risk review, all paused |
| accounts | `fake:demo`, `binance-demo:demo` (Binance Demo Trading), `dnse-sandbox:demo` |
| guide | `<home>/EXAMPLES.md` |

**Nothing in it can trade.** An account is `fake` or a connector of the demo allowlist, proved to be
core's own class at the allowlisted host whether or not `VT_DEMO_ONLY` is on. Each change is one `vth`
command, and `examples_manifest.check_args` refuses every command that is not one of the example's
own, `--live`, any `--env` but `sandbox`, and a schedule that is not paused. No order is sent, no
account is enabled, no paper session or agent is started.

### 8.7 Commands

`vth examples list` (`vt.examples.manifest.v1`) shows the manifest without changing anything. An
account's `fields` say which credentials of `VT_CONNECTORS_<CONNECTOR>_<FIELD>` are set; `value` is
always the constant mask and a value is in no answer, event, log or file. `command` is what the person
types at the terminal, where the secrets are asked for:

```json
{"key": "binance-demo:demo", "venue": "binance-demo", "kind": "sandbox", "needs_otp": false,
 "fields": [{"name": "api_key", "label": "API key", "set": false, "value": "***"}],
 "command": "vth connectors add binance-demo --account demo"}
```

`vth examples setup` (`vt.examples.setup.v1`) makes the items in fifteen steps, and `vth examples undo`
(`vt.examples.undo.v1`) removes them in the reverse order, also in fifteen. Both are streams and run as
one durable job: a gateway call uses the gateway's own job, any other call opens one, so `vth jobs show`
finds it. The labels are the manifest's `steps` and `undo_steps`. With `--ndjson` each change is one line,
followed by a `progress` line whose `percent` never goes back:

```json
{"event": "step", "schema": "vt.examples.fund_step.v1", "job_id": "jb_0f3a91c27d4e",
 "step": {"index": 14, "label": "add the three example accounts", "state": "needs_secret",
          "reason": "2 of 3 accounts need a secret: binance-demo:demo, dnse-sandbox:demo", "error": null},
 "items": [{"kind": "account", "id": "dnse-sandbox:demo", "name": "dnse-sandbox:demo",
            "state": "needs_secret", "reason": "credentials not set on this PC", "error": null,
            "step": 14, "owned": false, "ref": null}]}
```

- **A missing secret is skipped, not asked for.** The account is `needs_secret` and the rest goes on; the
  next setup after the credentials are set adds it. A DNSE account that is there and not signed in is
  `needs_otp`, with the command that asks for the code.
- **A setup twice changes nothing.** An item that is there is `skipped` (`already there`). An item that
  failed never stops the ones that do not need it, and the next setup tries it again. The command exits
  0 with the phase `partial`; it exits 1 only when it cannot start (`EXAMPLES_BUSY`, whose details name
  the running job, or a home that is not writable).
- **An undo removes only what the setup made and nobody changed.** What stays says why in its item, and
  in the `reason` of its step:

  | Stays | `reason` |
  |---|---|
  | an item that was there before the setup | `there before the setup; left as it is` |
  | an agent whose name, description, instructions (`AGENTS.md` above its marker, `SOUL.md`, a `CLAUDE.md` or `QWEN.md` a person wrote), department, harness, model, reasoning, arguments, platform access or skills changed, or that was disabled | `changed since the setup; left as it is` |
  | a schedule with any changed field, a resumed one included | the same |
  | an alpha, dataset, strategy or guide whose file changed; a department or account made again under the same id | the same |
  | an agent that still has an example schedule | `still has schedules: <ids>` |
  | a department that still has an agent, of the example or of the person | `still has agents: <ids>` |

  An agent that nobody used is deleted for good. One that was only used (new chats, notes, files or
  schedules, no changed setting) goes to the trash. A home that was set up before the record held the
  settings of an agent or schedule cannot always tell: there an agent goes only when nothing in its
  folder changed and it is in its department, and a schedule only when it is what a setup adds today;
  any other stays as changed. What no `vth` command removes stays: the job's record, the audit log, the
  kept sources of the alphas, and the simulated bars that every download leaves in the shared store
  (`data/store`), which another dataset may read.
- An undo also removes the profile `sim_perp_example` that the runs use, while the file is what vth
  wrote and `vth examples generate` did not run in this home (its runs use it too). It is no item of
  the record.
- With `VT_DEMO_ONLY` on, `fake:demo` is skipped: that mode has no fake venue.
- `setup` records one `examples_done` alert when it made something or something failed; `undo` none.

### 8.8 Where a setup is

`<home>/.examples-fund.json` is written after every item, before its event is sent. A client that loads
later, or lost the stream, reads `fund` of `vth examples status`; `setup` and `undo` return the same
object:

| Field | Meaning |
|---|---|
| `manifest` | `vt.examples.manifest.v1` |
| `phase` | `not_set_up`, `running`, `set_up`, `partial`, `undoing`, `undone` |
| `job` | `{id, kind, started_at}` of the job that runs or ran last (`kind` is `setup` or `undo`), or null |
| `steps` | fifteen of `{index, label, state, reason, error}`; `state` is `waiting`, `running`, `done`, `skipped`, `needs_secret` or `failed` |
| `items` | each item `{kind, id, name, state, reason, error, step, owned, ref}`; `state` adds `needs_otp` and `not_available`; `owned` says an undo would remove it; `ref` is a run's id |
| `done`, `total` | the steps that ended, of 15 |
| `needs` | `{secrets, otp}`: how many accounts wait for the person |
| `created` | the ids of what the home has of the example, by kind |
| `busy` | another examples job (`generate`) holds the home |
| `finished_at` | when the job ended, or null |

A record that says a job runs while no process holds the home's lock was left by one that stopped: the
phase is `partial` and the running step `failed` with the code `LOST`. After a cancel the phase is
`partial` too. In both cases the next `setup` goes on and `undo` removes what was made.

### 8.9 Who may run it

| Caller | `list`, `status` | `setup`, `undo` |
|---|---|---|
| the person at the PC | yes | yes |
| the chief of staff, in a chat at the PC or on a schedule | yes | handed over: `BOT_CONFIRM_REQUIRED` with the command to type |
| the chief of staff, in a chat from a phone | handed over | handed over |
| a head, a bot, the `mobile`, `operator` and `worker` scopes | no | no |

So a person can say "set up the example fund" in the chat: the chief of staff shows what it holds and
which credentials are missing, by name only, and the person starts it.

### 8.10 Tests of the example fund

- `tests/python/test_examples_manifest.py`: the manifest is valid and each way to break it is named; no
  order, live, paper or unpaused command passes; a field never shows its value.
- `tests/python/test_examples_undo.py`: setup, setup twice, undo, what an undo leaves, a missing and a
  set credential, `VT_DEMO_ONLY`, a failed command, a cancel, a lost process, the job id.
- `tests/cli/test_examples_cmd.py`: a setup and an undo by real child processes on a temporary home.
- `tests/python/test_bots_scopes.py`, `tests/python/test_remote_scopes.py`: section 8.9.
