"""Request and response models: the source of ``openapi.json`` (Spec 26 section 4)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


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
    params: list[ParamModel] = Field(default_factory=list)
    error: str | None = None


class NewAlpha(BaseModel):
    name: str
    template: str = "blank"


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
    interval: str = "1h"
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
    dataset: str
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


class OptimizeRequest(BaseModel):
    alpha: str | None = None
    source: str | None = None
    dataset: str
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


class SourceModel(Out):
    id: str
    name: str
    description: str
    notes: list[str]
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


class DownloadRequestModel(BaseModel):
    source: str
    market: str
    symbols: list[str] = Field(min_length=1)
    interval: str = "1d"
    start: str | None = Field(None, description="YYYY-MM-DD or ISO datetime (UTC)")
    end: str | None = None
    dataset_id: str
    mode: str = Field("replace", description="'replace' or 'merge' (upsert on symbol, datetime)")
    scale: float | None = Field(None, description="multiplies prices (VN30 futures: 100000)")
    live: bool = Field(
        True, description="keep the dataset current with a realtime feed once the download ends"
    )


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
