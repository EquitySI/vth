import React from "react";
import { render, waitFor } from "@testing-library/react-native";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import type { Transport } from "../../../api/transport";
import type { LiveDrift } from "../../../api/types";
import { argv } from "../../../api/argv";
import { en } from "../../../i18n/en";
import { vi } from "../../../i18n/vi";
import { DriftCard, formatBps } from "../DriftCard";

const UNKNOWN = { measured: 0, mean_bps: null, weighted_bps: null, worst_bps: null };

function report(over: Partial<LiveDrift> = {}): LiveDrift {
  return {
    account: "fake:main",
    since: null,
    threshold_bps: 25,
    audit_found: true,
    paper_found: true,
    alert: { state: "alert", threshold_bps: 25, symbols: ["BTCUSDT"] },
    summary: {
      orders: 2,
      sent: 2,
      arrival_slippage_bps: { measured: 2, mean_bps: 60, weighted_bps: 75.5, worst_bps: 100 },
      latency: { median_ms: 40, p95_ms: 90, max_ms: 90 },
    },
    outcomes: { submits: 3, dry_run: 1, sent: 2, not_sent: 1, duplicate: 0, statuses: {}, errors: {} },
    fills: {
      state: "unknown",
      reason: "unknown: fills not stored",
      implementation_shortfall_bps: null,
      fill_rate: null,
      fee_delta: null,
      tracking_error_bps: null,
    },
    symbols: [
      { symbol: "BTCUSDT", orders: 1, sent: 1, measured: 1, mean_bps: 100, weighted_bps: 100, worst_bps: 100, latency_median_ms: 40, alert: true },
    ],
    orders: [],
    notes: [],
    at: "2024-01-11T01:00:00Z",
    ...over,
  };
}

function transportFor(drift: unknown, accounts = ["fake:main"]) {
  const run = jest.fn(async (args: string[]) => {
    if (args[0] === "connectors") {
      return { ok: true, schema: "vt.connectors.accounts.v1", data: { accounts: accounts.map((key) => ({ key })) } };
    }
    return drift;
  });
  return { run, transport: { run, stream: jest.fn() } as unknown as Transport };
}

describe("DriftCard (issue 250)", () => {
  it("builds the read-only argv with the account after --", () => {
    expect(argv.liveDrift("fake:main")).toEqual(["live", "drift", "--json", "--", "fake:main"]);
    expect(argv.liveDrift("fake:main", 10)).toEqual([
      "live", "drift", "--threshold-bps", "10", "--json", "--", "fake:main",
    ]);
  });

  it("asks for the first account and shows the alert and the weighted slippage", async () => {
    const { run, transport } = transportFor({ ok: true, schema: "vt.live.drift.v1", data: report() });
    const { findByTestId, getByTestId } = await render(
      <ThemeProvider>
        <DriftCard transport={transport} />
      </ThemeProvider>
    );
    expect(await findByTestId("drift-alert")).toBeTruthy();
    expect(getByTestId("drift-weighted").props.children).toBe("+75.50");
    expect(run).toHaveBeenCalledWith(argv.liveDrift("fake:main"));
  });

  it("reads every fill metric as unknown, never zero", async () => {
    const { transport } = transportFor({ ok: true, schema: "vt.live.drift.v1", data: report() });
    const { findAllByText, queryByText } = await render(
      <ThemeProvider>
        <DriftCard transport={transport} />
      </ThemeProvider>
    );
    expect(await findAllByText(en.drift.unknownFills)).toHaveLength(4);
    expect(queryByText("+0.00")).toBeNull();
  });

  it("shows a dash and no alert when nothing could be measured", async () => {
    const data = report({
      alert: { state: "unknown", threshold_bps: 25, symbols: [] },
      summary: { orders: 0, sent: 0, arrival_slippage_bps: UNKNOWN, latency: { median_ms: null, p95_ms: null, max_ms: null } },
      symbols: [],
    });
    const { transport } = transportFor({ ok: true, schema: "vt.live.drift.v1", data });
    const { findByText, queryByTestId, getByTestId } = await render(
      <ThemeProvider>
        <DriftCard transport={transport} />
      </ThemeProvider>
    );
    expect(await findByText(en.drift.noOrders)).toBeTruthy();
    expect(queryByTestId("drift-alert")).toBeNull();
    expect(getByTestId("drift-weighted").props.children).toBe("–");
    expect(formatBps(null)).toBe("–");
  });

  it("says when the phone may not run the command", async () => {
    const { transport } = transportFor({
      ok: false,
      schema: "vt.error.v1",
      error: { code: "FORBIDDEN_COMMAND", message: "forbidden" },
    });
    const { findByText } = await render(
      <ThemeProvider>
        <DriftCard transport={transport} />
      </ThemeProvider>
    );
    expect(await findByText(en.drift.notAvailableFromPhone)).toBeTruthy();
  });

  it("says when there is no account and sends no drift call", async () => {
    const { run, transport } = transportFor({}, []);
    const { findByText } = await render(
      <ThemeProvider>
        <DriftCard transport={transport} />
      </ThemeProvider>
    );
    expect(await findByText(en.drift.noAccount)).toBeTruthy();
    await waitFor(() => expect(run).toHaveBeenCalledTimes(1));
  });

  it("keeps quant terms in English in Vietnamese", () => {
    expect(vi.drift.title).toBe("Drift & slippage");
    expect(vi.drift.unknownFills).toBe(en.drift.unknownFills);
  });
});
