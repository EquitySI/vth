"""Alpha files in the alphas directory: list, create, read, save, delete (Spec 26 section 5.2)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from vector_trading.errors import AlphaNotFoundError, ConfigError
from vector_trading.host import registry
from vector_trading.services import lint as lint_service
from vector_trading.services.settings import Settings

TEMPLATES: dict[str, str] = {
    "blank": '''"""{name}: describe the idea in one line."""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(name="{name}", description="")
def {name}(df: DataFrame, lookback: int = 20) -> Series:
    # Return one target weight per row: positive = long, negative = short, 0 = flat.
    signal = df["close"] > ta.ts_sma(df["close"], lookback)
    return signal * 1.0
''',
    "momentum": '''"""{name}: time-series momentum filtered by a trend."""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(name="{name}", description="Buy what rose, if the trend is up")
def {name}(df: DataFrame, lookback: int = 20, trend_span: int = 50) -> Series:
    momentum = df["close"].pct_change(lookback)
    trend = df["close"] > ta.ts_ema(df["close"], span=trend_span)
    return ((momentum > 0) & trend) * 1.0
''',
    "mean_reversion": '''"""{name}: buy oversold, flat otherwise."""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(name="{name}", description="Buy when RSI is low")
def {name}(df: DataFrame, period: int = 14, oversold: float = 30.0) -> Series:
    rsi = ta.ts_rsi(df["close"], period=period)
    return (rsi < oversold) * 1.0
''',
    "cross_sectional": '''"""{name}: hold the top share of symbols ranked by momentum."""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(name="{name}", description="Cross-sectional momentum")
def {name}(df: DataFrame, lookback: int = 20, top_pct: float = 0.4) -> Series:
    ranks = ta.cs_rank(df["close"].pct_change(lookback))
    return ta.cs_scale(((ranks >= 1.0 - top_pct) * 1.0), target_gross=1.0)
''',
}


def _file(settings: Settings, name: str) -> Path:
    if not registry.NAME_RE.match(name):
        raise ConfigError(
            f"alpha name '{name}' is invalid. Use lower-case letters, digits and underscores, "
            "starting with a letter (2 to 64 characters)."
        )
    path = (settings.alphas_dir / f"{name}.py").resolve()
    if settings.alphas_dir.resolve() not in path.parents:
        raise ConfigError("the alpha path is outside the alphas directory.")
    return path


def _path_of(settings: Settings, name: str) -> Path:
    spec = registry.ALPHAS.get(name)
    if spec is None:
        registry.discover_alphas(settings.alphas_dir)
        spec = registry.ALPHAS.get(name)
    if spec is not None and spec.file:
        return Path(spec.file)
    path = _file(settings, name)
    if path.is_file():
        return path
    raise AlphaNotFoundError(f"alpha '{name}' was not found. Create it first.")


def list_all(settings: Settings) -> list[dict[str, Any]]:
    """Every alpha file with its registered alphas or its last import error."""
    errors = registry.discover_alphas(settings.alphas_dir)
    rows: list[dict[str, Any]] = []
    seen_files: set[str] = set()
    for spec in registry.list_alphas():
        seen_files.add(spec.file or "")
        row = spec.to_dict()
        row["file"] = Path(spec.file).name if spec.file else None
        row["error"] = None
        rows.append(row)
    for file, message in errors.items():
        rows.append(
            {
                "name": Path(file).stem,
                "description": "",
                "file": file,
                "params": [],
                "source_hash": None,
                "error": message,
            }
        )
    return rows


def create(settings: Settings, name: str, template: str = "blank") -> dict[str, Any]:
    """Create ``{name}.py`` from a template and load it."""
    if template not in TEMPLATES:
        raise ConfigError(f"template '{template}' is unknown. Use one of {', '.join(TEMPLATES)}.")
    path = _file(settings, name)
    if path.exists():
        raise ConfigError(f"alpha file {path.name} already exists. Pick another name.")
    settings.alphas_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(TEMPLATES[template].format(name=name), encoding="utf-8")
    registry.load_file(path)
    return read_source(settings, name)


def read_source(settings: Settings, name: str) -> dict[str, Any]:
    """``{source, path, etag}`` of an alpha."""
    path = _path_of(settings, name)
    source = path.read_text(encoding="utf-8")
    return {"name": name, "source": source, "path": str(path), "etag": registry.source_hash(source)}


def save_source(settings: Settings, name: str, source: str, if_match: str | None) -> dict[str, Any]:
    """Save text; re-import it. A file that fails to import is still saved (the user is editing)
    and the error is returned as a diagnostic; the previous working version stays registered."""
    try:
        path = _path_of(settings, name)
    except AlphaNotFoundError:
        path = _file(settings, name)
    if if_match is not None and path.is_file():
        current = registry.source_hash(path.read_text(encoding="utf-8"))
        if current != if_match:
            raise ConfigError(
                f"{path.name} changed on disk since you opened it. Reload it before saving."
            )
    path.write_text(source, encoding="utf-8")
    diagnostics = lint_service.lint(source)
    error: str | None = None
    try:
        registry.load_file(path)
    except Exception as exc:
        error = str(exc)
    return {
        "name": name,
        "etag": registry.source_hash(source),
        "diagnostics": diagnostics,
        "import_error": error,
    }


def delete(settings: Settings, name: str) -> None:
    """Delete the alpha's file and forget its registration."""
    path = _path_of(settings, name)
    path.unlink()
    for stale in [n for n, s in registry.ALPHAS.items() if s.file == str(path)]:
        registry.ALPHAS.pop(stale)
