import React from "react";
import { render, waitFor } from "@testing-library/react-native";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import type { Transport } from "../../../api/transport";
import type { LiveDrift } from "../../../api/types";
import { argv } from "../../../api/argv";
import { en } from "../../../i18n/en";
import { vi } from "../../../i18n/vi";
import { DriftCard, formatBps, formatBpsUnit, formatLocalTime, formatRate } from "../DriftCard";

const UNKNOWN = { measured: 0, mean_bps: null, weighted_bps: null, worst_bps: null };
const NOT_STORED = "unknown: fills not stored";
const READ_THROUGH = "2024-01-11T00:59:00Z";
const METRIC_KEYS = ["implementation_shortfall_bps", "fill_rate", "fee_delta", "tracking_error_bps"] as const;

/** The `fills` block with a fill journal: every key present (`vt.live.drift.v1`). */
function journal(over: Partial<LiveDrift["fills"]> = {}): LiveDrift["fills"] {
  return {
    state: "read",
    reason: null,
    implementation_shortfall_bps: 12.5,
    fill_rate: 0.75,
    fee_delta: -1.25,
    tracking_error_bps: 3,
    reasons: { implementation_shortfall_bps: null, fill_rate: null, fee_delta: null, tracking_error_bps: null },
    read_through: READ_THROUGH,
    since: "2024-01-10T00:00:00Z",
    cursor: "5",
    stored: 4,
    unreadable_lines: 0,
    unmatched: 0,
    orders_read: 2,
    orders_not_read: 0,
    profile: "binance-spot",
    next: null,
    ...over,
  };
}

function withFills(fills: LiveDrift["fills"], shortfall: number | null = 10, fillRate: number | null = 1): LiveDrift {
  return report({
    fills,
    symbols: [
      {
        symbol: "BTCUSDT", orders: 1, sent: 1, measured: 1, mean_bps: 100, weighted_bps: 100, worst_bps: 100,
        latency_median_ms: 40, alert: true, shortfall_bps: shortfall, fill_rate: fillRate,
      },
    ],
  });
}

async function mount(data: unknown) {
  const { run, transport } = transportFor({ ok: true, schema: "vt.live.drift.v1", data });
  const screen = await render(
    <ThemeProvider>
      <DriftCard transport={transport} />
    </ThemeProvider>
  );
  await screen.findByTestId("drift-fill-state");
  return { run, screen };
}

/**
 * The visible text of one symbol value. Whatever a screen reader says for it (an
 * accessibilityLabel, if any) must carry the same value, never only the name.
 */
function symbolText(screen: Awaited<ReturnType<typeof render>>, kind: "shortfall" | "fill-rate", symbol = "BTCUSDT"): string {
  const node = screen.getByTestId(`drift-symbol-${kind}-${symbol}`);
  const text = node.props.children as string;
  const spoken = node.props.accessibilityLabel as string | undefined;
  if (spoken !== undefined) expect(spoken).toContain(text.slice(text.indexOf(": ") + 2));
  return text;
}

/** Every string rendered in a Text, joined: no "undefined" or "NaN" may appear. */
function allText(screen: Awaited<ReturnType<typeof render>>): string {
  return JSON.stringify(screen.toJSON());
}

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

  it("without a fill journal reads every fill metric as unknown with the reason, never zero", async () => {
    const data = report();
    data.symbols[0] = { ...data.symbols[0]!, shortfall_bps: null, fill_rate: null };
    const { screen } = await mount(data);
    for (const key of METRIC_KEYS) {
      expect(screen.getByTestId(`drift-${key}`).props.children).toBe(NOT_STORED);
    }
    expect(screen.getByTestId("drift-fill-state")).toHaveTextContent(en.drift.fillStateUnknown);
    expect(screen.queryByTestId("drift-read-through")).toBeNull();
    expect(screen.queryByTestId("drift-next")).toBeNull();
    expect(symbolText(screen, "shortfall")).toBe(`${en.drift.shortfall}: ${en.drift.stateUnknown}`);
    expect(symbolText(screen, "fill-rate")).toBe(`${en.drift.fillRate}: ${en.drift.stateUnknown}`);
    expect(screen.queryByText(/0\.00 bps|0\.0%/)).toBeNull();
  });

  it("shows each fill metric with its unit, the read state and read_through in local time", async () => {
    const { screen } = await mount(withFills(journal()));
    expect(screen.getByTestId("drift-fill-state")).toHaveTextContent(en.drift.fillStateRead);
    expect(screen.getByTestId("drift-implementation_shortfall_bps").props.children).toBe("+12.50 bps");
    expect(screen.getByTestId("drift-fill_rate").props.children).toBe("75.0%");
    expect(screen.getByTestId("drift-fee_delta").props.children).toBe("-1.25 bps");
    expect(screen.getByTestId("drift-tracking_error_bps").props.children).toBe("3.00 bps");
    expect(screen.getByTestId("drift-read-through").props.children).toBe(new Date(READ_THROUGH).toLocaleString());
    expect(symbolText(screen, "shortfall")).toBe(`${en.drift.shortfall}: +10.00 bps`);
    expect(symbolText(screen, "fill-rate")).toBe(`${en.drift.fillRate}: 100.0%`);
    expect(screen.queryByTestId("drift-next")).toBeNull();
    expect(allText(screen)).not.toMatch(/undefined|NaN/);
  });

  it("shows a real zero fill rate as 0.0%, not unknown", async () => {
    const { screen } = await mount(withFills(journal({ fill_rate: 0 }), null, 0));
    expect(screen.getByTestId("drift-fill_rate").props.children).toBe("0.0%");
    expect(symbolText(screen, "fill-rate")).toBe(`${en.drift.fillRate}: 0.0%`);
    expect(symbolText(screen, "shortfall")).toBe(`${en.drift.shortfall}: ${en.drift.stateUnknown}`);
  });

  it("shows a null metric as unknown with its own reason while the state is read", async () => {
    const { screen } = await mount(
      withFills(
        journal({
          implementation_shortfall_bps: null,
          fee_delta: null,
          tracking_error_bps: null,
          reasons: {
            implementation_shortfall_bps: "no filled order whose fills were read",
            fill_rate: null,
            fee_delta: "fee delta unknown for 1 filled orders (no price for BNB)",
            tracking_error_bps: "fewer than 2 decision bars with filled orders",
          },
        })
      )
    );
    expect(screen.getByTestId("drift-implementation_shortfall_bps").props.children).toBe(
      "unknown: no filled order whose fills were read"
    );
    expect(screen.getByTestId("drift-fee_delta").props.children).toBe(
      "unknown: fee delta unknown for 1 filled orders (no price for BNB)"
    );
    expect(screen.getByTestId("drift-tracking_error_bps").props.children).toBe(
      "unknown: fewer than 2 decision bars with filled orders"
    );
    expect(screen.getByTestId("drift-fill_rate").props.children).toBe("75.0%");
  });

  it("shows the stale state, its reason and the next command as selectable text only", async () => {
    const next = "vth connectors fills fake:main --since 5";
    const reason = "fills read through 2024-01-11T00:59:00Z, less than 60 s after the newest order";
    const { run, screen } = await mount(
      withFills(
        journal({
          state: "stale",
          reason,
          fill_rate: null,
          reasons: {
            implementation_shortfall_bps: null,
            fill_rate: "1 sent orders not read (not settled)",
            fee_delta: null,
            tracking_error_bps: null,
          },
          next,
        })
      )
    );
    expect(screen.getByTestId("drift-fill-state")).toHaveTextContent(en.drift.fillStateStale);
    expect(screen.getByTestId("drift-fill-reason").props.children).toBe(reason);
    const command = screen.getByTestId("drift-next");
    expect(command.props.children).toBe(next);
    expect(command.props.selectable).toBe(true);
    expect(command.props.onPress).toBeUndefined();
    expect(screen.getByTestId("drift-fill_rate").props.children).toBe("unknown: 1 sent orders not read (not settled)");
    expect(run).toHaveBeenCalledTimes(2);
  });

  it("shows no next command and an unknown read_through when the report has neither", async () => {
    const { screen } = await mount(
      withFills(journal({ state: "stale", reason: "the fill state has no read_through", read_through: null, next: null }))
    );
    expect(screen.getByTestId("drift-read-through").props.children).toBe(en.drift.stateUnknown);
    expect(screen.queryByTestId("drift-next")).toBeNull();
  });

  it("reads an older server's report (six fill keys, no symbol fill keys) without undefined or NaN", async () => {
    const { screen } = await mount(report());
    expect(allText(screen)).not.toMatch(/undefined|NaN/);
    expect(screen.getByTestId("drift-fill_rate").props.children).toBe(NOT_STORED);
    expect(symbolText(screen, "fill-rate")).toBe(`${en.drift.fillRate}: ${en.drift.stateUnknown}`);
  });

  it("names each symbol value on screen and lets a screen reader say the value, null as unknown", async () => {
    const data = report({
      symbols: [
        {
          symbol: "BTCUSDT", orders: 1, sent: 1, measured: 1, mean_bps: 100, weighted_bps: 100, worst_bps: 100,
          latency_median_ms: 40, alert: true, shortfall_bps: 10, fill_rate: 0.5,
        },
        {
          symbol: "ETHUSDT", orders: 1, sent: 1, measured: 0, mean_bps: null, weighted_bps: null, worst_bps: null,
          latency_median_ms: 90, alert: null, shortfall_bps: null, fill_rate: null,
        },
      ],
    });
    const { screen } = await mount(data);
    expect(symbolText(screen, "shortfall")).toBe("Implementation shortfall: +10.00 bps");
    expect(symbolText(screen, "fill-rate")).toBe("Fill rate: 50.0%");
    expect(symbolText(screen, "shortfall", "ETHUSDT")).toBe("Implementation shortfall: unknown");
    expect(symbolText(screen, "fill-rate", "ETHUSDT")).toBe("Fill rate: unknown");
    for (const kind of ["shortfall", "fill-rate"] as const) {
      for (const symbol of ["BTCUSDT", "ETHUSDT"]) {
        const node = screen.getByTestId(`drift-symbol-${kind}-${symbol}`);
        expect(node.props.accessibilityLabel).toBeUndefined();
        expect(node).toHaveAccessibleName(node.props.children as string);
      }
    }
    expect(screen.queryByText(/unknown unknown/)).toBeNull();
  });

  it("formats bps with the unit, a fraction as percent and an unreadable time as received", () => {
    expect(formatBpsUnit(-0.5)).toBe("-0.50 bps");
    expect(formatBpsUnit(2, false)).toBe("2.00 bps");
    expect(formatRate(1)).toBe("100.0%");
    expect(formatLocalTime("not a time")).toBe("not a time");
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
    expect(vi.drift.fillRate).toBe("Fill rate");
    expect(vi.drift.shortfall).toBe("Implementation shortfall");
    expect(vi.drift.fillStateStale).toBe("stale");
    expect(vi.drift.unknownWhy("x")).toBe(en.drift.unknownWhy("x"));
  });
});
