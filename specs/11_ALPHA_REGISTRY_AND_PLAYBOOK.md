# Spec 11: Alpha Registry and Example Playbook

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | Registry in M1. Playbook examples added as their operators land (M1 to M2). |
| **Owner lane** | REG |
| **Code** | Alphas are Python: `alphas/*.py`. The registry, discovery and import check are Rust: `crates/vt-app/src/{registry,import_check,alpha}.rs`, with the Python seam in `crates/vt-py/src/host.rs` ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 7); `crates/vt-cli/src/commands/alphas.rs` |
| **Depends on** | [03](03_DATA_MODEL_AND_CONTRACTS.md), [04](04_SERIES_AND_DATAFRAME_API.md), [05](05_TA_OPERATOR_CATALOG.md) |

---

## 1. Writing an alpha

```python
# alphas/sample_momentum.py
from vector_trading import DataFrame, Series, register_alpha, ta

@register_alpha("sample_momentum", description="Top 20% by 20-bar return, above the 50-bar EMA")
def sample_momentum(
    df: DataFrame,
    lookback: int = 20,
    ema_span: int = 50,
    top_pct: float = 0.20,
) -> Series:
    trend_ok = df['close'] > ta.ts_ema(df['close'], span=ema_span)
    momentum = df['close'].pct_change(lookback)
    eligible = momentum.where(trend_ok)                 # null where the trend filter fails
    rank     = ta.cs_rank(eligible)                     # nulls are not ranked
    return (rank >= 1.0 - top_pct) & trend_ok           # True = hold; equal weight after the pipeline
```

Rules for a strategy file:

| Rule | Detail |
|---|---|
| One alpha per file | The file name equals the alpha name: `alphas/<name>.py`. This avoids merge conflicts and makes discovery trivial. |
| Imports | Only `vector_trading`, `math`, `typing` and `__future__`. See section 4. |
| Signature | First parameter `df`. All others are keyword parameters with a type hint (`int`, `float`, `bool`, `str`) and a default. |
| Parameters live in the signature only | No parameter dictionaries in the decorator, no search grids in the file. |
| Return | One `Series` built from `df` ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 3). |
| Pure | No files, no network, no printing, no global variables. |

## 2. `@register_alpha`

```python
def register_alpha(
    name: str,
    description: str = "",
    *,
    lookback: int | None = None,       # declared lookback in bars (Spec 06)
    tags: tuple[str, ...] = (),        # free labels, e.g. ("momentum", "cross-sectional")
): ...
```

At import time the decorator inspects the function signature and stores an `AlphaSpec`:

```python
@dataclass(frozen=True)
class ParamSpec:
    name: str
    type: str            # "int" | "float" | "bool" | "str"
    default: Any

@dataclass(frozen=True)
class AlphaSpec:
    name: str
    description: str
    fn: Callable
    params: tuple[ParamSpec, ...]
    lookback: int | None
    tags: tuple[str, ...]
    source_file: str | None
    source_sha: str                      # sha256 of the source file

    def defaults(self) -> dict: ...
    def bind(self, **overrides) -> Callable[[DataFrame], Series]: ...
    def to_dict(self) -> dict: ...       # JSON-safe, without fn
```

| Behaviour | Rule |
|---|---|
| Name format | `^[a-z][a-z0-9_]*$` |
| Duplicate name | `DuplicateAlphaError` naming both source files. Re-importing the **same** file is allowed and replaces the entry. |
| Parameter without default or type hint | `AlphaError` at registration, naming the parameter |
| `bind()` with an unknown parameter | `AlphaError` listing the valid names |
| `bind()` type coercion | Values from the CLI are strings; they are converted using the declared type. `"12"` -> `12`, `"0.5"` -> `0.5`, `"true"` -> `True`. A failed conversion raises `ConfigError`. |
| The decorator returns the original function | So the alpha can still be called directly in tests |

## 3. Discovery

| Function | Behaviour |
|---|---|
| `discover_alphas(directory="alphas")` | Imports every `*.py` file in the directory (not recursive, skipping names starting with `_`). Returns the list of `AlphaSpec`. A file that fails to import is reported and skipped; the others still load. |
| `load_strategy_file(path)` | Imports one file and returns the `AlphaSpec` objects it registered. |
| `get_alpha(name)` | Returns the spec or raises `AlphaNotFoundError` listing close matches. |
| `list_alphas()` | All registered specs, sorted by name. |

CLI selection:

| Flags | Meaning |
|---|---|
| `--alpha NAME` | Discover in `--alphas-dir` (default `./alphas`), then look up `NAME`. |
| `--strategy PATH` | Load that file. If it registers exactly one alpha, use it. If more, `--alpha NAME` is also required. The other files in the same directory are discovered too, so an alpha may call `get_alpha()` on a sibling. |

## 4. Import check

Before a strategy file is imported, its source is parsed with `ast` and checked.

| Check | Result on violation |
|---|---|
| `import` / `from ... import` of a module outside the allowed list (`vector_trading`, `math`, `typing`, `__future__`) | `AlphaImportError` naming the line |
| Call to `eval`, `exec`, `compile`, `open`, `__import__`, `globals`, `getattr` on a module | `AlphaImportError` |
| Access to attributes starting with `_` on `vector_trading` objects | `AlphaImportError` |

Purpose: keep strategies vectorized and reproducible, and catch mistakes early. **It is not a
security boundary.** The flag `--unsafe-imports` (or env `VT_UNSAFE_IMPORTS=1`) disables it for a
user who knows what they are doing; runs made that way are flagged `unsafe_imports = true` in the
snapshot.

## 5. Playbook

Each example is a file in `alphas/`, has a unit test, passes `pbt check`, and is used in the docs.
The examples are written to be correct first and profitable never: they exist to show patterns.

### 5.1 Single instrument, trend following

Works on a one-symbol panel such as one Binance pair. Long-only on `binance_spot`; its short side needs a custom profile with `allow_short: true`.

```python
# alphas/trend_atr.py
from vector_trading import DataFrame, Series, register_alpha, ta

@register_alpha("trend_atr", description="EMA trend, only while volatility is expanding")
def trend_atr(df: DataFrame, fast_span: int = 10, slow_span: int = 30,
              atr_period: int = 14, atr_window: int = 20) -> Series:
    fast = ta.ts_ema(df['close'], span=fast_span)
    slow = ta.ts_ema(df['close'], span=slow_span)
    atr  = ta.ts_atr(df['high'], df['low'], df['close'], period=atr_period)
    expanding = atr > ta.ts_sma(atr, window=atr_window)
    return ta.if_else(expanding, (fast > slow) * 1.0 - (fast < slow) * 1.0, 0.0)
```

### 5.2 Single instrument, entry and exit with a latch

Shows how to hold a position between an entry signal and an exit signal.

```python
# alphas/quantile_reversion.py
from vector_trading import DataFrame, Series, register_alpha, ta

@register_alpha("quantile_reversion", description="Buy deep dips, hold until the median is regained")
def quantile_reversion(df: DataFrame, window: int = 30, depth: float = 1.0) -> Series:
    close = df['close']
    q20 = close.rolling(window).quantile(0.20)
    q50 = close.rolling(window).quantile(0.50)
    iqr = close.rolling(window).quantile(0.75) - close.rolling(window).quantile(0.25)
    entry = close < (q20 - depth * iqr).shift(1)        # compare with levels known one bar earlier
    exit_ = close >= q50
    return ta.ts_latch(entry, exit_)                    # True while holding
```

### 5.3 Cross-sectional selection

```python
# alphas/cs_momentum.py
from vector_trading import DataFrame, Series, register_alpha, ta

@register_alpha("cs_momentum", description="Hold the top N symbols by return, above their EMA")
def cs_momentum(df: DataFrame, lookback: int = 20, ema_span: int = 50, top_n: int = 5) -> Series:
    trend_ok = df['close'] > ta.ts_ema(df['close'], span=ema_span)
    score = df['close'].pct_change(lookback).where(trend_ok)
    return ta.cs_top_n(score, n=top_n)
```

Notes for readers: symbols failing the filter get `null`, so they are never selected. When fewer
than `top_n` symbols qualify, fewer are held. The pipeline gives each held symbol an equal weight.

### 5.4 Cross-sectional long/short, dollar neutral

Needs a profile that allows short positions and `position_mode: long_short_balanced`.

```python
# alphas/liquidity_reversal.py
from vector_trading import DataFrame, Series, register_alpha, ta

@register_alpha("liquidity_reversal", description="Long illiquid losers, short liquid winners")
def liquidity_reversal(df: DataFrame, amihud_window: int = 20, ret_window: int = 5) -> Series:
    illiq = ta.cs_zscore(ta.ts_amihud(df['close'], df['volume'], window=amihud_window))
    ret   = ta.cs_zscore(df['close'].pct_change(ret_window))
    score = illiq - ret                                   # high = illiquid and recently down
    return ta.cs_scale(ta.cs_demean(score), target_gross=1.0)
```

The docstring of this file must say "dollar neutral", not "beta neutral". Equal long and short
value does not remove market beta.

### 5.5 Reading another instrument

Shows `ta.ref`. A relative-strength filter against a benchmark symbol in the same panel.

```python
# alphas/relative_strength.py
from vector_trading import DataFrame, Series, register_alpha, ta

@register_alpha("relative_strength", description="Hold symbols that beat the benchmark symbol")
def relative_strength(df: DataFrame, benchmark: str = "VNINDEX", window: int = 60,
                      top_pct: float = 0.20) -> Series:
    ret   = df['close'].pct_change(window)
    bench = ta.ref(ret, benchmark)                        # benchmark return on every row
    excess = (ret - bench).where(df['symbol'] != benchmark)
    return ta.cs_rank(excess) >= 1.0 - top_pct
```

### 5.6 A custom operator

```python
# alphas/iqr_breakout.py
from vector_trading import DataFrame, Series, register_alpha, register_ta, ta

@register_ta("ts_iqr")
def ts_iqr(x: Series, window: int = 30) -> Series:
    return x.rolling(window).quantile(0.75) - x.rolling(window).quantile(0.25)

@register_alpha("iqr_breakout", description="Long when price exceeds the median by k IQRs")
def iqr_breakout(df: DataFrame, window: int = 30, k: float = 1.0) -> Series:
    med = df['close'].rolling(window).median()
    return df['close'] > (med + k * ta.ts_iqr(df['close'], window=window)).shift(1)
```

### 5.7 Blending alphas

```python
# alphas/blend_momentum_reversal.py
from vector_trading import DataFrame, Series, register_alpha, get_alpha, ta

@register_alpha("blend_momentum_reversal", description="60% momentum selection, 40% reversal")
def blend_momentum_reversal(df: DataFrame, w_mom: float = 0.6, w_rev: float = 0.4) -> Series:
    mom = ta.cs_scale(get_alpha("cs_momentum").bind()(df) * 1.0)         # gross 1.0
    rev = ta.cs_scale(get_alpha("liquidity_reversal").bind()(df))        # gross 1.0
    return w_mom * mom + w_rev * rev
```

Each component is scaled to the same gross exposure before blending; otherwise the component with
the larger raw numbers dominates. `combine_alphas({...})` ([Spec 10](10_BACKTEST_ENGINE.md),
section 7) does the same without writing a file.

### 5.8 What is deliberately not in the playbook

| Idea | Why not |
|---|---|
| Pairs trading between instruments on different venues | The legs live in different markets with different rules. One panel has one profile in version 1. |
| Machine-learning model inside an alpha | Needs a model-loading story and features beyond version 1. `target_context()` exists so labels can be built for offline research. |

## 6. CLI

```bash
pbt alphas list [--json]                          # alphas in VT_ALPHAS_DIR
pbt alphas show sample_momentum [--json]          # description, parameters, lookback, file, source hash
pbt alphas new my_alpha                           # writes alphas/my_alpha.py from a template
pbt alphas lint alphas/my_alpha.py                # import check only, no import
```

## 7. Acceptance checklist

- [ ] Each rule in section 2 has a unit test.
- [ ] `discover_alphas` continues after one broken file and reports it.
- [ ] The import check rejects `import polars`, `import numpy`, `import os`, `open(...)`, and accepts every playbook file.
- [ ] `--unsafe-imports` disables the check and the stored run is flagged.
- [ ] `AlphaSpec.source_sha` changes when the file changes and is stable otherwise.
- [ ] Every playbook file exists in `alphas/`, has a test, and passes `pbt check --samples 30`.
- [ ] `pbt alphas new` produces a file that passes `pbt alphas lint` and runs in `pbt backtest`.
- [ ] Test isolation: a fixture clears the registry between tests.

## 8. Tasks

`REG-01` to `REG-08` on the [task board](23_TASK_BOARD.md).
