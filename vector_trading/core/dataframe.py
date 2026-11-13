"""Custom DataFrame class wrapping Polars DataFrame with Pandas-compatible API."""

from __future__ import annotations
from typing import Optional, Union, List, Dict, Any, Sequence
from pathlib import Path
import polars as pl

from vector_trading.core.series import Series


class DataFrame:
    """VectorTrading DataFrame wrapping Polars DataFrame with Pandas ergonomics."""

    def __init__(self, data: Any = None):
        if data is None:
            self._df = pl.DataFrame()
        elif isinstance(data, DataFrame):
            self._df = data._df.clone()
        elif isinstance(data, pl.DataFrame):
            self._df = data
        elif isinstance(data, pl.LazyFrame):
            self._df = data.collect()
        elif isinstance(data, dict):
            # Dict of columns or Series
            converted = {}
            for k, v in data.items():
                if isinstance(v, Series):
                    converted[k] = v._s
                else:
                    converted[k] = v
            self._df = pl.DataFrame(converted)
        elif isinstance(data, list):
            self._df = pl.DataFrame(data)
        else:
            raise TypeError(f"Cannot initialize DataFrame from type: {type(data)}")

    @classmethod
    def read_parquet(cls, path: Union[str, Path]) -> DataFrame:
        """Load parquet file into DataFrame."""
        return cls(pl.read_parquet(path))

    def to_parquet(self, path: Union[str, Path]):
        """Save DataFrame to parquet file."""
        self._df.write_parquet(path)

    def to_polars(self) -> pl.DataFrame:
        """Export underlying Polars DataFrame."""
        return self._df

    @property
    def columns(self) -> List[str]:
        return self._df.columns

    @property
    def dtypes(self) -> Dict[str, Any]:
        return dict(zip(self._df.columns, self._df.dtypes))

    @property
    def shape(self):
        return self._df.shape

    def __len__(self) -> int:
        return self._df.height

    def __repr__(self) -> str:
        return f"DataFrame(rows={self._df.height}, cols={self._df.width})\n{self._df.head(5)}"

    def __getitem__(self, item: Any) -> Any:
        if isinstance(item, str):
            if item not in self._df.columns:
                raise KeyError(f"Column '{item}' not found. Available: {self._df.columns}")
            return Series(self._df[item], name=item, parent=self)
        elif isinstance(item, (list, tuple)):
            for col in item:
                if col not in self._df.columns:
                    raise KeyError(f"Column '{col}' not found. Available: {self._df.columns}")
            return DataFrame(self._df.select(list(item)))
        elif isinstance(item, Series):
            # Boolean mask filtering
            mask = item._s
            if mask.dtype != pl.Boolean:
                mask = mask.cast(pl.Boolean)
            return DataFrame(self._df.filter(mask))
        elif isinstance(item, slice):
            start = item.start or 0
            stop = item.stop if item.stop is not None else self._df.height
            length = max(0, stop - start)
            return DataFrame(self._df.slice(start, length))
        raise TypeError(f"Unsupported DataFrame indexing type: {type(item)}")

    def __setitem__(self, key: str, value: Any):
        if not isinstance(key, str):
            raise TypeError(f"Column key must be str, got {type(key)}")

        if isinstance(value, Series):
            s_val = value._s.alias(key)
        elif isinstance(value, pl.Series):
            s_val = value.alias(key)
        else:
            s_val = (
                pl.Series(key, [value] * self._df.height)
                if self._df.height > 0
                else pl.Series(key, [value])
            )

        if key in self._df.columns:
            self._df = self._df.with_columns(s_val)
        else:
            if self._df.width == 0:
                self._df = pl.DataFrame([s_val])
            else:
                self._df = self._df.with_columns(s_val)

    def __getattr__(self, name: str) -> Any:
        if "_df" in self.__dict__ and name in self._df.columns:
            return self[name]
        raise AttributeError(f"'DataFrame' object has no attribute '{name}'")

    def filter(self, condition: Union[Series, pl.Series]) -> DataFrame:
        """Filter rows based on boolean condition."""
        if isinstance(condition, Series):
            mask = condition._s
        elif isinstance(condition, pl.Series):
            mask = condition
        else:
            raise TypeError(f"filter condition must be Series, got {type(condition)}")

        if mask.dtype != pl.Boolean:
            mask = mask.cast(pl.Boolean)
        return DataFrame(self._df.filter(mask))

    def sort_values(
        self, by: Union[str, List[str]], ascending: Union[bool, List[bool]] = True
    ) -> DataFrame:
        """Sort DataFrame by one or more columns."""
        if isinstance(by, str):
            by = [by]
        descending = not ascending if isinstance(ascending, bool) else [not a for a in ascending]
        return DataFrame(self._df.sort(by, descending=descending))

    def select(self, *cols: str) -> DataFrame:
        """Select specific columns."""
        return DataFrame(self._df.select(list(cols)))

    def head(self, n: int = 5) -> DataFrame:
        """Preview first n rows."""
        return DataFrame(self._df.head(n))

    def tail(self, n: int = 5) -> DataFrame:
        """Preview last n rows."""
        return DataFrame(self._df.tail(n))

    def clone(self) -> DataFrame:
        """Deep clone DataFrame."""
        return DataFrame(self._df.clone())

    def with_columns(self, **kwargs) -> DataFrame:
        """Add or replace columns in DataFrame."""
        new_df = self.clone()
        for k, v in kwargs.items():
            new_df[k] = v
        return new_df
