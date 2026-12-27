/** The types of the `datasets` calls (`datasets.ts`) and the schemas of their data. */
import type { DatasetRow } from "../design/contract/datasets";
import type { Job } from "./jobs";
import type { components } from "./types";

/** The `datasets` schemas of the `vth` commands' `data`; `types.ts` joins every area's into `components`. */
export interface DatasetsSchemas {
    /** Body_upload_api_v1_datasets_upload_post */
    Body_upload_api_v1_datasets_upload_post: {
        /** Dataset Id */
        dataset_id: string;
        /** File */
        file: string;
    };
    /** DatasetModel */
    DatasetModel: {
        /** End */
        end: string | null;
        /** File */
        file: string;
        /** Fingerprint */
        fingerprint: string | null;
        /** Id */
        id: string;
        /** Interval */
        interval: string | null;
        /**
         * Live
         * @default false
         */
        live: boolean;
        /** Market */
        market: string | null;
        /** Modified */
        modified: string | null;
        /** Problems */
        problems: string[];
        /**
         * Refreshable
         * @default false
         */
        refreshable: boolean;
        /** Rows */
        rows: number | null;
        /** Size Bytes */
        size_bytes: number | null;
        /** Source */
        source: string | null;
        /** Start */
        start: string | null;
        /** Symbols */
        symbols: string[];
        /**
         * Valid
         * @default true
         */
        valid: boolean;
    };
    /** DateRange */
    DateRange: {
        /** From */
        from?: string | null;
        /** Symbols */
        symbols?: string[] | null;
        /** To */
        to?: string | null;
    };
    /** DownloadRequestModel */
    DownloadRequestModel: {
        /** Dataset Id */
        dataset_id: string;
        /** End */
        end?: string | null;
        /**
         * Interval
         * @default 1d
         */
        interval?: string;
        /**
         * Live
         * @description keep the dataset current with a realtime feed once the download ends
         * @default true
         */
        live?: boolean;
        /** Market */
        market: string;
        /**
         * Mode
         * @description 'replace' or 'merge' (upsert on symbol, datetime)
         * @default replace
         */
        mode?: string;
        /**
         * Scale
         * @description multiplies prices (VN30 futures: 100000)
         */
        scale?: number | null;
        /** Source */
        source: string;
        /**
         * Start
         * @description YYYY-MM-DD or ISO datetime (UTC)
         */
        start?: string | null;
        /** Symbols */
        symbols: string[];
    };
    /** DownloadStarted */
    DownloadStarted: {
        /** Dataset Id */
        dataset_id: string;
        /** Job Id */
        job_id: string;
    };
    /** FilterModel */
    FilterModel: {
        /** Column */
        column: string;
        /** Op */
        op: string;
        /** Value */
        value?: unknown;
    };
    /** GroupModel */
    GroupModel: {
        /** Count */
        count: number | null;
        /** Id */
        id: string;
        /** Name */
        name: string;
    };
    /** LiveStatus */
    LiveStatus: {
        /** Dataset Id */
        dataset_id: string;
        /** Job Id */
        job_id: string | null;
        /** Running */
        running: boolean;
    };
    /** MarketModel */
    MarketModel: {
        /** Currency */
        currency: string;
        /** Default Scale */
        default_scale: number | null;
        /** Description */
        description: string;
        /** Domestic */
        domestic: boolean;
        /** Id */
        id: string;
        /** Intervals */
        intervals: string[];
        /** Kind */
        kind: string;
        /** Name */
        name: string;
        /** Profile */
        profile: string | null;
        /**
         * Suffix
         * @default
         */
        suffix: string;
        /** Timezone */
        timezone: string;
        /** Tradable */
        tradable: boolean;
    };
    /** MergeRequest */
    MergeRequest: {
        /** Columns */
        columns?: string[] | null;
        /** Datasets */
        datasets: string[];
        /** End */
        end?: string | null;
        /**
         * How
         * @default outer
         */
        how?: string;
        /** Keys */
        keys?: string[];
        /**
         * Limit
         * @default 50
         */
        limit?: number;
        /**
         * Mode
         * @description 'union' stacks rows, 'join' adds columns
         * @default union
         */
        mode?: string;
        /**
         * Prefer
         * @default last
         */
        prefer?: string;
        /** Save As */
        save_as?: string | null;
        /** Start */
        start?: string | null;
        /** Symbols */
        symbols?: string[] | null;
    };
    /** MergeResult */
    MergeResult: {
        /** Columns */
        columns: string[];
        /** Conflicts */
        conflicts: number;
        /** Dtypes */
        dtypes: string[];
        /** Rows */
        rows: unknown[][];
        saved: components["schemas"]["DatasetModel"] | null;
        /** Summary */
        summary: {
            [key: string]: unknown;
        };
        /** Total */
        total: number;
    };
    /** OhlcvCatalog */
    OhlcvCatalog: {
        /** Intervals */
        intervals: components["schemas"]["OhlcvCount"][];
        /** Markets */
        markets: components["schemas"]["OhlcvCount"][];
        /** Rows */
        rows: number;
        /** Series */
        series: components["schemas"]["OhlcvSeries"][];
        /** Sources */
        sources: components["schemas"]["OhlcvCount"][];
    };
    /** OhlcvCount */
    OhlcvCount: {
        /** Instruments */
        instruments: number;
        /** Rows */
        rows: number;
        /** Value */
        value: string;
    };
    /** OhlcvDeleteResult */
    OhlcvDeleteResult: {
        /** Removed */
        removed: number;
    };
    /** OhlcvPanelRequest */
    OhlcvPanelRequest: {
        /**
         * Align To
         * @description the instrument whose bar ends are the clock; the others are stamped on it with their latest closed bar
         */
        align_to?: string | null;
        /** End */
        end?: string | null;
        /** Filters */
        filters?: components["schemas"]["FilterModel"][];
        /**
         * Instruments
         * @description exact panel names: BTCUSDT is spot only, BTCUSDT.PERP the perpetual
         */
        instruments?: string[] | null;
        /**
         * Interval
         * @description for a panel: its bar size; finer stored bars are resampled up to it
         */
        interval?: string | null;
        /**
         * Limit
         * @default 50
         */
        limit?: number;
        /** Markets */
        markets?: string[] | null;
        /**
         * Read At
         * @description for a panel: instrument to the stored bar size to read it at
         */
        read_at?: {
            [key: string]: string;
        } | null;
        /** Save As */
        save_as?: string | null;
        /** Sources */
        sources?: string[] | null;
        /** Start */
        start?: string | null;
        /**
         * Symbols
         * @description vendor symbols (BTCUSDT matches every market) or instruments (BTCUSDT.PERP)
         */
        symbols?: string[] | null;
        /** Tolerance Hours */
        tolerance_hours?: number | null;
    };
    /** OhlcvPanelResult */
    OhlcvPanelResult: {
        /** Columns */
        columns: string[];
        /** Dtypes */
        dtypes: string[];
        /** Instruments */
        instruments: components["schemas"]["PanelInstrument"][];
        /** Interval */
        interval: string;
        /** Rows */
        rows: unknown[][];
        saved: components["schemas"]["DatasetModel"] | null;
        /** Total */
        total: number;
    };
    /** OhlcvQueryRequest */
    OhlcvQueryRequest: {
        /** Columns */
        columns?: string[] | null;
        /**
         * Descending
         * @default false
         */
        descending?: boolean;
        /** End */
        end?: string | null;
        /** Filters */
        filters?: components["schemas"]["FilterModel"][];
        /**
         * Instruments
         * @description exact panel names: BTCUSDT is spot only, BTCUSDT.PERP the perpetual
         */
        instruments?: string[] | null;
        /**
         * Interval
         * @description for a panel: its bar size; finer stored bars are resampled up to it
         */
        interval?: string | null;
        /**
         * Limit
         * @default 100
         */
        limit?: number;
        /** Markets */
        markets?: string[] | null;
        /**
         * Offset
         * @default 0
         */
        offset?: number;
        /**
         * Read At
         * @description for a panel: instrument to the stored bar size to read it at
         */
        read_at?: {
            [key: string]: string;
        } | null;
        /** Sort */
        sort?: string | null;
        /** Sources */
        sources?: string[] | null;
        /** Start */
        start?: string | null;
        /**
         * Symbols
         * @description vendor symbols (BTCUSDT matches every market) or instruments (BTCUSDT.PERP)
         */
        symbols?: string[] | null;
    };
    /**
     * OhlcvSelection
     * @description Which bars of the store: every field narrows the selection.
     */
    OhlcvSelection: {
        /** End */
        end?: string | null;
        /** Filters */
        filters?: components["schemas"]["FilterModel"][];
        /**
         * Instruments
         * @description exact panel names: BTCUSDT is spot only, BTCUSDT.PERP the perpetual
         */
        instruments?: string[] | null;
        /**
         * Interval
         * @description for a panel: its bar size; finer stored bars are resampled up to it
         */
        interval?: string | null;
        /** Markets */
        markets?: string[] | null;
        /**
         * Read At
         * @description for a panel: instrument to the stored bar size to read it at
         */
        read_at?: {
            [key: string]: string;
        } | null;
        /** Sources */
        sources?: string[] | null;
        /** Start */
        start?: string | null;
        /**
         * Symbols
         * @description vendor symbols (BTCUSDT matches every market) or instruments (BTCUSDT.PERP)
         */
        symbols?: string[] | null;
    };
    /** OhlcvSeries */
    OhlcvSeries: {
        /** First */
        first: string;
        /** Instrument */
        instrument: string;
        /** Interval */
        interval: string;
        /** Last */
        last: string;
        /** Last Close */
        last_close: number | null;
        /** Market */
        market: string;
        /** Rows */
        rows: number;
        /** Scale */
        scale: number | null;
        /** Source */
        source: string;
        /** Symbol */
        symbol: string;
    };
    /** OhlcvSyncResult */
    OhlcvSyncResult: {
        /** Datasets */
        datasets: string[];
        /** Rows Added */
        rows_added: number;
    };
    /** PanelInstrument */
    PanelInstrument: {
        /** Clock */
        clock: boolean;
        /** First */
        first: string;
        /** Instrument */
        instrument: string;
        /** Last */
        last: string;
        /** Market */
        market: string;
        /** Panel Rows */
        panel_rows: number | null;
        /**
         * Read At
         * @description the stored bar size it was read at
         */
        read_at: string;
        /**
         * Resampled
         * @description true when read_at is finer than the panel's bar size
         */
        resampled: boolean;
        /** Rows */
        rows: number;
        /** Source */
        source: string;
        /**
         * Stamped
         * @description true when read_at is coarser: its latest closed bar is stamped on the clock
         * @default false
         */
        stamped: boolean;
    };
    /** QueryRequest */
    QueryRequest: {
        /** Columns */
        columns?: string[] | null;
        /**
         * Descending
         * @default false
         */
        descending?: boolean;
        /** End */
        end?: string | null;
        /** Filters */
        filters?: components["schemas"]["FilterModel"][];
        /**
         * Limit
         * @default 100
         */
        limit?: number;
        /**
         * Offset
         * @default 0
         */
        offset?: number;
        /** Sort */
        sort?: string | null;
        /** Start */
        start?: string | null;
        /** Symbols */
        symbols?: string[] | null;
    };
    /** QueryResult */
    QueryResult: {
        /** Columns */
        columns: string[];
        /** Dtypes */
        dtypes: string[];
        /** Limit */
        limit: number;
        /** Offset */
        offset: number;
        /** Rows */
        rows: unknown[][];
        /** Total */
        total: number;
    };
    /** QuoteModel */
    QuoteModel: {
        /** At */
        at: string | null;
        /** Change Pct */
        change_pct: number;
        /** Price */
        price: number;
        /** Session */
        session: string;
        /** Symbol */
        symbol: string;
        /** Volume */
        volume: number;
    };
    /** SampleRequest */
    SampleRequest: {
        /**
         * Bars
         * @default 1500
         */
        bars?: number;
        /**
         * Dataset Id
         * @default sample_panel
         */
        dataset_id?: string;
        /**
         * Interval
         * @default 60m
         */
        interval?: string;
        /**
         * Seed
         * @default 7
         */
        seed?: number;
        /**
         * Symbols
         * @default 5
         */
        symbols?: number;
    };
    /** SourceModel */
    SourceModel: {
        /** Description */
        description: string;
        /** Id */
        id: string;
        /** Markets */
        markets: components["schemas"]["MarketModel"][];
        /** Name */
        name: string;
        /**
         * Needs Login
         * @description whether a download may need a login; false only for a source that says it needs none
         */
        needs_login: boolean;
        /** Notes */
        notes: string[];
    };
    /** SymbolModel */
    SymbolModel: {
        /** Exchange */
        exchange: string;
        /** Kind */
        kind: string;
        /** Name */
        name: string;
        /** Symbol */
        symbol: string;
        /** Tradable */
        tradable: boolean;
    };
    /** ValueCount */
    ValueCount: {
        /** Count */
        count: number;
        /** Value */
        value: unknown;
    };
}

export type AnomalyKind = "spike" | "wick" | "zero_volume" | "flat" | "spread_z";

export interface SymbolHealth {
  bars: number;
  duplicate_bars: number;
  invalid_price_bars: number;
  zero_volume_bars: number;
  null_volume_bars: number;
  negative_volume_bars: number;
  flat_bars: number;
}

/** The `data` of `vth data anomalies`: a number is `null` with a `reason` when it cannot be computed. */
export interface SpreadAnomalies {
  dataset: string;
  a: string;
  b: string;
  interval: { a: string | null; b: string | null };
  thresholds: { pct: number; z: number };
  coverage: { a_bars: number; b_bars: number; both: number; only_a: number; only_b: number; first_shared: string | null; last_shared: string | null };
  spread: {
    bars: number; excluded: { invalid_price: number; non_finite: number };
    mean: number | null; std: number | null; min: number | null; p05: number | null; median: number | null;
    p95: number | null; max: number | null; mean_abs: number | null; reason: string | null; std_reason: string | null;
  };
  volume: { bars: number; a_total: number | null; b_total: number | null; share_a: number | null; ratio_a_to_b: number | null; reason: string | null };
  health: { a: SymbolHealth; b: SymbolHealth };
  zscore: { available: boolean; look_ahead: true; note: string; reason: string | null };
  anomalies: {
    total: number; by_kind: Record<AnomalyKind, number>; truncated: boolean;
    items: { datetime: string; symbol: string | null; kind: AnomalyKind; value: number | null; threshold: number | null; known_at_bar: boolean }[];
  };
  series: { total: number; step: number; datetime: string[]; close: (number | null)[]; low: (number | null)[]; high: (number | null)[] };
}

export interface AnomaliesRequest { a: string; b: string; from?: string; to?: string; thresholdPct?: number; zThreshold?: number; maxPoints?: number; maxAnomalies?: number }

/** One source and market of a download; `symbol_map` names vendor symbols in the dataset. */
export interface DownloadLeg {
  source: string;
  market: string;
  symbols: string[];
  symbol_map?: Record<string, string>;
  scale?: number | null;
}

/** A download of one source (`source`, `market`, `symbols`) or of several `legs`. */
export interface DownloadBody extends Partial<DownloadLeg> {
  dataset_id: string;
  legs?: DownloadLeg[];
  interval?: string;
  start?: string | null;
  end?: string | null;
  mode?: string;
  live?: boolean;
  /** Where the download runs (DIST-04): `["--on", "auto" | "main" | NODE_ID]`, or none. */
  on?: readonly string[];
}

/** The commands of the datasets list (S-12). A download and a refresh are jobs of this window: the call starts one and
 * `onDone` runs when it ends. A failed call rejects with the CLI's message. */
export interface DatasetsCalls {
  list: (signal: AbortSignal) => Promise<DatasetRow[]>;
  download: (id: string, start: string, onDone: (job: Job) => void) => Promise<unknown>;
  refresh: (id: string, onDone: (job: Job) => void) => Promise<unknown>;
  cancel: (jobId: string) => void;
  remove: (id: string) => Promise<unknown>;
  save: (id: string) => Promise<unknown>;
  importFile: (file: File, id: string, venue: { source?: string; market?: string }) => Promise<unknown>;
  sample: () => Promise<unknown>;
}
