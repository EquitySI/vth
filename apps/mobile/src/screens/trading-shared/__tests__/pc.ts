import { makePc, type Answer, type Pc } from "../../shared/__tests__/pc";

// A paired PC for the tests of the Live tab: every answer has the shape the CLI sends (`vt.connectors.*.v1`,
// `vt.live.drift.v1`, `vt.paper.*.v1`), keyed by the command and its subcommand, and every call is kept so a test reads
// exactly what was sent. No venue is called: this is a recorded answer, nothing else.

const NOW = Date.now();
export const ago = (minutes: number): string => new Date(NOW - minutes * 60_000).toISOString();

export interface WireAccount {
  key: string;
  connector: string;
  account: string;
  environment: "SANDBOX" | "LIVE";
  version: number;
  fields: [];
  session: { present: boolean; expires_at: string | null };
  pending: null;
  authenticated_at: string | null;
  live_enabled: boolean;
  max_order_value: string | null;
  max_orders_per_day: number | null;
  max_notional_per_day: string | null;
  caps_currency: string | null;
  created_at: string;
  updated_at: string;
  halted: boolean;
  strategy: { active: string | null; pending: string | null };
}

export function account(connector: string, name: string, environment: "SANDBOX" | "LIVE", over: Partial<WireAccount> = {}): WireAccount {
  return {
    key: `${connector}:${name}`,
    connector,
    account: name,
    environment,
    version: 2,
    fields: [],
    session: { present: true, expires_at: null },
    pending: null,
    authenticated_at: ago(600),
    live_enabled: environment === "LIVE",
    max_order_value: "50",
    max_orders_per_day: 20,
    max_notional_per_day: "500",
    caps_currency: "USDT",
    created_at: ago(9000),
    updated_at: ago(120),
    halted: false,
    strategy: { active: null, pending: null },
    ...over,
  };
}

/** A live account that trades, a sandbox account that needs a sign-in, one made before the split (`bybit:main`, the venue id
 * with SANDBOX), a halted one and the bundled fake. */
export const ACCOUNTS: WireAccount[] = [
  account("binance", "main", "LIVE", { strategy: { active: "crypto_core@2", pending: "crypto_core@3" } }),
  account("okx-sandbox", "test", "SANDBOX", { session: { present: false, expires_at: null }, authenticated_at: null }),
  account("bybit", "main", "SANDBOX"),
  account("binance-sandbox", "main", "SANDBOX", { halted: true }),
  account("fake", "main", "SANDBOX", { caps_currency: "USD" }),
];

const connector = (id: string, name: string, over: Record<string, unknown> = {}) => ({
  id,
  name,
  version: "1.0.0",
  description: `${name}.`,
  fields: [],
  auth_steps: [],
  capabilities: { markets: ["spot"], order_types: ["MARKET", "LIMIT"], tifs: ["GTC"], environments: ["SANDBOX"], supports_cancel: true, supports_partial_fill: true, supports_stream: false, instrument_source: "api", notes: "" },
  halves: [],
  kind: "sandbox",
  venue: id.replace(/-sandbox$/, ""),
  installed: true,
  install: null,
  ...over,
});

const row = (venue: string, name: string, group: string, region: string, sandbox: boolean, state: "built" | "planned", perpetual: string, source: string | null) => ({
  venue,
  name,
  group,
  region,
  sandbox: sandbox ? `${venue}-sandbox` : null,
  live: venue,
  state,
  capabilities: { spot: "yes", perpetual, margin: "later", short: "later" },
  market_data: { source, public: source !== null },
});

/** Spec 33 section 15.1: the ten venues, in the table's order. */
export const VENUES = [
  row("dnse", "DNSE", "stock_brokers", "Vietnam", true, "built", "no", "dnse"),
  row("ssi", "SSI", "stock_brokers", "Vietnam", false, "built", "no", "vietnam"),
  row("alpaca", "Alpaca Markets", "stock_brokers", "United States", true, "planned", "no", null),
  row("ibkr", "Interactive Brokers", "stock_brokers", "many markets", true, "planned", "no", null),
  row("binance", "Binance", "crypto_exchanges", "global", true, "built", "later", "binance"),
  row("okx", "OKX", "crypto_exchanges", "global", true, "built", "later", "okx"),
  row("bybit", "Bybit", "crypto_exchanges", "global", true, "built", "later", "bybit"),
  row("bitget", "Bitget", "crypto_exchanges", "global", true, "planned", "later", "bitget"),
  row("gate", "Gate.io", "crypto_exchanges", "global", true, "planned", "later", "gate"),
  row("htx", "HTX", "crypto_exchanges", "global", false, "planned", "later", "htx"),
];

/** The live connector of `bybit` is not installed (its package is missing); `binance` is. */
export const CONNECTORS = [
  connector("binance-sandbox", "Binance Spot sandbox"),
  connector("binance", "Binance Spot", { kind: "live", venue: "binance" }),
  connector("bybit-sandbox", "Bybit sandbox"),
  connector("bybit", "Bybit", { kind: "live", installed: false, install: "vector-trading-connectors" }),
  connector("okx-sandbox", "OKX sandbox"),
  connector("okx", "OKX Spot", { kind: "live", installed: false, install: "vector-trading-connectors" }),
  connector("dnse-sandbox", "DNSE sandbox"),
  connector("dnse", "DNSE OpenAPI", { kind: "live", installed: false, install: "vector-trading-connectors" }),
  connector("ssi", "SSI", { kind: "live", installed: false, install: "vector-trading-connectors" }),
  connector("fake", "Fake connector", { kind: "test", venue: "fake" }),
];

export const snapshot = (key: string, over: Record<string, unknown> = {}) => ({
  key,
  account_id: "acct-1",
  environment: key.startsWith("binance:") ? "LIVE" : "SANDBOX",
  currency: key.startsWith("fake") ? "USD" : "USDT",
  cash: "412.50",
  equity: key.startsWith("fake") ? "100000.00" : "529.32",
  buying_power: "412.50",
  positions: [{ symbol: "BTCUSDT", qty: "0.00120", avg_price: "97100.00", market_price: "97350.10", market_value: "116.82" }],
  at: ago(1),
  ...over,
});

export const OPEN_ORDER = {
  client_order_id: "binance-main-1733486400-BTCUSDT-0",
  venue_order_id: "8812331",
  symbol: "BTCUSDT",
  side: "BUY",
  type: "LIMIT",
  qty: "0.00050",
  filled_qty: "0",
  avg_fill_price: null,
  limit_price: "96000.00",
  status: "NEW",
  updated_at: ago(2),
  reject_reason: null,
};

export const auditRow = (id: string, at: string, over: Record<string, unknown> = {}) => ({
  at,
  action: "submit",
  account: "main",
  environment: "LIVE",
  dry_run: false,
  client_order_id: id,
  sent: true,
  latency_ms: 80,
  request: { client_order_id: id, symbol: "BTCUSDT", side: "BUY", type: "LIMIT", qty: "0.00050", limit_price: "96000.00" },
  ...over,
});

export const orders = (key: string, over: Record<string, unknown> = {}) => ({
  key,
  open_orders: [OPEN_ORDER],
  history: [
    auditRow("older", ago(300)),
    auditRow("dry", ago(20), { dry_run: true }),
    auditRow("newest", ago(12), { request: { symbol: "ETHUSDT", side: "SELL", type: "MARKET", qty: "1" } }),
    auditRow("refused", ago(5), { sent: false }),
  ],
  ...over,
});

export const fill = (id: string, minutes: number) => ({
  fill_id: id,
  client_order_id: `order-${id}`,
  symbol: "BTCUSDT",
  side: "BUY",
  qty: "0.00120",
  price: "97100.00",
  fee: "0.00000120",
  fee_currency: "BTC",
  at: ago(minutes),
});

export const doctor = (key: string, failing = false) => ({
  key,
  ok: !failing,
  checks: [
    { name: "auth", ok: true, detail: "session valid", fix: "" },
    { name: "clock", ok: !failing, detail: failing ? "the clock is 9 s off" : "in sync", fix: failing ? "Set the PC clock." : "" },
  ],
});

export const DRIFT = {
  account: "binance:main",
  audit_found: true,
  alert: { state: "ok", threshold_bps: 25, symbols: [] },
  summary: { orders: 4, sent: 4, arrival_slippage_bps: { measured: 4, mean_bps: 3, weighted_bps: 3.2, worst_bps: 5 } },
  fills: { state: "read", reason: null, fill_rate: 1 },
  notes: [],
};

/** The change document of `connectors halt` (`vt.connectors.change.v1`). */
export const haltChange = (key: string, reason = "halted from Pixel") => ({
  action: "halt",
  key,
  account: { ...ACCOUNTS.find((item) => item.key === key), halted: true, updated_at: new Date().toISOString() },
  removed: false,
  canceled: false,
  client_order_id: null,
  reason,
});

export const PAPER_STATUS = {
  session: { id: "p_406287ca", started_at: ago(900), alpha: "mom_demo", params: "{}", profile: "binance_spot", feed: "dataset:sample_panel", interval: "60m", config: "{}", risk: "{}", max_order_value: 2000, max_orders_per_bar: 50 },
  control_state: "running",
  flatten_on_stop: false,
  stop_file: false,
  last_bar: ago(30),
  equity: 8578.57,
  cash: 16.96,
  drawdown: -0.17087,
  positions: [{ symbol: "ETHUSDT", qty: 19.75983, avg_price: 213.209, market_value: 4294.62 }],
  counts: { bars: 7500, fills: 2673, decisions: 1478 },
  events: [{ at: ago(60), code: "CONTROL_PAUSED", details: { flatten: false, by: "cli" } }],
};

export const FILLS_TABLE = {
  name: "fills",
  columns: {
    fill_id: ["F1", "F2"],
    datetime: [ago(60), ago(30)],
    symbol: ["XRPUSDT", "ETHUSDT"],
    side: ["SELL", "BUY"],
    qty: [0.55, 1.04],
    price: [403.5, 213.7],
    fee: [0.22, 0.22],
    pnl: [0.27, null],
    reason: ["REBALANCE", "REBALANCE"],
  },
};

export const EQUITY_TABLE = {
  name: "equity",
  columns: { datetime: [ago(120), ago(90), ago(60), ago(30)], equity: [8500, 8550, 8520, 8578.57] },
};

/** The commands the Live tab may send, by their first words: reads, `connectors halt` and the four paper controls. */
export const SENT_WORDS = [
  "connectors accounts",
  "connectors list",
  "connectors account",
  "connectors orders",
  "connectors fills",
  "connectors doctor",
  "live drift",
  "connectors halt",
  "paper status",
  "paper table",
  "paper pause",
  "paper resume",
  "paper stop",
];

export const wordsOf = (argv: string[]): string => {
  const first = argv.slice(0, 2).join(" ");
  return first;
};

/** A PC with the accounts above; a test replaces any answer. */
export function livePc(answers: Record<string, Answer> = {}): Pc {
  // What was halted stays halted when the accounts are read again.
  const halted = new Set<string>();
  return makePc({
    "connectors accounts": () => ({ accounts: ACCOUNTS.map((item) => (halted.has(item.key) ? { ...item, halted: true } : item)) }),
    "connectors list": { connectors: CONNECTORS, venues: VENUES },
    "connectors account": (argv: string[]) => snapshot(argv[argv.length - 1] ?? ""),
    "connectors orders": (argv: string[]) => orders(argv[argv.length - 1] ?? ""),
    "connectors fills": { key: "binance:main", fills: [], cursor: null },
    "connectors doctor": (argv: string[]) => doctor(argv[argv.length - 1] ?? ""),
    "live drift": DRIFT,
    "connectors halt": (argv: string[]) => {
      const key = argv[argv.length - 1] ?? "";
      halted.add(key);
      return haltChange(key);
    },
    "paper status": PAPER_STATUS,
    "paper table": (argv: string[]) => (argv[argv.length - 1] === "equity" ? EQUITY_TABLE : FILLS_TABLE),
    "paper pause": { ...PAPER_STATUS, control_state: "paused" },
    "paper resume": PAPER_STATUS,
    "paper stop": { ...PAPER_STATUS, control_state: "stopped" },
    ...answers,
  });
}
