"""VectorTrading: A Minimalist Vectorized Quantitative Trading Engine."""

__version__ = "0.1.0"

# Core Data Structures
import sys

# Domain-specific Technical Analysis Library
import vector_trading.ta as ta

# Causality & Guardrails
from vector_trading.core.causality import CausalityContext, LookaheadBiasError, target_context
from vector_trading.core.dataframe import DataFrame

# Market Profiles
from vector_trading.core.profile import (
    CRYPTO_PERP,
    US_EQUITY,
    VN_FUTURES_VN30,
    VN_STOCK_HSX,
    MarketProfile,
    ProfileValidationError,
    get_profile,
    list_profiles,
    load_profile_file,
    register_profile,
)
from vector_trading.core.reconciler import PortfolioReconciler

# Strategy Registration & Reflection
from vector_trading.core.registry import AlphaMetadata, get_alpha, list_alphas, register_alpha
from vector_trading.core.series import Series
from vector_trading.core.types import (
    AccountBalance,
    Fill,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
    ShareLot,
)

# Execution & Backtest
from vector_trading.engine.backtest import BacktestEngine, BacktestResult
from vector_trading.optimize.grid import expand_grid, parse_grid_spec

# Optimization
from vector_trading.optimize.runner import OptimizationResult, optimize
from vector_trading.optimize.snapshots import SnapshotStore
from vector_trading.ta import register_ta

try:
    from . import _core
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
