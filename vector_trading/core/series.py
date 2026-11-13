"""Custom Series class wrapping Polars Series with Pandas-compatible API and Look-Ahead Guards."""

from __future__ import annotations
import math
from typing import Optional, Union, Any, List
import polars as pl

from vector_trading.core.causality import CausalityContext, LookaheadBiasError


class Series:
    """VectorTrading Series wrapping Polars Series with Pandas API and look-ahead guardrails."""

    def __init__(
        self,
        data: Any,
        name: Optional[str] = None,
        parent: Optional[Any] = None,
    ):
        self._parent = parent
        if isinstance(data, Series):
            self._s = data._s
            self._name = name or data._name
            self._parent = parent or data._parent
        elif isinstance(data, pl.Series):
            self._s = data
            self._name = name or data.name
        elif isinstance(data, (list, tuple)):
            self._s = pl.Series(name or "series", data)
            self._name = name or "series"
        elif isinstance(data, (int, float, bool)):
            self._s = pl.Series(name or "scalar", [data])
            self._name = name or "scalar"
        else:
            try:
                self._s = pl.Series(name or "series", data)
                self._name = name or "series"
            except Exception as e:
                raise TypeError(f"Cannot initialize Series with data of type {type(data)}: {e}")

        if name is not None and self._s.name != name:
            self._s = self._s.alias(name)
            self._name = name

    @property
    def name(self) -> str:
        return self._name or self._s.name

    @name.setter
    def name(self, val: str):
        self._name = val
        self._s = self._s.alias(val)

    @property
    def parent(self) -> Optional[Any]:
        return self._parent

    @property
    def values(self):
        return self._s.to_numpy()

    @property
    def shape(self):
        return (len(self._s),)

    def __len__(self) -> int:
        return len(self._s)

    def __repr__(self) -> str:
        return f"Series({self.name}, len={len(self._s)}, dtype={self._s.dtype})\n{self._s.head(5)}"

    def to_list(self) -> List[Any]:
        return self._s.to_list()

    def to_numpy(self):
        return self._s.to_numpy()

    def to_polars(self) -> pl.Series:
        return self._s

    def __getitem__(self, item: Any) -> Any:
        if isinstance(item, Series):
            # Boolean indexing
            mask = item._s
            if mask.dtype != pl.Boolean:
                mask = mask.cast(pl.Boolean)
            return Series(self._s.filter(mask), name=self.name, parent=self._parent)
        elif isinstance(item, slice):
            start = item.start or 0
            stop = item.stop if item.stop is not None else len(self._s)
            length = max(0, stop - start)
            return Series(self._s.slice(start, length), name=self.name, parent=self._parent)
        elif isinstance(item, int):
            return self._s[item]
        raise TypeError(f"Unsupported Series indexing type: {type(item)}")

    # =========================================================================
    # Causality and Shifting
    # =========================================================================
    def shift(self, periods: int = 1) -> Series:
        """Shift series by N bars. Negative shifts are strictly guarded against look-ahead bias."""
        if periods < 0 and CausalityContext.is_signal_phase():
            raise LookaheadBiasError(
                f"CRITICAL LOOK-AHEAD VIOLATION: shift({periods}) looks into the future (bar t+{abs(periods)}). "
                f"Negative shifts are strictly prohibited inside strategy signal generation! "
                f"To calculate forward return labels for research, wrap your calculation inside "
                f"with vector_trading.target_context(): ..."
            )

        if (
            self._parent is not None
            and "symbol" in self._parent.columns
            and self._parent._df["symbol"].n_unique() > 1
        ):
            # Panel data: shift per symbol
            res_df = self._parent._df.select(pl.col(self.name).shift(periods).over("symbol"))
            return Series(res_df[self.name], name=self.name, parent=self._parent)

        return Series(self._s.shift(periods), name=self.name, parent=self._parent)

    def diff(self, periods: int = 1) -> Series:
        """1st discrete difference: x_t - x_{t-k}."""
        return self - self.shift(periods)

    def pct_change(self, periods: int = 1) -> Series:
        """Percentage change: (x_t - x_{t-k}) / x_{t-k}."""
        prev = self.shift(periods)
        return (self - prev) / prev

    def astype(self, dtype: Any) -> Series:
        if dtype in (float, "float", "float64"):
            return Series(self._s.cast(pl.Float64), name=self.name, parent=self._parent)
        elif dtype in (int, "int", "int64"):
            return Series(self._s.cast(pl.Int64), name=self.name, parent=self._parent)
        elif dtype in (bool, "bool"):
            return Series(self._s.cast(pl.Boolean), name=self.name, parent=self._parent)
        elif dtype in (str, "str"):
            return Series(self._s.cast(pl.String), name=self.name, parent=self._parent)
        return Series(self._s.cast(dtype), name=self.name, parent=self._parent)

    # =========================================================================
    # Math & Element-wise Transformations
    # =========================================================================
    def abs(self) -> Series:
        return Series(self._s.abs(), name=self.name, parent=self._parent)

    def log(self) -> Series:
        return Series(self._s.log(), name=self.name, parent=self._parent)

    def log1p(self) -> Series:
        return Series(self._s.log1p(), name=self.name, parent=self._parent)

    def exp(self) -> Series:
        return Series(self._s.exp(), name=self.name, parent=self._parent)

    def sqrt(self) -> Series:
        return Series(self._s.sqrt(), name=self.name, parent=self._parent)

    def sign(self) -> Series:
        return Series(self._s.sign(), name=self.name, parent=self._parent)

    def round(self, decimals: int = 2) -> Series:
        return Series(self._s.round(decimals), name=self.name, parent=self._parent)

    def clip(self, lower: Optional[float] = None, upper: Optional[float] = None) -> Series:
        return Series(
            self._s.clip(lower_bound=lower, upper_bound=upper), name=self.name, parent=self._parent
        )

    def fillna(self, value: Optional[float] = None, method: Optional[str] = None) -> Series:
        if method == "ffill":
            return self.ffill()
        elif method == "bfill":
            return self.bfill()
        elif value is not None:
            return Series(self._s.fill_null(value), name=self.name, parent=self._parent)
        return self

    def ffill(self) -> Series:
        if (
            self._parent is not None
            and "symbol" in self._parent.columns
            and self._parent._df["symbol"].n_unique() > 1
        ):
            res_df = self._parent._df.select(pl.col(self.name).forward_fill().over("symbol"))
            return Series(res_df[self.name], name=self.name, parent=self._parent)
        return Series(self._s.forward_fill(), name=self.name, parent=self._parent)

    def bfill(self) -> Series:
        if CausalityContext.is_signal_phase():
            raise LookaheadBiasError(
                "CRITICAL LOOK-AHEAD VIOLATION: bfill() propagates future values backwards into the past! "
                "bfill is prohibited in signal generation. Use ffill() or fillna(value)."
            )
        return Series(self._s.backward_fill(), name=self.name, parent=self._parent)

    def isna(self) -> Series:
        return Series(self._s.is_null() | self._s.is_nan(), name=self.name, parent=self._parent)

    def isnull(self) -> Series:
        return self.isna()

    def notna(self) -> Series:
        return Series(~(self._s.is_null() | self._s.is_nan()), name=self.name, parent=self._parent)

    def notnull(self) -> Series:
        return self.notna()

    # =========================================================================
    # Rolling & EWM Window Builders
    # =========================================================================
    def rolling(self, window: int) -> RollingWindow:
        return RollingWindow(self, window)

    def ewm(
        self,
        span: Optional[float] = None,
        halflife: Optional[float] = None,
        alpha: Optional[float] = None,
    ) -> EWMWindow:
        return EWMWindow(self, span=span, halflife=halflife, alpha=alpha)

    # =========================================================================
    # Arithmetic & Comparison Operators
    # =========================================================================
    def _unwrap(self, other: Any) -> Any:
        if isinstance(other, Series):
            return other._s
        return other

    def __add__(self, other: Any) -> Series:
        return Series(self._s + self._unwrap(other), parent=self._parent)

    def __radd__(self, other: Any) -> Series:
        return Series(self._unwrap(other) + self._s, parent=self._parent)

    def __sub__(self, other: Any) -> Series:
        return Series(self._s - self._unwrap(other), parent=self._parent)

    def __rsub__(self, other: Any) -> Series:
        return Series(self._unwrap(other) - self._s, parent=self._parent)

    def __mul__(self, other: Any) -> Series:
        val = self._s
        if val.dtype == pl.Boolean:
            val = val.cast(pl.Float64)
        oth = self._unwrap(other)
        if isinstance(oth, pl.Series) and oth.dtype == pl.Boolean:
            oth = oth.cast(pl.Float64)
        return Series(val * oth, parent=self._parent)

    def __rmul__(self, other: Any) -> Series:
        return self.__mul__(other)

    def __truediv__(self, other: Any) -> Series:
        val = self._s
        if val.dtype in (pl.Int32, pl.Int64, pl.UInt32, pl.UInt64, pl.Boolean):
            val = val.cast(pl.Float64)
        oth = self._unwrap(other)
        if isinstance(oth, pl.Series) and oth.dtype in (
            pl.Int32,
            pl.Int64,
            pl.UInt32,
            pl.UInt64,
            pl.Boolean,
        ):
            oth = oth.cast(pl.Float64)
        return Series(val / oth, parent=self._parent)

    def __rtruediv__(self, other: Any) -> Series:
        oth = self._unwrap(other)
        val = self._s
        if val.dtype in (pl.Int32, pl.Int64, pl.UInt32, pl.UInt64, pl.Boolean):
            val = val.cast(pl.Float64)
        return Series(oth / val, parent=self._parent)

    def __floordiv__(self, other: Any) -> Series:
        return Series(self._s // self._unwrap(other), parent=self._parent)

    def __rfloordiv__(self, other: Any) -> Series:
        return Series(self._unwrap(other) // self._s, parent=self._parent)

    def __mod__(self, other: Any) -> Series:
        return Series(self._s % self._unwrap(other), parent=self._parent)

    def __pow__(self, power: Any) -> Series:
        return Series(self._s ** self._unwrap(power), parent=self._parent)

    def __gt__(self, other: Any) -> Series:
        return Series(self._s > self._unwrap(other), parent=self._parent)

    def __ge__(self, other: Any) -> Series:
        return Series(self._s >= self._unwrap(other), parent=self._parent)

    def __lt__(self, other: Any) -> Series:
        return Series(self._s < self._unwrap(other), parent=self._parent)

    def __le__(self, other: Any) -> Series:
        return Series(self._s <= self._unwrap(other), parent=self._parent)

    def __eq__(self, other: Any) -> Series:
        return Series(self._s == self._unwrap(other), parent=self._parent)

    def __ne__(self, other: Any) -> Series:
        return Series(self._s != self._unwrap(other), parent=self._parent)

    def __and__(self, other: Any) -> Series:
        val = self._s
        oth = self._unwrap(other)
        if val.dtype != pl.Boolean:
            val = val.cast(pl.Boolean)
        if isinstance(oth, pl.Series) and oth.dtype != pl.Boolean:
            oth = oth.cast(pl.Boolean)
        return Series(val & oth, parent=self._parent)

    def __rand__(self, other: Any) -> Series:
        return self.__and__(other)

    def __or__(self, other: Any) -> Series:
        val = self._s
        oth = self._unwrap(other)
        if val.dtype != pl.Boolean:
            val = val.cast(pl.Boolean)
        if isinstance(oth, pl.Series) and oth.dtype != pl.Boolean:
            oth = oth.cast(pl.Boolean)
        return Series(val | oth, parent=self._parent)

    def __ror__(self, other: Any) -> Series:
        return self.__or__(other)

    def __invert__(self) -> Series:
        val = self._s
        if val.dtype != pl.Boolean:
            val = val.cast(pl.Boolean)
        return Series(~val, parent=self._parent)

    def __neg__(self) -> Series:
        val = self._s
        if val.dtype == pl.Boolean:
            val = val.cast(pl.Float64)
        return Series(-val, parent=self._parent)

    def __pos__(self) -> Series:
        return self


class RollingWindow:
    """Rolling window analytics on a Series."""

    def __init__(self, series: Series, window: int):
        if window <= 0:
            raise ValueError(f"Window must be positive integer, got {window}")
        self._series = series
        self._window = window

    def _apply_op(self, op_name: str, **kwargs) -> Series:
        s = self._series
        parent = s.parent
        col_name = s.name

        # If panel, perform over symbol
        if (
            parent is not None
            and "symbol" in parent.columns
            and parent._df["symbol"].n_unique() > 1
        ):
            expr = getattr(pl.col(col_name), f"rolling_{op_name}")(
                window_size=self._window, **kwargs
            )
            res_df = parent._df.select(expr.over("symbol"))
            return Series(res_df[col_name], name=col_name, parent=parent)

        # Single asset
        method = getattr(s._s, f"rolling_{op_name}")
        return Series(method(window_size=self._window, **kwargs), name=col_name, parent=parent)

    def mean(self) -> Series:
        return self._apply_op("mean")

    def std(self, ddof: int = 1) -> Series:
        return self._apply_op("std", ddof=ddof)

    def var(self, ddof: int = 1) -> Series:
        return self._apply_op("var", ddof=ddof)

    def min(self) -> Series:
        return self._apply_op("min")

    def max(self) -> Series:
        return self._apply_op("max")

    def sum(self) -> Series:
        return self._apply_op("sum")

    def median(self) -> Series:
        return self._apply_op("median")

    def quantile(self, q: float) -> Series:
        return self._apply_op("quantile", quantile=q)

    def skew(self) -> Series:
        return self._apply_op("skew")

    def zscore(self) -> Series:
        m = self.mean()
        s = self.std()
        return (self._series - m) / s


class EWMWindow:
    """Exponentially weighted moving window analytics."""

    def __init__(
        self,
        series: Series,
        span: Optional[float] = None,
        halflife: Optional[float] = None,
        alpha: Optional[float] = None,
    ):
        self._series = series
        self._span = span
        self._halflife = halflife
        self._alpha = alpha

    def _apply_ewm(self, op_name: str) -> Series:
        s = self._series
        parent = s.parent
        col_name = s.name

        kwargs = {}
        if self._span is not None:
            kwargs["span"] = int(self._span)
        elif self._halflife is not None:
            kwargs["half_life"] = self._halflife
        elif self._alpha is not None:
            kwargs["alpha"] = self._alpha
        else:
            kwargs["span"] = 20

        if (
            parent is not None
            and "symbol" in parent.columns
            and parent._df["symbol"].n_unique() > 1
        ):
            expr = getattr(pl.col(col_name), f"ewm_{op_name}")(**kwargs)
            res_df = parent._df.select(expr.over("symbol"))
            return Series(res_df[col_name], name=col_name, parent=parent)

        method = getattr(s._s, f"ewm_{op_name}")
        return Series(method(**kwargs), name=col_name, parent=parent)

    def mean(self) -> Series:
        return self._apply_ewm("mean")

    def std(self) -> Series:
        return self._apply_ewm("std")

    def var(self) -> Series:
        return self._apply_ewm("var")
