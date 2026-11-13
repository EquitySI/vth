"""Test package skeleton, module docstrings, __all__, and NotImplementedError bodies."""

import importlib
import subprocess
import sys
import types

import pytest

MODULES_IN_SPEC_02 = [
    "vector_trading",
    "vector_trading.errors",
    "vector_trading.version",
    "vector_trading.core",
    "vector_trading.core.types",
    "vector_trading.core.schema",
    "vector_trading.core.series",
    "vector_trading.core.rolling",
    "vector_trading.core.dataframe",
    "vector_trading.core.causality",
    "vector_trading.core.progress",
    "vector_trading.core.registry",
    "vector_trading.core.import_check",
    "vector_trading.core.profile",
    "vector_trading.core.calendar",
    "vector_trading.core.instruments",
    "vector_trading.profiles",
    "vector_trading.ta",
    "vector_trading.ta._registry",
    "vector_trading.ta._kernels",
    "vector_trading.ta.ts_trend",
    "vector_trading.ta.ts_momentum",
    "vector_trading.ta.ts_volatility",
    "vector_trading.ta.ts_volume",
    "vector_trading.ta.ts_stats",
    "vector_trading.ta.cs",
    "vector_trading.ta.tf",
    "vector_trading.ta.cdl",
    "vector_trading.ta.util",
    "vector_trading.data",
    "vector_trading.data.loader",
    "vector_trading.data.validate",
    "vector_trading.data.sample",
    "vector_trading.data.fingerprint",
    "vector_trading.data.catalog",
    "vector_trading.data.sources",
    "vector_trading.data.sources.binance",
    "vector_trading.portfolio",
    "vector_trading.portfolio.account",
    "vector_trading.portfolio.sim_account",
    "vector_trading.portfolio.weights",
    "vector_trading.portfolio.reconciler",
    "vector_trading.risk",
    "vector_trading.risk.config",
    "vector_trading.risk.state",
    "vector_trading.risk.stops",
    "vector_trading.risk.breakers",
    "vector_trading.engine",
    "vector_trading.engine.config",
    "vector_trading.engine.backtest",
    "vector_trading.engine.fills",
    "vector_trading.engine.metrics",
    "vector_trading.engine.result",
    "vector_trading.engine.compare",
    "vector_trading.engine.combine",
    "vector_trading.engine.check",
    "vector_trading.optimize",
    "vector_trading.optimize.grid",
    "vector_trading.optimize.constraint",
    "vector_trading.optimize.split",
    "vector_trading.optimize.overfit",
    "vector_trading.optimize.runner",
    "vector_trading.store",
    "vector_trading.store.snapshots",
    "vector_trading.store.hashing",
    "vector_trading.cli",
    "vector_trading.cli.output",
    "vector_trading.cli.common",
    "vector_trading.cli.markdown",
    "vector_trading.cli.signals",
    "vector_trading.cli.cmd_backtest",
    "vector_trading.cli.cmd_check",
    "vector_trading.cli.cmd_optimize",
    "vector_trading.cli.cmd_runs",
    "vector_trading.cli.cmd_alphas",
    "vector_trading.cli.cmd_profiles",
    "vector_trading.cli.cmd_data",
    "vector_trading.cli.cmd_misc",
    "vector_trading.cli.cmd_ui",
    "vector_trading.cli.cmd_signal",
    "vector_trading.cli.cmd_paper",
    "vector_trading.cli.cmd_tui",
    "vector_trading.paper",
    "vector_trading.paper.buffer",
    "vector_trading.paper.feed",
    "vector_trading.paper.feeds",
    "vector_trading.paper.feeds.binance",
    "vector_trading.paper.broker",
    "vector_trading.paper.paper_broker",
    "vector_trading.paper.checks",
    "vector_trading.paper.engine",
    "vector_trading.paper.state",
    "vector_trading.paper.brokers",
    "vector_trading.tui",
]

SKELETON_MODULES = [
    "vector_trading",
    "vector_trading.errors",
    "vector_trading.version",
    "vector_trading.core",
    "vector_trading.core.schema",
    "vector_trading.core.rolling",
    "vector_trading.core.progress",
    "vector_trading.core.import_check",
    "vector_trading.core.calendar",
    "vector_trading.core.instruments",
    "vector_trading.profiles",
    "vector_trading.ta",
    "vector_trading.ta._registry",
    "vector_trading.ta._kernels",
    "vector_trading.ta.ts_trend",
    "vector_trading.ta.ts_momentum",
    "vector_trading.ta.ts_volatility",
    "vector_trading.ta.ts_volume",
    "vector_trading.ta.ts_stats",
    "vector_trading.ta.util",
    "vector_trading.data",
    "vector_trading.data.loader",
    "vector_trading.data.validate",
    "vector_trading.data.sample",
    "vector_trading.data.fingerprint",
    "vector_trading.data.catalog",
    "vector_trading.data.sources",
    "vector_trading.data.sources.binance",
    "vector_trading.portfolio",
    "vector_trading.portfolio.account",
    "vector_trading.portfolio.sim_account",
    "vector_trading.portfolio.weights",
    "vector_trading.portfolio.reconciler",
    "vector_trading.risk",
    "vector_trading.risk.config",
    "vector_trading.risk.state",
    "vector_trading.risk.stops",
    "vector_trading.risk.breakers",
    "vector_trading.engine",
    "vector_trading.engine.config",
    "vector_trading.engine.fills",
    "vector_trading.engine.metrics",
    "vector_trading.engine.result",
    "vector_trading.engine.compare",
    "vector_trading.engine.combine",
    "vector_trading.engine.check",
    "vector_trading.optimize",
    "vector_trading.optimize.constraint",
    "vector_trading.optimize.split",
    "vector_trading.optimize.overfit",
    "vector_trading.store",
    "vector_trading.store.snapshots",
    "vector_trading.store.hashing",
    "vector_trading.cli",
    "vector_trading.cli.output",
    "vector_trading.cli.common",
    "vector_trading.cli.markdown",
    "vector_trading.cli.signals",
    "vector_trading.cli.cmd_backtest",
    "vector_trading.cli.cmd_check",
    "vector_trading.cli.cmd_optimize",
    "vector_trading.cli.cmd_runs",
    "vector_trading.cli.cmd_alphas",
    "vector_trading.cli.cmd_profiles",
    "vector_trading.cli.cmd_data",
    "vector_trading.cli.cmd_misc",
    "vector_trading.cli.cmd_ui",
    "vector_trading.cli.cmd_signal",
    "vector_trading.cli.cmd_paper",
    "vector_trading.cli.cmd_tui",
    "vector_trading.paper",
    "vector_trading.paper.buffer",
    "vector_trading.paper.feed",
    "vector_trading.paper.feeds",
    "vector_trading.paper.feeds.binance",
    "vector_trading.paper.broker",
    "vector_trading.paper.paper_broker",
    "vector_trading.paper.checks",
    "vector_trading.paper.engine",
    "vector_trading.paper.state",
    "vector_trading.paper.brokers",
    "vector_trading.tui",
]


@pytest.mark.parametrize("mod_name", MODULES_IN_SPEC_02)
def test_module_exists_and_imports(mod_name: str) -> None:
    """Verify that every module in Spec 02 §2 can be imported successfully."""
    mod = importlib.import_module(mod_name)
    assert isinstance(mod, types.ModuleType)


@pytest.mark.parametrize("mod_name", MODULES_IN_SPEC_02)
def test_module_docstring_exists(mod_name: str) -> None:
    """Verify that every module in Spec 02 §2 has a non-empty docstring."""
    mod = importlib.import_module(mod_name)
    assert mod.__doc__ is not None, f"Module {mod_name} is missing a docstring"
    assert len(mod.__doc__.strip()) > 0, f"Module {mod_name} has an empty docstring"


@pytest.mark.parametrize("mod_name", SKELETON_MODULES)
def test_skeleton_module_defines_all(mod_name: str) -> None:
    """Verify that skeleton modules define __all__ and every symbol in __all__ exists."""
    mod = importlib.import_module(mod_name)
    assert hasattr(mod, "__all__"), f"Module {mod_name} does not define __all__"
    assert isinstance(mod.__all__, (list, tuple)), f"__all__ in {mod_name} is not a list or tuple"
    for symbol in mod.__all__:
        assert hasattr(mod, symbol), f"Symbol '{symbol}' in __all__ not found in {mod_name}"


def test_import_vector_trading_succeeds() -> None:
    """Verify that importing vector_trading succeeds and exposes __version__."""
    import vector_trading

    assert hasattr(vector_trading, "__version__")
    assert vector_trading.__version__ == "0.1.0"


def test_import_vector_trading_does_not_import_heavy_dependencies() -> None:
    """Verify Spec 19 §3: import vector_trading must not import typer, rich, httpx, etc."""
    code = (
        "import sys, vector_trading; "
        "banned = ['typer', 'rich', 'httpx', 'websockets', 'textual']; "
        "imported = [m for m in banned if m in sys.modules]; "
        "assert not imported, f'Banned modules imported: {imported}'"
    )
    res = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert res.returncode == 0, res.stderr


def test_error_tree_hierarchy() -> None:
    """Verify error classes inherit correctly according to Spec 03 §9."""
    from vector_trading import errors

    assert issubclass(errors.ConfigError, errors.VectorTradingError)
    assert issubclass(errors.ProfileValidationError, errors.ConfigError)
    assert issubclass(errors.DataError, errors.VectorTradingError)
    assert issubclass(errors.AlphaError, errors.VectorTradingError)
    assert issubclass(errors.AlphaNotFoundError, errors.AlphaError)
    assert issubclass(errors.DuplicateAlphaError, errors.AlphaError)
    assert issubclass(errors.AlphaImportError, errors.AlphaError)
    assert issubclass(errors.AlphaOutputError, errors.AlphaError)
    assert issubclass(errors.BannedMethodError, errors.AlphaError)
    assert issubclass(errors.LookaheadBiasError, errors.VectorTradingError)
    assert issubclass(errors.StoreError, errors.VectorTradingError)
    assert issubclass(errors.CancelledError, errors.VectorTradingError)
    assert issubclass(errors.PaperError, errors.VectorTradingError)


def test_skeleton_functions_raise_not_implemented() -> None:
    """Verify skeleton function bodies raise NotImplementedError."""
    from vector_trading.core.schema import validate_panel
    from vector_trading.data.loader import load_data
    from vector_trading.portfolio.weights import apply_weight_pipeline

    with pytest.raises(NotImplementedError):
        validate_panel(None)

    with pytest.raises(NotImplementedError):
        load_data("dummy_path")

    with pytest.raises(NotImplementedError):
        apply_weight_pipeline(None)
