"""Cross-Sectional Operators across assets (ta.cs_*).

All cross-sectional operators execute across symbols at each timestamp.
When inputs are null, they do not participate in cross-sectional calculations
and remain null in the output.
"""

import polars as pl

from vector_trading.core.series import Series
from vector_trading.ta.registry import _ensure_series, ta_op


@ta_op(kind="cs", memory="finite", tier=1, outputs=("rank",))
def cs_rank(s: Series, pct: bool = True) -> Series:
    """Cross-sectional percentile rank across all assets at each timestamp.

    Rank ties are assigned average rank. If pct=True, ranks are normalized to
    [0.0, 1.0] using (rank - 1) / (count - 1), with a group of one yielding 0.5.
    Null inputs are ignored and stay null.
    """
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name

    if parent is not None and "datetime" in parent.columns:
        rk = pl.col(col_name).rank(method="average").over("datetime")
        cnt = pl.col(col_name).count().over("datetime")
        if pct:
            expr = (
                pl.when(pl.col(col_name).is_null())
                .then(None)
                .when(cnt <= 1)
                .then(0.5)
                .otherwise((rk - 1.0) / (cnt.cast(pl.Float64) - 1.0))
            )
        else:
            expr = pl.when(pl.col(col_name).is_null()).then(None).otherwise(rk)
        res_df = parent._df.select(expr.alias(col_name))
        return Series(res_df[col_name], name=col_name, parent=parent)

    # Standalone series
    raw_s = s._s
    rk = raw_s.rank(method="average")
    cnt = raw_s.drop_nulls().len()
    if pct:
        if cnt <= 1:
            res = pl.when(raw_s.is_null()).then(None).otherwise(0.5)
        else:
            res = pl.when(raw_s.is_null()).then(None).otherwise((rk - 1.0) / (cnt - 1.0))
    else:
        res = pl.when(raw_s.is_null()).then(None).otherwise(rk)
    return Series(res, name=col_name, parent=parent)


@ta_op(kind="cs", memory="finite", tier=1, outputs=("zscore",))
def cs_zscore(s: Series) -> Series:
    """Cross-sectional Z-Score at each timestamp: (x - mean) / std.

    Sample standard deviation (ddof=1) is used. If std is zero or count < 2,
    the output is null.
    """
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name

    if parent is not None and "datetime" in parent.columns:
        m = pl.col(col_name).mean().over("datetime")
        sd = pl.col(col_name).std(ddof=1).over("datetime")
        expr = (
            pl.when(pl.col(col_name).is_null() | sd.is_null() | (sd == 0.0))
            .then(None)
            .otherwise((pl.col(col_name) - m) / sd)
        )
        res_df = parent._df.select(expr.alias(col_name))
        return Series(res_df[col_name], name=col_name, parent=parent)

    # Standalone series
    raw_s = s._s
    cnt = raw_s.drop_nulls().len()
    m = raw_s.mean()
    sd = raw_s.std(ddof=1)
    if cnt < 2 or sd is None or sd == 0.0:
        res = pl.Series(col_name, [None] * len(raw_s), dtype=pl.Float64)
    else:
        res = pl.when(raw_s.is_null()).then(None).otherwise((raw_s - m) / sd)
    return Series(res, name=col_name, parent=parent)


@ta_op(kind="cs", memory="finite", tier=1, outputs=("demean",))
def cs_demean(s: Series) -> Series:
    """Cross-sectional de-meaning: x - cross_sectional_mean."""
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name

    if parent is not None and "datetime" in parent.columns:
        m = pl.col(col_name).mean().over("datetime")
        expr = pl.when(pl.col(col_name).is_null()).then(None).otherwise(pl.col(col_name) - m)
        res_df = parent._df.select(expr.alias(col_name))
        return Series(res_df[col_name], name=col_name, parent=parent)

    raw_s = s._s
    m = raw_s.mean()
    if m is None:
        res = pl.Series(col_name, [None] * len(raw_s), dtype=pl.Float64)
    else:
        res = pl.when(raw_s.is_null()).then(None).otherwise(raw_s - m)
    return Series(res, name=col_name, parent=parent)


@ta_op(kind="cs", memory="finite", tier=1, outputs=("scale",))
def cs_scale(s: Series, target_gross: float = 1.0) -> Series:
    """Scales weights cross-sectionally so sum(|w|) = target_gross at each bar.

    All-zero cross sections stay zero. Null inputs stay null.
    """
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name

    if parent is not None and "datetime" in parent.columns:
        abs_sum = pl.col(col_name).abs().sum().over("datetime")
        expr = (
            pl.when(pl.col(col_name).is_null())
            .then(None)
            .when(abs_sum == 0.0)
            .then(0.0)
            .otherwise((pl.col(col_name) / abs_sum) * target_gross)
        )
        res_df = parent._df.select(expr.alias(col_name))
        return Series(res_df[col_name], name=col_name, parent=parent)

    raw_s = s._s
    abs_sum = raw_s.abs().sum()
    if abs_sum is None or abs_sum == 0.0:
        res = pl.when(raw_s.is_null()).then(None).otherwise(0.0)
    else:
        res = pl.when(raw_s.is_null()).then(None).otherwise((raw_s / abs_sum) * target_gross)
    return Series(res, name=col_name, parent=parent)


@ta_op(kind="cs", memory="finite", tier=1, outputs=("sum",))
def cs_sum(s: Series) -> Series:
    """Cross-sectional sum at each datetime, repeated for each valid row."""
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name
    if parent is not None and "datetime" in parent.columns:
        val = pl.col(col_name).sum().over("datetime")
        expr = pl.when(pl.col(col_name).is_null()).then(None).otherwise(val)
        res_df = parent._df.select(expr.alias(col_name))
        return Series(res_df[col_name], name=col_name, parent=parent)
    val = s._s.sum()
    res = pl.when(s._s.is_null()).then(None).otherwise(val)
    return Series(res, name=col_name, parent=parent)


@ta_op(kind="cs", memory="finite", tier=1, outputs=("mean",))
def cs_mean(s: Series) -> Series:
    """Cross-sectional mean at each datetime, repeated for each valid row."""
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name
    if parent is not None and "datetime" in parent.columns:
        val = pl.col(col_name).mean().over("datetime")
        expr = pl.when(pl.col(col_name).is_null()).then(None).otherwise(val)
        res_df = parent._df.select(expr.alias(col_name))
        return Series(res_df[col_name], name=col_name, parent=parent)
    val = s._s.mean()
    res = pl.when(s._s.is_null()).then(None).otherwise(val)
    return Series(res, name=col_name, parent=parent)


@ta_op(kind="cs", memory="finite", tier=1, outputs=("std",))
def cs_std(s: Series) -> Series:
    """Cross-sectional standard deviation (ddof=1) at each datetime."""
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name
    if parent is not None and "datetime" in parent.columns:
        val = pl.col(col_name).std(ddof=1).over("datetime")
        expr = pl.when(pl.col(col_name).is_null()).then(None).otherwise(val)
        res_df = parent._df.select(expr.alias(col_name))
        return Series(res_df[col_name], name=col_name, parent=parent)
    val = s._s.std(ddof=1)
    res = pl.when(s._s.is_null()).then(None).otherwise(val)
    return Series(res, name=col_name, parent=parent)


@ta_op(kind="cs", memory="finite", tier=1, outputs=("count",))
def cs_count(s: Series) -> Series:
    """Cross-sectional non-null count at each datetime."""
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name
    if parent is not None and "datetime" in parent.columns:
        val = pl.col(col_name).count().over("datetime")
        expr = pl.when(pl.col(col_name).is_null()).then(None).otherwise(val.cast(pl.Float64))
        res_df = parent._df.select(expr.alias(col_name))
        return Series(res_df[col_name], name=col_name, parent=parent)
    val = float(s._s.drop_nulls().len())
    res = pl.when(s._s.is_null()).then(None).otherwise(val)
    return Series(res, name=col_name, parent=parent)


@ta_op(kind="cs", memory="finite", tier=1, outputs=("min",))
def cs_min(s: Series) -> Series:
    """Cross-sectional minimum at each datetime."""
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name
    if parent is not None and "datetime" in parent.columns:
        val = pl.col(col_name).min().over("datetime")
        expr = pl.when(pl.col(col_name).is_null()).then(None).otherwise(val)
        res_df = parent._df.select(expr.alias(col_name))
        return Series(res_df[col_name], name=col_name, parent=parent)
    val = s._s.min()
    res = pl.when(s._s.is_null()).then(None).otherwise(val)
    return Series(res, name=col_name, parent=parent)


@ta_op(kind="cs", memory="finite", tier=1, outputs=("max",))
def cs_max(s: Series) -> Series:
    """Cross-sectional maximum at each datetime."""
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name
    if parent is not None and "datetime" in parent.columns:
        val = pl.col(col_name).max().over("datetime")
        expr = pl.when(pl.col(col_name).is_null()).then(None).otherwise(val)
        res_df = parent._df.select(expr.alias(col_name))
        return Series(res_df[col_name], name=col_name, parent=parent)
    val = s._s.max()
    res = pl.when(s._s.is_null()).then(None).otherwise(val)
    return Series(res, name=col_name, parent=parent)


@ta_op(kind="cs", memory="finite", tier=1, outputs=("quantile",))
def cs_quantile(s: Series, buckets: int = 5) -> Series:
    """Bucket number 1..buckets based on cross-sectional rank."""
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name

    if parent is not None and "datetime" in parent.columns:
        rk = pl.col(col_name).rank(method="average").over("datetime")
        cnt = pl.col(col_name).count().over("datetime")
        pct_rk = pl.when(cnt <= 1).then(0.5).otherwise((rk - 1.0) / (cnt.cast(pl.Float64) - 1.0))
        bucket_expr = pl.min_horizontal(
            pl.lit(buckets),
            (pct_rk * float(buckets)).cast(pl.Int64) + 1,
        ).cast(pl.Float64)
        expr = pl.when(pl.col(col_name).is_null()).then(None).otherwise(bucket_expr)
        res_df = parent._df.select(expr.alias(col_name))
        return Series(res_df[col_name], name=col_name, parent=parent)

    raw_s = s._s
    cnt = raw_s.drop_nulls().len()
    if cnt == 0:
        return Series(pl.Series(col_name, [None] * len(raw_s), dtype=pl.Float64), parent=parent)
    rk = raw_s.rank(method="average")
    if cnt == 1:
        pct_rk = pl.when(raw_s.is_null()).then(None).otherwise(0.5)
    else:
        pct_rk = pl.when(raw_s.is_null()).then(None).otherwise((rk - 1.0) / (cnt - 1.0))
    b = (pct_rk * float(buckets)).cast(pl.Int64) + 1
    b = pl.min_horizontal(pl.lit(buckets), b).cast(pl.Float64)
    res = pl.when(raw_s.is_null()).then(None).otherwise(b)
    return Series(res, name=col_name, parent=parent)


@ta_op(kind="cs", memory="finite", tier=1, outputs=("top_bottom",))
def cs_top_bottom(s: Series, top_pct: float = 0.10, bottom_pct: float = 0.10) -> Series:
    """Long top quantile (+1.0), short bottom quantile (-1.0), 0.0 otherwise.

    At least one symbol per side when the percentage rounds to zero, provided
    there are at least two distinct symbols in the cross-section. Null inputs
    stay null.
    """
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name

    if parent is not None and "datetime" in parent.columns:
        cnt = pl.col(col_name).count().over("datetime")
        rk_asc = pl.col(col_name).rank(method="ordinal", descending=False).over("datetime")
        rk_desc = pl.col(col_name).rank(method="ordinal", descending=True).over("datetime")

        # Rounding rule: at least 1 per side when percentage rounds to zero
        cnt_f = cnt.cast(pl.Float64)
        n_top = pl.max_horizontal(pl.lit(1), (cnt_f * top_pct).round(0).cast(pl.Int64))
        n_bot = pl.max_horizontal(pl.lit(1), (cnt_f * bottom_pct).round(0).cast(pl.Int64))

        null_or_zero = pl.when(pl.col(col_name).is_null()).then(None).otherwise(0.0)
        expr = (
            pl.when(pl.col(col_name).is_null() | (cnt < 2))
            .then(None if parent is None else null_or_zero)
            .when(rk_desc <= n_top)
            .then(1.0)
            .when(rk_asc <= n_bot)
            .then(-1.0)
            .otherwise(0.0)
        )
        res_df = parent._df.select(expr.alias(col_name))
        return Series(res_df[col_name], name=col_name, parent=parent)

    raw_s = s._s
    cnt = raw_s.drop_nulls().len()
    if cnt < 2:
        res = pl.when(raw_s.is_null()).then(None).otherwise(0.0)
        return Series(res, name=col_name, parent=parent)

    rk_asc = raw_s.rank(method="ordinal", descending=False)
    rk_desc = raw_s.rank(method="ordinal", descending=True)
    n_top = max(1, round(cnt * top_pct))
    n_bot = max(1, round(cnt * bottom_pct))

    res = (
        pl.when(raw_s.is_null())
        .then(None)
        .when(rk_desc <= n_top)
        .then(1.0)
        .when(rk_asc <= n_bot)
        .then(-1.0)
        .otherwise(0.0)
    )
    return Series(res, name=col_name, parent=parent)


@ta_op(kind="cs", memory="finite", tier=1, outputs=("top_n",))
def cs_top_n(s: Series, n: int) -> Series:
    """True for the n largest values at each timestamp.

    Ties are broken by symbol name so the result is deterministic.
    Null inputs are never selected (return False).
    """
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name

    if parent is not None and "datetime" in parent.columns and "symbol" in parent.columns:
        # Use row index preservation
        df = parent._df.with_row_index("__row_id__")
        ranked = df.sort(
            by=["datetime", col_name, "symbol"],
            descending=[False, True, False],
            nulls_last=True,
        )
        ranked = ranked.with_columns(
            __selected__=(
                pl.col(col_name).is_not_null() & (pl.int_range(0, pl.len()).over("datetime") < n)
            )
        )
        original = ranked.sort("__row_id__")
        return Series(original["__selected__"], name=col_name, parent=parent)

    # Standalone series without symbols
    raw_s = s._s
    rk = raw_s.rank(method="ordinal", descending=True)
    res = raw_s.is_not_null() & (rk <= n)
    return Series(res, name=col_name, parent=parent)


@ta_op(kind="cs", memory="finite", tier=1, outputs=("weight_cap",))
def cs_weight_cap(s: Series, max_weight: float = 0.10) -> Series:
    """Clips absolute value to max_weight, preserving sign. Nulls stay null."""
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name

    if parent is not None and "datetime" in parent.columns:
        expr = pl.col(col_name).clip(-abs(max_weight), abs(max_weight))
        res_df = parent._df.select(expr.alias(col_name))
        return Series(res_df[col_name], name=col_name, parent=parent)

    res = s._s.clip(-abs(max_weight), abs(max_weight))
    return Series(res, name=col_name, parent=parent)


@ta_op(kind="cs", memory="finite", tier=1, outputs=("winsorize",))
def cs_winsorize(s: Series, lower: float = 0.05, upper: float = 0.95) -> Series:
    """Clips to cross-sectional quantiles at each datetime. Nulls stay null."""
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name

    if parent is not None and "datetime" in parent.columns:
        q_low = pl.col(col_name).quantile(lower).over("datetime")
        q_high = pl.col(col_name).quantile(upper).over("datetime")
        expr = pl.col(col_name).clip(q_low, q_high)
        res_df = parent._df.select(expr.alias(col_name))
        return Series(res_df[col_name], name=col_name, parent=parent)

    q_low = s._s.quantile(lower)
    q_high = s._s.quantile(upper)
    res = s._s.clip(q_low, q_high)
    return Series(res, name=col_name, parent=parent)


@ta_op(kind="cs", memory="finite", tier=2, outputs=("neutralize",))
def cs_neutralize(s: Series, group: Series | str) -> Series:
    """Cross-sectional de-meaning inside each group at each timestamp.

    group can be a Series or column name (e.g. df['sector'] or 'sector').
    Null values stay null.
    """
    s = _ensure_series(s)
    parent = s.parent
    col_name = s.name

    group_col = group.name if isinstance(group, Series) else str(group)

    if parent is not None and "datetime" in parent.columns and group_col in parent.columns:
        m = pl.col(col_name).mean().over(["datetime", group_col])
        expr = (
            pl.when(pl.col(col_name).is_null() | pl.col(group_col).is_null())
            .then(None)
            .otherwise(pl.col(col_name) - m)
        )
        res_df = parent._df.select(expr.alias(col_name))
        return Series(res_df[col_name], name=col_name, parent=parent)

    # Standalone or without datetime
    group_s = group._s if isinstance(group, Series) else pl.Series(group_col, [group] * len(s._s))
    temp_df = pl.DataFrame({col_name: s._s, "__grp__": group_s})
    m = pl.col(col_name).mean().over("__grp__")
    expr = (
        pl.when(pl.col(col_name).is_null() | pl.col("__grp__").is_null())
        .then(None)
        .otherwise(pl.col(col_name) - m)
    )
    res = temp_df.select(expr.alias(col_name))[col_name]
    return Series(res, name=col_name, parent=parent)
