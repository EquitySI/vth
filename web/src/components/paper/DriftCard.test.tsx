import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { setTransport, type Transport } from "../../api/transport";
import { I18nProvider, LOCALE_KEY, type Locale } from "../../lib/i18n";
import { en } from "../../locales/en";
import { vi as viMessages } from "../../locales/vi";
import { bps, DriftCard } from "./DriftCard";

const UNKNOWN = { measured: 0, mean_bps: null, weighted_bps: null, worst_bps: null };
const report = (over: Record<string, unknown> = {}) => ({
  account: "fake:main", since: null, threshold_bps: 25, audit_found: true, paper_found: true,
  alert: { state: "alert", threshold_bps: 25, symbols: ["BTCUSDT"] },
  summary: {
    orders: 2, sent: 2,
    arrival_slippage_bps: { measured: 2, mean_bps: 60, weighted_bps: 75.5, worst_bps: 100 },
    latency: { median_ms: 40, p95_ms: 90, max_ms: 90 },
  },
  outcomes: { submits: 3, dry_run: 1, sent: 2, not_sent: 1, duplicate: 0, statuses: { FILLED: 2 }, errors: {} },
  fills: { state: "unknown", reason: "unknown: fills not stored", implementation_shortfall_bps: null, fill_rate: null, fee_delta: null, tracking_error_bps: null },
  symbols: [
    { symbol: "BTCUSDT", orders: 1, sent: 1, measured: 1, mean_bps: 100, weighted_bps: 100, worst_bps: 100, latency_median_ms: 40, alert: true },
    { symbol: "ETHUSDT", orders: 1, sent: 1, measured: 0, mean_bps: null, weighted_bps: null, worst_bps: null, latency_median_ms: 90, alert: null },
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

  it("reads every fill metric as unknown, never as zero", async () => {
    mount();
    await screen.findByRole("alert");
    expect(screen.getAllByText(en["drift.unknownFills"])).toHaveLength(4);
    expect(screen.queryByText("+0.00")).toBeNull();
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
    await waitFor(() => expect(screen.getAllByText(viMessages["drift.unknownFills"])).toHaveLength(4));
    expect(viMessages["drift.title"]).toContain("Drift");
  });
});
