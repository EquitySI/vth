export * from "./transport";
export * from "./errors";
export * from "./pairing";

// Runs Types (Spec 30 Section 6.10.3 - 6.10.5)
export type RunState = "running" | "succeeded" | "failed" | "cancelled";

export interface Run {
  id: string;
  kind: "backtest" | "optimization";
  alpha: string;
  source_hash: string | null;
  dataset: string;
  profile: string;
  state: RunState;
  created: string;
  duration_ms: number | null;
  error: string | null;
  dataset_fingerprint: string | null;
  request: Record<string, unknown>;
  metrics: Record<string, number | string | boolean | null> | null;
  diagnostics: Record<string, unknown> | null;
  events: unknown[] | null;
}

export interface RunsPage {
  total: number;
  page: number;
  page_size: number;
  items: Run[];
}

export type Columns = Record<string, (string | number | null)[]>;

export interface TradesPage {
  total: number;
  page: number;
  page_size: number;
  columns: string[];
  rows: (string | number | null)[][];
}

export interface Step {
  index: number;
  params: Record<string, unknown>;
  train: number | null;
  train_metrics: Record<string, number | null>;
  test: number | null;
  test_metrics: Record<string, number | null>;
  trades: number | null;
  eligible: boolean;
  rank: number | null;
}

export interface StepsPage {
  total: number;
  page: number;
  page_size: number;
  objective: string;
  steps: Step[];
}

export interface RunCompare {
  equity: {
    datetime: string[];
    [key: string]: (number | null)[] | string[];
  };
  metrics: Record<string, Record<string, number | null>>;
}

// Alphas Types (Spec 30 Section 6.10.6)
export interface AlphaParam {
  name: string;
  type: string;
  default: unknown;
  choices: unknown[] | null;
}

export interface LibraryRow {
  name: string;
  description: string;
  file: string;
  source_hash: string | null;
  modified: string | null;
  error: string | null;
  data: Record<string, unknown> | null;
  params: AlphaParam[];
  runs: number;
  succeeded: number;
  last_run: {
    id: string;
    created: string;
    state: string;
    dataset: string;
    profile: string;
  } | null;
  metrics_run: string | null;
  metrics: Record<string, number | null> | null;
  best_sharpe: number | null;
  profiles: string[];
  datasets: string[];
}

export interface AlphaShow {
  name: string;
  description: string;
  file: string;
  source_hash: string | null;
  data: Record<string, unknown> | null;
  params: AlphaParam[];
  path: string;
  etag: string | null;
}

export interface AlphaSource {
  name: string;
  source: string;
}

// Datasets Types (Spec 30 Section 6.10.7)
export interface Dataset {
  id: string;
  file: string;
  size_bytes: number;
  modified: string;
  fingerprint: string;
  rows: number;
  valid: boolean;
  problems: string[];
  symbols: string[];
  interval: string | null;
  start: string | null;
  end: string | null;
  source: string | null;
  market: string | null;
  refreshable: boolean;
  live: boolean;
}

export interface DatasetShow extends Dataset {
  columns: { name: string; dtype: string }[];
  recipe: Record<string, unknown> | null;
}

export interface Preview {
  columns: string[];
  rows: (string | number | null)[][];
  total: number;
}

export interface ColumnStats {
  name: string;
  dtype: string;
  nulls: number;
  unique?: number;
  mean?: number | null;
  std?: number | null;
  min?: number | string | null;
  p25?: number | null;
  median?: number | null;
  p75?: number | null;
  max?: number | string | null;
}

export interface SymbolStats {
  symbol: string;
  rows: number;
  start: string;
  end: string;
  first_close: number | null;
  last_close: number | null;
  min_close: number | null;
  max_close: number | null;
  mean_volume: number | null;
  avg_value_traded: number | null;
  zero_volume_bars: number;
  volatility_per_bar: number | null;
  max_drawdown: number | null;
  gaps: number;
  largest_gap_seconds: number;
  total_return: number | null;
}

export interface DataStats {
  dataset: string;
  rows: number;
  columns: ColumnStats[];
  per_symbol: SymbolStats[];
}

// Paper Trading Types (Spec 30 Section 6.10.8)
export type ControlState = "running" | "paused" | "stopped";

export interface PaperSession {
  id: string;
  started_at: string;
  alpha: string;
  params: string;
  profile: string;
  feed: string;
  interval: string;
  config: string;
  risk: string;
  max_order_value: number | null;
  max_orders_per_bar: number;
}

export interface PaperPosition {
  symbol: string;
  qty: number;
  avg_price: number;
  market_value: number;
}

export interface PaperStatus {
  session: PaperSession | null;
  control_state: ControlState;
  flatten_on_stop: boolean;
  stop_file: boolean;
  last_bar: string | null;
  equity: number | null;
  cash: number | null;
  drawdown: number | null;
  positions: PaperPosition[];
  counts: { bars: number; fills: number; decisions: number };
  events: { at: string; code: string; details: Record<string, unknown> }[];
}

export interface PaperTable {
  name: "equity" | "fills" | "decisions" | "events";
  columns: Columns;
}

// Chat Types (Spec 30 Section 6.10.9)
export interface HarnessInfo {
  name: string;
  display_name: string;
  status: "ready" | "not_detected" | "disabled" | "planned";
  detected: boolean;
  path: string | null;
  version: string | null;
  enabled: boolean;
  default_model: string;
  extra_args: string[];
}

export interface ModelInfo {
  id: string;
  name: string;
  description: string;
  is_default: boolean;
  reasoning_levels: string[];
  source: string;
  reasoning: string;
}

export interface ModelsResult {
  harness: string;
  items: ModelInfo[];
  source: "live" | "static";
  note: string | null;
}

export interface ReasoningResult {
  harness: string;
  model: string | null;
  items: string[];
  source: string;
  note: string | null;
}

export interface ChatSession {
  id: string;
  harness: string;
  model: string;
  reasoning: string | null;
  conversation_id: string | null;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
  bot_id: string | null;
  schedule_id: string | null;
}

export interface ChatMessage {
  id: string;
  session_id: string;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  usage: Record<string, unknown> | null;
}

export interface SearchHit {
  message_id: string;
  session_id: string;
  session_title: string;
  harness: string;
  model: string;
  role: string;
  content: string;
  created_at: string;
}

export interface SendResult {
  session: ChatSession;
  message: ChatMessage;
  conversation_id: string | null;
  usage: Record<string, unknown> | null;
}

// Bots and Departments Types (Spec 31 Sections 7 and 9.2)
export interface BotHarness {
  name: string | null;
  model: string | null;
  reasoning: string | null;
  extra_args: string[];
}

export interface BotStats {
  skills: number;
  memory_files: number;
  memory_bytes: number;
  files: number;
  files_bytes: number;
  over_limit: boolean;
}

export interface BotInfo {
  id: string;
  name: string;
  description: string;
  kind: "bot" | "father";
  enabled: boolean;
  department: string | null;
  is_head: boolean;
  harness: BotHarness;
  platform_access: "read" | "none";
  dir: string;
  created_at: string;
  updated_at: string;
  stats: BotStats;
}

export interface BotsList {
  items: BotInfo[];
  total: number;
}

export interface Department {
  id: string;
  name: string;
  description: string;
  head: string | null;
  members: string[];
  position: number;
  created_at: string;
  updated_at: string;
}

export interface DepartmentsList {
  items: Department[];
  unassigned: string[];
}

export interface MemoryListItem {
  file: string;
  bytes: number;
  sha256: string;
  updated_at: string;
}

export interface MemoryList {
  bot_id: string;
  items: MemoryListItem[];
  total_bytes: number;
  limit_bytes: number;
  over_limit: boolean;
}

export interface MemoryFile {
  bot_id: string;
  file: string;
  text: string;
  bytes: number;
  sha256: string;
  updated_at: string;
}

// Schedules (Spec 32 Sections 10 and 11.2)
export type ScheduleStatus =
  | "active"
  | "paused"
  | "done"
  | "bot-disabled"
  | "scheduler-paused";

export type ScheduleSession = "new" | "reuse";

export type ScheduleMisfire = "run-once" | "skip";

export interface ScheduleOnceTrigger {
  kind: "once";
  at: string;
  timezone: string;
}

export interface ScheduleIntervalTrigger {
  kind: "interval";
  minutes: number;
  anchor: string;
}

export interface ScheduleCronTrigger {
  kind: "cron";
  cron: string;
  timezone: string;
}

export type ScheduleTrigger =
  | ScheduleOnceTrigger
  | ScheduleIntervalTrigger
  | ScheduleCronTrigger;

export type RunStatus = "running" | "ok" | "failed" | "timeout" | "skipped";

export interface ScheduleLastRun {
  run_id: string;
  status: RunStatus;
  started_at: string;
  finished_at: string | null;
}

export interface ScheduleInfo {
  bot_id: string;
  id: string;
  name: string;
  prompt: string;
  trigger: ScheduleTrigger;
  trigger_text: string;
  enabled: boolean;
  status: ScheduleStatus;
  session: ScheduleSession;
  harness: string | null;
  model: string | null;
  reasoning: string | null;
  misfire: ScheduleMisfire;
  catchup_minutes: number;
  timeout_minutes: number;
  fires_per_day: number;
  next_run_at: string | null;
  last_run: ScheduleLastRun | null;
  session_id: string | null;
  created_at: string;
  updated_at: string;
  created_by: string;
}

export interface ScheduleDetail extends ScheduleInfo {
  next_runs: string[];
}

export interface SchedulerState {
  enabled: boolean;
  running: boolean;
}

export interface SchedulesList {
  items: ScheduleInfo[];
  total: number;
  scheduler: SchedulerState;
}

export interface RunError {
  code: string;
  message: string;
}

export interface RunInfo {
  run_id: string;
  bot_id: string;
  schedule_id: string;
  trigger: "schedule" | "manual";
  actor: string;
  due_at: string | null;
  started_at: string;
  finished_at: string | null;
  status: RunStatus;
  reason: "missed" | "overlap" | null;
  late_seconds: number;
  missed_count: number;
  session_id: string | null;
  message_id: string | null;
  error: RunError | null;
  duration_ms: number;
}

export interface SchedulesRuns {
  bot_id: string;
  schedule_id: string | null;
  items: RunInfo[];
  total: number;
}

export type ScheduleState =
  | { scope: "one"; schedule: ScheduleDetail; scheduler_enabled: boolean }
  | { scope: "all"; schedule: null; scheduler_enabled: boolean };

export interface SchedulerHolder {
  pid: number;
  host: string;
  started_at: string;
  heartbeat_at: string;
  version: string;
}

export interface SchedulerActiveRun {
  bot_id: string;
  schedule_id: string;
  run_id: string;
  started_at: string;
}

export interface SchedulerCounts {
  schedules: number;
  active: number;
  paused: number;
  done: number;
}

export interface SchedulerStatus {
  enabled: boolean;
  running: boolean;
  holder: SchedulerHolder | null;
  max_concurrent_runs: number;
  default_timezone: string;
  active_runs: SchedulerActiveRun[];
  counts: SchedulerCounts;
}
