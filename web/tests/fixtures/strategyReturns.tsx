import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import type { MethodCheck, MethodProblem, ReturnsCombined, ReturnsView } from "../../src/api/strategies";
import { type Envelope, type Transport, setTransport } from "../../src/api/transport";
import type { MetricsBlock } from "../../src/design/contract/strategies";
import { I18nBridge } from "../../src/i18n";
import { I18nProvider } from "../../src/lib/i18n";
import { strategiesRoutes } from "../../src/routes/strategies";
import type { ReturnsReason } from "../../src/screens/strategy-builder/returns";

// The fake PC of the research side of the builder: the Returns view with its combination, each refusal of it, and the code
// method's templates and checks. tests/strategy-returns.test.tsx reads it.

export const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
export const refuse = (reason: string, problems: { field: string; message: string }[]): Envelope => ({
  ok: false,
  schema: "vt.error.v1",
  error: { code: "STRATEGY_INVALID", message: problems.map((problem) => `${problem.field}: ${problem.message}`).join(" "), details: { reason, problems: problems.map((problem) => ({ ...problem, code: reason })) as unknown as string[] } },
});
export const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

// ------------------------------------------------------------------------------------------------ the fixtures

export const library = (name: string) => ({
  name, description: `${name} description`, file: `alphas/${name}.py`, source_hash: "96786eea6d99ed9c", modified: "2026-12-01T00:00:00Z", error: null, runs: 3, succeeded: 3, best_sharpe: 1.4,
  metrics: { sharpe_ratio: 1.4, total_return: 0.18, max_drawdown: -0.09, win_rate: 0.54, turnover: 12.3 }, metrics_run: "r_67341871",
  last_run: { id: "r_67341871", created: "2026-12-01T00:00:00Z", state: "succeeded", dataset: "majors_1d", profile: "binance_spot" },
  datasets: ["majors_1d"], profiles: ["binance_spot"], params: [], data: null,
});
export const LIBRARY = [library("mom_demo"), library("rev_demo")];
export const DATASETS = [{ id: "majors_1d", file: "majors_1d.parquet", interval: "1d", start: "2021-01-01", end: "2026-11-30", source: "binance", market: "spot-usdt", valid: true, symbols: ["BTCUSDT", "ETHUSDT"], problems: [] }];
export const PROFILES = [{ id: "binance_spot", builtin: true, file: "", valid: true, problems: [], profile: { currency: "USDT" } }];

export const NOTES = [
  "Research only: a Returns view has no profile, is not saved and cannot run on an account.",
  "Each return is the candidate's own backtest equity, net of the fees and slippage of the profile that run used; nothing here nets positions between candidates.",
];

export const VIEW: ReturnsView = {
  id: "rv_0123456789abcdef", kind: "returns", research_only: true, assignable: false, profile: null, target: "BTCUSDT", dataset: "majors_1d", timezone: "UTC", min_days: 120,
  period: { start: "2024-01-02", end: "2026-06-30", days: 812 },
  candidates: [
    { candidate: "mom_demo", alpha: "mom_demo", run: "r_11111111", days: 812, first_day: "2024-01-02", last_day: "2026-06-30", mean: 0.0007, vol: 0.021, total_return: 0.42 },
    { candidate: "rev_demo", alpha: "rev_demo", run: "r_22222222", days: 812, first_day: "2024-01-02", last_day: "2026-06-30", mean: 0.0003, vol: 0.017, total_return: 0.11 },
  ],
  dates: ["2024-01-02"], returns: { mom_demo: [0.01], rev_demo: [-0.004] },
  correlation: { names: ["mom_demo", "rev_demo"], matrix: [[1, 0.31], [0.31, 1]] },
  notes: NOTES, combined: null,
};

export const figures = (total: number, sharpe: number | null): MetricsBlock => ({
  total_return: total, sharpe_ratio: sharpe, annual_volatility: sharpe === null ? null : 0.18, max_drawdown: -0.07, fee_rate: null, turnover: null, cost_drag: null, win_rate: null, round_trips: null,
});
export const span = (start: string, end: string, days: number) => ({ start, end, days });

/** The answer of `strategies returns --method inverse_vol --cap 0.6`: two folds, a candidate dropped in the first. */
export const COMBINED: ReturnsCombined = {
  method: "inverse_vol",
  weights: { cap: 0.6, floor: 0.01, max_change: 0.1 },
  walk_forward: { mode: "rolling", window_days: 252, step_days: 63, embargo_days: 0 },
  folds: [
    {
      fold: 0, train: span("2025-06-19", "2026-02-25", 252), test: span("2026-02-26", "2026-04-29", 63), method_used: "inverse_vol",
      members: [{ candidate: "mom_demo", target: 1, weight: 1 }], dropped: [{ candidate: "rev_demo", reason: "duplicate", of: "mom_demo" }],
    },
    {
      fold: 1, train: span("2025-08-21", "2026-04-29", 252), test: span("2026-04-30", "2026-07-01", 63), method_used: "inverse_vol",
      members: [{ candidate: "mom_demo", target: 0.45, weight: 0.47 }, { candidate: "rev_demo", target: 0.55, weight: 0.53 }], dropped: [],
    },
  ],
  next: { method_used: "inverse_vol", members: [{ candidate: "mom_demo", weight: 0.44 }, { candidate: "rev_demo", weight: 0.56 }] },
  metrics: { out_of_sample: figures(0.0812, 1.31), in_sample: figures(0.1204, 1.62), equal_weight: figures(0.0644, 1.05) },
  series: { dates: ["2026-02-26", "2026-04-30", "2026-07-01"], equity: [10_020, 10_400, 10_812], equal_weight: [10_010, 10_300, 10_644], drawdown: [0, -0.02, 0] },
};
export const MIXED: ReturnsView = { ...VIEW, combined: COMBINED };

/** Each refusal reason as the command words it, on the second candidate where it names one. */
export const REFUSALS: Record<ReturnsReason, { field: string; message: string }[]> = {
  candidates: [{ field: "candidates", message: "named more than once: mom_demo." }],
  no_backtest: [{ field: "candidates[1]", message: "rev_demo is neither an alpha with a succeeded backtest nor such a run." }],
  mixed_targets: [{ field: "candidates[1]", message: "rev_demo has no backtest of BTCUSDT alone: its newest (run r_22222222) trades BTCUSDT, ETHUSDT." }],
  mixed_datasets: [{ field: "candidates[1]", message: "rev_demo reads dataset alts_1d and mom_demo reads majors_1d: a Returns view takes one dataset." }],
  mixed_timezones: [{ field: "candidates[1]", message: "rev_demo reads timezone Asia/Ho_Chi_Minh and mom_demo reads UTC: a Returns view takes one timezone." }],
  too_few_days: [{ field: "candidates", message: "the candidates share 40 days, fewer than 120." }],
  walk_forward: [{ field: "candidates", message: "the candidates share 200 days; combining them needs 315: 252 to fit the weights and 63 to test them." }],
  weights: [{ field: "weights.cap", message: "Fold 0 keeps 2 members (mom_demo, rev_demo); a cap of 0.2 needs at least 5. Add candidates or raise the cap to 0.5 or more." }],
};

export const problem = (code: string, line: number, severity: MethodProblem["severity"] = "error"): MethodProblem => ({ severity, code, message: `The ${code} rule at line ${line}.`, line, column: 1, fix: `Fix ${code}.` });
export const TEMPLATE = `from __future__ import annotations

from vector_trading import register_method


@register_method(name="equal_floor", description="Equal weights with a floor.")
def method(returns, previous, floor: float = 0.02):
    members = list(returns)
    return {member: 1.0 / len(members) for member in members}
`;
export const TEMPLATES = [
  { id: "blank", name: "Blank", group: "templates", summary: "The function and the decorator, equal weight until you change it.", source: "# blank\n" },
  { id: "equal_floor", name: "Equal weight with floor", group: "templates", summary: "1 / n, no member below the floor or above the cap.", source: TEMPLATE },
  { id: "equal", name: "Equal weight", group: "built-in", summary: "The built-in equal weight as code, before its cap, floor and change limit.", source: "# equal\n" },
];
export const PASSED: MethodCheck = { ok: true, ran: false, problems: [], params: [{ name: "floor", type: "float", default: 0.02, choices: null }], members: [], sum: null, rerun: null, hash: "9f2c41aa0b7d3e55" };
export const BLOCKED: MethodCheck = { ok: false, ran: false, problems: [problem("banned-import", 1), problem("get_alpha", 6), problem("look_ahead", 7, "warning")], params: [], members: [], sum: null, rerun: null, hash: null };

// ------------------------------------------------------------------------------------------------ the fake PC

export interface Pc {
  calls: string[][];
  stdin: (string | undefined)[];
  /** The answer of `strategies returns`, with and without `--method`. */
  returns: Envelope;
  combined: Envelope;
  /** Holds the answer of a combination. */
  gate?: Promise<void> | undefined;
  check: Envelope;
}
export let pc: Pc;

export const transport: Transport = {
  async run(argv, stdin) {
    pc.calls.push(argv);
    pc.stdin.push(stdin);
    const [a, b] = argv;
    if (a === "alphas" && b === "library") return ok({ items: LIBRARY });
    if (a === "data" && b === "list") return ok({ items: DATASETS });
    if (a === "profiles" && b === "list") return ok({ items: PROFILES });
    if (a === "strategies" && b === "list") return ok({ items: [] });
    if (a === "strategies" && b === "returns" && argv.includes("--method")) {
      await pc.gate;
      return pc.combined;
    }
    if (a === "strategies" && b === "returns") return pc.returns;
    if (a === "strategies" && b === "method-check") return pc.check;
    if (a === "strategies" && b === "method-templates") return ok({ items: TEMPLATES });
    return fail("UNEXPECTED", argv.join(" "));
  },
  stream(argv) {
    pc.calls.push(argv);
    return { cancel() {}, done: Promise.resolve(fail("UNEXPECTED", argv.join(" "))) };
  },
};

export function Probe() {
  const here = useLocation();
  return (
    <>
      <output data-testid="address">{here.pathname + here.search}</output>
      <Outlet />
    </>
  );
}

export function open(address: string, over: Partial<Pc> = {}) {
  pc = { calls: [], stdin: [], returns: ok(VIEW), combined: ok(MIXED), check: ok(PASSED), ...over };
  setTransport(transport);
  const router = createMemoryRouter([{ element: <Probe />, children: [...strategiesRoutes, { path: "*", element: <p>another page</p> }] }], { initialEntries: [address] });
  return render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
}

export const address = () => screen.getByTestId("address").textContent ?? "";
export const press = (name: string | RegExp, scope: HTMLElement = document.body) => fireEvent.click(within(scope).getByRole("button", { name }));
export const RETURNS = "/research/strategies/new?step=candidates&candidates=mom_demo,rev_demo&mode=returns&target=BTCUSDT";
export const COMBINE = "/research/strategies/new?step=combine&dataset=majors_1d&profile=binance_spot&candidates=mom_demo";
export const returnsCalls = () => pc.calls.filter((argv) => argv[0] === "strategies" && argv[1] === "returns");
