"""The ``run_steps`` metric columns of the run store (Spec 12 section 5.3), split from
``store.py``, which re-exports them."""

#: The training metrics a step stores, as the ``run_steps`` columns (Spec 12 section 5.3).
STEP_METRICS = (
    "sharpe_ratio",
    "sortino_ratio",
    "calmar_ratio",
    "cagr",
    "total_return",
    "annual_volatility",
    "max_drawdown",
    "win_rate",
    "profit_factor",
    "trades",
    "turnover",
    "fee_rate",
)

#: The test metrics a step stores as ``run_steps`` columns, without their ``test_`` prefix.
STEP_TEST_METRICS = ("sharpe_ratio", "cagr", "total_return", "max_drawdown", "trades")

#: Every column ``runs show --order-by`` accepts: ``rank``, ``idx``, ``eligible``, the train
#: and test objective, and the metric columns of ``run_steps``.
STEP_COLUMNS = (
    "rank",
    "idx",
    "eligible",
    "train",
    "test",
    *STEP_METRICS,
    *(f"test_{m}" for m in STEP_TEST_METRICS),
)
