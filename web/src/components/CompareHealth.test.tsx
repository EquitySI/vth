import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { datasetAnomaliesArgv, type SpreadAnomalies } from "../api/commands";
import { setTransport, type Transport } from "../api/transport";
import { I18nProvider, LOCALE_KEY, type Locale } from "../lib/i18n";
import { CompareHealth, parseThreshold } from "./CompareHealth";

vi.mock("./Chart", () => ({ Chart: ({ lines }: { lines: { name: string }[] }) => <div data-testid="chart">{lines.map((l) => l.name).join(",")}</div> }));

const health = { bars: 4, duplicate_bars: 0, invalid_price_bars: 0, zero_volume_bars: 0, null_volume_bars: 0, negative_volume_bars: 0, flat_bars: 0 };
const RESULT: SpreadAnomalies = {
  dataset: "venues", a: "BTC_BINANCE", b: "BTC_HL",
  interval: { a: "60m", b: "60m" }, thresholds: { pct: 2, z: 4 },
  coverage: { a_bars: 4, b_bars: 4, both: 3, only_a: 1, only_b: 1, first_shared: "2024-01-01T00:00:00Z", last_shared: "2024-01-01T02:00:00Z" },
  spread: { bars: 3, excluded: { invalid_price: 0, non_finite: 0 }, mean: 66.6667, std: 152.7525, min: -100, p05: -80, median: 100, p95: 190, max: 200, mean_abs: 133.33, reason: null, std_reason: null },
  volume: { bars: 3, a_total: 60, b_total: 40, share_a: 0.6, ratio_a_to_b: 1.5, reason: null },
  health: { a: health, b: { ...health, zero_volume_bars: 1, flat_bars: 1 } },
  zscore: { available: true, look_ahead: true, note: "uses later bars", reason: null },
  anomalies: {
    total: 2, by_kind: { spike: 1, wick: 0, zero_volume: 0, flat: 0, spread_z: 1 }, truncated: false,
    items: [
      { datetime: "2024-01-01T02:00:00Z", symbol: "BTC_BINANCE", kind: "spike", value: -2.9412, threshold: 2, known_at_bar: true },
      { datetime: "2024-01-01T02:00:00Z", symbol: null, kind: "spread_z", value: -1.0911, threshold: 1, known_at_bar: false },
    ],
  },
  series: { total: 3, step: 1, datetime: ["2024-01-01T00:00:00Z", "2024-01-01T01:00:00Z", "2024-01-01T02:00:00Z"], close: [100, 200, -100], low: [100, 200, -100], high: [100, 200, -100] },
};

let calls: string[][] = [];
let reply: () => unknown = () => ({ ok: true, schema: "vt.data.anomalies.v1", data: RESULT });
const transport: Transport = {
  async run(argv) {
    calls.push(argv);
    return reply() as never;
  },
  stream() {
    return { cancel() {}, done: new Promise(() => {}) };
  },
};

function show(symbols = ["BTC_BINANCE", "BTC_HL", "ETH_HL"], locale: Locale = "en") {
  localStorage.setItem(LOCALE_KEY, locale);
  return render(
    <I18nProvider>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <CompareHealth id="venues" symbols={symbols} />
      </QueryClientProvider>
    </I18nProvider>,
  );
}

beforeEach(() => {
  calls = [];
  reply = () => ({ ok: true, schema: "vt.data.anomalies.v1", data: RESULT });
  localStorage.clear();
  setTransport(transport);
});
afterEach(() => setTransport(null));

describe("datasetAnomaliesArgv", () => {
  it("builds the argv the CLI accepts", () => {
    expect(datasetAnomaliesArgv("venues", { a: "BTC_BINANCE", b: "BTC_HL" })).toEqual(["data", "anomalies", "venues", "--a", "BTC_BINANCE", "--b", "BTC_HL"]);
    expect(datasetAnomaliesArgv("venues", { a: "A", b: "B", from: "2024-01-01", to: "2024-02-01", thresholdPct: 2.5, zThreshold: 3, maxPoints: 100, maxAnomalies: 50 })).toEqual([
      "data", "anomalies", "venues", "--a", "A", "--b", "B", "--from", "2024-01-01", "--to", "2024-02-01",
      "--threshold-pct", "2.5", "--z-threshold", "3", "--max-points", "100", "--max-anomalies", "50",
    ]);
  });

  it("reads a threshold only when it is a finite number above zero", () => {
    expect(parseThreshold("2,5")).toBe(2.5);
    expect(parseThreshold(" 4 ")).toBe(4);
    for (const bad of ["", "0", "-1", "abc", "Infinity", "NaN"]) expect(parseThreshold(bad), bad).toBeNull();
  });
});

describe("CompareHealth", () => {
  it("asks for nothing until Compare, then shows the spread, chart, health and flags", async () => {
    show();
    expect(calls).toHaveLength(0);
    fireEvent.change(screen.getByLabelText("Spike and wick threshold (%)"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Compare" }));
    await screen.findByText("Flagged bars: 2");
    expect(calls[0]).toEqual(["data", "anomalies", "venues", "--a", "BTC_BINANCE", "--b", "BTC_HL", "--threshold-pct", "2", "--z-threshold", "4"]);
    expect(screen.getByText("66.67")).toBeInTheDocument();
    expect(screen.getByText("60.00%")).toBeInTheDocument();
    expect(screen.getByTestId("chart")).toHaveTextContent("spread");
    expect(screen.getByText("close move")).toBeInTheDocument();
    expect(screen.getByText("no: uses later bars")).toBeInTheDocument();
    expect(screen.getByText(/it was not known at that bar's time/)).toBeInTheDocument();
    expect(screen.getByText(/not a tradable arbitrage/)).toBeInTheDocument();
    expect(screen.getByText(/not proof of wrong data/)).toBeInTheDocument();
  });

  it("refuses the same symbol twice and a bad threshold before asking", () => {
    show();
    fireEvent.change(screen.getByLabelText("Symbol B (reference)"), { target: { value: "BTC_BINANCE" } });
    expect(screen.getByText("Choose two different symbols.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Compare" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Symbol B (reference)"), { target: { value: "BTC_HL" } });
    fireEvent.change(screen.getByLabelText("Spread z-score threshold"), { target: { value: "0" } });
    expect(screen.getByText("Each threshold must be a number above zero.")).toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it("shows the empty state of a dataset with one symbol", () => {
    show(["ONLY"]);
    expect(screen.getByText(/fewer than two/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Compare" })).toBeNull();
  });

  it("shows no shared bar and no flags with their reasons", async () => {
    const empty = {
      ...RESULT,
      coverage: { ...RESULT.coverage, both: 0, first_shared: null, last_shared: null },
      spread: { ...RESULT.spread, bars: 0, mean: null, std: null, min: null, median: null, max: null, reason: "no shared timestamp with a valid close on both sides", std_reason: "no shared timestamp with a valid close on both sides" },
      volume: { ...RESULT.volume, share_a: null, reason: "no shared bar with a valid volume on both sides" },
      anomalies: { total: 0, by_kind: { spike: 0, wick: 0, zero_volume: 0, flat: 0, spread_z: 0 }, truncated: false, items: [] },
      series: { total: 0, step: 1, datetime: [], close: [], low: [], high: [] },
    };
    reply = () => ({ ok: true, schema: "vt.data.anomalies.v1", data: empty });
    show();
    fireEvent.click(screen.getByRole("button", { name: "Compare" }));
    await screen.findByText(/No shared bar: no shared timestamp/);
    expect(screen.getByText("No bar is flagged with these thresholds.")).toBeInTheDocument();
    expect(screen.queryByTestId("chart")).toBeNull();
  });

  it("says the list is capped and the series thinned", async () => {
    reply = () => ({
      ok: true, schema: "vt.data.anomalies.v1",
      data: { ...RESULT, anomalies: { ...RESULT.anomalies, total: 500, truncated: true }, series: { ...RESULT.series, total: 30, step: 10 } },
    });
    show();
    fireEvent.click(screen.getByRole("button", { name: "Compare" }));
    await screen.findByText(/Showing the first 2 of 500/);
    expect(screen.getByText(/3 points for 30 bars: each point is 10 bars/)).toBeInTheDocument();
    expect(screen.getByTestId("chart")).toHaveTextContent("spread,low,high");
  });

  it("shows the server's error", async () => {
    reply = () => ({ ok: false, schema: "vt.error.v1", error: { code: "CONFIG_ERROR", message: "'BTC_BINANCE' has 60m bars and 'BTC_HL' has 1d bars." } });
    show();
    fireEvent.click(screen.getByRole("button", { name: "Compare" }));
    await screen.findByText(/has 60m bars and 'BTC_HL' has 1d bars/);
  });

  it("speaks Vietnamese", async () => {
    show(undefined, "vi");
    fireEvent.click(screen.getByRole("button", { name: "So sánh" }));
    await screen.findByText("Nến bị đánh dấu: 2");
    expect(screen.getByText("không: dùng các nến sau")).toBeInTheDocument();
    await waitFor(() => expect(calls).toHaveLength(1));
  });
});
