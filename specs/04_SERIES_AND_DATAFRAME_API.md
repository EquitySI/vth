# Spec 04: Series and DataFrame API

| | |
|---|---|
| **Status** | Ready |
| **Milestone** | M1 |
| **Owner lane** | SER |
| **Code** | Rust: `crates/vt-frame/src/{series,rolling,dataframe,causality}.rs`; Python classes: `crates/vt-py/src/{series,dataframe}.rs` |
| **Language** | Implemented in Rust (Polars crate) and exposed to Python as `Series` and `DataFrame`. Strategy authors write Python against this API; nothing in this spec changes for them ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 8). |
| **Depends on** | [03 Contracts](03_DATA_MODEL_AND_CONTRACTS.md) |
| **Used by** | [05 TA catalog](05_TA_OPERATOR_CATALOG.md), [06 Causality](06_CAUSALITY_AND_PARITY.md), [11 Alphas](11_ALPHA_REGISTRY_AND_PLAYBOOK.md) |

---

## 1. Purpose

Strategy authors write pandas-like code. They never import Polars. The wrapper exists for three
reasons:

1. **Correct panel semantics by default.** A rolling mean must not run across the boundary between
   two symbols. The wrapper applies the right grouping automatically.
2. **A small, safe surface.** Only operations that are vectorized and causal are offered.
3. **Familiar syntax.** `df['close'].rolling(20).mean()` works.

## 2. Model

### 2.1 `DataFrame`

- Wraps one eager Polars `DataFrame` that satisfies the panel contract ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 1).
- Is created by `load_data()` or by the engine. Strategy authors do not construct it.
- Carries `interval` (bar interval string) and, optionally, the instruments table.

### 2.2 `Series`

- Wraps one eager Polars `Series` with **exactly one value per row of its parent `DataFrame`**, in
  the same order.
- Keeps a reference to its parent.
- Every operation returns a new `Series` with the same parent. Nothing is modified in place.
- Operations run immediately (eager). Each operation is one vectorized Polars expression evaluated
  on the parent frame, so there are no nested window expressions and intermediate results can be
  inspected with `.head()`.

### 2.3 Combining

| Combination | Result |
|---|---|
| `Series` op `Series` with the same parent | Row-by-row |
| `Series` op scalar (`int`, `float`, `bool`) | Scalar is broadcast |
| String `Series` `==` / `!=` a `str` scalar | Allowed, for example `df['symbol'] != "VNINDEX"` |
| `Series` op `Series` with a different parent | `AlphaError("Series come from different DataFrames")` |
| `Series` op anything else | `TypeError` |

## 3. The three kinds of operation

This is the most important rule in this spec. Every method and every `ta` function belongs to
exactly one kind.

| Kind | Grouping applied automatically | Examples |
|---|---|---|
| **Element-wise** | none | `+`, `>`, `abs()`, `clip()`, `log()` |
| **Time-axis** | per `symbol`, in `datetime` order | `shift`, `diff`, `pct_change`, `rolling(...)`, `ewm(...)`, `ffill`, `cumsum`, every `ta.ts_*` |
| **Cross-sectional** | per `datetime`, across symbols | every `ta.cs_*` |

Consequences:

- `df['close'].pct_change(20)` is the 20-bar return **of each symbol**. The first 20 rows of each
  symbol are null.
- `ta.cs_rank(x)` ranks the symbols that have a row at that datetime.
- There is **no** operation that reduces a whole column to one number. `x.sum()`, `x.mean()`,
  `x.max()`, `x.std()` without `rolling` do not exist on `Series`, because a whole-column statistic
  includes future bars. Use `x.rolling(n).sum()` (time-axis) or `ta.cs_sum(x)` (cross-sectional).

## 4. Missing values

| Rule | Detail |
|---|---|
| One kind of missing | Missing is always Polars `null`. `NaN` and `±inf` produced by arithmetic (for example division by zero) are converted to `null` by the wrapper. |
| Rolling windows | Result is `null` until the window is full (`min_periods = window`). `rolling(n, min_periods=k)` relaxes this. |
| Arithmetic | `null` in, `null` out. |
| Comparisons | `null` compared to anything is `null`. |
| Logic | Kleene logic: `null & False` is `False`, `null & True` is `null`. |
| Alpha output | `null` means weight `0.0`. |

## 5. Type rules

| Situation | Behaviour |
|---|---|
| `bool * number`, `bool + bool`, `bool - bool` | Booleans are cast to `0.0` / `1.0` first |
| `&`, `|`, `~` on non-boolean | `TypeError` with advice to compare first |
| `astype(float | int | bool | str)` | Cast |
| Integer division, modulo | Follow Polars semantics; division by zero gives `null` |

## 6. `Series` method catalog

Legend for **Kind**: E = element-wise, T = time-axis (per symbol).

### 6.1 Operators

| Operator | Kind | Notes |
|---|---|---|
| `+ - * / // % **` with Series or scalar, and reflected forms | E | |
| `-s`, `abs(s)` | E | |
| `> >= < <= == !=` | E | Return boolean Series |
| `& | ~ ^` | E | Boolean only |

### 6.2 Element-wise methods

| Method | Notes |
|---|---|
| `abs()`, `sign()`, `sqrt()`, `exp()`, `log()`, `log1p()` | `log` of a non-positive value is `null` |
| `round(decimals=0)` | |
| `clip(lower=None, upper=None)` | |
| `astype(dtype)` | |
| `isna()`, `notna()` (aliases `isnull`, `notnull`) | |
| `fillna(value)` | Constant fill only. `fillna(method=...)` is not offered; use `ffill()`. |
| `where(cond, other=None)` | Keep the value where `cond` is true, else `other` (default `null`). pandas semantics. |
| `mask(cond, other=None)` | Opposite of `where`. |
| `isin(values)` | Mainly for `df['symbol'].isin([...])` |

### 6.3 Time-axis methods (per symbol)

| Method | Notes |
|---|---|
| `shift(periods=1)` | `periods < 0` raises `LookaheadBiasError` unless inside `target_context()` |
| `diff(periods=1)` | `periods >= 1` |
| `pct_change(periods=1)` | `periods >= 1`. Division by zero gives `null`. |
| `ffill(limit=None)` | Forward fill |
| `bfill()` | Raises `LookaheadBiasError` unless inside `target_context()` |
| `cumsum()`, `cumprod()`, `cummax()`, `cummin()` | **Cumulative**: the result depends on the first bar of the panel. See [Spec 06](06_CAUSALITY_AND_PARITY.md), section 5. |
| `rolling(window, min_periods=None)` | Returns a `Rolling` object |
| `ewm(span=None, halflife=None, alpha=None, adjust=False, min_periods=None)` | Returns an `Ewm` object. Exactly one of `span`, `halflife`, `alpha`. |

`Rolling` methods: `mean()`, `sum()`, `std(ddof=1)`, `var(ddof=1)`, `min()`, `max()`, `median()`,
`quantile(q)`, `skew()`, `kurt()`, `rank(pct=True)`, `zscore(ddof=1)`, `count()`.

`Ewm` methods: `mean()`, `std()`, `var()`.

`rolling(window)` requires `window >= 1`. There is no `center=True` option.

### 6.4 Inspection (not allowed while the engine is evaluating an alpha)

| Method | Notes |
|---|---|
| `head(n=5)`, `tail(n=5)` | Returns a small table with `datetime`, `symbol`, value |
| `to_polars()` | Returns the underlying Polars Series |
| `to_list()` | |
| `name`, `dtype`, `len()` | Always allowed |

Calling `to_polars()` or `to_list()` while an alpha is being evaluated raises `BannedMethodError`.
This prevents Python loops over values inside strategies.

## 7. `DataFrame` method catalog

| Member | Notes |
|---|---|
| `df['close']` | Returns a `Series`. Price columns are adjusted; `raw_*` names give unadjusted prices ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 1.4). |
| `df['x'] = series` | Adds or replaces a named column on **this** `DataFrame` object. The engine gives each alpha call its own shallow copy, so this never leaks between runs. |
| `df.columns`, `df.dtypes`, `df.shape` | |
| `df.symbols` | Sorted list of symbols |
| `df.interval` | `"1d"`, `"60m"`, `"5m"`, ... An hour is `"60m"`; `"1h"` is still accepted and stored as `"60m"` ([Spec 03](03_DATA_MODEL_AND_CONTRACTS.md), section 1.3). |
| `df.start`, `df.end` | First and last `datetime` |
| `df.head(n=5)`, `df.tail(n=5)` | Not allowed during alpha evaluation |
| `df.to_polars()` | Not allowed during alpha evaluation |
| `df.slice_time(start=None, end=None)` | New `DataFrame` restricted to a time range. Used by the engine and by research code. Not allowed during alpha evaluation. |
| `df.last_n_bars(n)` | New `DataFrame` with the last `n` datetimes. Used by the checker and the paper trading buffer. |

## 8. Blocked operations

Each of these raises `BannedMethodError` with the message shown.

| Call | Message advice |
|---|---|
| `df.apply`, `s.apply`, `s.map` | "Python-level loops are disabled. Use vectorized operators or write an indicator with `@register_ta`." |
| `df.iterrows`, `df.itertuples`, `iter(s)` | Same |
| `df[bool_series]`, `df.filter(...)`, `df.query(...)` | "Row filtering breaks panel alignment. Multiply by the condition or use `s.where(cond)`." |
| `df.groupby(...)` | "Time-axis methods already run per symbol. Cross-sectional operators are `ta.cs_*`." |
| `df.sort_values`, `df.sort` | "The panel is always sorted by symbol and datetime." |
| `df.merge`, `df.join`, `pd.concat`-style calls | "Alphas work on one panel." |
| `s.sum()`, `s.mean()`, `s.std()`, `s.min()`, `s.max()`, `s.median()`, `s.quantile()` | "Whole-column statistics use future bars. Use `.rolling(n)` or `ta.cs_*`." |
| `s.iloc`, `s.loc`, `df.iloc`, `df.loc` | "Positional access is disabled." |

## 9. Causality guard (`core/causality.py`)

Two context variables (from `contextvars`, so they are safe with threads and async code):

| Variable | Default | Set by | Effect |
|---|---|---|---|
| `forward_allowed` | `False` | `with target_context():` | When `False`, `shift(k<0)`, `bfill()` and any `ta` operator declared `forward=True` raise `LookaheadBiasError`. |
| `in_alpha_eval` | `False` | The engine, around each alpha call | When `True`, inspection and export methods raise `BannedMethodError`, and `target_context()` itself raises `LookaheadBiasError`. |

```python
from vector_trading import target_context

# Research code that builds a label for model training:
with target_context():
    fwd_ret = df['close'].shift(-5) / df['close'] - 1.0
```

The guard is a convenience. It is not the proof of causality. The proof is the prefix test in
[Spec 06](06_CAUSALITY_AND_PARITY.md).

## 10. Implementation notes

- Time-axis operations are implemented as `pl.col(tmp).<op>().over("symbol")` on the parent frame,
  relying on the frame being sorted by `(symbol, datetime)`.
- Cross-sectional operations are implemented as `<expr>.over("datetime")`.
- A helper `Series._eval(expr: pl.Expr) -> Series` is the only place that touches the parent frame.
  All methods and all `ta` functions go through it. This keeps the conversion of `NaN` / `inf` to
  `null` in one place.
- `Series` and `DataFrame` use `__slots__`. They define `__array__` to raise `BannedMethodError`, so
  NumPy functions cannot silently pull values out. (NumPy is not a dependency at all, [D-08](24_DECISIONS_AND_OPEN_QUESTIONS.md).)
- The evaluated alpha is a Rust `Series` already; the engine reads it without any conversion. Strategies never see Rust types other than through these classes.
- Python Polars is not involved. An optional `DataFrame.from_polars` / `to_polars` interop exists outside alpha evaluation ([Spec 25](25_RUST_CORE_AND_PYTHON_BINDING.md) section 8).
- Do not add a method that is not in this spec. Open a contract change request instead.

## 11. Acceptance checklist

- [ ] Every method in sections 6 and 7 exists and has a unit test with a two-symbol panel that would fail if grouping were wrong.
- [ ] `df['close'].shift(1)` on a two-symbol panel gives `null` in the first row of **each** symbol.
- [ ] `rolling(3).mean()` gives `null` for the first two rows of each symbol.
- [ ] Division by zero gives `null`, not `inf` or `NaN`.
- [ ] Every call in section 8 raises `BannedMethodError` with the documented advice.
- [ ] `shift(-1)` raises `LookaheadBiasError` outside `target_context()` and works inside it.
- [ ] `target_context()` raises when entered during alpha evaluation.
- [ ] Combining Series from two different DataFrames raises `AlphaError`.
- [ ] A strategy file can be written using only `from vector_trading import DataFrame, Series, register_alpha, ta`.
- [ ] The guard works correctly when two threads evaluate alphas at the same time (test with `threading`).

## 12. Implementation notes

Decisions taken where this spec left a detail open. They are covered by tests and apply to the Rust
implementation (`vt-frame`) and the Python classes (`vt-py`).

| Topic | Decision |
|---|---|
| Missing values | `Series::from_f64` ("finish") is the only place `NaN` and `±inf` become null. Boolean, integer, text and datetime Series carry nulls natively. |
| Integers | `astype(int)` gives `Int64`. `+ - * // %` of two integer operands stay integer (overflow gives null); `/`, `**` and any float operand give `Float64`. Floor division and modulo follow Python (the result of `%` has the sign of the divisor). |
| `Series op` wrong type | `TypeError` (the builtin). In Rust this is `ErrorKind::Type`, outside the Spec 03 tree. A Python alpha that raises it is reported by the alpha host as `AlphaError`. |
| Datetime and text Series | `df['datetime']` and `df['symbol']` are Series. A text Series supports `==`, `!=`, `isin`, `shift`, `ffill`; a datetime Series compares with another datetime Series, an ISO string (`"2026-03-02T07:45:00Z"`) or UTC nanoseconds. Other arithmetic is a `TypeError`. |
| `where` / `mask` | A null condition counts as false: `where` replaces the value, `mask` keeps it. The result type follows the operands (`other=None` keeps the dtype and gives nulls). |
| `round` | Ties go to the even neighbour (pandas behaviour). `clip` returns `Float64` and raises `ConfigError` when `lower > upper`. |
| `isin` | Nulls give `False`; text compares with text and numbers with numbers; other pairs never match. |
| Cumulative methods | Nulls stay null and do not reset the running value. |
| `rolling` | A window holds the last `window` bars **of one symbol** (shorter at the start of a symbol). Every output is recomputed from its own window with a fixed operation order, so it never depends on bars outside the window. `min_periods` must be in `1..=window`. `count()` ignores `min_periods` and reports the number of non-null values of the window. `skew` needs 3 values and `kurt` 4; both are null for a constant window. `rank(pct)` ranks the newest value inside its window, ties share the average rank. `zscore` is null when the window is constant. |
| `ewm` | `min_periods` defaults to 1. A null input gives a null output and leaves the filter state unchanged. `std` and `var` are bias-corrected like the sample variance and need 2 observations. |
| `head` / `tail` | `Series.head(n)` returns `{"datetime": [...], "symbol": [...], "value": [...]}`; `DataFrame.head(n)` returns a dict of column lists. Datetimes are timezone-aware UTC `datetime` objects with microsecond precision. |
| `DataFrame.__setitem__` | Replaces or adds any column except `datetime` and `symbol`. The Series must come from the same `DataFrame` object (identity, not equality). `shallow_copy()` creates a new identity; Series of two copies cannot be combined. |
| `to_polars()` | Exists on both classes, is blocked during alpha evaluation, and raises `ConfigError` unless the optional `interop` build feature is present. |
| Construction | `DataFrame` has no public constructor. The private helper `_core._panel_from_columns(columns, interval=None)` builds a sorted, validated panel from column lists for tests and for the data lane until `load_data` exists. |
| Blocked calls | The advice text lives in `vt-frame/src/blocked.rs`, the single source for both Python classes. `Series` also blocks `var`, `__getitem__` (positional access) and `__array__`; `DataFrame` also blocks `__iter__` and `__array__`. |

## 13. Tasks

`SER-01` to `SER-08` on the [task board](23_TASK_BOARD.md).
