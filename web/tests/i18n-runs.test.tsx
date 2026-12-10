import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { JobProgress } from "../src/components/JobProgress";
import { MetricsGrid } from "../src/components/MetricsGrid";
import { RiskPanel } from "../src/components/RiskPanel";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { traceTranslations, translate } from "../src/i18n/translate";
import { I18nProvider, LOCALE_KEY, type Locale } from "../src/lib/i18n";
import { runsRoutes } from "../src/routes/runs";
import { resetOptimizeApi } from "../src/screens/optimize/client";
import { forgetCurrencies } from "../src/screens/runs/client";
import { body, renderIn } from "./fixtures/research";

// The runs screens (S-08 to S-11) in both languages: English stays the default, the Vietnamese follows `vt-locale`, and
// every text of the screens has a Vietnamese entry unless it is a quant, trading or platform term or data. The texts are read
// from the page in English and looked up as the Vietnamese page would look them up. The components these screens do not own
// (MetricsGrid, RiskPanel, JobProgress) keep their cases.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const LINE = { total_return: 0.1834, sharpe_ratio: 1.42, max_drawdown: -0.0912, fee_rate: 0.0042, turnover: 12.3, win_rate: 0.54, round_trips: 132 };
const WALK = {
  mode: "rolling", window_bars: 80, step_bars: 50, embargo_bars: 5, stability_score: 0.5, rank_stability: 0.25, oos_total_return: 0.1, oos_max_drawdown: -0.2, positive_test_folds: 1,
  folds: [{ fold: 1, train_start: "2024-01-01T00:00:00Z", train_end: "2024-01-10T00:00:00Z", test_start: "2024-01-12T00:00:00Z", test_end: "2024-01-20T00:00:00Z", params: { fast: 5 }, train: 1.25, test: -0.5, error: null }],
};

const run = (id: string, over: Record<string, unknown> = {}) => ({
  id, kind: "backtest", alpha: "mom_demo", source_hash: "96786eea6d99ed9c", dataset: "sample_panel", profile: "binance_spot", state: "succeeded",
  created: "2026-12-06T04:59:14Z", duration_ms: 160, error: null, dataset_fingerprint: "0c632e6881ecf70c",
  request: { alpha: "mom_demo", params: { window: 20 }, initial_cash: 10000, fill_at: "next_open", slippage_bps: 2 },
  metrics: { ...LINE, cagr: 0.2, trades: 214, sortino_ratio: 2.1, calmar_ratio: 2.3, profit_factor: 1.8, max_drawdown_days: 41, fees_paid: 312 },
  diagnostics: { bars: 1200, symbols: 3, interval: "1d", checked: true, check_bars: 300, rule_counts: { max_weight: 4 }, rejection_counts: {} },
  events: null, book: null, ...over,
});
const OPT = run("o_12345678", {
  kind: "optimization", alpha: "ema_cross", dataset: "btc_1d",
  request: { alpha: "ema_cross", grid: { fast: "[8,10]" }, objective: "sharpe_ratio", min_trades: 10, test_frac: 0.3, range: { from: "2020-01-01", to: "2024-01-01" } },
  metrics: { objective: "sharpe_ratio", combinations: 2, eligible: 2, best_train: 1.4, best_test: 0.7, rank_correlation: 0.6, in_sample_only: false, split_time: "2023-01-01T00:00:00Z", walk_forward: WALK },
});
const ROWS = [
  run("r_aaaaaaaa"),
  run("r_bbbbbbbb", { alpha: "rev_demo" }),
  run("r_failed00", { state: "failed", metrics: null, diagnostics: null, error: "AlphaError: lookback must be positive" }),
  run("r_running0", { state: "running", metrics: null, diagnostics: null, duration_ms: null, progress: 40, events: [{ t: "2026-12-06T05:00:00Z", kind: "started", detail: {} }] }),
  run("r_book0000", { alpha: "book", book: { name: "Cash and carry", legs: 2 } }),
  OPT,
];
const STEP = (index: number) => ({ index, params: { fast: 6 + 2 * index }, train: 1.5, train_metrics: { ...LINE, trades: 60 }, test: 0.8, test_metrics: { ...LINE, trades: 60 }, trades: 60, eligible: true, rank: index });

const transport: Transport = {
  async run(argv) {
    const key = argv.slice(0, 2).join(" ");
    if (key === "runs list") return ok({ total: ROWS.length, page: 1, page_size: 20, items: ROWS });
    if (key === "alphas list") return ok({ items: [{ name: "mom_demo" }, { name: "rev_demo" }] });
    if (key === "runs show") {
      const found = ROWS.find((row) => row.id === argv[2]);
      return found ? ok({ run: found, book: found.book ? { name: "Cash and carry", legs: 2, assumptions: ["Funding is paid every 8 h."] } : null }) : fail("STORE_ERROR", "run was not found");
    }
    if (key === "runs series" && argv.includes("equity")) return ok({ datetime: ["2024-01-02T00:00:00Z", "2024-02-01T00:00:00Z", "2024-03-01T00:00:00Z"], equity: [10000, 10400, 11834], drawdown: [0, -0.02, 0] });
    if (key === "runs series") return ok({ total: 1, page: 1, page_size: 25, columns: ["datetime", "symbol", "side", "qty", "price", "value", "fee", "pnl", "reason", "fill_id"], rows: [["2024-01-03T00:00:00Z", "BTCUSDT", "BUY", 0.5, 42000, 21000, 8.4, null, "entry", "f1"]] });
    if (key === "runs steps") return ok({ total: 2, page: 1, page_size: 25, objective: "sharpe_ratio", steps: [STEP(1), STEP(2)] });
    if (key === "runs compare") {
      const ids = argv.slice(2, argv.indexOf("--max-points"));
      return ok({ equity: { datetime: ["2024-01-01T00:00:00Z", "2024-03-01T00:00:00Z"], ...Object.fromEntries(ids.map((id) => [id, [10000, 11800]])) }, metrics: Object.fromEntries(ids.map((id) => [id, { ...LINE, trades: 214 }])) });
    }
    if (key === "profiles list") return ok({ items: [{ id: "binance_spot", valid: true, profile: { currency: "USDT" } }] });
    if (key === "metrics list") return ok({ items: [{ key: "sharpe_ratio", description: "Sharpe" }] });
    if (key === "data list") return ok({ items: [{ id: "btc_1d", symbols: ["BTC"], start: "2020-01-01", end: "2024-01-01" }] });
    if (key === "alphas library") return ok({ items: [{ name: "ema_cross", description: "Fast and slow EMA cross.", error: null, file: "x.py", best_sharpe: null, metrics: null, datasets: ["btc_1d"], data: null, last_run: { id: "r_old", dataset: "btc_1d" }, params: [{ name: "fast", type: "int", default: 8, choices: null }] }] });
    if (argv[0] === "optimize") return ok({ alpha: "ema_cross", combinations: 4, problem: null, sample: [] });
    return fail("offline", "not served");
  },
  stream() {
    return { cancel() {}, done: new Promise(() => undefined) };
  },
};

function renderAt(locale: Locale, address: string) {
  localStorage.setItem(LOCALE_KEY, locale);
  resetOptimizeApi();
  forgetCurrencies();
  return render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={createMemoryRouter(runsRoutes, { initialEntries: [address] })} />
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  setTransport(transport);
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.restoreAllMocks();
});

const NAMED = ["aria-label", "title", "placeholder", "alt", "data-label"];
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  // The words of one element are one text, as the translator reads them: "2 of 6 runs." and " Every line ..." are two nodes.
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no], script, style")) continue;
    const own = [...element.childNodes].filter((node) => node.nodeType === Node.TEXT_NODE).map((node) => node.textContent ?? "").join("").replace(/\s+/g, " ").trim();
    if (own !== "") found.add(own);
  }
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no]")) continue;
    for (const name of NAMED) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}

function exempt(text: string): boolean {
  // A turnover such as 12.3x is a figure.
  const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text.replace(/\d[\d.,]*x\b/g, " "));
  if (!/\p{L}/u.test(rest)) return true;
  return /^(Ctrl|Cmd|Alt|Shift|Esc|Enter|Tab|[A-Z])( [A-Z0-9]+)*$/.test(text);
}

/** The texts with no Vietnamese entry that are not data or terms. Ids, names, errors and values of the fake PC are data. */
const DATA = [
  "r_", "o_", "mom_demo", "rev_demo", "ema_cross", "sample_panel", "btc_1d", "binance_spot", "binance", "USDT", "BTCUSDT", "AlphaError", "Cash and carry",
  "96786eea6d99ed9c", "0c632e6881ecf70c", "next_open", "max_weight", "fast", "window", "YYYY-MM-DD", "1d", "started", "entry", "Funding is paid every 8 h.", "Fast and slow EMA cross.", "nothing_here",
];
/** The catalog has an entry for the text, even one that reads the same ("Sharpe ratio"). */
function inCatalog(text: string): boolean {
  const seen = new Set<string>();
  traceTranslations(seen);
  try {
    translate(text, "vi");
  } finally {
    traceTranslations(null);
  }
  return seen.size > 0;
}

function missing(texts: readonly string[]): string[] {
  return texts.map((text) => text.replace(/\u200b/g, "")).filter((text) => !exempt(text) && text !== "book" && !DATA.some((item) => text.includes(item)) && !inCatalog(text)).sort();
}

const findings = async (address: string, ready: () => Promise<unknown>) => {
  renderAt("en", address);
  await ready();
  await new Promise((resolve) => setTimeout(resolve, 50));
  return missing(textsOf(document.body));
};

describe("English stays the default", () => {
  it("Runs", async () => {
    renderAt("en", "/runs");
    expect(await screen.findByRole("region", { name: "Runs" })).toBeTruthy();
    expect(screen.getByRole("checkbox", { name: "Select run r_aaaaaaaa for Compare" })).toBeTruthy();
    expect(body()).toContain("Page 1 of 1");
  });

  it("Optimize", async () => {
    renderAt("en", "/optimize");
    expect(await screen.findByRole("button", { name: /Start optimization/ })).toBeTruthy();
    expect(body()).toContain("Train and test split");
  });

  it("MetricsGrid and RiskPanel", () => {
    const m = renderIn("en", <MetricsGrid metrics={{ sharpe_ratio: 1.5, total_return: 0.1 }} />);
    expect(screen.getByText("Sharpe")).toBeTruthy();
    expect(screen.getByText("Profit factor")).toBeTruthy();
    expect(screen.getAllByText("n/a").length).toBeGreaterThan(0);
    m.unmount();

    renderIn("en", <RiskPanel value={{}} onChange={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /Risk controls/ }));
    expect(screen.getByLabelText("Stop loss %")).toBeTruthy();
    expect(screen.getByLabelText("Max gross leverage")).toBeTruthy();
    expect(screen.getAllByPlaceholderText("off").length).toBeGreaterThan(0);
    expect(screen.getAllByRole("option", { name: "default" }).length).toBe(2);
  });

  it("JobProgress shows the job state", () => {
    renderIn("en", <JobProgress view={{ state: "running", percent: 40, phase: "fetch", label: "", info: {}, log: [], result: null, error: null }} onCancel={() => {}} />);
    expect(body()).toContain("running · fetch");
    expect(screen.getByRole("button", { name: /Stop/ })).toBeTruthy();
  });});

describe("every text of the runs screens has a Vietnamese entry", () => {
  it("Runs, with a failed, a running, a book and an optimization row", async () => {
    expect((await findings("/runs", () => screen.findByRole("region", { name: "Runs" }))).join(" | ")).toBe("");
  });

  it("Runs, with two runs picked for Compare", async () => {
    renderAt("en", "/runs");
    await screen.findByRole("region", { name: "Runs" });
    fireEvent.click(screen.getByRole("checkbox", { name: "Select run r_aaaaaaaa for Compare" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select run r_bbbbbbbb for Compare" }));
    expect(missing(textsOf(document.body)).join(" | ")).toBe("");
  });

  it("Runs, with a filter that matches nothing", async () => {
    expect((await findings("/runs?alpha=nothing_here", () => screen.findByRole("region", { name: "Runs" }))).join(" | ")).toBe("");
  });

  it("Run detail of a backtest, a failed, a running, a book run and an optimization", async () => {
    const out: string[] = [];
    for (const id of ["r_aaaaaaaa", "r_failed00", "r_running0", "r_book0000", "o_12345678"]) {
      out.push(...(await findings(`/runs/${id}`, () => screen.findByRole("heading", { level: 1 }))).map((text) => `${id}: ${text}`));
      cleanup();
    }
    expect(out.join(" | ")).toBe("");
  });

  it("Run detail that is gone", async () => {
    expect((await findings("/runs/r_gone0000", () => screen.findByText("This run no longer exists"))).join(" | ")).toBe("");
  });

  it("Compare", async () => {
    expect((await findings("/runs?compare=r_aaaaaaaa,r_bbbbbbbb", () => screen.findByText("Equity, rebased to 1.00"))).join(" | ")).toBe("");
  });

  it("Optimize, the form and an optimization", async () => {
    expect((await findings("/optimize", () => screen.findByRole("button", { name: /Start optimization/ }))).join(" | ")).toBe("");
    cleanup();
    expect((await findings("/optimize/o_12345678", () => screen.findByText("Best parameters"))).join(" | ")).toBe("");
  });
});

describe("Vietnamese", () => {
  it("Runs: the heading, the filters and the table", async () => {
    renderAt("vi", "/runs");
    await waitFor(() => expect(screen.getAllByRole("region").length).toBeGreaterThan(0));
    expect(await screen.findByText("r_aaaaaaaa")).toBeTruthy();
    expect(translate("Runs", "vi")).not.toBe("");
    expect(body()).not.toContain("Change a filter, or clear them");
    expect(body()).not.toContain("Compare runs");
  });

  it("Run detail of an optimization: the folds and the empty value in Vietnamese", async () => {
    renderAt("vi", "/runs/o_12345678");
    expect((await screen.findAllByText("Các fold walk-forward")).length).toBeGreaterThan(0);
    expect(screen.getByText("Độ ổn định thứ hạng")).toBeTruthy();
    expect(body()).not.toContain("Walk-forward folds");
  });

  it("Optimize: the form is in Vietnamese and keeps its terms", async () => {
    renderAt("vi", "/optimize");
    await waitFor(() => expect(body()).not.toContain("Start optimization"));
    expect(body()).not.toContain("Train and test split");
    expect(body()).toContain("Sharpe");
  });

  it("MetricsGrid keeps every metric label in English and translates the empty value", () => {
    renderIn("vi", <MetricsGrid metrics={{ sharpe_ratio: 1.5 }} />);
    for (const label of ["Total return", "CAGR", "Volatility", "Sharpe", "Sortino", "Max drawdown", "Calmar", "VaR 95", "Win rate", "Profit factor", "Turnover", "Gross exposure", "Net exposure"]) {
      expect(screen.getByText(label), label).toBeTruthy();
    }
    expect(screen.getAllByText("chưa có").length).toBeGreaterThan(0);
    expect(screen.queryByText("n/a")).toBeNull();
    expect(body()).not.toMatch(/metric\.\w+/);
  });

  it("RiskPanel translates its prose and keeps its terms", () => {
    renderIn("vi", <RiskPanel value={{}} onChange={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /Risk controls/ }));
    expect(screen.getByLabelText("Stop-loss %")).toBeTruthy();
    expect(screen.getByLabelText("Take-profit %")).toBeTruthy();
    expect(screen.getByLabelText("Trailing stop %")).toBeTruthy();
    expect(screen.getByLabelText("Max gross leverage")).toBeTruthy();
    expect(screen.getByLabelText("Giới hạn lỗ trong ngày %")).toBeTruthy();
    expect(screen.getByText(/Chế độ position/)).toBeTruthy();
    expect(screen.getAllByPlaceholderText("tắt").length).toBeGreaterThan(0);
    expect(screen.getAllByRole("option", { name: "mặc định" }).length).toBe(2);
    expect(screen.getByRole("option", { name: "LONG_SHORT_BALANCED" })).toBeTruthy();
    expect(body()).not.toMatch(/risk\.\w+\.(label|hint)/);
  });

  it("JobProgress shows the job state in Vietnamese", () => {
    renderIn("vi", <JobProgress view={{ state: "running", percent: 40, phase: "fetch", label: "", info: {}, log: [], result: null, error: null }} onCancel={() => {}} />);
    expect(body()).toContain("đang chạy · fetch");
    expect(screen.getByRole("button", { name: /Dừng/ })).toBeTruthy();
  });
});
