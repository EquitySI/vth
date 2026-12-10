/** The types of the `paper` calls (`paper.ts`). */
type Obj = Record<string, unknown>;

/** The metrics line of a session so far (`metrics` of `paper status`; Spec 16 section 17.5). */
export interface PaperMetrics {
  total_return: number | null;
  sharpe_ratio: number | null;
  max_drawdown: number | null;
  fee_rate: number | null;
  turnover: number | null;
  win_rate: number | null;
  round_trips: number | null;
}

/** `vt.paper.status.v1`. The figures `metrics`, `members` and `residual` come with `paper status` only: the answer of a
 *  control has none, and a server older than D-126 and D-127 sends none either. */
export interface PaperStatus {
  session: {
    id: string;
    alpha: string;
    profile: string;
    feed: string;
    started_at?: string;
    interval?: string;
    max_order_value?: number | null;
    max_orders_per_bar?: number | null;
    /** The version a session runs; null for an alpha's session. */
    strategy?: { name: string; version: number } | null;
  } | null;
  control_state: string;
  flatten_on_stop?: boolean;
  stop_file: boolean;
  last_bar: string | null;
  equity: number | null;
  cash: number | null;
  drawdown: number | null;
  metrics?: PaperMetrics | null;
  members?: { alpha: string; weight: number; contribution: number | null }[];
  residual?: number | null;
  positions: { symbol: string; qty: number; avg_price: number; market_value: number | null }[];
  counts: { bars: number; fills: number; decisions: number };
  events: { at: string; code: string; details: Obj }[];
}

/** `vt.live.drift.v1` (`vth live drift`, read only). Every `null` metric is unknown, never zero. */
export interface DriftSlippage { measured: number; mean_bps: number | null; weighted_bps: number | null; worst_bps: number | null }

export interface LiveDrift {
  account: string;
  since: string | null;
  threshold_bps: number;
  audit_found: boolean;
  paper_found: boolean;
  alert: { state: "ok" | "alert" | "unknown"; threshold_bps: number; symbols: string[] };
  summary: { orders: number; sent: number; arrival_slippage_bps: DriftSlippage; latency: { median_ms: number | null; p95_ms: number | null; max_ms: number | null } };
  outcomes: { submits: number; dry_run: number; sent: number; not_sent: number; duplicate: number; statuses: Record<string, number>; errors: Record<string, number> };
  /** Without a fill journal (or from an older server) only the first six keys are present. A `null`
   *  metric is unknown with its reason in `reasons`, even while `state` is "read" or "stale". */
  fills: {
    state: "unknown" | "stale" | "read";
    reason: string | null;
    implementation_shortfall_bps: number | null;
    /** 0..1; a real 0 is a value. */
    fill_rate: number | null;
    /** bps. */
    fee_delta: number | null;
    tracking_error_bps: number | null;
    reasons?: { implementation_shortfall_bps: string | null; fill_rate: string | null; fee_delta: string | null; tracking_error_bps: string | null };
    read_through?: string | null;
    since?: string | null;
    cursor?: string | null;
    stored?: number;
    unreadable_lines?: number;
    unmatched?: number;
    orders_read?: number;
    orders_not_read?: number;
    profile?: string | null;
    /** A command for the person to run; the card only shows it. */
    next?: string | null;
  };
  /** `shortfall_bps` and `fill_rate` are null without a fill journal and absent from an older server. */
  symbols: (DriftSlippage & {
    symbol: string; orders: number; sent: number; latency_median_ms: number | null; alert: boolean | null;
    shortfall_bps?: number | null; fill_rate?: number | null;
  })[];
  orders: { at: string; client_order_id: string; symbol: string; side: string; arrival_slippage_bps: number | null; unknown_reason: string | null }[];
  notes: string[];
  at: string;
}
