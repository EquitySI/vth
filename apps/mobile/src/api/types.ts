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
  login_hint?: string | null;
  last_turn?: { ok: boolean; at: string; code: string | null; message: string | null } | null;
  /** The rest is not sent by an older computer. */
  state?: "ready" | "needs-login" | "not-installed";
  models?: { id: string; name: string; is_default: boolean }[];
  /** The reasoning levels of its models together. */
  efforts?: string[];
  default_effort?: string | null;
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
  home?: boolean;
  /** Left out by an older vth; null before the chat's first turn. */
  work?: ChatWork | null;
}

/** What a chat is doing (Spec 29 section 5.4): fixed words, never text of the chat. */
export interface ChatWork {
  state: "working" | "waiting" | "failed" | "done";
  activity: "thinking" | "writing" | "reading" | "searching" | "editing" | "command" | "web" | "agent" | "tool" | null;
  since: string | null;
  needs: { kind: "confirm"; command: string; at: string } | null;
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
  /** The three of `bots list` alone; an older vth leaves them out. */
  replying?: boolean;
  paused?: boolean;
  last_spoke_at?: string | null;
  /** Spec 31 section 7: the mark the owner chose. A `picture` names a file, never its content. */
  avatar?: { style: number; tint: number | null; picture: { mime: string; bytes: number; sha256: string } | null };
  /** The template it was made from; an older vth leaves it out. */
  template?: string | null;
}

/** One role of `bots templates list` (Spec 39 section 6.4). */
export interface BotTemplateInfo {
  id: string;
  version: number;
  name: string;
  description: string;
  skills: string[];
  role: string;
  department: string;
  harness: string;
  model: string | null;
  head: boolean;
  reach: string[];
  avatar: { style: number; tint: number | null };
  available: boolean;
  /** Why it cannot be hired yet. */
  reason: string | null;
}

export interface BotSkillInfo {
  name: string;
  description: string;
  bytes: number;
  source: "own" | "shared" | "builtin";
  valid: boolean;
  enabled: boolean;
  /** Why it cannot be on, or null. */
  blocked_reason: string | null;
  new: boolean;
  /** For a hidden one: the kind of the skill that is used in its place. */
  overridden: "own" | "shared" | "builtin" | null;
}

/** `bots skills list`: the skills the agent has, and the ones another of the same name stands in for. */
export interface BotSkillsList {
  bot_id: string;
  items: BotSkillInfo[];
  hidden: BotSkillInfo[];
}

export interface BotSkillText {
  name: string;
  description: string;
  text: string;
  bytes: number;
  sha256: string;
  updated_at: string | null;
}

/** `bots soul show` and `set` (Spec 39 section 5.1). */
export interface BotSoul {
  bot: string;
  file: string;
  text: string;
  bytes: number;
  sha256: string;
  default: boolean;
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

export type ScheduleRepeat = "daily" | "weekdays" | "weekly" | "monthly";

export type ScheduleMisfire = "run-once" | "skip";

/** What a schedule runs: a prompt as a chat turn, or a command registered on the PC, with no agent (Spec 32 section 7.2). */
export type ScheduleKind = "agent" | "command";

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

/** A time of day that comes back (Spec 32 section 7.3). `days` are 0 (Sunday) to 6 (Saturday) in ascending order for
 * `weekly` and `[]` for the others; `month_day` is 1 to 31 for `monthly` and null for the others. */
export interface ScheduleRepeatTrigger {
  kind: "repeat";
  repeat: ScheduleRepeat;
  time: string;
  days: number[];
  month_day: number | null;
  timezone: string;
}

export type ScheduleTrigger =
  | ScheduleOnceTrigger
  | ScheduleIntervalTrigger
  | ScheduleRepeatTrigger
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
  /** Left out for an `agent` schedule. */
  kind?: ScheduleKind;
  /** The name of the registered command, for a `command` schedule only. */
  command?: string;
  /** Null for a `command` schedule. */
  prompt: string | null;
  trigger: ScheduleTrigger;
  trigger_text: string;
  enabled: boolean;
  status: ScheduleStatus;
  harness: string | null;
  model: string | null;
  reasoning: string | null;
  misfire: ScheduleMisfire;
  catchup_minutes: number;
  timeout_minutes: number;
  fires_per_day: number;
  next_run_at: string | null;
  last_run: ScheduleLastRun | null;
  /** The latest runs, oldest first, skips included: at most 8. */
  recent_runs: ScheduleLastRun[];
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
  /** Left out by a PC older than the command schedules: `agent`. */
  kind?: ScheduleKind;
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
  /** The program's exit code when a command run ended by itself; null otherwise. */
  exit_code?: number | null;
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

// Connector types (Spec 33, docs/cli/07_json_schemas.md 4.33-4.43).
// Money and quantities stay decimal strings; the screen formats them through formatMoney.
export type ConnectorEnvironment = "SANDBOX" | "LIVE";
export type ConnectorSide = "BUY" | "SELL";
export type ConnectorOrderType = "MARKET" | "LIMIT";
export type ConnectorFieldKind = "text" | "password" | "secret" | "otp" | "select";
export type ConnectorAuthKind = "credentials" | "challenge" | "complete";
export type ConnectorOrderStatus =
  | "PENDING"
  | "NEW"
  | "PARTIALLY_FILLED"
  | "FILLED"
  | "CANCELED"
  | "REJECTED"
  | "EXPIRED"
  | "UNKNOWN";

export interface ConnectorFieldSpec {
  name: string;
  label: string;
  kind: ConnectorFieldKind;
  required: boolean;
  secret: boolean;
  pattern: string | null;
  help: string;
  placeholder: string;
  default: string | null;
  options: string[];
}

export interface ConnectorAuthStep {
  id: string;
  kind: ConnectorAuthKind;
  title: string;
  description: string;
  fields: ConnectorFieldSpec[];
  expires_at: string | null;
  hint: string | null;
}

export interface ConnectorCapabilities {
  markets: string[];
  order_types: ConnectorOrderType[];
  tifs: ("DAY" | "IOC" | "FOK" | "GTC")[];
  environments: ConnectorEnvironment[];
  supports_cancel: boolean;
  supports_partial_fill: boolean;
  supports_stream: boolean;
  instrument_source: string;
  notes: string;
}

export interface ConnectorDescriptor {
  id: string;
  name: string;
  version: string;
  description: string;
  fields: ConnectorFieldSpec[];
  auth_steps: ConnectorAuthStep[];
  capabilities: ConnectorCapabilities;
}

export interface ConnectorAccountField {
  name: string;
  present: boolean;
  secret: boolean;
  required: boolean;
  fingerprint: string | null;
  source: "store" | "env" | null;
}

export interface ConnectorAccountSession {
  present: boolean;
  expires_at: string | null;
}

export interface ConnectorPendingStep {
  step_id: string;
  started_at: string;
  expires_at: string | null;
}

export interface ConnectorAccount {
  key: string;
  connector: string;
  account: string;
  environment: ConnectorEnvironment;
  version: number;
  fields: ConnectorAccountField[];
  session: ConnectorAccountSession;
  pending: ConnectorPendingStep | null;
  authenticated_at: string | null;
  live_enabled: boolean;
  max_order_value: string | null;
  max_orders_per_day: number | null;
  max_notional_per_day: string | null;
  created_at: string;
  updated_at: string;
  halted: boolean;
}

export interface ConnectorAccounts {
  accounts: ConnectorAccount[];
}

export interface ConnectorPosition {
  symbol: string;
  qty: string;
  avg_price: string;
  market_price: string;
  market_value: string;
}

export interface ConnectorSnapshot {
  key: string;
  account_id: string;
  environment: ConnectorEnvironment;
  currency: string;
  cash: string;
  equity: string;
  buying_power: string;
  positions: ConnectorPosition[];
  at: string;
}

export interface ConnectorInstrument {
  symbol: string;
  base: string;
  quote: string;
  kind: string;
  market: string;
  tick_size: string;
  step_size: string;
  min_qty: string;
  max_qty: string;
  min_notional: string;
}

export interface ConnectorInstruments {
  connector: string;
  account: string | null;
  instruments: ConnectorInstrument[];
}

export interface ConnectorOrderState {
  client_order_id: string;
  venue_order_id: string | null;
  symbol: string;
  side: ConnectorSide;
  type: ConnectorOrderType;
  qty: string;
  filled_qty: string;
  avg_fill_price: string | null;
  limit_price: string | null;
  status: ConnectorOrderStatus;
  updated_at: string;
  reject_reason: string | null;
}

export interface ConnectorAuditRow {
  at: string;
  action: "submit" | "cancel";
  account: string;
  environment: ConnectorEnvironment;
  dry_run: boolean;
  client_order_id: string;
  sent: boolean;
  latency_ms: number;
}

export interface ConnectorOrders {
  key: string;
  open_orders: ConnectorOrderState[];
  history: ConnectorAuditRow[];
}

export interface ConnectorFill {
  fill_id: string;
  client_order_id: string;
  symbol: string;
  side: ConnectorSide;
  qty: string;
  price: string;
  fee: string;
  fee_currency: string;
  at: string;
}

export interface ConnectorFillsPage {
  key: string;
  fills: ConnectorFill[];
  cursor: string | null;
}

export interface ConnectorCheck {
  name: string;
  ok: boolean;
  detail: string;
  fix: string;
}

export interface ConnectorDoctor {
  key: string;
  ok: boolean;
  checks: ConnectorCheck[];
}

/** `vt.live.drift.v1`: every `null` metric is unknown, never zero. */
export interface LiveDriftSlippage {
  measured: number;
  mean_bps: number | null;
  weighted_bps: number | null;
  worst_bps: number | null;
}

export interface LiveDrift {
  account: string;
  since: string | null;
  threshold_bps: number;
  audit_found: boolean;
  paper_found: boolean;
  alert: { state: "ok" | "alert" | "unknown"; threshold_bps: number; symbols: string[] };
  summary: {
    orders: number;
    sent: number;
    arrival_slippage_bps: LiveDriftSlippage;
    latency: { median_ms: number | null; p95_ms: number | null; max_ms: number | null };
  };
  outcomes: {
    submits: number;
    dry_run: number;
    sent: number;
    not_sent: number;
    duplicate: number;
    statuses: Record<string, number>;
    errors: Record<string, number>;
  };
  /**
   * Without a fill journal (or from an older server) only the first six keys are present. A
   * `null` metric is unknown with its reason in `reasons`, even while `state` is "read" or "stale".
   */
  fills: {
    state: "unknown" | "stale" | "read";
    reason: string | null;
    implementation_shortfall_bps: number | null;
    /** 0..1; a real 0 is a value. */
    fill_rate: number | null;
    /** bps. */
    fee_delta: number | null;
    tracking_error_bps: number | null;
    reasons?: {
      implementation_shortfall_bps: string | null;
      fill_rate: string | null;
      fee_delta: string | null;
      tracking_error_bps: string | null;
    };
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
  symbols: (LiveDriftSlippage & {
    symbol: string;
    orders: number;
    sent: number;
    latency_median_ms: number | null;
    alert: boolean | null;
    shortfall_bps?: number | null;
    fill_rate?: number | null;
  })[];
  orders: {
    at: string;
    client_order_id: string;
    symbol: string;
    side: string;
    arrival_slippage_bps: number | null;
    unknown_reason: string | null;
  }[];
  notes: string[];
  at: string;
}

// Alerts (Spec 30 sections 14.3 and 14.7): what happened on the PC, as the PC recorded it. The PC
// writes the severity, the subject, the message and the link; the app only shows them.
export type AlertKind =
  | "live_halted"
  | "paper_stopped"
  | "paper_paused"
  | "needs_sign_in"
  | "run_finished"
  | "run_failed"
  | "examples_done";

/** `critical` means trading stopped or a session died and a person must act. */
export type Severity = "info" | "warning" | "critical";

export interface Alert {
  /** `al_` and the store's sequence number: it rises with each alert and is never reused. */
  id: string;
  kind: AlertKind;
  severity: Severity;
  /** One line, at most 80 characters, that names the object. */
  subject: string;
  /** Plain text, at most 280 characters, English, written by the PC. */
  message: string;
  /** UTC `YYYY-MM-DDTHH:MM:SSZ`; the screen shows local time (Spec 30 section 6.9). */
  time: string;
  read: boolean;
  read_at: string | null;
  /** How many events this alert stands for (1 or more). */
  count: number;
  /** An account key, a session id, a run id, or `examples`. */
  ref: string;
  /** The PC address of the screen that shows the object; the app maps it (`links.ts`). */
  link: string;
  /** The facts of the kind, shown as label and value lines. */
  details: Record<string, string | number | null>;
}

/** What a badge needs: `alerts list --limit 0`. */
export interface AlertsCounts {
  /** Unread alerts in the home, whatever the filter. */
  unread: number;
  /** The highest severity among the unread alerts, or null. */
  worst: Severity | null;
  /** The id of the newest alert, read or not, or null. */
  newest: string | null;
}

/** `vt.alerts.list.v1`. */
export interface AlertsList extends AlertsCounts {
  /** Alerts that match the filter. */
  total: number;
  /** The `before` of the next page (the last item's id), or null on the last page. */
  next: string | null;
  /** Newest first. */
  items: Alert[];
}

/** `vt.alerts.read.v1`. */
export interface AlertsReadResult extends AlertsCounts {
  marked: number;
}

export interface AlertsQuery {
  /** `--unread`. */
  unread: boolean;
  /** 0 to 200; 0 answers the counts with no items. */
  limit: number;
  /** `--before`: the alerts older than this id. */
  before?: string | null;
}

/** What an agent did or asks for (Spec 30 section 14.10); the sentence is the computer's own. */
export interface AgentEventInfo {
  type: "agent";
  /** `ev_31`. */
  id: string;
  kind: "confirm" | "share" | "failed" | "finished";
  agent_id: string | null;
  session: string | null;
  title: string;
  details: Record<string, unknown>;
  at: string;
  read: boolean;
  count: number;
}

/** An alert in `activity list`: its subject is the title, and its fields beside. */
export interface ActivityAlertInfo {
  type: "alert";
  /** `al_1047`. */
  id: string;
  kind: AlertKind;
  title: string;
  severity: Severity;
  message: string;
  link: string;
  details: Record<string, unknown>;
  at: string;
  read: boolean;
  count: number;
  agent_id: string | null;
  session: string | null;
}

export interface ActivityListResult {
  unread: number;
  total: number;
  items: (AgentEventInfo | ActivityAlertInfo)[];
}

/** `bots schedules preview`. */
export interface SchedulePreviewInfo {
  trigger: ScheduleTrigger;
  trigger_text: string;
  fires_per_day: number;
  next_runs: string[];
}
