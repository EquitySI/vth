import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, vi } from "vitest";
import { setTransport, type Transport } from "../../src/api/transport";
import { I18nProvider, LOCALE_KEY, type Locale } from "../../src/lib/i18n";

// What the page cases of i18n-alphas, i18n-runs, i18n-datasets and i18n-profiles share: the answers of the lists the
// pages read, the transport and `renderIn`. Each test file keeps its own `vi.mock("../src/api/desktop", ...)`:
// Vitest hoists a mock only in the file that writes it.

export const ok = (data: unknown) => ({ ok: true, schema: "vt.ok.v1", data });

export const LIBRARY_ROW = {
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

export const RUN = {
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

export const DATASET = {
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

export const CATALOG = {
  rows: 4321,
  intervals: [{ value: "1d", instruments: 1, rows: 4321 }],
  markets: [{ value: "spot", instruments: 1, rows: 4321 }],
  sources: [{ value: "binance", instruments: 1, rows: 4321 }],
  series: [{ instrument: "BTCUSDT.SPOT", symbol: "BTCUSDT", market: "spot", source: "binance", interval: "1d", rows: 4321, first: "2020-01-01T00:00:00Z", last: "2026-01-01T00:00:00Z", last_close: 90000, scale: null }],
};

export const PROFILES = [{ id: "binance_spot", builtin: true, valid: true, problems: [], file: "binance_spot.yaml", profile: { taker_fee_bps: 10, maker_fee_bps: 8, allow_short: false } }];

// Only the lists the pages under test read answer; every other command fails, so the rest shows its empty state.
export const transport: Transport = {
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

export function renderIn(locale: Locale, ui: ReactElement, initial = "/") {
  localStorage.setItem(LOCALE_KEY, locale);
  return render(
    <I18nProvider>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={[initial]}>{ui}</MemoryRouter>
      </QueryClientProvider>
    </I18nProvider>,
  );
}

export const body = () => document.body.textContent ?? "";

/** Sets the transport before each case and removes it after: call it once at the top of a test file. */
export function useResearchTransport(): void {
  beforeEach(() => {
    localStorage.clear();
    setTransport(transport);
  });
  afterEach(() => {
    setTransport(null);
    vi.restoreAllMocks();
  });
}
