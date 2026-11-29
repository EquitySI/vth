# Spec 22: Roadmap and Milestones

| | |
|---|---|
| **Status** | Ready. No milestone has been accepted yet: `specs/acceptance/` holds only `prototype_audit.md` and no version is tagged. The records of section 6 are written when a release is cut. GitHub issues track the work ([Q-12](24_DECISIONS_AND_OPEN_QUESTIONS.md)). |
| **Audience** | Project manager first; everyone for orientation |
| **Related** | [23 Task board](23_TASK_BOARD.md), [21 Team workflow](21_TEAM_WORKFLOW.md), [24 Decisions](24_DECISIONS_AND_OPEN_QUESTIONS.md) |

---

## 1. Overview

Seven milestones. Each ends with something a person can run and check. M0 to M3 are version 1
(the research and simulation product). M4 to M6 are extensions. **Paper trading (M5) is the priority
extension and needs only M2**, so it can run in parallel with M3 ([D-31](24_DECISIONS_AND_OPEN_QUESTIONS.md)).

```
M0 Foundation ──► M1 Research core ──► M2 Trust ──┬──► M3 Research workflow ──► M4 Web UI
   contracts        first honest         risk,      │     optimize, store,
   frozen           backtest             checks,    │     JSON, skill
                                         Binance    │
                                         data       └──► M5 Paper trading ──► M6 Extras
                                                          (priority)           custom feed/broker,
                                                                               terminal UI
```

| Milestone | Name | Outcome in one sentence | Tasks | Effort (dev-days) |
|---|---|---|---|---|
| M0 | Foundation | The Rust workspace, the Python alpha host and `pbt` launcher, the design spike, contracts, CI and fixtures exist, so lanes can work in parallel. | 20 | 20.0 |
| M1 | Research core | A user backtests a Python alpha on crypto data from the Rust CLI and can trust the mechanics. Output is Markdown by default. | 66 | 86.0 |
| M2 | Trust | Stops, breakers, the causality checker, the wider indicator set, and datasets: download Binance public data with progress and cancel, list, show, preview and refresh them. | 33 | 44.0 |
| M3 | Research workflow | Parameter sweeps with out-of-sample reporting, run history, stable JSON, agent skill, installable wheels. | 16 | 21.5 |
| M4 | Web UI | The research workflow and the datasets page (download, refresh, progress, cancel) in a browser. | 14 | 24.0 |
| M5 | Paper trading | The same alpha runs bar by bar on Binance live bars (or a replay) against a simulated broker, with replay parity. | 12 | 22.0 |
| M6 | Extras | Custom feed and broker extension, optional terminal UI, backlog items. | 6 | 13.0 |
| | **Total** | | **167** | **230.5** |

Version 1 (M0 to M3) is 171.5 dev-days by this measure. These figures include the Rust binding tasks but not the 20 to 30% premium expected for the first Rust modules ([Spec 23](23_TASK_BOARD.md) section 1.0); the PM re-estimates after M0.

Effort is the sum of task sizes on the board (`S` = 0.5, `M` = 1.5, `L` = 4 days). It assumes the
developer has read the spec and excludes review, rework and waiting. For planning, multiply by
about 1.5. Elapsed time depends on how many lanes run in parallel
([Spec 21](21_TEAM_WORKFLOW.md), section 3, "parallel capacity").

## 2. Milestone details

Each milestone lists its goal, what is delivered, how many people can work at once, the exit
criteria, and a demo script that must run on a clean checkout.

### M0. Foundation

| | |
|---|---|
| **Goal** | Make parallel work safe: structure, names, tools. |
| **Delivers** | Repository layout; the six-crate Rust workspace and the PyO3 module `vector_trading._core` (`maturin develop` works, the `pbt` launcher runs); the spike and decision record (Series/alpha-host design, FFI cost, compile time, abi3); error mapping and Python-visible types; CI (Rust and Python); error tree; domain types; schema constants; architecture tests; frozen contracts (Spec 03 and the Python-visible API and host traits of Spec 25) as typed stubs; shared fixtures and fakes (`vt-testkit`); setup script; prototype audit |
| **Lanes active** | FND, RS, DOC |
| **People** | 2 to 3. Keep it small; the binding tasks are sequential and need one strong Rust developer. |
| **Needs from PM** | Q-01, Q-02, Q-11, Q-12, Q-14, Q-16, Q-17, Q-18 |

Exit criteria:

- [ ] `make check` passes locally and in CI on an (almost) empty implementation, including `cargo fmt`, `clippy`, `cargo test`, `cargo deny` and `maturin develop`.
- [ ] `maturin develop` builds the wheel and `pbt version` runs; a Python alpha is called from Rust threads and its `Series` calls release the GIL; the FFI cost per call is measured against the budget ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 14).
- [ ] Every module of [Spec 02](02_ARCHITECTURE.md), section 2 exists with signatures.
- [ ] The contract freeze review is held and [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) and the Python-visible API and host traits of [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) sections 6 and 7 are marked frozen.
- [ ] Fakes exist for the account and the profile, so M1 lanes can start against them.
- [ ] The prototype audit lists a verdict per existing module.

Demo:

```bash
bash setup.sh --no-dev && bash setup.sh      # checks the Rust toolchain, runs maturin develop
make check
pbt version
python -c "import vector_trading as vt; print(vt.__version__, sorted(vt.__all__)[:5])"
```

### M1. Research core

| | |
|---|---|
| **Goal** | The first backtest whose mechanics are right: per-symbol indicators, quantity steps and minimum order values, fees, next-bar fills, honest metrics. |
| **Delivers** | `Series` / `DataFrame` and tier-1 operators (Rust, with their Python classes); registry, discovery, import check and the alpha host; profiles and calendar, simulated account, reconciler, weight pipeline (mode, cap, gross), backtest loop, metrics, panel normalization and validation, sample generator, loader, store and result object; prefix pre-check; snapshot store for single runs; CLI `backtest`, `alphas`, `profiles`, `data`, `version`; loader, validator, sample generator; three playbook alphas; README |
| **Lanes active** | SER, TA, PRF, ACC, RSK, ENG, REG, OPT (store), CLI, DAT, DOC, QA, RS |
| **People** | Up to 10 in parallel after wave 1 (see the waves on the task board). The TA lane alone takes up to 6. |
| **Needs from PM** | Q-03, Q-04, Q-05, Q-08; review of D-24 and D-25 |

Exit criteria:

- [ ] Acceptance checklists of Specs 04, 07, 08 (without property tests), 10 (M1 parts), 11, 14 (without the fetcher) pass.
- [ ] Golden scenario `backtest_basic` passes and its arithmetic was checked by a second person.
- [ ] Invariants I1, I2, I3, I5, I7 hold on the sample data for the three playbook alphas.
- [ ] Built-in profile facts are verified (`PRF-08`) or the release notes list what is unverified.
- [ ] No prototype module that the specs replace remains (`ACC-05`, `OPT-04`, `CLI-10`, `PRF-07`, `REG-07`).

Demo:

```bash
pbt data sample -o /tmp/panel.parquet --seed 7 && pbt data validate /tmp/panel.parquet
pbt profiles show binance_spot
pbt profiles calendar binance_spot --from 2026-03-01 --to 2026-03-07  # 24x7: all seven days
pbt alphas list
pbt backtest -a sample_momentum                                      # summary with assumptions block
pbt backtest -a sample_momentum --set lookback=25 --json | python -m json.tool | head -40
pbt backtest -s tests/fixtures/alphas/leaky.py; echo "exit code $?"   # a deliberately leaky alpha: must print 3
```

### M2. Trust

| | |
|---|---|
| **Goal** | Everything needed to believe a result, plus real Binance data to run it on. |
| **Delivers** | Stops with the re-entry rule; circuit breakers; sector cap and balanced mode; `compare()`; lookback measurement and `pbt check`; positions frame; tier-2 operators and loop kernels; remaining playbook alphas; invariant suite; performance tests; remaining golden scenarios; `BinanceClient` and `pbt data fetch binance` with percent progress and cancel; dataset catalog with `pbt data list / show / preview / refresh`; signal handling; account property tests |
| **Lanes active** | ACC, RSK, ENG, TA, REG, CLI, DAT, QA |
| **People** | 5 to 7 |
| **Needs from PM** | Q-06, Q-07; review of D-18 and D-23 |

Exit criteria:

- [ ] Acceptance checklists of Specs 05 (tiers 1 and 2), 06, 08, 09, 10, 14 pass completely.
- [ ] All golden scenarios pass.
- [ ] Invariants I1 to I8 and I10 pass over every registered operator and playbook alpha.
- [ ] Performance budgets of [Spec 02](02_ARCHITECTURE.md), section 7 are met in the nightly job.

Demo:

```bash
pbt backtest -a trend_atr --max-gross-leverage 1                 # on the committed sample
pbt check -a trend_atr                                           # prefix PASS, lookback reported
pbt backtest -a cs_momentum --risk risk.yaml --compare           # raw, managed, benchmark side by side
pbt backtest -a liquidity_reversal -p binance_spot_longshort --position-mode long_short_balanced
pbt ta list | head
pbt data fetch binance --symbols BTCUSDT,ETHUSDT --interval 1h --from 2025-01-01 --to 2025-02-01 \
    -o data/demo_1h.parquet --instruments-out data/demo_instruments.parquet   # needs network; shows percent on stderr; Ctrl-C cancels, exit code 4
pbt data list                                                    # Markdown table of datasets
pbt data show demo_1h
pbt data preview demo_1h --limit 5
pbt data refresh demo_1h                                         # downloads the snapshot again
pbt data list --json | python -m json.tool | head
```

### M3. Research workflow

| | |
|---|---|
| **Goal** | Make research repeatable and scriptable; finish version 1. |
| **Delivers** | Grid syntax, constraints, experiment files; train/test split; sweep runner with parallel jobs; overfitting indicators; full snapshot store; CLI `optimize` and `runs`; NDJSON events; JSON Schema files for every output; agent skill with its test; user guides; end-to-end test |
| **Lanes active** | OPT, CLI, DOC, QA |
| **People** | 3 to 4 |
| **Needs from PM** | Decision to release version 1 |

Exit criteria:

- [ ] Acceptance checklists of Specs 12, 13 and 18 pass.
- [ ] Invariant I9 passes: every `--json` output validates against its schema.
- [ ] The end-to-end test passes on a clean checkout.
- [ ] An AI agent, given only the skill file and the sample data, completes the example session of [Spec 18](18_AGENT_SKILL_AND_SETUP.md), section 4 and reports test metrics next to train metrics.

Demo:

```bash
pbt optimize -a trend_atr \
    -g "fast_span=[8,10,12]" -g "slow_span=20..40:10" --constraint "fast_span < slow_span" -j 4
pbt runs list
pbt runs show <id> --order-by test_sharpe_ratio --desc
pbt runs export <id> --what equity --variant test --format csv | head
pbt optimize --config experiments/trend_atr_sweep.yaml --ndjson | head -5
```

**Version 1 is released at the end of M3.**

### M4. Web UI

| | |
|---|---|
| **Goal** | The M3 workflow in a browser, with charts. |
| **Delivers** | Next.js app: bridge, generated types, jobs with streaming, pages for backtest, optimize, runs, alphas, profiles and **datasets (list, preview, download, refresh, percent progress, cancel)**; `pbt ui` |
| **Lanes active** | WEB |
| **People** | 2 for the base (`WEB-01` to `WEB-07`), then up to 4 on pages |
| **Depends on** | M3 schemas frozen. Independent of M5. |

Exit criteria:

- [ ] Acceptance checklist of [Spec 16](16_WEB_UI.md) passes.
- [ ] A run started in the browser is visible in the terminal and the reverse.

Demo: `pbt ui --open`, open Datasets, download two symbols and watch the percent bar, cancel one
download and see the dataset unchanged, refresh a dataset, preview its rows; then run a backtest with
comparison, run a 12-combination sweep, open the stored run, cancel a running job.

### M5. Paper trading

| | |
|---|---|
| **Goal** | Run the alpha bar by bar with the same decisions as the backtest, on live Binance bars, without any real order. |
| **Delivers** | Bar buffer; replay feed; Binance live feed; broker protocol and contract tests; simulated broker; state store and control; paper loop; order checks; `pbt signal`, `pbt paper start / status / pause / resume / stop`; restart recovery; replay parity test |
| **Lanes active** | LIV |
| **People** | 3 |
| **Depends on** | M2 (risk, checker, Binance client). Independent of M3 and M4. |
| **Needs from PM** | A person to verify the Binance stream design (`LIV-12`); review of D-26 and D-31 |

Exit criteria:

- [ ] Acceptance checklist of [Spec 15](15_PAPER_TRADING.md), section 12 passes.
- [ ] Replay parity holds for every playbook alpha on the sample data.

Demo:

```bash
pbt signal -a cs_momentum --holdings holdings.csv --cash 10000
pbt paper start -a cs_momentum --feed replay:data/sample_crypto_panel.parquet --from 2025-01-01 \
          --speed max --cash 10000 --max-order-value 2000 &
pbt paper status
pbt paper stop --flatten
pbt paper start -a trend_atr --feed binance:BTCUSDT,ETHUSDT --interval 1h --cash 10000 \
          --max-order-value 2000                                  # needs network; run by hand
```

### M6. Extras

| | |
|---|---|
| **Goal** | Optional items, each decided on its own. |
| **Delivers** | Custom feed and broker registry with a worked example (`LIV-13`); terminal UI (if wanted); tier-3 operators on request; walk-forward and deflated Sharpe |
| **People** | 1 per item |
| **Needs from PM** | A go/no-go per item. A broker that places real orders needs its own design review first (not planned). |

There is no single exit for M6. Each item closes with its own spec checklist.

## 3. Lanes per milestone

Number of tasks per lane and milestone (from the task board).

| Lane | M0 | M1 | M2 | M3 | M4 | M5 | M6 | Total |
|---|---|---|---|---|---|---|---|---|
| FND | 13 | | | | | | | 13 |
| RS | 6 | 2 | | 1 | | | | 9 |
| SER | | 7 | 1 | | | | | 8 |
| TA | | 9 | 6 | | | | 1 | 16 |
| PRF | | 8 | | | | | | 8 |
| ACC | | 5 | 1 | | | | | 6 |
| RSK | | 3 | 5 | | | | | 8 |
| ENG | | 8 | 5 | | | | | 13 |
| REG | | 6 | 2 | | | | | 8 |
| OPT | | 4 | | 7 | | | 1 | 12 |
| CLI | | 5 | 5 | 4 | | | | 14 |
| DAT | | 5 | 6 | | | | | 11 |
| LIV | | | | | | 12 | 1 | 13 |
| WEB | | | | | 14 | | | 14 |
| TUI | | | | | | | 3 | 3 |
| DOC | 1 | 2 | | 3 | | | | 6 |
| QA | | 2 | 2 | 1 | | | | 5 |
| **Total** | **20** | **66** | **33** | **16** | **14** | **12** | **6** | **167** |

`QA-04` (milestone acceptance) is listed once under M1 and is repeated at the end of every
milestone.

## 4. Staffing examples

These show how elapsed time changes with team size. They are illustrations, not commitments.

| Team | M0 | M1 | M2 | M3 | Version 1 total |
|---|---|---|---|---|---|
| 1 developer | ~5 weeks | ~26 weeks | ~13 weeks | ~7 weeks | ~51 weeks |
| 3 developers | ~3 weeks | ~9 weeks | ~5 weeks | ~3 weeks | ~20 weeks |
| 6 developers (people or AI agents with one human reviewer per two lanes) | ~3 weeks | ~5 weeks | ~3 weeks | ~2 weeks | ~13 weeks |

Basis: effort from section 1 times 1.5, five working days per week, and parallel work limited by
the waves on the task board. M0 does not speed up much with more people because it is sequential.
With AI agents writing most code, elapsed time is limited by **review capacity** and by the human
tasks (`PRF-08`, `ENG-14`, `QA-04`), not by typing speed.

## 5. Order of priorities when time is short

If the schedule slips, cut in this order (first cut first). Each cut is safe because later work
does not depend on it.

1. Tier-2 candlestick patterns (`TA-15`), then the rest of tier 2 except what playbook alphas use.
2. Parallel sweep execution (`OPT-11`).
3. The sector cap (the `RSK-03` sector part).
4. `NEXT_CLOSE` fills and the volume cap (keep `NEXT_OPEN` only).
5. The custom feed and broker registry (`LIV-13`) and the terminal UI.
6. Web UI (M4) entirely; the CLI is complete without it.

Never cut: the prefix test, the golden scenarios, the invariant suite, the train/test split, the
assumptions block. They are what makes the numbers worth reading.

## 6. Milestone acceptance procedure

1. All GitHub issues of the milestone are closed ([Q-12](24_DECISIONS_AND_OPEN_QUESTIONS.md)).
2. QA runs the acceptance walk-through ([Spec 20](20_TESTING_AND_QUALITY.md), section 11) and writes
   `specs/acceptance/M<n>.md`.
3. The demo script of the milestone runs on a clean checkout, executed by someone who did not
   write the code.
4. Open items become tasks. The PM accepts the milestone or sends it back.
5. A version is tagged ([Spec 21](21_TEAM_WORKFLOW.md), section 11).

## 7. What the project manager must decide, by milestone

| Before | Decide |
|---|---|
| M0 starts | Q-01 license, Q-02 metadata, Q-11 hosting, Q-12 tracker, Q-14 refactor or rewrite (after `FND-11`), Q-16 platforms, Q-17 version policy, Q-18 custom Python per-symbol functions |
| M1 starts | Q-03 who verifies Binance facts, Q-05 alias |
| M1 ends | Confirm D-24 (fill convention) and D-25 (sample symbols) |
| M2 starts | Q-06 candlesticks, Q-07 indicator source (D-18), D-23 balanced mode |
| M3 ends | Release version 1 |
| M2 ends | Start M5 (paper trading) in parallel with M3; D-26, D-31 |
| M5 starts | A person assigned to verify the Binance stream design |
| M5 ends | Which M6 items to fund (custom venue, terminal UI); Q-09 terminal UI |
