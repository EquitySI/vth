"""Alpha files in the alphas directory: list, create, read, save, delete (Spec 26 section 5.2)."""

from __future__ import annotations

import json
import logging
import random
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.errors import AlphaNotFoundError, ConfigError
from vector_trading.host import listing, registry
from vector_trading.host import recipe as recipe_mod
from vector_trading.services import alpha_sources
from vector_trading.services import lint as lint_service
from vector_trading.services.names import readable_name
from vector_trading.services.settings import Settings

log = logging.getLogger("vector_trading.alphas")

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


def _keep_file(settings: Settings, path: Path, source: str) -> None:
    """Keep the source of a file read for the first time (Spec 40 section 8.2). A source that
    does not import is not a version, so it is not kept."""
    digest = registry.source_hash(source)
    names = alpha_sources.registered(digest)
    if not names:
        with alpha_sources.connect(settings.db_path) as conn:
            if alpha_sources.holds(conn, source):
                return
        listing.rediscover(settings.alphas_dir)  # the file may have changed since its load
        names = alpha_sources.registered(digest)
    if names:
        with alpha_sources.connect(settings.db_path) as conn:
            alpha_sources.record_file(conn, source, names[0], path, datetime.now(UTC))


def _keep_before_change(settings: Settings, path: Path) -> None:
    """Keep a file's source before it is overwritten or removed; failing leaves the file."""
    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:  # not Python source: nothing that could import
        return
    _keep_file(settings, path, source)


def _keep_loaded(settings: Settings, specs: list[registry.AlphaSpec], origin: str) -> None:
    """Keep the source that was just saved and imported, under its first alpha."""
    if not specs or specs[0]._source is None:
        return
    with alpha_sources.connect(settings.db_path) as conn:
        alpha_sources.record(conn, specs[0]._source, specs[0].name, origin, datetime.now(UTC))


def list_all(settings: Settings) -> list[dict[str, Any]]:
    """Every alpha file with its registered alphas or its last import error."""
    errors = listing.rediscover(settings.alphas_dir)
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


# ---- alphas written over a data recipe ---------------------------------------------------------

DATA_TEMPLATES: dict[str, str] = {
    "blank": "Nothing yet: a flat position until you write the rule",
    "trend": "Follow the target's EMA trend, long or short",
    "mean_reversion": "Fade the target's stretch from its recent mean",
    "spread": "Trade the target against a reference instrument",
    "cross_sectional": "Long the strongest and short the weakest of every instrument",
}
_DATA_BODIES: dict[str, str] = {
    "blank": """    # Return one target weight per row: positive = long, negative = short, 0 = flat.
    close = df["close"]
    signal = close * 0.0
    return signal.where(df["symbol"] == target, 0.0)""",
    "trend": """    close = df["close"]
    up = ta.ts_ema(close, span=fast) > ta.ts_ema(close, span=slow)
    weight = ta.if_else(up, 1.0, -1.0)
    return weight.where(df["symbol"] == target, 0.0)""",
    "mean_reversion": """    close = df["close"]
    z = ta.ts_zscore(close, window=window)
    long_book = ta.ts_latch(z < -entry, z > -exit_z)
    short_book = ta.ts_latch(z > entry, z < exit_z)
    weight = long_book * 1.0 - short_book * 1.0
    return weight.where(df["symbol"] == target, 0.0)""",
    "spread": """    close = df["close"]
    other = ta.ref(close, symbol=reference)  # the reference's bar at the same time
    z = ta.ts_zscore(close.log() - other.log(), window=window)
    long_book = ta.ts_latch(z < -entry, z > -exit_z)
    short_book = ta.ts_latch(z > entry, z < exit_z)
    weight = long_book * 1.0 - short_book * 1.0
    return weight.where(df["symbol"] == target, 0.0)""",
    "cross_sectional": """    close = df["close"]
    score = close.pct_change(lookback) / close.pct_change(1).rolling(lookback).std()
    return ta.cs_top_bottom(score, top_pct=top_pct, bottom_pct=top_pct)""",
}
_DATA_SIGNATURES: dict[str, str] = {
    "blank": 'target: str = "{target}"',
    "trend": 'target: str = "{target}", fast: int = 20, slow: int = 60',
    "mean_reversion": (
        'target: str = "{target}", window: int = 30, entry: float = 1.5, exit_z: float = 0.25'
    ),
    "spread": (
        'target: str = "{target}", reference: str = "{reference}", window: int = 60, '
        "entry: float = 1.5, exit_z: float = 0.25"
    ),
    "cross_sectional": "lookback: int = 30, top_pct: float = 0.25",
}


def data_block(data: dict[str, Any]) -> str:
    """The recipe as the ``data=`` argument of the decorator (readable Python, one key a line)."""
    lines = ["    data={"]
    for key in recipe_mod.KEYS:
        if key not in data:
            continue
        value = data[key]
        if isinstance(value, list):
            inner = ", ".join(json.dumps(v) for v in value)
            lines.append(f'        "{key}": [{inner}],')
        elif isinstance(value, dict):
            inner = ", ".join(f"{json.dumps(k)}: {json.dumps(v)}" for k, v in value.items())
            lines.append(f'        "{key}": {{{inner}}},')
        else:
            lines.append(f'        "{key}": {json.dumps(value)},')
    lines.append("    },")
    return "\n".join(lines)


def _targets(data: dict[str, Any]) -> tuple[str, str]:
    names = data["instruments"]
    target = data.get("align_to") or names[0]
    others = [n for n in names if n != target]
    return target, (others[0] if others else target)


def render_with_data(
    name: str, template: str, data: dict[str, Any], description: str | None = None
) -> str:
    """Source of a new alpha whose ``df`` is built from ``data`` (the recipe the UI generated)."""
    if template not in DATA_TEMPLATES:
        raise ConfigError(
            f"template '{template}' is unknown for an alpha with data. "
            f"Use one of {', '.join(DATA_TEMPLATES)}."
        )
    data = recipe_mod.validate(data)
    target, reference = _targets(data)
    names = data["instruments"]
    size = data.get("interval") or "stored size"
    summary = description or (
        f"{DATA_TEMPLATES[template]} ({target}, {size})"
        if template != "cross_sectional"
        else f"{DATA_TEMPLATES[template]} ({len(names)} instruments, {size})"
    )
    resampled = [f"{n} from {s} bars" for n, s in (data.get("read_at") or {}).items()]
    notes = [
        "df is the panel this alpha reads, built from the data= recipe above:",
        f"  instruments : {', '.join(names)}",
        f"  bar size    : {size}"
        + (f" ({'; '.join(resampled)}, resampled up)" if resampled else ""),
    ]
    if data.get("align_to"):
        notes.append(
            f"  clock       : {data['align_to']} (the others are stamped on its bar ends with "
            "their latest closed bar; df['age_s'] is how old each is)"
        )
    notes.append(
        "  columns     : open, high, low, close, volume"
        + (", age_s" if data.get("align_to") else "")
    )
    note_block = "\n".join(f"    # {line}" for line in notes)
    signature = _DATA_SIGNATURES[template].format(target=target, reference=reference)
    return (
        f'"""{name}: {summary}."""\n\n'
        "from vector_trading import DataFrame, Series, register_alpha, ta\n\n\n"
        "@register_alpha(\n"
        f"    name={json.dumps(name)},\n"
        f"    description={json.dumps(summary)},\n"
        f"{data_block(data)}\n"
        ")\n"
        f"def {name}(df: DataFrame, {signature}) -> Series:\n"
        f"{note_block}\n"
        f"{_DATA_BODIES[template]}\n"
    )


def suggest_name(settings: Settings, rng: random.Random | None = None) -> str:
    """A readable random name no alpha file or registered alpha uses yet."""
    taken = {p.stem for p in settings.alphas_dir.glob("*.py")} | set(registry.ALPHAS)
    return readable_name(taken, rng)


def preview(
    settings: Settings,
    name: str | None,
    template: str,
    data: dict[str, Any] | None,
    description: str | None = None,
) -> dict[str, Any]:
    """The source ``create`` would write, without writing it."""
    name = name or suggest_name(settings)
    if not registry.NAME_RE.match(name):
        raise ConfigError(
            f"alpha name '{name}' is invalid. Use lower-case letters, digits and underscores, "
            "starting with a letter (2 to 64 characters)."
        )
    if data is not None:
        return {"name": name, "source": render_with_data(name, template, data, description)}
    if template not in TEMPLATES:
        raise ConfigError(f"template '{template}' is unknown. Use one of {', '.join(TEMPLATES)}.")
    return {"name": name, "source": TEMPLATES[template].format(name=name)}


def create(
    settings: Settings,
    name: str | None = None,
    template: str = "blank",
    data: dict[str, Any] | None = None,
    description: str | None = None,
) -> dict[str, Any]:
    """Create ``{name}.py`` from a template and load it. Without a name a readable random one is
    chosen. With ``data`` the alpha carries that data recipe and reads its ``df`` from it."""
    made = preview(settings, name, template, data, description)
    name = made["name"]
    path = _file(settings, name)
    if path.exists():
        raise ConfigError(f"alpha file {path.name} already exists. Pick another name.")
    settings.alphas_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(made["source"], encoding="utf-8")
    _keep_loaded(settings, registry.load_file(path), "new")
    return read_source(settings, name)


def read_source(settings: Settings, name: str) -> dict[str, Any]:
    """``{source, path, etag}`` of an alpha."""
    path = _path_of(settings, name)
    source = path.read_text(encoding="utf-8")
    try:
        _keep_file(settings, path, source)
    except Exception as exc:  # reading a file never depends on keeping its history
        log.warning("the source of alpha %s was not kept: %s", name, exc)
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
    if path.is_file():
        _keep_before_change(settings, path)
    path.write_text(source, encoding="utf-8")
    diagnostics = lint_service.lint(source)
    error: str | None = None
    found: list[registry.AlphaSpec] = []
    try:
        found = registry.load_file(path)
    except Exception as exc:
        error = str(exc)
    _keep_loaded(settings, found, "save")
    return {
        "name": name,
        "etag": registry.source_hash(source),
        "diagnostics": diagnostics,
        "import_error": error,
    }


def delete(settings: Settings, name: str) -> None:
    """Delete the alpha's file and forget its registration; its kept sources stay."""
    path = _path_of(settings, name)
    _keep_before_change(settings, path)
    path.unlink()
    for stale in [n for n, s in registry.ALPHAS.items() if s.file == str(path)]:
        registry.ALPHAS.pop(stale)
