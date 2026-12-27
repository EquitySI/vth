"""Request and response models: the source of ``openapi.json`` (Spec 26 section 4)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Out(BaseModel):
    """Base of every response model: fields with defaults are still always present in the
    JSON, so the OpenAPI document (and the generated TypeScript) lists them as required."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class ErrorBody(Out):
    kind: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    problems: list[str] = Field(default_factory=list)
    request_id: str | None = None


class ErrorResponse(Out):
    error: ErrorBody


class Health(Out):
    status: str
    service: str
    version: str
    engine_version: str
    python: str
    api_versions: list[str]


class Meta(Out):
    data_dir: str
    alphas_dir: str
    profiles_dir: str
    db_path: str
    max_jobs: int


class UpdateAsset(Out):
    name: str
    url: str
    size: int


class UpdateStatus(Out):
    current_version: str
    latest_version: str | None = Field(description="null when no release is published")
    update_available: bool
    install_mode: Literal["pip_wheel", "editable_git", "frozen_sidecar"]
    release_url: str | None
    published_at: str | None
    notes: str
    assets: list[UpdateAsset]


class UpdateInstallRequest(BaseModel):
    force: bool = Field(False, description="ignore the cache and reinstall the newest release")
    prerelease: bool = False


class ParamModel(Out):
    name: str
    type: str
    default: Any = None
    choices: list[Any] | None = None


class AlphaModel(Out):
    name: str
    description: str = ""
    file: str | None = None
    source_hash: str | None = None
    data: dict[str, Any] | None = None
    params: list[ParamModel] = Field(default_factory=list)
    error: str | None = None


class NewAlpha(BaseModel):
    name: str | None = Field(None, description="blank: a readable random name is chosen")
    template: str = "blank"
    description: str | None = None
    data: dict[str, Any] | None = Field(
        None, description="the data recipe the alpha's df is built from (see the Alpha data block)"
    )


class AlphaPreview(Out):
    name: str
    source: str


class SuggestedName(Out):
    name: str


class AlphaSource(Out):
    name: str
    source: str
    path: str
    etag: str


class SaveSource(BaseModel):
    source: str


class SaveResult(Out):
    name: str
    etag: str
    diagnostics: list[dict[str, Any]]
    import_error: str | None = None


class ValidateRequest(BaseModel):
    source: str
    dataset: str | None = None


class ValidateResponse(Out):
    diagnostics: list[dict[str, Any]]


class CompletionRequest(BaseModel):
    source: str
    line: int = Field(ge=1)
    column: int = Field(ge=0)
    kind: str = "complete"
    dataset: str | None = None
    trigger: str | None = None


class CompletionItem(Out):
    label: str
    kind: str
    detail: str = ""
    documentation: str = ""
    insert_text: str
    insert_text_format: str = "plain"
    sort_text: str = ""
    deprecated: bool = False


class CompletionResponse(Out):
    items: list[CompletionItem] = Field(default_factory=list)
    incomplete: bool = False
    elapsed_ms: int = 0
    contents: str | None = None
    signatures: list[dict[str, Any]] | None = None
    active_parameter: int | None = None


class DatasetModel(Out):
    id: str
    file: str
    valid: bool = True
    problems: list[str] = Field(default_factory=list)
    rows: int | None = None
    symbols: list[str] = Field(default_factory=list)
    interval: str | None = None
    start: str | None = None
    end: str | None = None
    fingerprint: str | None = None
    size_bytes: int | None = None
    modified: str | None = None
    source: str | None = None
    market: str | None = None
    refreshable: bool = False
    live: bool = False


class SampleRequest(BaseModel):
    dataset_id: str = "sample_panel"
    symbols: int = Field(5, ge=1, le=8)
    bars: int = Field(1500, ge=20, le=200_000)
    interval: str = "60m"
    seed: int = 7


class DateRange(BaseModel):
    from_: str | None = Field(None, alias="from")
    to: str | None = None
    symbols: list[str] | None = None

    model_config = {"populate_by_name": True}


class BacktestRequest(BaseModel):
    alpha: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    source: str | None = None
    dataset: str | None = Field(
        None, description="blank: the alpha's data recipe is built from the OHLCV store"
    )
    profile: str = "binance_spot"
    range: DateRange | None = None
    risk: dict[str, Any] = Field(default_factory=dict)
    config: dict[str, Any] = Field(default_factory=dict)
    save: bool = True


class JobStarted(Out):
    job_id: str
    run_id: str | None = None


class JobModel(Out):
    id: str
    kind: str
    label: str
    state: str
    progress: float
    started: str | None = None
    finished: str | None = None
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None


class RunModel(Out):
    id: str
    kind: str
    alpha: str | None = None
    source_hash: str | None = None
    dataset: str | None = None
    dataset_fingerprint: str | None = None
    profile: str | None = None
    state: str
    created: str
    duration_ms: int | None = None
    error: str | None = None
    request: dict[str, Any]
    metrics: dict[str, Any] | None = None
    diagnostics: dict[str, Any] | None = None
    events: list[Any] | None = None


class RunList(Out):
    total: int
    page: int
    page_size: int
    runs: list[RunModel]


class CompareRequest(BaseModel):
    run_ids: list[str] = Field(min_length=2, max_length=12)
    max_points: int = Field(1500, ge=50, le=20_000)


class ProfileYaml(BaseModel):
    yaml: str


class ProfileRow(Out):
    id: str
    builtin: bool
    file: str
    valid: bool
    problems: list[str]
    profile: dict[str, Any] | None = None
    kind: Literal["spot", "stock", "future"] = Field(
        "spot", description="the profile's kind; a file that does not load has the kind it names"
    )
    profile_hash: str = Field(
        "", description="hash of the loaded profile; empty when it does not load"
    )
    settlement_days: int | None = Field(
        None, description="T+n of a stock profile (Spec 07 section 2.6); null for every other kind"
    )


class WalkForward(BaseModel):
    """Walk-forward options of an optimization (Spec 12 section 3.2)."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["rolling", "expanding"] = "rolling"
    window_bars: int = Field(ge=10, description="bars of each training window (rolling)")
    step_bars: int = Field(ge=10, description="bars of each test fold; folds move on by this")
    embargo_bars: int = Field(0, ge=0, description="bars skipped between training and test")


class OptimizeRequest(BaseModel):
    alpha: str | None = None
    source: str | None = None
    dataset: str | None = Field(
        None, description="blank: the alpha's data recipe is built from the OHLCV store"
    )
    profile: str = "binance_spot"
    grid: dict[str, Any] = Field(
        default_factory=dict,
        description="parameter -> list of values, or a spec such as '8..16:2' or '[1,2,3]'",
    )
    constraint: str | None = Field(None, description="e.g. 'fast < slow'")
    objective: str = "sharpe_ratio"
    min_trades: int = Field(0, ge=0)
    test_frac: float = Field(0.3, ge=0.05, le=0.7)
    test_start: str | None = None
    no_split: bool = False
    max_combos: int = Field(5000, ge=1, le=100_000)
    range: DateRange | None = None
    risk: dict[str, Any] = Field(default_factory=dict)
    config: dict[str, Any] = Field(default_factory=dict)
    walk_forward: WalkForward | None = Field(
        None,
        description="walk-forward folds instead of one train/test split; combinations x folds "
        "count against max_combos",
    )


class OptimizePreview(Out):
    alpha: str
    combinations: int
    problem: str | None = None
    sample: list[dict[str, Any]]


class OptimizationResults(Out):
    total: int
    page: int
    page_size: int
    objective: str
    steps: list[dict[str, Any]]


class MarketModel(Out):
    id: str
    name: str
    kind: str
    currency: str
    timezone: str
    intervals: list[str]
    domestic: bool
    tradable: bool
    default_scale: float | None = None
    description: str
    profile: str | None = None
    suffix: str = ""


class SourceModel(Out):
    id: str
    name: str
    description: str
    notes: list[str]
    needs_login: bool = Field(
        description="whether a download may need a login; false only for a source that says it "
        "needs none"
    )
    markets: list[MarketModel]


class GroupModel(Out):
    id: str
    name: str
    count: int | None = None


class SymbolModel(Out):
    symbol: str
    name: str
    exchange: str
    kind: str
    tradable: bool


class DownloadLegModel(BaseModel):
    """One source and market of a multi-leg download."""

    model_config = ConfigDict(extra="forbid")

    source: str
    market: str
    symbols: list[str] = Field(min_length=1)
    symbol_map: dict[str, str] = Field(
        default_factory=dict, description="vendor symbol to the name it has in the dataset"
    )
    symbol_template: str | None = Field(
        None, description="names the unmapped symbols; takes {symbol}, {source} and {market}"
    )
    scale: float | None = Field(None, description="multiplies this leg's prices")


class DownloadRequestModel(BaseModel):
    """Either ``source``, ``market`` and ``symbols`` (one source) or ``legs``."""

    source: str | None = None
    market: str | None = None
    symbols: list[str] | None = Field(None, min_length=1)
    legs: list[DownloadLegModel] | None = Field(None, min_length=1)
    symbol_map: dict[str, str] = Field(
        default_factory=dict,
        description="vendor symbol to the name it has in the dataset (one source; with legs, "
        "give each leg its own)",
    )
    symbol_template: str | None = Field(
        None,
        description="names the unmapped symbols, e.g. {symbol}_{source}; with legs it is the "
        "default of every leg",
    )
    interval: str = "1d"
    start: str | None = Field(None, description="YYYY-MM-DD or ISO datetime (UTC)")
    end: str | None = None
    dataset_id: str
    mode: str = Field("replace", description="'replace' or 'merge' (upsert on symbol, datetime)")
    scale: float | None = Field(None, description="multiplies prices (VN30 futures: 100000)")
    live: bool = Field(
        True, description="keep the dataset current with a realtime feed once the download ends"
    )

    @model_validator(mode="after")
    def _one_shape(self) -> DownloadRequestModel:
        single = {"source": self.source, "market": self.market, "symbols": self.symbols}
        if self.legs is None:
            missing = [k for k, v in single.items() if v is None]
            if missing:
                raise ValueError(
                    f"missing {', '.join(missing)}: give source, market and symbols, or legs"
                )
            return self
        both = {**single, "scale": self.scale, "symbol_map": self.symbol_map or None}
        mixed = [k for k, v in both.items() if v is not None]
        if mixed:
            raise ValueError(f"a request with legs cannot also set {', '.join(mixed)}")
        return self


class DownloadStarted(Out):
    job_id: str
    dataset_id: str


class LiveStatus(Out):
    dataset_id: str
    running: bool
    job_id: str | None = None


class QuoteModel(Out):
    symbol: str
    price: float
    change_pct: float
    volume: float
    at: str | None = None
    session: str


class FilterModel(BaseModel):
    column: str
    op: str
    value: Any = None


class QueryRequest(BaseModel):
    columns: list[str] | None = None
    symbols: list[str] | None = None
    start: str | None = None
    end: str | None = None
    filters: list[FilterModel] = Field(default_factory=list)
    sort: str | None = None
    descending: bool = False
    offset: int = Field(0, ge=0)
    limit: int = Field(100, ge=1, le=5000)


class QueryResult(Out):
    columns: list[str]
    dtypes: list[str]
    rows: list[list[Any]]
    total: int
    offset: int
    limit: int


class ValueCount(Out):
    value: Any
    count: int


class MergeRequest(BaseModel):
    datasets: list[str] = Field(min_length=2, max_length=10)
    mode: str = Field("union", description="'union' stacks rows, 'join' adds columns")
    keys: list[str] = Field(default_factory=lambda: ["datetime", "symbol"])
    how: str = "outer"
    prefer: str = "last"
    symbols: list[str] | None = None
    start: str | None = None
    end: str | None = None
    columns: list[str] | None = None
    rename_map: dict[str, str | dict[str, str]] | None = Field(
        None,
        description="dataset id to a symbol prefix or a {symbol: new name} object, applied "
        "before the merge",
    )
    save_as: str | None = None
    limit: int = Field(50, ge=1, le=1000)


class MergeResult(Out):
    columns: list[str]
    dtypes: list[str]
    rows: list[list[Any]]
    total: int
    summary: dict[str, Any]
    conflicts: int
    saved: DatasetModel | None = None


# ---- the OHLCV store (Spec 27 section 6) -----------------------------------------------------


class OhlcvSelection(BaseModel):
    """Which bars of the store: every field narrows the selection."""

    symbols: list[str] | None = Field(
        None,
        description="vendor symbols (BTCUSDT matches every market) or instruments (BTCUSDT.PERP)",
    )
    instruments: list[str] | None = Field(
        None, description="exact panel names: BTCUSDT is spot only, BTCUSDT.PERP the perpetual"
    )
    markets: list[str] | None = None
    sources: list[str] | None = None
    interval: str | None = Field(
        None, description="for a panel: its bar size; finer stored bars are resampled up to it"
    )
    read_at: dict[str, str] | None = Field(
        None, description="for a panel: instrument to the stored bar size to read it at"
    )
    start: str | None = None
    end: str | None = None
    filters: list[FilterModel] = Field(default_factory=list)


class OhlcvQueryRequest(OhlcvSelection):
    columns: list[str] | None = None
    sort: str | None = None
    descending: bool = False
    offset: int = Field(0, ge=0)
    limit: int = Field(100, ge=1, le=5000)


class OhlcvPanelRequest(OhlcvSelection):
    align_to: str | None = Field(
        None,
        description="the instrument whose bar ends are the clock; the others are stamped on it "
        "with their latest closed bar",
    )
    tolerance_hours: float | None = Field(None, gt=0)
    save_as: str | None = None
    limit: int = Field(50, ge=1, le=1000)


class OhlcvSeries(Out):
    source: str
    market: str
    instrument: str
    symbol: str
    interval: str
    rows: int
    first: str
    last: str
    last_close: float | None = None
    scale: float | None = None


class OhlcvCount(Out):
    value: str
    rows: int
    instruments: int


class OhlcvCatalog(Out):
    rows: int
    series: list[OhlcvSeries]
    markets: list[OhlcvCount]
    sources: list[OhlcvCount]
    intervals: list[OhlcvCount]


class PanelInstrument(Out):
    instrument: str
    source: str
    market: str
    rows: int
    panel_rows: int | None = None
    first: str
    last: str
    clock: bool
    read_at: str = Field(description="the stored bar size it was read at")
    resampled: bool = Field(description="true when read_at is finer than the panel's bar size")
    stamped: bool = Field(
        False,
        description="true when read_at is coarser: its latest closed bar is stamped on the clock",
    )


class OhlcvPanelResult(Out):
    columns: list[str]
    dtypes: list[str]
    rows: list[list[Any]]
    total: int
    interval: str
    instruments: list[PanelInstrument]
    saved: DatasetModel | None = None


class OhlcvDeleteResult(Out):
    removed: int


class OhlcvSyncResult(Out):
    datasets: list[str]
    rows_added: int


# ---- the alpha library and the pool (Spec 26 section 5.6) ------------------------------------


class RunBrief(Out):
    id: str
    created: str
    state: str
    dataset: str | None = None
    profile: str | None = None


class LibraryRow(Out):
    name: str
    description: str = ""
    file: str | None = None
    source_hash: str | None = None
    modified: str | None = None
    error: str | None = None
    params: list[ParamModel] = Field(default_factory=list)
    runs: int
    succeeded: int
    last_run: RunBrief | None = None
    data: dict[str, Any] | None = None
    metrics_run: str | None = Field(None, description="the run the metrics are from")
    metrics: dict[str, float | None] | None = None
    best_sharpe: float | None = None
    profiles: list[str]
    datasets: list[str]


class PoolRequest(BaseModel):
    alphas: list[str] = Field(min_length=1, max_length=40)
    runs: dict[str, str] | None = Field(
        None, description="alpha to run id; default is the latest successful backtest"
    )
    suggest: bool = True


class PoolCurve(Out):
    curve: list[float | None]
    days: int
    sharpe: float | None = None
    annual_return: float | None = None
    total_return: float
    mdd: float
    start: str | None = None
    end: str | None = None


class PoolMember(Out):
    alpha: str
    run: str
    days: int
    total_return: float
    sharpe: float | None = None
    mean_abs_corr: float | None = None


class PoolSuggestion(Out):
    alpha: str
    run: str
    sharpe: float | None = None
    total_return: float | None = None
    max_corr: float | None = None
    mean_abs_corr: float | None = None
    pool_corr: float | None = None


class PoolResult(Out):
    alphas: list[str]
    runs: dict[str, str]
    missing: list[str]
    matrix: list[list[float | None]]
    counts: list[list[int]]
    dates: list[str]
    curves: dict[str, list[float | None]]
    pool: PoolCurve
    members: list[PoolMember]
    suggestions: list[PoolSuggestion]
    candidates: int = 0


class ServerInfo(Out):
    name: str
    version: str
    home_label: str


class PairRequest(BaseModel):
    code: str
    device_name: str
    platform: str


class PairResponse(Out):
    device_id: str
    token: str
    scope: str
    server: ServerInfo


class MeResponse(Out):
    device_id: str
    name: str
    platform: str
    scope: str
    created: str
    last_seen: str
    server: ServerInfo


class UnpairResponse(Out):
    device_id: str
    revoked: bool
