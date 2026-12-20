# Spec 11: Alpha Registry and Example Playbook

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | Registry in M1. Playbook examples added as their operators land (M1 to M2). |
| **Owner lane** | REG |
| **Code** | Alphas are Python: `alphas/*.py`. The registry, discovery and import check are Python: `vector_trading/host/{registry,import_check,surface,evaluate}.py` and `vector_trading/fence.py`, the alpha host ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 7); `vector_trading/cli/commands/alphas.py` |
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
    name: str | None = None,           # default: the function name
    description: str = "",             # default: the first line of the docstring
    *,
    data: dict | None = None,          # the data recipe (host/recipe.py, Spec 27 section 6a)
    lookback: int | None = None,       # declared lookback in bars (Spec 06)
    tags: Sequence[str] = (),          # free labels, e.g. ("momentum", "cross-sectional")
    ranges: dict | None = None,        # per parameter: min, max, step, grid (host/spec.py)
    targets: Sequence[dict] | None = None,  # what it trades (host/spec.py)
    legs: Sequence[dict] | None = None,     # the legs of its book (host/spec.py)
): ...
```

At import time the decorator inspects the function signature and stores an `AlphaSpec`
(`vector_trading/host/registry.py`):

```python
@dataclass(frozen=True)
class ParamSpec:
    name: str
    type: str                            # "int" | "float" | "bool" | "str" | "choice"
    default: Any
    choices: tuple[Any, ...] | None = None   # the values of a Literal[...] hint
    min: float | None = None             # from ranges
    max: float | None = None
    step: float | None = None
    grid: tuple[float, float] | None = None  # the range a grid of it starts with

@dataclass
class AlphaSpec:
    name: str
    description: str
    fn: Callable
    params: list[ParamSpec]
    file: str | None = None              # the file it was loaded from
    source_hash: str | None = None       # first 16 hex of the sha256 of the source text
    module: str | None = None
    data: dict | None = None             # the data recipe
    lookback: int | None = None
    tags: tuple[str, ...] = ()
    targets: tuple[dict, ...] = ()
    legs: tuple[dict, ...] = ()
    extra: dict = {}

    @property
    def defaults(self) -> dict: ...
    def bind(self, **overrides) -> Callable[[DataFrame], Series]: ...
    def to_dict(self) -> dict: ...       # JSON-safe, without fn: name, description, file,
                                         # source_hash, data, lookback, tags, params, and
                                         # targets and legs when declared
```

| Behaviour | Rule |
|---|---|
| Name format | `^[a-z][a-z0-9_]*$`; another name raises `ConfigError` |
| Duplicate name | `DuplicateAlphaError` naming both source files. Re-importing the **same** file is allowed and replaces the entry. |
| Parameter types | A hint of `int`, `float`, `bool` or `str`, or `Literal[...]` (type `choice`). Without a hint the type is read from the default. |
| Parameter without a default, or of another type | `AlphaError` at registration, naming the parameter |
| `bind()` with an unknown parameter | `AlphaError` listing the valid names |
| `bind()` type coercion | Values from the CLI are strings; they are converted using the declared type. `"12"` -> `12`, `"0.5"` -> `0.5`, `"true"` -> `True` (also `1`, `yes`, `on`; `false`, `0`, `no`, `off` give `False`); a `choice` takes one of its values. A failed conversion raises `ConfigError`. |
| The decorator returns the original function | So the alpha can still be called directly in tests |

## 3. Discovery

| Function | Behaviour |
|---|---|
| `discover_alphas(directory)` | Imports every `*.py` file in the directory (not recursive, skipping names starting with `_`). Returns `{file name: error text}` for the files that failed to import; the others are registered. |
| `load_file(path)` (`vector_trading.host`) | Imports one file and returns the `AlphaSpec` objects it registered, replacing that file's earlier registration; on an error the earlier one stays. |
| `get_alpha(name)` | Returns the spec or raises `AlphaNotFoundError` listing the registered alphas. |
| `list_alphas()` | All registered specs, sorted by name. |

CLI selection:

| Flags | Meaning |
|---|---|
| `--alpha NAME` | Discover in the home's alphas directory (`<VT_HOME>/alphas`, or `VT_ALPHAS_DIR`), then look up `NAME`. |
| `--source PATH` | Load that file (or `-`, standard input) without saving it. The alpha named by `--alpha` is used when the text registers it, otherwise the first one it registers. |

## 4. Import check

Before a strategy file is imported, its source is parsed with `ast` and checked.

| Check | Result on violation |
|---|---|
| `import` / `from ... import` of a module outside the allowed list (`math`, `typing`, `__future__` and the alpha surface of `vector_trading`, section 4.1) | `AlphaImportError` naming the line |
| A name of `vector_trading` or `vector_trading.ta` outside the alpha surface (section 4.1) | `AlphaImportError` |
| Call to `eval`, `exec`, `compile`, `open`, `__import__`, `globals`, `getattr` on a module | `AlphaImportError` |
| Access to attributes starting with `_` on `vector_trading` objects | `AlphaImportError` |
| Binding a `__dunder__` name (`__name__ = ...`, `global __name__`, `as __name__`, `def __getattr__` outside a class); a method of a class may have one | `AlphaImportError` |

Purpose: keep strategies vectorized and reproducible, and catch mistakes early. **It is not a
security boundary** (D-13). The flag `--unsafe-imports` (or env `VT_UNSAFE_IMPORTS=1`) disables it
for a user who knows what they are doing; runs made that way are flagged `unsafe_imports = true`
in the snapshot. `vth alphas lint` reports the same problems (codes `banned-import`,
`banned-call`, `private-access`, `module-access`, `dunder-binding`).

### 4.1 The alpha surface

An alpha may use exactly these names of `vector_trading`; everything else in the package (the
command runner, the services, the store, the connectors, the server, the registry, the
`vector_trading.api` names such as `backtest`, `load_data` and `SnapshotStore`, and every other
submodule) is refused, by import, by attribute and by `from vector_trading import *`.

| Module | Allowed names |
|---|---|
| `vector_trading` | `DataFrame`, `Series`, `register_alpha`, `register_ta`, `ta`, `get_alpha` |
| `vector_trading.ta` | the operators (built-in names, and names starting with `ts_`, `cs_`, `tf_`, `cdl_`), `Series`, `register_ta` |
| `math`, `typing`, `__future__` | every name the rows above do not refuse (`typing.get_type_hints`, `ForwardRef` and objects of other modules stay refused) |

Two names are allowed only in one form, because the object behind them is shared with every
other run in the process:

- `get_alpha` only as `get_alpha(name).bind(...)`; the bound function may be kept and called.
  Reading or keeping the `AlphaSpec` itself is refused.
- `ta.CUSTOM` only as `"ts_x" not in ta.CUSTOM` (or `in`), with literal text on the left: the
  guard before `register_ta`, which refuses a name that exists.

An alpha binds no `__dunder__` name outside a class's methods, so it cannot hide its frames from
the run-time fence (section 4.2).

### 4.2 The run-time fence

Every alpha source runs in a module named `_alpha_<hash>` (section 3). While a frame of such a
module is on the calling thread's stack (`vector_trading.fence.alpha_on_stack`):

- every `vth` command refuses with `CONFIG_ERROR`, whether typed, run through the gateway
  (`runner.run_in_process`) or by the server; nothing it would do happens (no order, no file);
- `Store` refuses to open (`ConfigError`), so no run, snapshot or file is written;
- `load_source(..., unsafe_imports=True)` refuses, even when a person granted the setting;
- every `vector_trading.api` function (`load_data`, `backtest`, `SnapshotStore`, ...) refuses.

The fence is a second line behind the static check: it holds for an object the static check
missed only while that object's code runs as alpha code, which it does because alpha code
cannot rebind `__name__`.

### 4.3 Outside the guarantee

The guarantee is: **a source that passes the import check, in a process where no alpha was loaded
with `--unsafe-imports`, names no part of `vector_trading` outside section 4.1, and while its
code runs, no `vth` command runs and no store opens.** These stay outside it:

1. **`--unsafe-imports`.** A process where a person loaded any alpha with the check off has no
   guarantee: that code may import anything and change any object, including other alphas. With
   `--unsafe-imports --alpha NAME`, every file of the alphas directory loads unchecked.
2. **Objects the static check cannot see:** attributes of call results, parameters and container
   items (`f().x`, `d["k"].x`), dynamic keyword names (`f(**{"_x": 1})`), and classes and
   functions built at run time (`type(name, bases, ns)`, `property(f).fget`). The `_` and frame
   rules still apply to every attribute name in the source.
3. **Attributes written on shared objects.** An alpha may set attributes (`f.k = 1`), including
   on an operator of `ta` (`ta.ts_ema.k = 3`), which every alpha in the process shares. Writes to
   a module's names stay refused. Such state cannot carry values between the evaluations of the
   look-ahead check, each of which runs in a fresh process (Spec 06 section 3.5); within one
   backtest or optimization process it can, and the run's weights are then compared with a fresh
   process's (Spec 06 section 3.6). It is not a route to a command or the store.
4. **Sinks other than a command and the store.** The fence guards the command runner, the store,
   the unchecked load and the `vector_trading.api` functions only. The connector service
   (`ConnectorService`) has no fence of its own; an alpha cannot name it (section 4.1), and a
   command that uses it is refused.
5. **Other threads and later calls.** The fence reads the calling thread's stack. Host code that
   acts later on a value an alpha returned (a recipe, a weight) acts as host code, by design.
6. **Objects of other alpha modules.** Custom operators are shared by every alpha in the process.
   In a checked process each came from a checked source.
7. **Alphas registered by a plain Python import** (a person's own script) are not checked at all.
   The look-ahead check loads such a module again in its fresh process from the text the parent
   verified (Spec 06 section 3.5); an alpha defined in a function or in `__main__` is refused by
   the check.

It is still a lint, not a sandbox: the tests show which routes are refused, not that no route
is left. A real boundary needs a separate process or a sandbox per alpha.

## 5. Playbook

Each example is a file in `alphas/`, has a unit test, passes `vth check`, and is used in the docs.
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
    bench = ta.ref(ret, benchmark)    # benchmark return on every row; the sample has "BTCUSDT"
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
vth alphas list [--json]                          # alphas in VT_ALPHAS_DIR
vth alphas show sample_momentum [--json]          # description, parameters, lookback, file, source hash
vth alphas new my_alpha                           # writes alphas/my_alpha.py from a template
vth alphas lint alphas/my_alpha.py                # import check only, no import
```

## 7. Acceptance checklist

- [ ] Each rule in section 2 has a unit test.
- [ ] `discover_alphas` continues after one broken file and reports it.
- [ ] The import check rejects `import polars`, `import numpy`, `import os`, `open(...)`, and accepts every playbook file.
- [ ] The import check refuses every name outside the alpha surface (4.1) and `__dunder__` bindings; while alpha code is on the stack, a `vth` command and `Store` refuse (4.2).
- [ ] `--unsafe-imports` disables the check and the stored run is flagged.
- [ ] `AlphaSpec.source_sha` changes when the file changes and is stable otherwise.
- [ ] Every playbook file exists in `alphas/`, has a test, and passes `vth check --samples 30`.
- [ ] `vth alphas new` produces a file that passes `vth alphas lint` and runs in `vth backtest`.
- [ ] Test isolation: a fixture clears the registry between tests.

## 8. Tasks

`REG-01` to `REG-08` on the [task board](23_TASK_BOARD.md).
