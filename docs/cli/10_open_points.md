# 10. Open Points: Spec Contradictions, Gaps and Assumptions

The specs are authoritative. While writing `docs/cli/` the points below were found. Section A lists
places where specs **disagree**; section B lists **gaps** where a behaviour had to be assumed (tagged
**[proposed]** in the documents). Each should be ratified, or corrected, in the specs before the CLI
contract is frozen, through the process of [Spec 21](../../specs/21_TEAM_WORKFLOW.md) §6. Nothing in
`specs/` was changed.

## A. Contradictions

| # | Where | Conflict | What these docs use |
|---|---|---|---|
| A1 | [Spec 13](../../specs/13_CLI.md) §4.2 vs [Spec 10](../../specs/10_BACKTEST_ENGINE.md) §3 and D-31/Q-04 | `--cash` default is `1000000000` in Spec 13; `initial_cash` default is `10_000` in Spec 10 and the decision log. The experiment file in [Spec 12](../../specs/12_OPTIMIZATION_AND_SNAPSHOTS.md) §2.4 also shows `1000000000`. | `10000` |
| A2 | Spec 13 §4.1 vs [Spec 11](../../specs/11_ALPHA_REGISTRY_AND_PLAYBOOK.md) §3 | Spec 13: "one of `--alpha` / `--strategy` is required". Spec 11: `--strategy` plus `--alpha` is allowed when the file registers several alphas. | Spec 11 |
| A3 | Spec 13 §3.1 vs §3.4 | `--debug` is used in §3.4 but is not in the global options table. | Added to the global options |
| A4 | Spec 13 §2 vs [Spec 17](../../specs/17_TERMINAL_UI.md) | `vth tui` is not in the command tree. | Listed as deferred. `vth tui` exists now (`vector_trading/cli/commands/serve.py`, Spec 28) |
| A5 | Spec 13 §2 vs Q-05 | The tree says "alias: simulate"; Q-05 is still open about keeping it. | Hidden alias kept |
| A6 | Spec 13 §5 `vt.compare.v1` | Variants are "shaped like `vt.backtest.v1` without `run_id`" but `reused` makes no sense per variant. | Both removed |

## B. Gaps filled with proposals

### B1. Errors and exit codes

1. `AlphaError` (unknown `--set` name, bad parameter registration) and `PaperError` have no entry in the
   Spec 13 §3.4 table and would become `INTERNAL` (a bug). Proposed `ALPHA_ERROR` and `PAPER_ERROR`, exit 1.
2. Argument-parser usage errors exit with 2 by default, which collides with `INTERNAL`. Proposed:
   `CONFIG_ERROR`, exit 1.
3. **Failing reports** (`check`, `data validate`, `profiles validate`, `alphas lint`): the specs give
   both a data schema with `valid`/`ok` and an error code. Proposed: a failing report is the error
   envelope with the whole report in `error.details`, so `ok` mirrors the exit code
   ([01 §7](01_conventions.md#7-report-commands-check-validate-lint-proposed)). Alternative: data
   envelope with `valid: false` and a non-zero exit.
4. `runs delete` declined at the prompt exits 4 ("cancelled by the user"); without a terminal and
   without `--yes` it is `CONFIG_ERROR`.

### B2. Flags and behaviour

5. Date-only `--start`/`--end` compare with the bar's trading date; both inclusive.
6. `--no-save`: no database access at all, `run_id: null`, no reuse lookup.
7. `--benchmark` without `--compare` is `CONFIG_ERROR`. `--combine` with `--alpha` is `CONFIG_ERROR`; the
   stored alpha name is `combo(a=0.4,b=0.6)`.
8. `--instruments` is never auto-detected, even though `data/sample_instruments.csv` ships next to the
   sample panel.
9. `--curve-points` downsamples evenly and keeps the first and last point.
10. Flags missing from the specs: `--data-dir` (dataset commands), `--state` (paper), `--base-url`
    (`data fetch`), `--overwrite` (`data sample`, `data convert`), `--force` (`alphas new`,
    `profiles init`), `--instruments-out` (`data sample`), `--profile` on `data inspect`, risk flags on
    `signal` and `paper start`.
11. `data fetch` requires `-o`; with `--append`, `--from` is ignored and `--symbols`/`--interval` must match.
12. `runs export` defaults: `--what equity`, variant `main` else `train`, format from `-o` else `csv`;
    CSV to stdout is raw data (not Markdown); parquet needs `-o`.
13. `data sample` default bars for `5m` (8640) and the instruments file location.
14. `--ndjson` stage names and counts for `backtest` and `check`; `paper start` NDJSON events.
15. The holdings file format of `vth signal` (`symbol,qty[,avg_price]`) and that stops and breakers are
    not evaluated by a one-shot signal.
16. `vth ui` prints its `vt.ui.v1` document (`url`) only when the server stops; `profiles calendar` requires `--from` and `--to` and has a 3660-day cap.

### B3. Schemas

17. Schemas with no definition in Spec 13 §5: `vt.runs.export.v1`, `vt.runs.delete.v1`, `vt.alphas.new.v1`,
    `vt.alphas.lint.v1`, `vt.profiles.init.v1`, `vt.profiles.calendar.v1`, `vt.data.convert.v1`,
    `vt.data.sample.v1`, `vt.paper.control.v1`; and `data refresh` reusing `vt.data.fetch.v1`.
18. Inner shapes not defined: `events[]`, `Mismatch`, `split.train/test`, `Run`, `Session`, `OpenOrder`,
    `ta list params`.
19. Additive fields: `in_sample_only` (optimize), `severity` (data problems), `modified` (datasets),
    `positions_output` (signal).
20. Schema file naming (`backtest.v1.json`), JSON formatting (2-space indent), Markdown `null` as `-`,
    number patterns.

### B4. Implementation hazards

21. (Resolved.) The old concern was that a Python package re-exporting its API eagerly could not meet the `vth version` budget. The CLI is Python again ([Spec 28](../../specs/28_CLI_CORE_AND_CLIENTS.md)); `vector_trading/cli/runner.py` stays light, and the extension and the services are imported only when a command runs.

    _Original note:_ `vector_trading/__init__.py` re-exports the public API. If it is eager, `import vector_trading.cli.main`
    imports Polars and the engine first, and the `vth version` budget of 0.3 s
    ([Spec 13](../../specs/13_CLI.md) §9) cannot be met. Re-exports should be lazy (PEP 562). The file belongs to the
    FND lane.
22. The prototype database format is refused by the new store ([Spec 12](../../specs/12_OPTIMIZATION_AND_SNAPSHOTS.md)
    §5.5). The prototype's `alpha.sqlite3` must be moved or deleted before the first run.
