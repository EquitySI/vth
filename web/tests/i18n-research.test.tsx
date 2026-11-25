import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setTransport, type Transport } from "../src/api/transport";
import { JobProgress } from "../src/components/JobProgress";
import { MetricsGrid } from "../src/components/MetricsGrid";
import { RiskPanel } from "../src/components/RiskPanel";
import { I18nProvider, LOCALE_KEY, type Locale } from "../src/lib/i18n";
import { en } from "../src/locales/en";
import { vi as viMessages } from "../src/locales/vi";
import { Alphas } from "../src/pages/Alphas";
import { Datasets } from "../src/pages/Datasets";
import { Ohlcv } from "../src/pages/Ohlcv";
import { Optimize } from "../src/pages/Optimize";
import { Profiles } from "../src/pages/Profiles";
import { Runs } from "../src/pages/Runs";

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown) => ({ ok: true, schema: "vt.ok.v1", data });

const LIBRARY_ROW = {
  name: "ema_cross",
  description: "Fast EMA over slow EMA",
  file: "ema_cross.py",
  error: null,
  data: null,
  params: [{ name: "fast", type: "int", default: 8, choices: null }],
  profiles: ["binance_spot"],
  datasets: ["btc_1d"],
  runs: 3,
  succeeded: 2,
  modified: "2026-01-02T00:00:00Z",
  best_sharpe: 1.5,
  metrics_run: "r1",
  metrics: { sharpe_ratio: 1.5, sortino_ratio: 2, total_return: 0.25, cagr: 0.2, max_drawdown: -0.1, calmar_ratio: 2, turnover: 3, trades: 40 },
  last_run: { id: "r1", dataset: "btc_1d", profile: "binance_spot", created: "2026-01-01T00:00:00Z", state: "succeeded" },
};

const RUN = {
  id: "r1",
  alpha: "ema_cross",
  dataset: "btc_1d",
  profile: "binance_spot",
  state: "succeeded",
  kind: "backtest",
  created: "2026-01-01T00:00:00Z",
  error: null,
  metrics: { total_return: 0.25, sharpe_ratio: 1.5, max_drawdown: -0.1, trades: 40 },
};

const DATASET = {
  id: "btc_1d",
  file: "btc_1d.parquet",
  rows: 1200,
  symbols: ["BTCUSDT"],
  interval: "1d",
  start: "2023-01-01T00:00:00Z",
  end: "2026-01-01T00:00:00Z",
  valid: true,
  problems: [],
  refreshable: false,
  source: null,
  market: null,
};

const CATALOG = {
  rows: 4321,
  intervals: [{ value: "1d", instruments: 1, rows: 4321 }],
  markets: [{ value: "spot", instruments: 1, rows: 4321 }],
  sources: [{ value: "binance", instruments: 1, rows: 4321 }],
  series: [{ instrument: "BTCUSDT.SPOT", symbol: "BTCUSDT", market: "spot", source: "binance", interval: "1d", rows: 4321, first: "2020-01-01T00:00:00Z", last: "2026-01-01T00:00:00Z", last_close: 90000, scale: null }],
};

const PROFILES = [{ id: "binance_spot", builtin: true, valid: true, problems: [], file: "binance_spot.yaml", profile: { taker_fee_bps: 10, maker_fee_bps: 8, allow_short: false } }];

// Only the lists the pages under test read answer; every other command fails, so the rest shows its empty state.
const transport: Transport = {
  async run(argv) {
    const [a, b] = argv;
    if (a === "alphas" && b === "library") return ok({ items: [LIBRARY_ROW] });
    if (a === "runs" && b === "list") return ok({ total: 1, page: 1, page_size: 25, items: [RUN] });
    if (a === "data" && b === "list") return ok({ items: [DATASET] });
    if (a === "ohlcv" && b === "catalog") return ok(CATALOG);
    if (a === "profiles" && b === "list") return ok({ items: PROFILES });
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream() {
    return { cancel() {}, done: Promise.resolve({ ok: true, schema: "vt.ok.v1", data: {} }) };
  },
};

function renderIn(locale: Locale, ui: ReactElement, initial = "/") {
  localStorage.setItem(LOCALE_KEY, locale);
  return render(
    <I18nProvider>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={[initial]}>{ui}</MemoryRouter>
      </QueryClientProvider>
    </I18nProvider>,
  );
}

const body = () => document.body.textContent ?? "";

beforeEach(() => {
  localStorage.clear();
  setTransport(transport);
});

afterEach(() => {
  setTransport(null);
  vi.restoreAllMocks();
});

const RESEARCH_PREFIXES = ["shared.", "state.", "jobProgress.", "metric.", "risk.", "paramForm.", "heatmap.", "alphas.", "library.", "pool.", "dossier.", "runs.", "runDetail.", "datasets.", "profiles.", "optimize.", "newAlpha.", "studio.", "download.", "datasetView.", "ohlcv."];
const researchKeys = () => Object.keys(en).filter((k) => RESEARCH_PREFIXES.some((p) => k.startsWith(p)));

describe("research and data dictionaries", () => {
  it("cover a real set of keys", () => {
    expect(researchKeys().length).toBeGreaterThan(400);
  });

  it("en and vi have the same keys and no empty value", () => {
    expect(Object.keys(viMessages).sort()).toEqual(Object.keys(en).sort());
    for (const key of researchKeys() as (keyof typeof en)[]) {
      expect(en[key].trim(), `en ${key}`).not.toBe("");
      expect(viMessages[key].trim(), `vi ${key}`).not.toBe("");
    }
  });

  it("vi keeps the {placeholders}, `code` spans and **bold** spans of en", () => {
    const names = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    for (const key of researchKeys() as (keyof typeof en)[]) {
      expect(names(viMessages[key]), key).toEqual(names(en[key]));
      expect(viMessages[key].split("`").length, key).toBe(en[key].split("`").length);
      expect(viMessages[key].split("**").length, key).toBe(en[key].split("**").length);
    }
  });

  it("translates the chrome but keeps quant terms in English", () => {
    for (const key of ["alphas.sub", "runs.sub", "optimize.addRange", "ohlcv.intro", "newAlpha.pickIntro", "download.keepLiveAbout"] as const) {
      expect(viMessages[key], key).not.toBe(en[key]);
    }
    const KEEP: [keyof typeof en, string][] = [
      ["alphas.sub", "alpha"],
      ["alphas.sub", "backtest"],
      ["runs.sub", "backtest"],
      ["runs.sub", "equity"],
      ["library.aboutSharpe", "volatility"],
      ["library.aboutSortino", "Sharpe"],
      ["library.aboutCalmar", "max drawdown"],
      ["optimize.introTraining", "training"],
      ["optimize.run", "optimization"],
      ["optimize.inSampleOnly", "in-sample"],
      ["dossier.inSample", "out-of-sample"],
      ["ohlcv.intro", "market"],
      ["newAlpha.transformIntro", "resample"],
      ["download.keepLiveAbout", "realtime feed"],
      ["risk.stop_loss_pct.label", "Stop-loss"],
      ["risk.take_profit_pct.label", "Take-profit"],
      ["risk.max_gross_leverage.label", "leverage"],
      ["risk.stop_execution.hint", "INTRABAR"],
      ["metric.sharpe_ratio", "Sharpe"],
      ["metric.profit_factor", "Profit factor"],
      ["metric.win_rate", "Win rate"],
      ["metric.max_drawdown", "Max drawdown"],
      ["metric.turnover", "Turnover"],
      ["shared.sharpe", "Sharpe"],
      ["shared.maxDd", "Max DD"],
    ];
    for (const [key, term] of KEEP) expect(viMessages[key], `${key} keeps ${term}`).toContain(term);
  });

  it("never translates a quant term into Vietnamese", () => {
    const TRANSLATED = [
      "tỷ lệ sharpe", "tỉ số sharpe", "hệ số sharpe", "rút vốn tối đa", "sụt giảm tối đa", "lệnh thị trường", "lệnh giới hạn",
      "kiểm thử ngược", "kiểm tra ngược", "độ biến động", "trượt giá", "hoa hồng", "thanh nến", "tỷ lệ thắng", "khớp lệnh",
      "cắt lỗ", "chốt lời", "đòn bẩy", "vị thế", "lưới tham số", "bản đồ nhiệt", "trong mẫu", "ngoài mẫu", "hệ số lợi nhuận",
    ];
    for (const key of researchKeys() as (keyof typeof en)[]) {
      for (const bad of TRANSLATED) expect(viMessages[key].toLowerCase(), key).not.toContain(bad);
    }
  });
});

describe("English stays the default", () => {
  it("Alphas", async () => {
    renderIn("en", <Alphas />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Alphas");
    expect(body()).toContain("Every alpha with its latest backtest.");
    expect(screen.getByRole("link", { name: /New alpha/ })).toBeTruthy();
    expect(await screen.findByText("ema_cross")).toBeTruthy();
    expect(body()).toContain("1 of 1 alphas · 1 with runs");
    expect(screen.getByRole("tab", { name: /Library/ })).toBeTruthy();
    expect(screen.getByRole("tab", { name: /Pool/ })).toBeTruthy();
    expect(screen.getByLabelText("Search")).toBeTruthy();
  });

  it("Runs", async () => {
    renderIn("en", <Runs />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Runs");
    expect(screen.getByRole("button", { name: /Compare \(0\)/ })).toBeTruthy();
    expect(await screen.findByText("succeeded", { selector: ".badge" })).toBeTruthy();
    expect(body()).toContain("Page 1 of 1");
    expect(body()).toContain("1 runs");
    expect(screen.getByRole("option", { name: "Every alpha" })).toBeTruthy();
  });

  it("Datasets, Ohlcv, Profiles and Optimize", async () => {
    const { unmount } = renderIn("en", <Datasets />);
    expect(screen.getByRole("link", { name: /Download data/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Sample data" })).toBeTruthy();
    expect(await screen.findByText("btc_1d")).toBeTruthy();
    unmount();

    const o = renderIn("en", <Ohlcv />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("OHLCV store");
    expect(await screen.findByText("BTCUSDT.SPOT")).toBeTruthy();
    expect(body()).toContain("bars in");
    expect(screen.getByRole("tab", { name: "Panel for backtests" })).toBeTruthy();
    o.unmount();

    const p = renderIn("en", <Profiles />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Market profiles");
    expect(await screen.findByText("valid")).toBeTruthy();
    expect(body()).toContain("Validate a profile (YAML)");
    p.unmount();

    renderIn("en", <Optimize />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Optimize");
    expect(body()).toContain("Add a range to a parameter.");
    expect(screen.getByRole("button", { name: /Run optimization/ })).toBeTruthy();
    expect(body()).toContain("in-sample only");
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
  });
});

describe("Vietnamese", () => {
  it("Alphas switches the chrome and keeps quant terms", async () => {
    renderIn("vi", <Alphas />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Alphas");
    expect(body()).toContain("Mọi alpha cùng backtest mới nhất của nó.");
    expect(screen.getByRole("link", { name: /Alpha mới/ })).toBeTruthy();
    expect(await screen.findByText("ema_cross")).toBeTruthy();
    expect(body()).toContain("1 / 1 alphas · 1 có runs");
    expect(screen.getByLabelText("Tìm kiếm")).toBeTruthy();
    expect(screen.getByText("Chạy gần nhất trên")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Có runs" })).toBeTruthy();
    for (const term of ["Sharpe", "Sortino", "CAGR", "Calmar", "Turnover", "Max DD", "Return", "Trades"]) {
      expect(screen.getAllByText(term).length, term).toBeGreaterThan(0);
    }
    expect(body()).not.toContain("Every alpha");
  });

  it("Runs", async () => {
    renderIn("vi", <Runs />);
    expect(body()).toContain("Mọi backtest cùng metrics của nó.");
    expect(screen.getByRole("button", { name: /So sánh \(0\)/ })).toBeTruthy();
    expect(screen.getByRole("option", { name: "Mọi alpha" })).toBeTruthy();
    expect(await screen.findByText("thành công", { selector: ".badge" })).toBeTruthy();
    expect(body()).toContain("Trang 1 / 1");
    expect(body()).toContain("1 runs");
    for (const term of ["Sharpe", "Max DD", "Trades", "Return"]) expect(screen.getAllByText(term).length, term).toBeGreaterThan(0);
    expect(screen.getByText("Trạng thái")).toBeTruthy();
  });

  it("Datasets", async () => {
    renderIn("vi", <Datasets />);
    expect(screen.getByRole("link", { name: /Tải dữ liệu/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Dữ liệu mẫu" })).toBeTruthy();
    expect(screen.getByText(/Tải lên/)).toBeTruthy();
    expect(await screen.findByText("btc_1d")).toBeTruthy();
    for (const term of ["Dataset", "Source", "Rows", "Symbols", "Interval"]) expect(screen.getByText(term), term).toBeTruthy();
    expect(screen.getByText("Giai đoạn")).toBeTruthy();
  });

  it("Ohlcv", async () => {
    renderIn("vi", <Ohlcv />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("OHLCV store");
    expect(screen.getByRole("link", { name: "Tải dữ liệu" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Sync datasets/ })).toBeTruthy();
    expect(await screen.findByText("BTCUSDT.SPOT")).toBeTruthy();
    expect(body()).toContain("Mọi bar đã tải của mọi market");
    expect(body()).toContain("bars trong");
    expect(screen.getByRole("tab", { name: "Panel cho backtest" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Biểu đồ" })).toBeTruthy();
    expect(screen.getByPlaceholderText("Tìm symbol…")).toBeTruthy();
    expect(screen.getByText("Last close")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Thêm bộ lọc/ })).toBeTruthy();
  });

  it("Profiles", async () => {
    renderIn("vi", <Profiles />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Market profiles");
    expect(await screen.findByText("hợp lệ")).toBeTruthy();
    expect(screen.getByText("có sẵn")).toBeTruthy();
    expect(screen.getByText("Trạng thái")).toBeTruthy();
    expect(screen.getByText("Kiểm tra một profile (YAML)")).toBeTruthy();
    expect(screen.getByText("Fees (bps)")).toBeTruthy();
  });

  it("Optimize", () => {
    renderIn("vi", <Optimize />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Optimize");
    expect(screen.getByRole("button", { name: /Chạy optimization/ })).toBeTruthy();
    expect(body()).toContain("Hãy thêm một khoảng giá trị cho một tham số.");
    expect(body()).toContain("Ràng buộc");
    expect(body()).toContain("chỉ in-sample");
    expect(body()).toContain("Min trades");
    expect(body()).toContain("Chọn một grid và chạy nó.");
    expect(body()).not.toContain("Run optimization");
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
