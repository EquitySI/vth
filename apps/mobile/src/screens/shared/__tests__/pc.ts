import type { Transport } from "../../../api/transport";
import type { Dataset, LibraryRow, Run } from "../../../api/types";

// A paired PC for the tests of the Research screens: every answer is in the shape the CLI sends (`vt.*.v1` data), keyed
// by the command and its subcommand, and every call is kept so a test can read what was sent.

export type Answer = unknown | ((argv: string[]) => unknown);

export interface Pc {
  transport: Transport;
  run: jest.Mock;
  answers: Record<string, Answer>;
  /** The argv of every call, in order. */
  sent: () => string[][];
  /** How many calls opened with these words ("runs list"). */
  count: (key: string) => number;
}

export const keyOf = (argv: string[]): string => argv.slice(0, 2).join(" ");

/** A command that fails: its envelope carries the CLI's error. */
export const failure = (code: string, message: string) => () => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

export function makePc(answers: Record<string, Answer> = {}): Pc {
  const held = { ...answers };
  const run = jest.fn(async (argv: string[]) => {
    const found = held[keyOf(argv)] ?? held[argv.slice(0, 3).join(" ")];
    if (found === undefined) {
      return { ok: false, schema: "vt.error.v1", error: { code: "NOT_FOUND", message: `no answer for ${keyOf(argv)}` } };
    }
    const data = typeof found === "function" ? (found as (argv: string[]) => unknown)(argv) : found;
    if (typeof data === "object" && data !== null && "ok" in data && (data as { ok: unknown }).ok === false) {
      return data;
    }
    return { ok: true, schema: "vt.test.v1", data };
  });
  return {
    transport: { run, stream: jest.fn() } as unknown as Transport,
    run,
    answers: held,
    sent: () => run.mock.calls.map(([argv]) => argv as string[]),
    count: (key) => run.mock.calls.filter(([argv]) => keyOf(argv as string[]) === key).length,
  };
}

/** The id the command was given: the last element after the `--`. */
export const idOf = (argv: string[]): string => argv[argv.length - 1] ?? "";

export const option = (argv: string[], name: string): string | undefined => {
  const at = argv.indexOf(name);
  return at >= 0 ? argv[at + 1] : undefined;
};

// ------------------------------------------------------------------------------------------------ fixtures

const NOW = Date.now();
const ago = (minutes: number) => new Date(NOW - minutes * 60_000).toISOString();

export const METRICS = { total_return: 0.2134, cagr: 0.18, sharpe_ratio: 1.42, max_drawdown: -0.0912, sortino_ratio: 2.1, calmar_ratio: 1.9, profit_factor: 1.6, trades: 120, fees_paid: 310.5, max_drawdown_days: 21 };

export function runRow(id: string, overrides: Partial<Run> = {}): Run {
  return {
    id,
    kind: "backtest",
    alpha: "mom_demo",
    source_hash: "96786eea6d99ed9c",
    dataset: "sample_panel",
    profile: "binance_spot",
    state: "succeeded",
    created: ago(30),
    duration_ms: 160,
    error: null,
    dataset_fingerprint: "vt1:0c632e6881ecf70c",
    request: { alpha: "mom_demo", params: { lookback: 20 } },
    metrics: METRICS,
    diagnostics: { bars: 500, symbols: 4, interval: "1d", checked: true, check_bars: 40, rule_counts: {}, rejection_counts: {} },
    events: [],
    ...overrides,
  };
}

export const RUNS: Run[] = [
  runRow("r_1"),
  runRow("r_2", { state: "running", metrics: null, created: ago(2), duration_ms: null, diagnostics: null, ...({ progress: 40 } as object) }),
  runRow("o_1", { kind: "optimization", metrics: { objective: "sharpe_ratio", combinations: 6, best_train: 0.29, best_test: 0.11, rank_correlation: 0.5, split_time: "2024-02-01T00:00:00Z" } }),
  runRow("r_3", { state: "failed", error: "profile binance_spot has no fee table", metrics: null, diagnostics: null }),
];

export const runsPage = (items: Run[] = RUNS, over: object = {}) => ({ total: items.length, page: 1, page_size: 20, items, ...over });

export const EQUITY = {
  datetime: ["2024-01-01T00:00:00Z", "2024-02-01T00:00:00Z", "2024-03-01T00:00:00Z", "2024-04-01T00:00:00Z"],
  cash: [10000, 9000, 8000, 7000],
  positions_value: [0, 1500, 3000, 4800],
  equity: [10000, 10500, 10200, 12134],
  drawdown: [0, 0, -0.0286, 0],
};

export const TRADES = (page = 1) => ({
  total: 120,
  page,
  page_size: 50,
  columns: ["datetime", "symbol", "side", "qty", "price", "value", "fee", "pnl", "reason"],
  rows: [["2024-01-03T03:00:00Z", page === 1 ? "ETHUSDT" : "BTCUSDT", "BUY", 13.97, 238.61, 3335, 3.33, null, "REBALANCE"]],
});

export const STEPS = {
  total: 6,
  page: 1,
  page_size: 25,
  objective: "sharpe_ratio",
  steps: [{ index: 5, params: { lookback: 30 }, train: 0.29, train_metrics: { sharpe_ratio: 0.29 }, test: 0.11, test_metrics: { sharpe_ratio: 0.11 }, trades: 90, eligible: true, rank: 1 }],
};

export const COMPARE = {
  equity: { datetime: ["2024-01-01T00:00:00Z", "2024-03-01T00:00:00Z"], r_1: [10000, 12134], o_9: [5000, 4650] },
  metrics: { r_1: { total_return: 0.2134, sharpe_ratio: 1.42, max_drawdown: -0.09 }, o_9: { total_return: -0.07, sharpe_ratio: null, max_drawdown: -0.2 } },
};

export function libraryRow(name: string, overrides: Partial<LibraryRow> = {}): LibraryRow {
  return {
    name,
    description: `${name} description`,
    file: `/home/pc/alphas/${name}.py`,
    source_hash: "abc",
    modified: ago(600),
    error: null,
    data: null,
    params: [{ name: "lookback", type: "int", default: 20, choices: null }],
    runs: 3,
    succeeded: 2,
    last_run: { id: "r_1", created: ago(30), state: "succeeded", dataset: "sample_panel", profile: "binance_spot" },
    metrics_run: "r_1",
    metrics: { total_return: 0.2134, sharpe_ratio: 1.42, max_drawdown: -0.09 },
    best_sharpe: 1.42,
    profiles: ["binance_spot"],
    datasets: ["sample_panel"],
    ...overrides,
  };
}

export const LIBRARY = { items: [libraryRow("mom_demo"), libraryRow("rev_demo", { runs: 0, succeeded: 0, last_run: null, metrics_run: null, metrics: null, best_sharpe: null }), libraryRow("broken_alpha", { error: "SyntaxError: line 3", runs: 0, metrics: null })] };

export function dataset(id: string, overrides: Partial<Dataset> = {}): Dataset {
  return {
    id,
    file: `/data/${id}.parquet`,
    size_bytes: 2_400_000,
    modified: ago(900),
    fingerprint: "vt1:aa11",
    rows: 4000,
    valid: true,
    problems: [],
    symbols: ["BTCUSDT", "ETHUSDT"],
    interval: "1d",
    start: "2024-01-01T00:00:00Z",
    end: "2024-06-30T00:00:00Z",
    source: "binance",
    market: "binance_spot",
    refreshable: true,
    live: false,
    ...overrides,
  };
}

export const DATASETS = { items: [dataset("binance_spot_1d"), dataset("sample_panel", { source: null, symbols: ["AAA", "BBB", "CCC"], size_bytes: 800 }), dataset("broken_1m", { valid: false, problems: ["gap in BTCUSDT"], interval: "1m" })] };

export const PREVIEW = {
  columns: ["datetime", "symbol", "open", "high", "low", "close", "volume"],
  rows: [
    ["2024-01-01T00:00:00Z", "BTCUSDT", 42000, 42500, 41800, 42300, 1200],
    ["2024-01-02T00:00:00Z", "BTCUSDT", 42300, 43000, 42100, 42900, 1500],
    ["2024-01-03T00:00:00Z", "BTCUSDT", 42900, 43200, 42500, 42600, null],
  ],
  total: 4000,
};

export const STATS = {
  dataset: "binance_spot_1d",
  rows: 4000,
  columns: [],
  per_symbol: [
    { symbol: "BTCUSDT", rows: 2000, start: "2024-01-01T00:00:00Z", end: "2024-06-30T00:00:00Z", first_close: 42300, last_close: 61000, min_close: 40000, max_close: 70000, mean_volume: 1300, avg_value_traded: 1e6, zero_volume_bars: 2, volatility_per_bar: 0.03, max_drawdown: -0.2, gaps: 1, largest_gap_seconds: 172800, total_return: 0.44 },
  ],
};

/** The answers of a PC that holds all of the above. */
export function fullPc(): Pc {
  const pc = makePc({
    "alphas library": LIBRARY,
    "alphas list": { items: [{ name: "mom_demo" }, { name: "rev_demo" }] },
    "alphas show": { name: "mom_demo", description: "Momentum", file: "/home/pc/alphas/mom_demo.py", source_hash: "abc", data: null, params: [{ name: "lookback", type: "int", default: 20, choices: null }], path: "/home/pc/alphas/mom_demo.py", etag: "e1" },
    "alphas source": { name: "mom_demo", source: "def alpha(df):\n    return df.close" },
    "runs list": (argv: string[]) => runsPage(option(argv, "--alpha") ? RUNS.filter((run) => run.alpha === option(argv, "--alpha")) : RUNS),
    "runs show": (argv: string[]) => ({ run: RUNS.find((run) => run.id === idOf(argv)) ?? runRow(idOf(argv)) }),
    "runs series": (argv: string[]) => (option(argv, "--what") === "trades" ? TRADES(Number(option(argv, "--page") ?? 1)) : EQUITY),
    "runs steps": STEPS,
    "runs compare": COMPARE,
    "data list": DATASETS,
    "data show": (argv: string[]) => ({ ...(DATASETS.items.find((item) => item.id === idOf(argv)) ?? dataset(idOf(argv))), columns: [{ name: "datetime", dtype: "datetime" }, { name: "close", dtype: "float" }], recipe: null }),
    "data preview": PREVIEW,
    "data stats": STATS,
  });
  return pc;
}

// ------------------------------------------------------------------------------------------------ the app's state

/** Watches the app move to the background and back: what `useActive` listens to. */
export function trackAppState(AppState: { addEventListener: (...args: never[]) => unknown }, spy: typeof jest.spyOn) {
  let handlers: ((state: string) => void)[] = [];
  spy(AppState as never, "addEventListener" as never).mockImplementation(((_type: string, handler: (state: string) => void) => {
    handlers.push(handler);
    return { remove: () => (handlers = handlers.filter((candidate) => candidate !== handler)) };
  }) as never);
  return { send: (state: string) => handlers.forEach((handler) => handler(state)) };
}
