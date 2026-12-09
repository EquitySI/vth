/** The types of the `alphas` calls (`alphas.ts`) and the schemas of their data. */
import type { components } from "./types";

/** The `alphas` schemas of the `vth` commands' `data`; `types.ts` joins every area's into `components`. */
export interface AlphasSchemas {
    /** AlphaModel */
    AlphaModel: {
        /** Data */
        data: {
            [key: string]: unknown;
        } | null;
        /**
         * Description
         * @default
         */
        description: string;
        /** Error */
        error: string | null;
        /** File */
        file: string | null;
        /** Name */
        name: string;
        /** Params */
        params: components["schemas"]["ParamModel"][];
        /** Source Hash */
        source_hash: string | null;
    };
    /** AlphaPreview */
    AlphaPreview: {
        /** Name */
        name: string;
        /** Source */
        source: string;
    };
    /** AlphaSource */
    AlphaSource: {
        /** Etag */
        etag: string;
        /** Name */
        name: string;
        /** Path */
        path: string;
        /** Source */
        source: string;
    };
    /** CompletionItem */
    CompletionItem: {
        /**
         * Deprecated
         * @default false
         */
        deprecated: boolean;
        /**
         * Detail
         * @default
         */
        detail: string;
        /**
         * Documentation
         * @default
         */
        documentation: string;
        /** Insert Text */
        insert_text: string;
        /**
         * Insert Text Format
         * @default plain
         */
        insert_text_format: string;
        /** Kind */
        kind: string;
        /** Label */
        label: string;
        /**
         * Sort Text
         * @default
         */
        sort_text: string;
    };
    /** CompletionRequest */
    CompletionRequest: {
        /** Column */
        column: number;
        /** Dataset */
        dataset?: string | null;
        /**
         * Kind
         * @default complete
         */
        kind?: string;
        /** Line */
        line: number;
        /** Source */
        source: string;
        /** Trigger */
        trigger?: string | null;
    };
    /** CompletionResponse */
    CompletionResponse: {
        /** Active Parameter */
        active_parameter: number | null;
        /** Contents */
        contents: string | null;
        /**
         * Elapsed Ms
         * @default 0
         */
        elapsed_ms: number;
        /**
         * Incomplete
         * @default false
         */
        incomplete: boolean;
        /** Items */
        items: components["schemas"]["CompletionItem"][];
        /** Signatures */
        signatures: {
            [key: string]: unknown;
        }[] | null;
    };
    /** LibraryRow */
    LibraryRow: {
        /** Best Sharpe */
        best_sharpe: number | null;
        /** Data */
        data: {
            [key: string]: unknown;
        } | null;
        /** Datasets */
        datasets: string[];
        /**
         * Description
         * @default
         */
        description: string;
        /** Error */
        error: string | null;
        /** File */
        file: string | null;
        last_run: components["schemas"]["RunBrief"] | null;
        /** Metrics */
        metrics: {
            [key: string]: number | null;
        } | null;
        /**
         * Metrics Run
         * @description the run the metrics are from
         */
        metrics_run: string | null;
        /** Modified */
        modified: string | null;
        /** Name */
        name: string;
        /** Params */
        params: components["schemas"]["ParamModel"][];
        /** Profiles */
        profiles: string[];
        /** Runs */
        runs: number;
        /** Source Hash */
        source_hash: string | null;
        /** Succeeded */
        succeeded: number;
    };
    /** NewAlpha */
    NewAlpha: {
        /**
         * Data
         * @description the data recipe the alpha's df is built from (see the Alpha data block)
         */
        data?: {
            [key: string]: unknown;
        } | null;
        /** Description */
        description?: string | null;
        /**
         * Name
         * @description blank: a readable random name is chosen
         */
        name?: string | null;
        /**
         * Template
         * @default blank
         */
        template?: string;
    };
    /** ParamModel */
    ParamModel: {
        /** Choices */
        choices: unknown[] | null;
        /** Default */
        default: unknown;
        /** Name */
        name: string;
        /** Type */
        type: string;
    };
    /** PoolCurve */
    PoolCurve: {
        /** Annual Return */
        annual_return: number | null;
        /** Curve */
        curve: (number | null)[];
        /** Days */
        days: number;
        /** End */
        end: string | null;
        /** Mdd */
        mdd: number;
        /** Sharpe */
        sharpe: number | null;
        /** Start */
        start: string | null;
        /** Total Return */
        total_return: number;
    };
    /** PoolMember */
    PoolMember: {
        /** Alpha */
        alpha: string;
        /** Days */
        days: number;
        /** Mean Abs Corr */
        mean_abs_corr: number | null;
        /** Run */
        run: string;
        /** Sharpe */
        sharpe: number | null;
        /** Total Return */
        total_return: number;
    };
    /** PoolRequest */
    PoolRequest: {
        /** Alphas */
        alphas: string[];
        /**
         * Runs
         * @description alpha to run id; default is the latest successful backtest
         */
        runs?: {
            [key: string]: string;
        } | null;
        /**
         * Suggest
         * @default true
         */
        suggest?: boolean;
    };
    /** PoolResult */
    PoolResult: {
        /** Alphas */
        alphas: string[];
        /**
         * Candidates
         * @default 0
         */
        candidates: number;
        /** Counts */
        counts: number[][];
        /** Curves */
        curves: {
            [key: string]: (number | null)[];
        };
        /** Dates */
        dates: string[];
        /** Matrix */
        matrix: (number | null)[][];
        /** Members */
        members: components["schemas"]["PoolMember"][];
        /** Missing */
        missing: string[];
        pool: components["schemas"]["PoolCurve"];
        /** Runs */
        runs: {
            [key: string]: string;
        };
        /** Suggestions */
        suggestions: components["schemas"]["PoolSuggestion"][];
    };
    /** PoolSuggestion */
    PoolSuggestion: {
        /** Alpha */
        alpha: string;
        /** Max Corr */
        max_corr: number | null;
        /** Mean Abs Corr */
        mean_abs_corr: number | null;
        /** Pool Corr */
        pool_corr: number | null;
        /** Run */
        run: string;
        /** Sharpe */
        sharpe: number | null;
        /** Total Return */
        total_return: number | null;
    };
    /** SaveResult */
    SaveResult: {
        /** Diagnostics */
        diagnostics: {
            [key: string]: unknown;
        }[];
        /** Etag */
        etag: string;
        /** Import Error */
        import_error: string | null;
        /** Name */
        name: string;
    };
    /** SaveSource */
    SaveSource: {
        /** Source */
        source: string;
    };
    /** SuggestedName */
    SuggestedName: {
        /** Name */
        name: string;
    };
    /** ValidateRequest */
    ValidateRequest: {
        /** Dataset */
        dataset?: string | null;
        /** Source */
        source: string;
    };
    /** ValidateResponse */
    ValidateResponse: {
        /** Diagnostics */
        diagnostics: {
            [key: string]: unknown;
        }[];
    };
}

export type WeightMethod = "equal" | "inverse-vol" | "custom";

export interface PoolFigures {
  days: number;
  sharpe: number | null;
  annual_return: number | null;
  total_return: number;
  mdd: number;
  start: string | null;
  end: string | null;
  vol: number | null;
}

/** The `portfolio` of a weighted pool call: research output, not a tradable result. */
export interface PoolPortfolio {
  method: WeightMethod;
  weights: Record<string, number>;
  rule: string;
  in_sample: boolean;
  dates: string[];
  equity: (number | null)[];
  drawdown: (number | null)[];
  alphas_per_day: number[];
  stats: PoolFigures & { alphas: number; overlap_days: number };
  diversification: { ratio: number | null; weighted_vol: number | null; portfolio_vol: number | null; days: number; alphas: number; reason: string | null };
  table: (PoolFigures & { alpha: string; weight: number })[];
  turnover: { value: null; reason: string };
  notes: string[];
}

export type EditorKind = "complete" | "hover" | "signature";
