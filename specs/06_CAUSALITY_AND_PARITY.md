# Spec 06: Causality, Lookback and Backtest-Paper Parity

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | M2 (a minimal prefix test ships in M1 with the first backtest) |
| **Owner lane** | ENG (checker), SER (guard) |
| **Code** | Python over `_core`: `vector_trading/services/check.py` (prefix test, lookback; it re-evaluates the alpha), `vector_trading/services/check_process.py` and `vector_trading/host/lookahead_child.py` (one fresh process per evaluation), `vector_trading/services/parity.py` (the run against a fresh process), `vector_trading/cli/commands/backtests.py` (the `check` command); Rust: `crates/vt-frame/src/causality.rs` (guard) |
| **Depends on** | [04 Series API](04_SERIES_AND_DATAFRAME_API.md), [11 Registry](11_ALPHA_REGISTRY_AND_PLAYBOOK.md) |

---

## 1. Two questions this spec answers

| Question | Why it matters | Answered by |
|---|---|---|
| Does the alpha use data from the future? | A look-ahead makes a backtest worthless. | **Prefix test** |
| How many past bars does the alpha need so that a short window gives the same answer as full history? | The paper trading engine only holds a window. If the window is too short, live trades differ from the backtest. | **Lookback measurement** |

Both are properties of the alpha's *behaviour*. They are measured by running the alpha, not by
inspecting its code. This works for any alpha, including ones that use custom operators.

## 2. Definitions

Let `P` be a panel, `t` a bar time in `P`, and `alpha(P)[t]` the vector of raw outputs for all
symbols at `t`.

- `P[..t]` is `P` with every row after `t` removed.
- `P[t-L+1..t]` is the last `L` bar times of `P[..t]`.

**Prefix property (no look-ahead).** For every `t`:

```
alpha(P)[t]  ==  alpha(P[..t])[t]
```

**Lookback `L*`.** The smallest `L` such that for every tested `t`:

```
alpha(P[t-L+1..t])[t]  ≈  alpha(P[..t])[t]
```

**Comparison.** Two outputs match when, for every symbol,
`abs(a - b) <= atol + rtol * abs(b)` with `atol = 1e-9`, `rtol = 1e-6` (both configurable).
`null` is treated as `0.0`.

## 3. The prefix test

### 3.1 Algorithm

```
full = alpha(P)                                  # one evaluation
times = sample_times(P, k)                       # see 3.2
for t in times:
    part = alpha(P[..t])
    compare full[t] with part[t]                 # all symbols
    if mismatch: record (t, symbol, full value, part value)
```

### 3.2 Sampling

- `k` bar times, evenly spaced between 40% and 95% of the timeline, plus the last bar time that has
  at least one bar after it. The choice is deterministic for a given panel and `k`.
- `--full` tests every bar time. Use it for small panels or before paper trading.

| Caller | Default `k` |
|---|---|
| `vth backtest` and `vth optimize` (automatic pre-check) | 5 |
| `vth check` | 30 |

### 3.3 Result

- No mismatch: `PASS`.
- Any mismatch: `FAIL`. `vth backtest` stops with `LookaheadBiasError` and exit code 3 before
  simulating. The message lists the first mismatching bar, symbol and both values, and names the
  usual causes (a whole-column statistic, a custom operator that normalizes by the full sample).
- `--no-check` skips the automatic pre-check. The stored run is then flagged `checked = false`.

### 3.4 Limits (state these in the user docs)

- A sampled test can miss a look-ahead that only appears on bars that were not sampled. `--full`
  removes this limit at the cost of one alpha evaluation per bar.
- The test proves the alpha is causal **on this data**. A data file that itself contains future
  information (for example a fundamentals column stamped with the wrong date) is outside its reach.

### 3.5 One fresh process per evaluation

Every evaluation of the check (the full run, each prefix, each lookback window) runs in a new
process in which no alpha was loaded before (`vector_trading/services/check_process.py`, parent
side; `vector_trading/host/lookahead_child.py`, child side). A value an alpha keeps anywhere in a
process (its own module, another alpha's module, a custom operator from another file, an
attribute of a shared operator such as `ta.ts_ema.k`, a module imported by plain Python) cannot
reach the next evaluation, so the comparison of section 3.1 compares two independent runs.

- **Start.** `sys.executable -I -c <bootstrap>` (a frozen build: `sys.executable
  --vt-lookahead-child`), spawned, never forked, in its own process group (POSIX) or process
  group flag (Windows). The parent's `sys.path` is sent as absolute directory names, because `-I`
  drops `PYTHONPATH` and the current directory.
- **Environment.** The child keeps `PATH`, `HOME`, the Windows system and temporary-directory
  variables, `LANG`, `LANGUAGE`, `TZ`, `LC_*` and the `VT_` variables that place the home and
  restrict a bot: `VT_HOME`, `VT_ALPHAS_DIR`, `VT_DATA_DIR`, `VT_DB_PATH`, `VT_PROFILES_DIR`,
  `VT_BOT_ID`, `VT_BOT_ORIGIN`, `VT_BOT_DIR`, `VT_UNSAFE_IMPORTS`, `VT_DEBUG`. Nothing else
  passes: no `VT_CONNECTORS_KEY` or `VT_CONNECTORS_<CONNECTOR>_<FIELD>`, no `VT_CONNECTORS`, no
  server setting, no token of another program, no `PYTHONPATH`. A test lists every `VT_` name of
  the package and fails on a new one until it is kept or dropped here.
- **What the child loads.** The parent sends what it loaded, in load order: the source texts of
  its alpha files (with their unsafe-imports grant), the text of every module that registered an
  alpha or operator by a plain import (sent only after the parent compiled the file on disk and
  found the code of the registered function in it unchanged; the child checks the code hash
  again), and the recipe of a blend. An alpha or operator that cannot be loaded again (defined
  inside a function, in `__main__`, or not a Python function) is refused when it is the alpha
  under test (`ConfigError`: define it in a file of the alphas directory or at the top level of
  an importable module) and is replaced by a stand-in that raises when another alpha calls it.
- **Panel and parameters.** The panel is sent exactly: every column with its type, `datetime` as
  UTC nanoseconds, numbers as 8-byte floats with a validity mask (null and NaN stay apart), the
  order and the interval. A column of another type is refused. A parameter passes only when it
  is a plain number, text or boolean whose JSON round trip gives the same value of the same type.
- **Result.** The child writes one JSON object to its original standard output (what the alpha
  prints goes to standard error, which the child inherits). The parent reads at most 1 MiB plus
  40 bytes per row, runs nothing of it, and accepts only `{dtype, weights, seconds}` with the
  right length and item types (a boolean is not a number), or an error whose class is on a fixed
  list (any other becomes `AlphaError`).
- **Fail closed.** A child that cannot start is `InternalError`; a non-zero exit, a signal, no or
  malformed output, too much output or a timeout (600 s per evaluation) is `AlphaError`; wrong
  weights are `AlphaOutputError`. No report and no run is stored as passed. Cancelling kills the
  children; a child exits as soon as its standard input closes, so a parent killed with `SIGKILL`
  leaves none behind.
- **Parallelism.** Up to `min(4, CPUs)` children run at once; results are used in order, and a
  caller that stops early (the lookback measurement) stops the later children.

### 3.6 Parity of the run with a fresh process

The check vouches for the weights of a fresh process. With the check on, the weights the backtest
or optimization process actually simulates are compared, row by row in the same order, with those
of a fresh process on the same frame before anything is simulated, stored, scored or returned
(`vector_trading/services/parity.py`). Both null, both NaN, or two numbers within the check's
tolerance (`atol`, `rtol`) agree; null against a number, another type or another length is a
difference. A difference raises `LookaheadBiasError` (exit code 3); the run is stored as failed and
a later request runs it again.

| Path | Compared weights |
|---|---|
| `vth backtest` and every other caller of `run_backtest` (the server route, `vector_trading.api`) | the full run; the pre-check's fresh full-run weights are reused, so it costs no extra child |
| `vth optimize` sweep | every trial, one extra child per trial |
| walk-forward | every train trial and every test-fold evaluation, one extra child each |

`vth compare` and paper trading run no look-ahead check, before and after this change, so they
compare nothing.

This was chosen by the developer bot Jiren (stricter and reversible, not a decision of the CEO):
without it, an alpha that is causal in a fresh process and reads ahead after earlier runs of the
same process (a counter kept on `ta.ts_ema`) passed the fresh-process check and then ran its
look-ahead branch in the backtest.

### 3.7 Limits of the fresh process

- **Effect for users.** An alpha whose weights depend on earlier runs in the same process now
  fails the backtest and the optimization with the check on, even when each run is causal. An
  alpha defined in a function, in a notebook cell or in a script's `__main__` is refused by the
  check (`--no-check` still skips the pre-check; no new way to skip it was added).
- **Parity shows only** that the run's weights equal a fresh run of the same frame. It is not a
  second look-ahead test.
- **The child can tell that it is a check process** (its parent, its command line, its
  environment, standard output pointed at standard error). Unchecked code can behave differently
  there than in the backtest; parity catches a difference in the weights of the simulated run,
  not a difference in anything else the code does.
- **What the child loads is what the parent loaded.** A plain-import alpha's own module is sent
  verified; a module it imports in turn is imported again from disk in the child, and is not
  compared. A data file, a clock or the network the alpha reads is read again in each child.
- **It is not a sandbox.** The child runs the alpha with the user's rights, home and bot
  restrictions; it is isolated from the parent's memory, not from the machine.
- **Cost.** Each evaluation pays a process start and a reload of the alphas (see section 9).
- **Limits of a chat turn's evaluation step** (Spec 29 section 9.5): its CPU-time and data-size
  limits are per process, so they bound each evaluation process (up to `min(4, CPUs)` at once),
  not the step and its processes together. The step's wall-clock limit still bounds the whole
  check: its evaluation processes run in their own process group, which the step's group kill
  does not reach, and each exits as soon as the step that started it is gone (its standard input
  closes).

## 4. Lookback measurement

### 4.1 Algorithm

```
candidates = [32, 64, 128, 256, 512, 1024, 2048]      # --max-lookback extends the list
times      = sample_times(P, k=10), restricted to times with enough history
for L in candidates:
    ok = True
    for t in times:
        ref = alpha(P[..t])[t]
        win = alpha(P[t-L+1..t])[t]
        if not match(ref, win): ok = False; record worst difference; break
    if ok: return L
return None                                           # unbounded
```

The result is the smallest passing candidate. It is an upper bound on the true minimum; that is
intended (safe side).

### 4.2 Outcomes

| Outcome | Meaning | Action |
|---|---|---|
| `L*` found | The alpha is safe to run in paper trading with a buffer of `L*` bars. | Stored in the report. The paper trading engine uses `max(L*, declared lookback)`. |
| `None` | Output depends on the start of the data: a cumulative operator (`ts_obv`, `cumsum`, a latch that never resets) reaches the output directly. | `WARN`. The report lists which declared-`cumulative` operators exist in the library so the author knows what to look for. Paper and live modes refuse to start unless the alpha declares `lookback=` explicitly. |
| Panel too short | Fewer bars than the smallest candidate plus the sample range. | `SKIP` with a message. |

### 4.3 Declaring a lookback

```python
@register_alpha("trend_atr", lookback=400)
def alpha(df, fast_span: int = 10, slow_span: int = 30): ...
```

- A declared value is a promise by the author. `vth check` still measures and reports `FAIL` if the
  declared value is smaller than the measured one.
- The lookback can depend on parameters. `vth check --set slow_span=200` measures with those values.
  `vth optimize` does not re-measure for every combination; paper trading must run `vth check`
  with the final parameters.

## 5. Guidance for authors (goes into the skill and the docs)

| Pattern | Problem | Fix |
|---|---|---|
| `x / x.sum()` | No whole-column `sum` exists; if written through a custom route it uses the future | `ta.cs_scale(x)` |
| Min-max scaling over the whole series | Uses future extremes | `x.rolling(n).rank()` or `ta.cs_rank(x)` |
| `ts_obv(...) > 0` | Cumulative level depends on the first bar | `ts_obv(...).diff(20) > 0` or compare to its own `rolling(n).mean()` |
| `ts_ema(x, 200)` with a 300-bar paper trading buffer | About 5% of the weight still sits on the first bar | Let `vth check` report the lookback (about 2,000 bars for 1e-6) or use a shorter span |
| Entry/exit logic with `ffill` on a clipped Series | No nulls, so nothing is filled | `ta.ts_latch(entry, exit)` |

## 6. Parity between backtest and paper trading

**Statement.** For an alpha with measured lookback `L*`, evaluated in paper trading on a buffer of at
least `L*` bars per symbol, the raw output at the latest bar equals the backtest output at that bar
within the comparison tolerance.

Parity of *trades* additionally needs the same weight pipeline, the same reconciler and the same
account state. The backtest loop and paper trading both call the **same Rust step**
(`Simulator::step`, [Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) sections 3 and 6.2), so the first
two are one implementation, not two copies kept in sync. The account state is tested by the replay
test below. The check itself is Rust code that calls the alpha through the host seam
([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 7), so it can be tested with Rust fake alphas
that are deliberately causal or leaky.

**Replay parity test (M5, task `LIV-08`).** Run a backtest over a panel. Then feed the same panel bar
by bar into the paper engine with the paper broker configured with the same fill model. The two
fill lists must be identical in symbol, side, quantity and price, because both use the same
fill model and the same `NEXT_OPEN` timing.

## 7. `CheckReport`

```python
@dataclass(frozen=True)
class CheckReport:
    alpha: str
    params: dict
    data_fingerprint: str
    prefix_status: str            # "PASS" | "FAIL" | "SKIP"
    prefix_bars_tested: int
    prefix_mismatches: tuple[Mismatch, ...]    # first 20
    lookback_status: str          # "OK" | "UNBOUNDED" | "DECLARED_TOO_SMALL" | "SKIP"
    lookback_measured: int | None
    lookback_declared: int | None
    worst_difference: float | None
    alpha_eval_seconds: float     # one full evaluation
    def ok(self) -> bool: ...     # prefix PASS and lookback not DECLARED_TOO_SMALL
```

## 8. CLI

```bash
vth check --alpha sample_momentum                     # 30 bars, lookback measurement
vth check --alpha sample_momentum --full              # every bar
vth check --alpha trend_atr --set slow_span=60 --max-lookback 8192
vth check --alpha sample_momentum --json
```

| Flag | Default | Meaning |
|---|---|---|
| `--alpha`, `--strategy`, `--data`, `--set` | as in `vth backtest` | |
| `--samples N` | 30 | Bars for the prefix test |
| `--full` | off | Test every bar |
| `--max-lookback N` | 2048 | Largest window to try |
| `--no-lookback` | off | Prefix test only |
| `--atol`, `--rtol` | `1e-9`, `1e-6` | Tolerance |

Exit code `0` when `report.ok()`, else `3`.

## 9. Cost

Each alpha evaluation of the check runs in its own process (section 3.5), and parity (section 3.6)
adds one process per simulated evaluation. `k` is the sample count (section 3.2), `T` the trials of
a grid, `F` the walk-forward folds, `F_t` the test folds that evaluate a chosen combination
(`F_t <= F`) and `P` the pre-checks of an optimization (1, or 2 when the best combination is not
the first).

| Run, check on | Evaluation processes |
|---|---|
| Automatic pre-check (`vth backtest`) | `1 + (k + 1)` = 7 for `k = 5`; parity reuses the full run: `+ 0` |
| `vth check` default | `1 + 31` (prefix) `+` the lookback windows (up to `7 x 10`) |
| `--full` | `1 +` number of bar times |
| `vth optimize` | `T + 7P` |
| walk-forward | `T x F + F_t + 7P` |

These were counted in a run (a counter on every evaluation process): 7 for a backtest; 16
(`9 + 7`) and 23 (`9 + 14`) for a 9-trial optimization; 54 (`36 + 4 + 14`) for a 9-trial,
4-fold walk-forward; 1,501 and 5,001 for `--full` on 1,500 and 5,000 bar times; 60 and 61 for the
default `vth check`.

Measured on an AMD Ryzen 5 3600 (12 CPUs, 31 GiB), a shared host at load average 10 to 13 (one
`--full` run at 15), network cut. The panel is the generated sample panel; the alpha is two
`ts_sma` compared; the grid is 3 x 3 = 9 trials; walk-forward is rolling with 4 folds. Median of 3
runs in seconds, before (the code without fresh processes) and after:

| Run | 5 x 1,500 bars: before | after | 8 x 5,000 bars: before | after |
|---|---|---|---|---|
| `vth check` (default) | 0.32 | 1.75 (5.4x) | 0.97 | 4.25 (4.4x) |
| backtest, check off | 0.14 | 0.13 | 0.48 | 0.52 |
| backtest, check on | 0.20 | 0.51 (2.5x) | 0.63 | 1.40 (2.2x) |
| optimize, check off | 0.38 | 0.35 | 1.33 | 1.54 |
| optimize, check on | 0.40 | 1.56 (3.9x) | 1.58 | 5.20 (3.3x) |
| walk-forward, check off | 0.38 | 0.40 | 1.58 | 1.86 |
| walk-forward, check on | 0.55 | 4.69 (8.6x) | 2.42 | 9.80 (4.1x) |
| `vth check --full` (one run) | 5.12 | 29.38 (5.7x) | 86.0 | 374.4 (4.4x) |

With the check on, optimize and walk-forward were 3.3x to 8.6x slower in these runs; a run with the
check off costs about the same as before. One added process costs about 0.06 s of wall time on the
smaller panel and 0.15 s on the larger one (the added time of the counted optimize and walk-forward
runs over their added processes). **Extrapolation, not measured:** an optimization of 100 trials
would add about 114 processes, or 7 to 17 s; one of 1,000 trials about 1,014 processes, or 60 to
150 s.

Possible speed-ups, not built: start the next process before it is needed (it imports the package
but loads no alpha until it reads its request), or run a trial's parity process while the trial
evaluates in process, still comparing before anything is simulated or stored.

## 10. Acceptance checklist

- [ ] A test alpha that uses `shift(-1)` through `target_context()` misuse or through a deliberately leaky custom operator makes the prefix test `FAIL` with the first bad bar reported.
- [ ] A test alpha that returns `close / ts_sma(close, 20) - 1` measures lookback `32`.
- [ ] A test alpha that returns `close / ts_ema(close, 50) - 1` measures a lookback between 256 and 1024.
- [ ] A test alpha that returns `ts_obv(...)` directly reports `UNBOUNDED`.
- [ ] A declared lookback smaller than the measured one gives `DECLARED_TOO_SMALL` and exit code 3.
- [ ] `vth backtest` runs the pre-check by default and refuses to simulate on `FAIL`.
- [ ] `--no-check` skips it and the stored run has `checked = false`.
- [ ] Sampling is deterministic: two runs on the same panel test the same bars.
- [ ] The guard and the checker agree on the example alphas in [Spec 11](11_ALPHA_REGISTRY_AND_PLAYBOOK.md): all pass.

## 11. Tasks

`ENG-09`, `ENG-10`, `ENG-11`, `CLI-04`, `SER-06` on the [task board](23_TASK_BOARD.md).
