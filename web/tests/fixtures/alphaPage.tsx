import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import type { SetupAnswer, SetupParamRow, SetupPlan } from "../../src/api/alphas";
import type { NodeRow } from "../../src/api/nodes-types";
import { type CliEvent, type Envelope, type Transport, setTransport } from "../../src/api/transport";
import { UpdatingMark } from "../../src/design/primitives";
import { I18nBridge } from "../../src/i18n";
import { I18nProvider } from "../../src/lib/i18n";
import { alphasRoutes } from "../../src/routes/alphas";
import { resetOptimizeApi } from "../../src/screens/optimize/client";
import { forgetCurrencies } from "../../src/screens/runs/client";
import { GPU_REPORT, MAIN_REPORT } from "./workers";

// A fake PC for the alpha page (`/research/alphas/:name`): `alphas show`, `runs list`, `runs series --what returns`,
// `alphas setup` (an answer the test can change per argv), the Optimize form's reads, and the streamed
// `alphas setup --run` and `optimize`, which the test drives by hand (`pc.emit`, `pc.finish`).

export const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
export const fail = (code: string, message: string, details?: Record<string, unknown>): Envelope => ({
  ok: false,
  schema: "vt.error.v1",
  error: { code, message, ...(details ? { details } : {}) },
});

export const METRICS = { total_return: 0.183, cagr: 0.12, sharpe_ratio: 1.42, max_drawdown: -0.048, win_rate: 0.54, trades: 214, fee_rate: 0.004 };

export const RETURNS = {
  timezone: "UTC",
  currency: "USDT",
  initial_cash: 10000,
  days: 4,
  date: ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"],
  equity: [10400, 9900, 10200, 11834],
  return: [0.04, -0.048077, 0.030303, 0.160196],
};

export const runRow = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  kind: "backtest",
  alpha: "setup_mom",
  source_hash: "96786eea6d99ed9c",
  dataset: "sample_panel",
  profile: "binance_spot",
  state: "succeeded",
  created: "2026-12-06T04:59:14Z",
  duration_ms: 160,
  error: null,
  dataset_fingerprint: "0c632e6881ecf70c",
  request: { alpha: "setup_mom", params: { window: 20, scale: 1 }, range: { from: "2024-01-01", to: "2024-06-30" } },
  metrics: METRICS,
  diagnostics: null,
  events: null,
  book: null,
  ...over,
});

export const optimizationRow = (id: string, over: Record<string, unknown> = {}) =>
  runRow(id, {
    kind: "optimization",
    request: { alpha: "setup_mom", grid: { window: "10..20:5" }, objective: "sharpe_ratio", min_trades: 10, test_frac: 0.3, range: { from: "2024-01-01", to: "2024-06-30" } },
    metrics: { objective: "sharpe_ratio", combinations: 3, eligible: 3, best_train: 1.4, best_test: 0.7, rank_correlation: 0.6, in_sample_only: false, split_time: "2024-05-01T00:00:00Z" },
    ...over,
  });

const param = (over: Partial<SetupParamRow> & { name: string; kind: string }): SetupParamRow => ({
  default: null,
  choices: null,
  min: null,
  max: null,
  step: null,
  grid_from: null,
  grid_to: null,
  ...over,
});

export const PARAMS: SetupParamRow[] = [
  param({ name: "window", kind: "int", default: 10, min: 5, max: 40, step: 5, grid_from: 10, grid_to: 20 }),
  param({ name: "scale", kind: "float", default: 1, min: 0.5, max: 2, step: 0.5 }),
  param({ name: "side", kind: "choice", default: "long", choices: ["long", "short"] }),
];

export const plan = (mode: "one" | "grid", trials: number, cells = 1): SetupPlan => ({
  mode,
  cells,
  trials_per_cell: trials / cells,
  trials,
  seconds_estimate: trials * 0.2,
  soft_cap: 200,
  hard_cap: 5000,
  needs_confirm: trials > 200,
});

/** The answer of `alphas setup setup_mom` for the code's own setup: one symbol, one profile, a grid of 3 windows. */
export function setupAnswer(over: Partial<SetupAnswer> = {}): SetupAnswer {
  return {
    declared: true,
    spec: {
      name: "setup_mom",
      summary: "Buys when the close is above its moving average.",
      declared: true,
      file: "alphas/setup_mom.py",
      source_hash: "96786eea6d99ed9c",
      params: PARAMS,
      datasets: [
        {
          name: "sample_panel",
          installed: true,
          symbols: ["BTCUSDT"],
          fields: ["open", "high", "low", "close", "volume"],
          bar: "1d",
          stamped: "bar end, UTC",
          read_at: "next_open",
          alignment: null,
          dropped_bars: 0,
          first: "2024-01-01",
          last: "2024-06-30",
        },
      ],
      dataset: null,
      targets: [
        { id: "binance:spot:BTCUSDT", venue: "binance", kind: "spot", symbol: "BTCUSDT", data_symbol: "BTCUSDT", declared: true, fills_at: "next_open", profile: "binance_spot", status: "ok", backtest: true, live: false, funding_not_modelled: false },
      ],
      time: { data_start: "2024-01-01", data_end: "2024-06-30", start: "2024-01-01", end: "2024-06-30", bars: ["1d"], bar: "1d", warmup_bars: 20, warmup_derived: true, timezone: "UTC" },
      legs: [],
      profiles: [
        { name: "binance_spot", tier: "spot", currency: "USDT", fee_bps: 10, slippage_bps: 2, leverage_cap: 1, perp: false, funding_bps: null, funding: "not modelled", close_rule: null },
        { name: "bybit_spot", tier: "spot", currency: "USDT", fee_bps: 10, slippage_bps: 3, leverage_cap: 1, perp: false, funding_bps: null, funding: "not modelled", close_rule: null },
      ],
      chosen_profiles: ["binance_spot"],
      symbols: ["BTCUSDT"],
      lookahead: "checked before every backtest",
    },
    setup: { values: { window: 10, scale: 1, side: "long" }, grid: { window: [10, 20] }, start: "2024-01-01", end: "2024-06-30", profiles: ["binance_spot"], symbols: ["BTCUSDT"] },
    plan: plan("grid", 3),
    plans: { one: plan("one", 1), grid: plan("grid", 3) },
    checks: [],
    ...over,
  };
}

const ALPHA_SHOWN = {
  name: "setup_mom",
  description: "A momentum alpha with a run setup.",
  file: "alphas/setup_mom.py",
  source_hash: "96786eea6d99ed9c",
  data: { instruments: ["BTCUSDT"], interval: "1d" },
  lookback: 20,
  tags: ["momentum"],
  params: [
    { name: "window", type: "int", default: 10, choices: null },
    { name: "scale", type: "float", default: 1, choices: null },
  ],
  universe: null,
};

const LIBRARY_ROW = {
  name: "setup_mom",
  description: "A momentum alpha with a run setup.",
  error: null,
  file: "alphas/setup_mom.py",
  best_sharpe: null,
  metrics: null,
  datasets: ["sample_panel"],
  data: null,
  last_run: { id: "r_latest00", dataset: "sample_panel" },
  params: [
    { name: "window", type: "int", default: 10, choices: null },
    { name: "scale", type: "float", default: 1, choices: null },
    { name: "side", type: "str", default: "long", choices: ["long", "short"] },
  ],
};

export interface Pc {
  calls: string[][];
  /** The streamed commands, in order. */
  streamed: string[][];
  runs: Record<string, unknown>[];
  /** Over the answer of `alphas show`. */
  shown: Record<string, unknown>;
  /** Over the alpha's row of `alphas library`. */
  row: Record<string, unknown>;
  /** What `alphas setup` answers for an argv. */
  setup: (argv: string[]) => Envelope;
  returns: Envelope;
  /** What `optimize --preview` counts. */
  combinations: number;
  fails: Record<string, Envelope>;
  gates: Record<string, () => Promise<void>>;
  emit: ((event: Record<string, unknown>) => void) | null;
  finish: ((envelope: Envelope) => void) | null;
  cancelled: number;
  /** What `alphas versions` lists, newest first; none is ALPHA_NOT_FOUND, as the PC answers. */
  versions: { source_hash: string; first_saved: string; origin: string }[];
  /** What `alphas lint` finds in the file, and the file itself; a test changes them between two reads. */
  lint: Record<string, unknown>[];
  source: string;
  /** The workers `nodes list` holds ("Run on"); each answers `nodes ready ID` as connected and ready. */
  nodes: NodeRow[];
}

export let pc: Pc;

export const words = (argv: string[]) => argv.slice(0, 2).join(" ");

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    const key = words(argv);
    await pc.gates[key]?.();
    const failed = pc.fails[key];
    if (failed) return failed;
    switch (key) {
      case "alphas show":
        return ok({ ...ALPHA_SHOWN, name: argv[2], ...pc.shown });
      case "alphas setup":
        return pc.setup(argv);
      case "alphas library":
        return ok({ items: [{ ...LIBRARY_ROW, ...pc.row }] });
      case "alphas source":
        if (argv.includes("--hash")) {
          const hash = argv[argv.indexOf("--hash") + 1] ?? "";
          return ok({ name: argv[2], source: `# stored ${hash}\ndef setup_mom(df):\n    return df.open\n`, path: null, etag: hash });
        }
        return ok({ name: argv[2], source: pc.source, path: "alphas/setup_mom.py", etag: "e1" });
      case "alphas lint":
        return ok({ ok: pc.lint.length === 0, diagnostics: pc.lint });
      case "alphas versions":
        return pc.versions.length > 0 ? ok({ name: argv[2], items: pc.versions }) : fail("ALPHA_NOT_FOUND", `the source store has no source of '${argv[2]}'.`);
      case "alphas duplicate":
        return ok({ name: argv[4], duplicate_of: argv[2], file: `${argv[4]}.py`, etag: "e2", import_error: null });
      case "alphas archive":
        return ok({ name: argv[2], archived: true, file: `.archive/${argv[2]}.py` });
      case "runs list": {
        const kind = argv.includes("--kind") ? (argv[argv.indexOf("--kind") + 1] ?? "") : null;
        const items = pc.runs.filter((row) => kind === null || String(row.kind).startsWith(kind.slice(0, 5)));
        return ok({ total: items.length, page: 1, page_size: 200, items });
      }
      case "runs series":
        return pc.returns;
      case "runs show":
        return ok({ run: pc.runs.find((row) => row.id === argv[2]) ?? runRow(argv[2] ?? ""), book: null });
      case "runs steps":
        return ok({ total: 0, page: 1, page_size: 1, objective: "sharpe_ratio", steps: [] });
      case "profiles list":
        return ok({ items: [{ id: "binance_spot", valid: true, profile: { currency: "USDT" } }, { id: "bybit_spot", valid: true, profile: { currency: "USDT" } }] });
      case "metrics list":
        return ok({ items: [{ key: "sharpe_ratio", description: "Sharpe" }, { key: "total_return", description: "Total return" }] });
      case "data list":
        return ok({ items: [{ id: "sample_panel", symbols: ["BTCUSDT"], start: "2024-01-01", end: "2024-06-30" }] });
      case "data markets":
        return ok({ items: [] });
      case "nodes list":
        return ok({ items: pc.nodes });
      case "nodes ready": {
        const node = pc.nodes.find((one) => one.id === argv[2]);
        return node ? ok({ ...GPU_REPORT, node_id: node.id, name: node.name, state: node.state }) : ok(MAIN_REPORT);
      }
      default:
        if (argv[0] === "optimize" && argv.includes("--preview")) {
          return ok({ alpha: "setup_mom", combinations: pc.combinations, problem: null, sample: [] });
        }
        return fail("DATA_ERROR", `not served: ${argv.join(" ")}`);
    }
  },
  stream(argv, onEvent: (event: CliEvent) => void) {
    pc.streamed.push(argv);
    pc.emit = (event) => onEvent(event as CliEvent);
    const done = new Promise<Envelope>((resolve) => {
      pc.finish = resolve;
    });
    return { cancel: () => void (pc.cancelled += 1), done };
  },
};

function Probe() {
  const here = useLocation();
  return (
    <>
      <output data-testid="address">{here.pathname + here.search}</output>
      <Outlet />
    </>
  );
}

export function openPage(address = "/research/alphas/setup_mom", over: Partial<Pc> = {}) {
  pc = {
    calls: [],
    streamed: [],
    runs: [runRow("r_latest00")],
    shown: {},
    row: {},
    setup: () => ok(setupAnswer()),
    returns: ok(RETURNS),
    combinations: 3,
    fails: {},
    gates: {},
    emit: null,
    finish: null,
    cancelled: 0,
    versions: [],
    lint: [],
    source: "@register_alpha()\ndef setup_mom(df):\n    return df.close\n",
    nodes: [],
    ...over,
  };
  resetOptimizeApi();
  forgetCurrencies();
  setTransport(transport);
  const router = createMemoryRouter(
    [{ element: <Probe />, children: [...alphasRoutes, { path: "*", element: <p>another page</p> }] }],
    { initialEntries: [address] },
  );
  return render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <UpdatingMark />
          <RouterProvider router={router} />
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
}

export const address = () => screen.getByTestId("address").textContent;
export const callsOf = (key: string) => pc.calls.filter((argv) => words(argv) === key);
export const flagsOf = (argv: string[] | undefined, flag: string) =>
  (argv ?? []).flatMap((item, at, all) => (item === flag ? [all[at + 1] ?? ""] : []));
