# Spec 06: Causality, Lookback and Backtest-Paper Parity

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | M2 (a minimal prefix test ships in M1 with the first backtest) |
| **Owner lane** | ENG (checker), SER (guard) |
| **Code** | Python over `_core`: `vector_trading/services/check.py` (prefix test, lookback; it re-evaluates the alpha), `vector_trading/cli/commands/backtests.py` (the `check` command); Rust: `crates/vt-frame/src/causality.rs` (guard) |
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

| Check | Alpha evaluations |
|---|---|
| Automatic pre-check | `1 + 5` |
| `vth check` default | `1 + 30` (prefix) `+ up to 7 x 10` (lookback) |
| `--full` | `1 + number of bar times` |

For the reference panel (30 symbols x 1,250 daily bars, tier-1 indicators) one evaluation is under
100 ms, so the default check finishes in a few seconds.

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
