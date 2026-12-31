/** The types of the `runs` calls (`runs.ts`) and the schemas of their data. */
import type { components } from "./types";

type Obj = Record<string, unknown>;

/** The `runs` schemas of the `vth` commands' `data`; `types.ts` joins every area's into `components`. */
export interface RunsSchemas {
    /** BacktestRequest */
    BacktestRequest: {
        /** Alpha */
        alpha?: string | null;
        /** Config */
        config?: {
            [key: string]: unknown;
        };
        /**
         * Dataset
         * @description blank: the alpha's data recipe is built from the OHLCV store
         */
        dataset?: string | null;
        /** Params */
        params?: {
            [key: string]: unknown;
        };
        /**
         * Profile
         * @default binance_spot
         */
        profile?: string;
        range?: components["schemas"]["DateRange"] | null;
        /** Risk */
        risk?: {
            [key: string]: unknown;
        };
        /**
         * Save
         * @default true
         */
        save?: boolean;
        /** Source */
        source?: string | null;
    };
    /** CompareRequest */
    CompareRequest: {
        /**
         * Max Points
         * @default 1500
         */
        max_points?: number;
        /** Run Ids */
        run_ids: string[];
    };
    /** OptimizationResults */
    OptimizationResults: {
        /** Objective */
        objective: string;
        /** Page */
        page: number;
        /** Page Size */
        page_size: number;
        /** Steps */
        steps: {
            [key: string]: unknown;
        }[];
        /** Total */
        total: number;
    };
    /** OptimizePreview */
    OptimizePreview: {
        /** Alpha */
        alpha: string;
        /** Combinations */
        combinations: number;
        /** Problem */
        problem: string | null;
        /** Sample */
        sample: {
            [key: string]: unknown;
        }[];
    };
    /** OptimizeRequest */
    OptimizeRequest: {
        /** Alpha */
        alpha?: string | null;
        /** Config */
        config?: {
            [key: string]: unknown;
        };
        /**
         * Constraint
         * @description e.g. 'fast < slow'
         */
        constraint?: string | null;
        /**
         * Dataset
         * @description blank: the alpha's data recipe is built from the OHLCV store
         */
        dataset?: string | null;
        /**
         * Grid
         * @description parameter -> list of values, or a spec such as '8..16:2' or '[1,2,3]'
         */
        grid?: {
            [key: string]: unknown;
        };
        /**
         * Max Combos
         * @default 5000
         */
        max_combos?: number;
        /**
         * Min Trades
         * @default 0
         */
        min_trades?: number;
        /**
         * No Split
         * @default false
         */
        no_split?: boolean;
        /**
         * Objective
         * @default sharpe_ratio
         */
        objective?: string;
        /**
         * Profile
         * @default binance_spot
         */
        profile?: string;
        range?: components["schemas"]["DateRange"] | null;
        /** Risk */
        risk?: {
            [key: string]: unknown;
        };
        /** Source */
        source?: string | null;
        /**
         * Test Frac
         * @default 0.3
         */
        test_frac?: number;
        /** Test Start */
        test_start?: string | null;
    };
    /** RunBrief */
    RunBrief: {
        /** Created */
        created: string;
        /** Dataset */
        dataset: string | null;
        /** Id */
        id: string;
        /** Profile */
        profile: string | null;
        /** State */
        state: string;
    };
    /** RunList */
    RunList: {
        /** Page */
        page: number;
        /** Page Size */
        page_size: number;
        /** Runs */
        runs: components["schemas"]["RunModel"][];
        /** Total */
        total: number;
    };
    /** RunModel */
    RunModel: {
        /** Alpha */
        alpha: string | null;
        /** Created */
        created: string;
        /** Dataset */
        dataset: string | null;
        /** Dataset Fingerprint */
        dataset_fingerprint: string | null;
        /** Diagnostics */
        diagnostics: {
            [key: string]: unknown;
        } | null;
        /** Duration Ms */
        duration_ms: number | null;
        /** Error */
        error: string | null;
        /** Events */
        events: unknown[] | null;
        /** Id */
        id: string;
        /** Kind */
        kind: string;
        /** Metrics */
        metrics: {
            [key: string]: unknown;
        } | null;
        /** Profile */
        profile: string | null;
        /** Request */
        request: {
            [key: string]: unknown;
        };
        /** Source Hash */
        source_hash: string | null;
        /** State */
        state: string;
    };
}

export interface RunBody {
  alpha?: string | null;
  source?: string | null;
  dataset?: string | null;
  profile?: string;
  params?: Obj;
  range?: { from?: string | null; to?: string | null; symbols?: string[] | null } | null;
  risk?: Obj;
  config?: Obj;
  save?: boolean;
  /** Where a backtest or an optimization runs (DIST-04): `["--on", "auto" | "main" | NODE_ID]`, or none. */
  on?: readonly string[];
}

/** Off by default: an identical stored run is reused (`result.reused`); on, `--rerun` runs it again. */
export interface Rerun {
  rerun?: boolean;
}

export interface OptimizeBody extends RunBody {
  grid?: Record<string, string>;
  constraint?: string | null;
  objective?: string;
  min_trades?: number;
  test_frac?: number;
  test_start?: string | null;
  no_split?: boolean;
  max_combos?: number;
  top_k_artifacts?: number;
  jobs?: number;
  /** Experiment YAML read in the browser; when set it is the whole request (`--experiment -`). */
  experiment?: string | null;
  walk_forward?: { mode: "rolling" | "expanding"; window_bars: number; step_bars: number; embargo_bars: number } | null;
}

/** A row of `runs list` and `runs show`: the run, with the seven keys of the metrics line in `metrics` and, for a book run,
 * `book` (its name and how many legs it has). `progress` is the share done of a running run, when the engine says it. */
export type RunRow = components["schemas"]["RunModel"] & {
  book?: { name: string; legs: number } | null;
  progress?: number | null;
  /** The worker that ran it and the job that brought it back, for a run a main sent to a worker. */
  ran_on?: { worker_id: string; name: string; job_id: string } | null;
  /** Of `runs show` alone: "unknown" when the end of the period had no offset, so the computer that made the run set
   * its zone. An older main leaves it out. */
  end_zone?: "known" | "unknown" | null;
};

export interface RunsFilter {
  alpha?: string;
  dataset?: string;
  profile?: string;
  state?: string;
  kind?: string;
  /** Text in the run's id, alpha, dataset or profile (`--query`). */
  query?: string;
  sort?: string;
  desc?: boolean;
  page?: number;
  page_size?: number;
}
