"""VectorTrading: A Minimalist Vectorized Quantitative Trading Engine."""

__version__ = "0.1.0"

# Core Data Structures
from vector_trading.core.dataframe import DataFrame
from vector_trading.core.series import Series

# Causality & Guardrails
from vector_trading.core.causality import target_context, LookaheadBiasError, CausalityContext

# Strategy Registration & Reflection
from vector_trading.core.registry import register_alpha, get_alpha, list_alphas, AlphaMetadata

# Market Profiles
from vector_trading.core.profile import (
    MarketProfile,
    ProfileValidationError,
    get_profile,
    list_profiles,
    load_profile_file,
    register_profile,
    VN_STOCK_HSX,
    VN_FUTURES_VN30,
    CRYPTO_PERP,
    US_EQUITY,
)

# Execution & Backtest
from vector_trading.engine.backtest import BacktestEngine, BacktestResult
from vector_trading.core.reconciler import PortfolioReconciler
from vector_trading.core.types import (
    Order,
    OrderSide,
    OrderType,
    OrderStatus,
    Fill,
    Position,
    AccountBalance,
    ShareLot,
)

# Optimization
from vector_trading.optimize.runner import optimize, OptimizationResult
from vector_trading.optimize.grid import expand_grid, parse_grid_spec
from vector_trading.optimize.snapshots import SnapshotStore

# Domain-specific Technical Analysis Library
import vector_trading.ta as ta
from vector_trading.ta import register_ta

import sys

try:
    from . import _core  # type: ignore
except ImportError:
    try:
        import _core  # type: ignore

        sys.modules["vector_trading._core"] = _core
    except ImportError:
        _core = None  # type: ignore

__all__ = [
    # Data Structures
    "DataFrame",
    "Series",
    # Causality
    "target_context",
    "LookaheadBiasError",
    "CausalityContext",
    # Registry
    "register_alpha",
    "get_alpha",
    "list_alphas",
    "AlphaMetadata",
    # Profiles
    "MarketProfile",
    "get_profile",
    "VN_STOCK_HSX",
    "VN_FUTURES_VN30",
    "CRYPTO_PERP",
    "US_EQUITY",
    # Backtesting & Reconciler
    "BacktestEngine",
    "BacktestResult",
    "PortfolioReconciler",
    "Order",
    "OrderSide",
    "OrderType",
    "OrderStatus",
    "Fill",
    "Position",
    "AccountBalance",
    "ShareLot",
    # Optimization
    "optimize",
    "OptimizationResult",
    "expand_grid",
    "parse_grid_spec",
    "SnapshotStore",
    # Technical Analysis
    "ta",
    "register_ta",
]
