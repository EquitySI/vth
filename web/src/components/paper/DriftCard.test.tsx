import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { setTransport, type Transport } from "../../api/transport";
import { I18nProvider, LOCALE_KEY, type Locale } from "../../lib/i18n";
import { en } from "../../locales/en";
import { vi as viMessages } from "../../locales/vi";
import { bps, bpsUnit, DriftCard, localTime, rate } from "./DriftCard";

const UNKNOWN = { measured: 0, mean_bps: null, weighted_bps: null, worst_bps: null };
const NOT_STORED = "unknown: fills not stored";
const READ_THROUGH = "2024-01-11T00:59:00Z";
/** The `fills` block with a fill journal: every key present (`vt.live.drift.v1`). */
const journal = (over: Record<string, unknown> = {}) => ({
  state: "read", reason: null,
  implementation_shortfall_bps: 12.5, fill_rate: 0.75, fee_delta: -1.25, tracking_error_bps: 3,
  reasons: { implementation_shortfall_bps: null, fill_rate: null, fee_delta: null, tracking_error_bps: null },
  read_through: READ_THROUGH, since: "2024-01-10T00:00:00Z", cursor: "5", stored: 4, unreadable_lines: 0, unmatched: 0,
  orders_read: 2, orders_not_read: 0, profile: "binance-spot", next: null,
  ...over,
});
const withFills = (fills: Record<string, unknown>, shortfall: number | null = 10, fillRate: number | null = 1) =>
  report({
    fills,
    symbols: [
      { symbol: "BTCUSDT", orders: 1, sent: 1, measured: 1, mean_bps: 100, weighted_bps: 100, worst_bps: 100, latency_median_ms: 40, alert: true, shortfall_bps: shortfall, fill_rate: fillRate },
    ],
  });
const report = (over: Record<string, unknown> = {}) => ({
  account: "fake:main", since: null, threshold_bps: 25, audit_found: true, paper_found: true,
  alert: { state: "alert", threshold_bps: 25, symbols: ["BTCUSDT"] },
  summary: {
    orders: 2, sent: 2,
    arrival_slippage_bps: { measured: 2, mean_bps: 60, weighted_bps: 75.5, worst_bps: 100 },
    latency: { median_ms: 40, p95_ms: 90, max_ms: 90 },
  },
  outcomes: { submits: 3, dry_run: 1, sent: 2, not_sent: 1, duplicate: 0, statuses: { FILLED: 2 }, errors: {} },
  fills: { state: "unknown", reason: NOT_STORED, implementation_shortfall_bps: null, fill_rate: null, fee_delta: null, tracking_error_bps: null },
  symbols: [
    { symbol: "BTCUSDT", orders: 1, sent: 1, measured: 1, mean_bps: 100, weighted_bps: 100, worst_bps: 100, latency_median_ms: 40, alert: true, shortfall_bps: null, fill_rate: null },
    { symbol: "ETHUSDT", orders: 1, sent: 1, measured: 0, mean_bps: null, weighted_bps: null, worst_bps: null, latency_median_ms: 90, alert: null, shortfall_bps: null, fill_rate: null },
  ],
  orders: [], notes: [], at: "2024-01-11T01:00:00Z",
  ...over,
});

let calls: string[][] = [];
let data: unknown = report();
const transport: Transport = {
  async run(argv) {
    calls.push(argv);
    if (argv[0] === "connectors") return { ok: true, schema: "vt.connectors.accounts.v1", data: { accounts: [{ key: "fake:main" }] } };
    return { ok: true, schema: "vt.live.drift.v1", data };
  },
  stream() {
    return { cancel() {}, done: new Promise(() => {}) };
  },
};

function mount(locale: Locale = "en") {
  localStorage.setItem(LOCALE_KEY, locale);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><I18nProvider><DriftCard /></I18nProvider></QueryClientProvider>);
}

describe("DriftCard", () => {
  beforeEach(() => {
    calls = [];
    data = report();
    setTransport(transport);
  });
  afterEach(() => {
    localStorage.clear();
    setTransport(null);
  });

  it("asks the read-only command for the first account and the threshold", async () => {
    mount();
    await screen.findByText(en["drift.state.alert"], { selector: ".v" });
    expect(calls).toContainEqual(["live", "drift", "fake:main", "--threshold-bps", "25"]);
  });

  it("shows the alert banner with the symbols over the threshold", async () => {
    mount();
    const banner = await screen.findByRole("alert");
    expect(banner.textContent).toContain("BTCUSDT");
    expect(screen.getByText("+75.50")).toBeTruthy();
  });

  it("without a fill journal reads every fill metric as unknown with the reason, never as zero", async () => {
    mount();
    await screen.findByRole("alert");
    for (const key of ["implementation_shortfall_bps", "fill_rate", "fee_delta", "tracking_error_bps"]) {
      expect(screen.getByTestId(`drift-${key}`).textContent).toBe(NOT_STORED);
    }
    expect(screen.getByTestId("drift-fill-state").textContent).toBe(en["drift.fillState.unknown"]);
    expect(screen.queryByTestId("drift-read-through")).toBeNull();
    expect(screen.queryByTestId("drift-next")).toBeNull();
    expect(screen.queryByText(/0\.00 bps|0\.0%/)).toBeNull();
    const row = screen.getByText("ETHUSDT").closest("tr")!;
    expect(row.textContent).toContain(en["drift.state.unknown"]);
  });

  it("shows each fill metric with its unit, the read state and read_through in local time", async () => {
    data = withFills(journal());
    const { container } = mount();
    await screen.findByTestId("drift-fill-state");
    expect(screen.getByTestId("drift-fill-state").textContent).toBe(en["drift.fillState.read"]);
    expect(screen.getByTestId("drift-implementation_shortfall_bps").textContent).toBe("+12.50 bps");
    expect(screen.getByTestId("drift-fill_rate").textContent).toBe("75.0%");
    expect(screen.getByTestId("drift-fee_delta").textContent).toBe("-1.25 bps");
    expect(screen.getByTestId("drift-tracking_error_bps").textContent).toBe("3.00 bps");
    expect(screen.getByTestId("drift-read-through").textContent).toBe(new Date(READ_THROUGH).toLocaleString());
    expect(screen.queryByTestId("drift-next")).toBeNull();
    const row = screen.getByText("BTCUSDT", { selector: "td" }).closest("tr")!;
    expect(row.textContent).toContain("+10.00 bps");
    expect(row.textContent).toContain("100.0%");
    expect(container.textContent).not.toMatch(/undefined|NaN/);
  });

  it("shows a real zero fill rate as 0.0%, not unknown", async () => {
    data = withFills(journal({ fill_rate: 0 }), null, 0);
    mount();
    await screen.findByTestId("drift-fill-state");
    expect(screen.getByTestId("drift-fill_rate").textContent).toBe("0.0%");
    const row = screen.getByText("BTCUSDT", { selector: "td" }).closest("tr")!;
    expect(row.textContent).toContain("0.0%");
  });

  it("shows a null metric as unknown with its own reason while the state is read", async () => {
    data = withFills(journal({
      implementation_shortfall_bps: null, fee_delta: null, tracking_error_bps: null,
      reasons: {
        implementation_shortfall_bps: "no filled order whose fills were read",
        fill_rate: null,
        fee_delta: "fee delta unknown for 1 filled orders (no price for BNB)",
        tracking_error_bps: "fewer than 2 decision bars with filled orders",
      },
    }));
    mount();
    await screen.findByTestId("drift-fill-state");
    expect(screen.getByTestId("drift-implementation_shortfall_bps").textContent).toBe("unknown: no filled order whose fills were read");
    expect(screen.getByTestId("drift-fee_delta").textContent).toBe("unknown: fee delta unknown for 1 filled orders (no price for BNB)");
    expect(screen.getByTestId("drift-tracking_error_bps").textContent).toBe("unknown: fewer than 2 decision bars with filled orders");
    expect(screen.getByTestId("drift-fill_rate").textContent).toBe("75.0%");
  });

  it("shows the stale state, its reason and the next command as text only", async () => {
    const next = "vth connectors fills fake:main --since 5";
    const reason = "fills read through 2024-01-11T00:59:00Z, less than 60 s after the newest order";
    data = withFills(journal({ state: "stale", reason, fill_rate: null, reasons: { implementation_shortfall_bps: null, fill_rate: "1 sent orders not read (not settled)", fee_delta: null, tracking_error_bps: null }, next }));
    mount();
    await screen.findByTestId("drift-next");
    expect(screen.getByTestId("drift-fill-state").textContent).toBe(en["drift.fillState.stale"]);
    expect(screen.getByText(reason)).toBeTruthy();
    const code = screen.getByTestId("drift-next");
    expect(code.tagName).toBe("CODE");
    expect(code.textContent).toBe(next);
    expect(screen.getByTestId("drift-fill_rate").textContent).toBe("unknown: 1 sent orders not read (not settled)");
    expect(calls).toHaveLength(2);
  });

  it("shows no next command and an unknown read_through when the report has neither", async () => {
    data = withFills(journal({ state: "stale", reason: "the fill state has no read_through", read_through: null, next: null }));
    mount();
    await screen.findByTestId("drift-fill-state");
    expect(screen.getByTestId("drift-read-through").textContent).toBe(en["drift.state.unknown"]);
    expect(screen.queryByTestId("drift-next")).toBeNull();
  });

  it("reads an older server's report (six fill keys, no symbol fill keys) without undefined or NaN", async () => {
    data = report({
      symbols: [{ symbol: "BTCUSDT", orders: 1, sent: 1, measured: 1, mean_bps: 100, weighted_bps: 100, worst_bps: 100, latency_median_ms: 40, alert: true }],
    });
    const { container } = mount();
    await screen.findByTestId("drift-fill-state");
    expect(container.textContent).not.toMatch(/undefined|NaN/);
    expect(screen.getByTestId("drift-fill_rate").textContent).toBe(NOT_STORED);
    const row = screen.getByText("BTCUSDT", { selector: "td" }).closest("tr")!;
    expect(row.textContent).toContain(en["drift.state.unknown"]);
  });

  it("formats bps with the unit, a fraction as percent and an unreadable time as received", () => {
    expect(bpsUnit(-0.5)).toBe("-0.50 bps");
    expect(bpsUnit(2, false)).toBe("2.00 bps");
    expect(rate(1)).toBe("100.0%");
    expect(localTime("not a time")).toBe("not a time");
  });

  it("shows an unknown slippage as a dash and no banner when nothing was measured", async () => {
    data = report({ alert: { state: "unknown", threshold_bps: 25, symbols: [] }, summary: { orders: 0, sent: 0, arrival_slippage_bps: UNKNOWN, latency: { median_ms: null, p95_ms: null, max_ms: null } }, symbols: [] });
    mount();
    await screen.findByText(en["drift.noOrders"]);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(bps(null)).toBe("–");
  });

  it("speaks Vietnamese with English quant terms", async () => {
    mount("vi");
    await waitFor(() => expect(screen.getByTestId("drift-fill-state").textContent).toBe(viMessages["drift.fillState.unknown"]));
    expect(screen.getByTestId("drift-fill_rate").textContent).toBe(NOT_STORED);
    expect(viMessages["drift.title"]).toContain("Drift");
    expect(viMessages["drift.fillRate"]).toBe("Fill rate");
    expect(viMessages["drift.shortfall"]).toBe("Implementation shortfall");
  });
});
