# Spec 22: Roadmap and Milestones

| | |
|---|---|
| **Status** | Ready |
| **Audience** | Project manager first; everyone for orientation |
| **Related** | [23 Task board](23_TASK_BOARD.md), [21 Team workflow](21_TEAM_WORKFLOW.md), [24 Decisions](24_DECISIONS_AND_OPEN_QUESTIONS.md) |

---

## 1. Overview

Seven milestones. Each ends with something a person can run and check. M0 to M3 are version 1
(the research product). M4 to M6 are extensions.

```
M0 Foundation ──► M1 Research core ──► M2 Trust ──► M3 Research workflow ──┬──► M4 Web UI
   contracts        first honest         risk, margin,   optimize, store,   │
   frozen           backtest             checks          JSON, skill        ├──► M5 Paper trading ──► M6 Live broker,
                                                                            │                          terminal UI, extras
                                                        version 1 ──────────┘
```

| Milestone | Name | Outcome in one sentence | Tasks | Effort (dev-days) |
|---|---|---|---|---|
| M0 | Foundation | The skeleton, contracts, CI and fixtures exist, so lanes can work in parallel. | 13 | 12.5 |
| M1 | Research core | A user backtests an alpha on Vietnam stocks from the CLI and can trust the mechanics. | 62 | 90.0 |
| M2 | Trust | Margin markets, stops, breakers, the causality checker and the wider indicator set. | 35 | 47.5 |
| M3 | Research workflow | Parameter sweeps with out-of-sample reporting, run history, stable JSON, agent skill. | 15 | 20.0 |
| M4 | Web UI | The research workflow in a browser. | 12 | 21.0 |
| M5 | Paper trading | The same alpha runs bar by bar against a mock broker, with replay parity. | 11 | 19.0 |
| M6 | Live and extras | One real broker, optional terminal UI, backlog items. | 7 | 19.5 |
| | **Total** | | **155** | **229.5** |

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
| **Delivers** | Repository layout; CI; error tree; domain types; schema constants; architecture tests; frozen contracts as typed stubs; shared fixtures and fakes; setup script; prototype audit |
| **Lanes active** | FND, DOC |
| **People** | 1 to 2. Keep it small; this is sequential work. |
| **Needs from PM** | Q-01, Q-02, Q-11, Q-12, Q-14 |

Exit criteria:

- [ ] `make check` passes locally and in CI on an (almost) empty implementation.
- [ ] Every module of [Spec 02](02_ARCHITECTURE.md), section 2 exists with signatures.
- [ ] The contract freeze review is held and [Spec 03](03_DATA_MODEL_AND_CONTRACTS.md) is marked frozen.
- [ ] Fakes exist for the account and the profile, so M1 lanes can start against them.
- [ ] The prototype audit lists a verdict per existing module.

Demo:

```bash
bash setup.sh --no-dev && bash setup.sh
make check
python -c "import vector_trading as vt; print(vt.__version__, sorted(vt.__all__)[:5])"
```

### M1. Research core

| | |
|---|---|
| **Goal** | The first backtest whose mechanics are right: per-symbol indicators, lot sizes, settlement lock, fees, next-bar fills, honest metrics. |
| **Delivers** | `Series` / `DataFrame`; tier-1 operators; registry, discovery, import check; profiles and calendar; cash account; reconciler; weight pipeline (mode, cap, gross); backtest loop; metrics; result object; prefix pre-check; snapshot store for single runs; CLI `backtest`, `alphas`, `profiles`, `data`, `version`; loader, validator, sample generator; three playbook alphas; README |
| **Lanes active** | SER, TA, PRF, ACC, RSK, ENG, REG, OPT (store), CLI, DAT, DOC, QA |
| **People** | Up to 10 in parallel after wave 1 (see the waves on the task board). The TA lane alone takes up to 6. |
| **Needs from PM** | Q-03, Q-04, Q-05, Q-08; review of D-24 and D-25 |

Exit criteria:

- [ ] Acceptance checklists of Specs 04, 07, 08 (cash parts), 10 (M1 parts), 11, 14 pass.
- [ ] Golden scenario `backtest_basic` passes and its arithmetic was checked by a second person.
- [ ] Invariants I1, I2, I3, I5, I7 hold on the sample data for the three playbook alphas.
- [ ] Built-in profile facts are verified (`PRF-08`) or the release notes list what is unverified.
- [ ] No prototype module that the specs replace remains (`ACC-05`, `OPT-04`, `CLI-10`, `PRF-07`, `REG-07`).

Demo:

```bash
pbt data sample -o /tmp/panel.parquet --seed 7 && pbt data validate /tmp/panel.parquet
pbt profiles show vn_stock_hsx
pbt profiles sellable vn_stock_hsx --bought "2026-03-06 10:00"      # prints Tuesday 13:00
pbt alphas list
pbt backtest -a sample_momentum                                      # summary with assumptions block
pbt backtest -a sample_momentum --set lookback=25 --json | python -m json.tool | head -40
pbt backtest -s tests/fixtures/alphas/leaky.py; echo "exit code $?"   # a deliberately leaky alpha: must print 3
```

### M2. Trust

| | |
|---|---|
| **Goal** | Everything needed to believe a result and to cover leveraged markets. |
| **Delivers** | Margin account, funding, liquidation; price band; corporate actions; stops with the re-entry rule; circuit breakers; sector cap and balanced mode; `compare()`; lookback measurement and `pbt check`; positions frame; tier-2 operators and loop kernels; remaining playbook alphas; invariant suite; performance tests; remaining golden scenarios |
| **Lanes active** | ACC, RSK, ENG, TA, REG, CLI, DAT, QA |
| **People** | 6 to 8 |
| **Needs from PM** | Q-06, Q-07, Q-13; review of D-18 and D-23 |

Exit criteria:

- [ ] Acceptance checklists of Specs 05 (tiers 1 and 2), 06, 08, 09, 10 pass completely.
- [ ] All golden scenarios pass.
- [ ] Invariants I1 to I8 and I10 pass over every registered operator and playbook alpha.
- [ ] Performance budgets of [Spec 02](02_ARCHITECTURE.md), section 7 are met in the nightly job.

Demo:

```bash
pbt data sample --kind futures -o /tmp/fut.parquet --seed 7
pbt backtest -a trend_atr -d /tmp/fut.parquet -p vn_futures_vn30 --max-gross-leverage 1
pbt check -a trend_atr -d /tmp/fut.parquet -p vn_futures_vn30        # prefix PASS, lookback reported
pbt backtest -a cs_momentum --risk risk.yaml --compare               # raw, managed, benchmark side by side
pbt backtest -a liquidity_reversal -p us_equity --position-mode long_short_balanced -d /tmp/panel.parquet
pbt ta list | head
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
pbt optimize -a trend_atr -d /tmp/fut.parquet -p vn_futures_vn30 \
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
| **Delivers** | Next.js app: bridge, generated types, jobs with streaming, pages for backtest, optimize, runs, alphas, profiles; `pbt ui` |
| **Lanes active** | WEB |
| **People** | 2 for the base (`WEB-01` to `WEB-07`), then up to 4 on pages |
| **Depends on** | M3 schemas frozen. Independent of M5. |

Exit criteria:

- [ ] Acceptance checklist of [Spec 16](16_WEB_UI.md) passes.
- [ ] A run started in the browser is visible in the terminal and the reverse.

Demo: `pbt ui --open`, run a backtest with comparison, run a 12-combination sweep, open the stored
run, cancel a running job.

### M5. Paper trading

| | |
|---|---|
| **Goal** | Run the alpha bar by bar with the same decisions as the backtest, without real money. |
| **Delivers** | Bar buffer; replay feed; broker protocol and contract tests; mock broker; state store and control; live loop; order checks; `pbt signal`, `pbt paper`, `pbt live status / pause / resume / kill`; restart recovery; replay parity test |
| **Lanes active** | LIV |
| **People** | 3 |
| **Depends on** | M2 (risk, margin, checker). Independent of M4. |
| **Needs from PM** | Q-09, Q-10; review of D-26 |

Exit criteria:

- [ ] Acceptance checklist of [Spec 15](15_LIVE_AND_PAPER_TRADING.md), section 11 passes.
- [ ] Replay parity holds for every playbook alpha on the sample data.

Demo:

```bash
pbt signal -a cs_momentum --holdings holdings.csv --cash 500000000
pbt paper -a cs_momentum --feed replay:data/sample_vn30_panel.parquet --from 2025-01-01 \
          --speed max --max-order-value 200000000 &
pbt live status
pbt live kill --flatten
```

### M6. Live broker and extras

| | |
|---|---|
| **Goal** | Optional items, each decided on its own. |
| **Delivers** | First real broker adapter and feed (after a design review); terminal UI (if wanted); tier-3 operators on request; walk-forward and deflated Sharpe; data fetchers |
| **People** | 1 per item |
| **Needs from PM** | A go/no-go per item; the go-live checklist of [Spec 15](15_LIVE_AND_PAPER_TRADING.md), section 10 for real trading |

There is no single exit for M6. Each item closes with its own spec checklist.

## 3. Lanes per milestone

Number of tasks per lane and milestone (from the task board).

| Lane | M0 | M1 | M2 | M3 | M4 | M5 | M6 | Total |
|---|---|---|---|---|---|---|---|---|
| FND | 12 | | | | | | | 12 |
| SER | | 7 | 1 | | | | | 8 |
| TA | | 9 | 6 | | | | 1 | 16 |
| PRF | | 7 | 1 | | | | | 8 |
| ACC | | 5 | 4 | | | | | 9 |
| RSK | | 3 | 6 | | | | | 9 |
| ENG | | 8 | 7 | | | | | 15 |
| REG | | 6 | 2 | | | | | 8 |
| OPT | | 4 | | 7 | | | 1 | 12 |
| CLI | | 4 | 4 | 4 | | | | 12 |
| DAT | | 5 | 2 | | | | 1 | 8 |
| LIV | | | | | | 11 | 1 | 12 |
| WEB | | | | | 12 | | | 12 |
| TUI | | | | | | | 3 | 3 |
| DOC | 1 | 2 | | 3 | | | | 6 |
| QA | | 2 | 2 | 1 | | | | 5 |
| **Total** | **13** | **62** | **35** | **15** | **12** | **11** | **7** | **155** |

`QA-04` (milestone acceptance) is listed once under M1 and is repeated at the end of every
milestone.

## 4. Staffing examples

These show how elapsed time changes with team size. They are illustrations, not commitments.

| Team | M0 | M1 | M2 | M3 | Version 1 total |
|---|---|---|---|---|---|
| 1 developer | ~4 weeks | ~27 weeks | ~14 weeks | ~6 weeks | ~51 weeks |
| 3 developers | ~2 weeks | ~10 weeks | ~5 weeks | ~3 weeks | ~20 weeks |
| 6 developers (people or AI agents with one human reviewer per two lanes) | ~2 weeks | ~5 weeks | ~3 weeks | ~2 weeks | ~12 weeks |

Basis: effort from section 1 times 1.5, five working days per week, and parallel work limited by
the waves on the task board. M0 does not speed up much with more people because it is sequential.
With AI agents writing most code, elapsed time is limited by **review capacity** and by the human
tasks (`PRF-08`, `ENG-14`, `QA-04`), not by typing speed.

## 5. Order of priorities when time is short

If the schedule slips, cut in this order (first cut first). Each cut is safe because later work
does not depend on it.

1. Tier-2 candlestick patterns (`TA-15`), then the rest of tier 2 except what playbook alphas use.
2. Parallel sweep execution (`OPT-11`).
3. Sector cap and instruments table (`RSK-03` sector part, `PRF-05`).
4. `NEXT_CLOSE` fills and the volume cap (keep `NEXT_OPEN` only).
5. Crypto and US profiles (keep the two Vietnam families).
6. Web UI (M4) entirely; the CLI is complete without it.

Never cut: the prefix test, the golden scenarios, the invariant suite, the train/test split, the
assumptions block. They are what makes the numbers worth reading.

## 6. Milestone acceptance procedure

1. All tasks of the milestone are ticked on the board.
2. QA runs the acceptance walk-through ([Spec 20](20_TESTING_AND_QUALITY.md), section 11) and writes
   `specs/acceptance/M<n>.md`.
3. The demo script of the milestone runs on a clean checkout, executed by someone who did not
   write the code.
4. Open items become tasks. The PM accepts the milestone or sends it back.
5. A version is tagged ([Spec 21](21_TEAM_WORKFLOW.md), section 11).

## 7. What the project manager must decide, by milestone

| Before | Decide |
|---|---|
| M0 starts | Q-01 license, Q-02 metadata, Q-11 hosting, Q-12 tracker, Q-14 refactor or rewrite (after `FND-11`) |
| M1 starts | Q-03 who verifies market facts, Q-04 default cash, Q-05 alias, Q-08 price quotation |
| M1 ends | Confirm D-24 (fill convention) and D-25 (sample symbols) |
| M2 starts | Q-06 candlesticks, Q-07 indicator source (D-18), Q-13 dividends, D-23 balanced mode |
| M3 ends | Release version 1 |
| M5 starts | Q-09 terminal UI, D-26 scope of live trading |
| M5 ends | Q-10 first broker; schedule the M6 design review |
