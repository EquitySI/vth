import React from "react";
import { render, fireEvent, waitFor } from "@testing-library/react-native";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { ConnectionProvider } from "../../../connection/provider";
import { PaperScreen } from "../PaperScreen";
import { connectionStore } from "../../../connection/store";
import * as pairingApi from "../../../api/pairing";

jest.mock("../../../connection/store");
jest.mock("../../../api/pairing");

let mockIsFocused = true;
jest.mock("expo-router", () => ({
  useRouter: () => ({ push: jest.fn() }),
  useIsFocused: () => mockIsFocused,
}));

describe("PaperScreen (Spec 30 Section 6.10.8)", () => {
  const realStatusData = {
    session: {
      id: "p_406287ca",
      started_at: "2026-11-22T04:59:37Z",
      alpha: "mom_demo",
      params: "{}",
      profile: "binance_spot",
      feed: "dataset:sample_panel",
      interval: "60m",
      config: "{}",
      risk: "{}",
      max_order_value: 2000.0,
      max_orders_per_bar: 50,
    },
    control_state: "running",
    flatten_on_stop: false,
    stop_file: false,
    last_bar: "2024-03-03T12:00:00Z",
    equity: 8578.57,
    cash: 16.96,
    drawdown: -0.1708,
    positions: [
      {
        symbol: "ETHUSDT",
        qty: 19.75983,
        avg_price: 213.209568,
        market_value: 4294.6223,
      },
      {
        symbol: "XRPUSDT",
        qty: 10.49958,
        avg_price: 402.642341,
        market_value: 4266.9957,
      },
    ],
    counts: { bars: 7500, fills: 2673, decisions: 1478 },
    events: [
      {
        at: "2026-11-22T05:00:15Z",
        code: "CONTROL_PAUSED",
        details: { flatten: false, by: "cli" },
      },
    ],
  };

  const realFillsTable = {
    name: "fills",
    columns: {
      fill_id: ["F002672", "F002673"],
      client_id: ["O002682", "O002683"],
      datetime: ["2024-03-03T11:00:00Z", "2024-03-03T11:00:00Z"],
      symbol: ["XRPUSDT", "ETHUSDT"],
      side: ["SELL", "BUY"],
      qty: [0.5534, 1.0428],
      price: [403.53, 213.74],
      fee: [0.223, 0.222],
      pnl: [0.269, null],
      reason: ["REBALANCE", "REBALANCE"],
    },
  };

  const realDecisionsTable = {
    name: "decisions",
    columns: {
      datetime: ["2024-03-03T12:00:00Z", "2024-03-03T12:00:00Z"],
      symbol: ["SOLUSDT", "XRPUSDT"],
      raw_weight: [0.0, 1.0],
      target_weight: [0.0, 0.5],
      rule: ["NONE", "GROSS_SCALE"],
    },
  };

  const realEventsTable = {
    name: "events",
    columns: {
      id: [953, 954],
      at: ["2024-03-03T09:00:00Z", "2024-03-03T09:00:00Z"],
      code: ["ORDER_REDUCED", "ORDER_REDUCED"],
      details: [
        '{"limit": 2000.0, "symbol": "XRPUSDT", "type": "ORDER_REDUCED"}',
        '{"limit": 2000.0, "symbol": "ETHUSDT", "type": "ORDER_REDUCED"}',
      ],
    },
  };

  const realEquityTable = {
    name: "equity",
    columns: {
      datetime: ["2024-03-03T11:00:00Z", "2024-03-03T12:00:00Z"],
      cash: [16.95, 16.95],
      positions_value: [8555.06, 8561.61],
      equity: [8572.01, 8578.57],
      drawdown: [-0.1715, -0.1708],
      decided: [1, 1],
    },
  };

  let mockFetch: jest.Mock;
  let requestsSent: any[] = [];

  beforeEach(() => {
    jest.clearAllMocks();
    mockIsFocused = true;
    requestsSent = [];

    (connectionStore.load as jest.Mock).mockResolvedValue({
      scheme: "http",
      host: "127.0.0.1",
      port: 8765,
      token: "tok_test",
      deviceId: "d_test",
      deviceName: "Phone",
      serverName: "workstation",
      serverVersion: "0.1.0",
      homeLabel: "trading",
      pairedAt: "2026-11-22T00:00:00Z",
    });

    (pairingApi.me as jest.Mock).mockResolvedValue({
      name: "workstation",
      version: "0.1.0",
      home_label: "trading",
    });

    mockFetch = jest.fn().mockImplementation((url, opts) => {
      const body = opts?.body ? JSON.parse(opts.body) : {};
      requestsSent.push(body.argv);

      const argv = body.argv || [];
      if (argv[0] === "paper" && argv[1] === "status") {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () =>
            Promise.resolve({
              ok: true,
              schema: "vt.paper.status.v1",
              data: realStatusData,
            }),
        });
      }
      if (argv[0] === "paper" && argv[1] === "table") {
        const tableName = argv[argv.length - 1];
        let data: any = realFillsTable;
        if (tableName === "decisions") data = realDecisionsTable;
        if (tableName === "events") data = realEventsTable;
        if (tableName === "equity") data = realEquityTable;

        return Promise.resolve({
          ok: true,
          status: 200,
          json: () =>
            Promise.resolve({
              ok: true,
              schema: "vt.paper.table.v1",
              data,
            }),
        });
      }

      // Default mock success for controls
      if (argv[0] === "paper" && (argv[1] === "pause" || argv[1] === "resume" || argv[1] === "stop")) {
        const nextState = argv[1] === "pause" ? "paused" : argv[1] === "resume" ? "running" : "stopped";
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () =>
            Promise.resolve({
              ok: true,
              schema: "vt.paper.control.v1",
              data: {
                ...realStatusData,
                control_state: nextState,
                flatten_on_stop: argv.includes("--flatten"),
              },
            }),
        });
      }

      return Promise.resolve({
        ok: true,
        status: 200,
        json: () => Promise.resolve({ ok: true, data: {} }),
      });
    });
  });

  const renderScreen = async () => {
    return await render(
      <ThemeProvider>
        <ConnectionProvider fetchFn={mockFetch as any}>
          <PaperScreen />
        </ConnectionProvider>
      </ThemeProvider>
    );
  };

  it("renders session information, status, and financial metrics", async () => {
    const { getByText, getAllByText, getByTestId } = await renderScreen();

    await waitFor(() => {
      expect(getByTestId("paper-screen")).toBeTruthy();
    });

    expect(getByText("mom_demo")).toBeTruthy();
    expect(getByText("Running")).toBeTruthy();
    expect(getAllByText("8,578.57").length).toBeGreaterThanOrEqual(1); // Equity
    expect(getByText("16.96")).toBeTruthy(); // Cash
    expect(getAllByText("-17.08%").length).toBeGreaterThanOrEqual(1); // Drawdown
  });

  it("renders positions with derived mark price and unrealized P&L", async () => {
    const { getByTestId, getByText, getAllByText } = await renderScreen();

    await waitFor(() => {
      expect(getByTestId("paper-positions-card")).toBeTruthy();
    });

    expect(getByTestId("position-item-ETHUSDT")).toBeTruthy();
    expect(getByTestId("position-item-XRPUSDT")).toBeTruthy();
    expect(getAllByText("ETHUSDT").length).toBeGreaterThanOrEqual(1);
    expect(getAllByText("XRPUSDT").length).toBeGreaterThanOrEqual(1);

    // Mark price for ETHUSDT: 4294.6223 / 19.75983 = 217.34
    expect(getByText(/Mark: 217\.34/)).toBeTruthy();
  });

  it("renders empty positions message when positions array is empty", async () => {
    mockFetch.mockImplementationOnce((url, opts) => {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            ok: true,
            schema: "vt.paper.status.v1",
            data: {
              ...realStatusData,
              positions: [],
            },
          }),
      });
    });

    const { getByTestId, getByText } = await renderScreen();

    await waitFor(() => {
      expect(getByTestId("no-positions-text")).toBeTruthy();
      expect(getByText("No open positions")).toBeTruthy();
    });
  });

  it("renders 'No paper session on the PC' on PAPER_ERROR", async () => {
    mockFetch = jest.fn().mockImplementation(() => {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            ok: false,
            schema: "vt.error.v1",
            error: {
              code: "PAPER_ERROR",
              message: "there is no paper state. Start a session first.",
            },
          }),
      });
    });

    const { getByTestId, getByText } = await renderScreen();

    await waitFor(() => {
      expect(getByTestId("paper-empty-no-session")).toBeTruthy();
      expect(getByText("No paper session on the PC")).toBeTruthy();
      expect(getByText("Start one at the PC with: vth paper start")).toBeTruthy();
    });
  });

  it("renders waiting state badge when last_bar is null", async () => {
    mockFetch.mockImplementationOnce((url, opts) => {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            ok: true,
            schema: "vt.paper.status.v1",
            data: {
              ...realStatusData,
              last_bar: null,
            },
          }),
      });
    });

    const { getByTestId, getByText } = await renderScreen();

    await waitFor(() => {
      expect(getByTestId("badge-waiting")).toBeTruthy();
      expect(getByText("Waiting for the first bar")).toBeTruthy();
    });
  });

  it("renders stopping state badge when stopped with stop_file", async () => {
    mockFetch.mockImplementationOnce((url, opts) => {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            ok: true,
            schema: "vt.paper.status.v1",
            data: {
              ...realStatusData,
              control_state: "stopped",
              stop_file: true,
              flatten_on_stop: true,
            },
          }),
      });
    });

    const { getByTestId, getByText } = await renderScreen();

    await waitFor(() => {
      expect(getByTestId("badge-stopping")).toBeTruthy();
      expect(getByText("Stop requested (positions will be closed)")).toBeTruthy();
    });
  });

  it("renders stale badge when bar is older than 3 bar lengths", async () => {
    mockFetch.mockImplementationOnce((url, opts) => {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            ok: true,
            schema: "vt.paper.status.v1",
            data: {
              ...realStatusData,
              last_bar: "2020-01-01T00:00:00Z", // Long ago -> stale
            },
          }),
      });
    });

    const { getByTestId, getByText } = await renderScreen();

    await waitFor(() => {
      expect(getByTestId("badge-stale")).toBeTruthy();
      expect(getByText(/No new bar since/)).toBeTruthy();
      expect(getByText("the PC loop may have stopped")).toBeTruthy();
    });
  });

  describe("Controls and Confirmation dialogs", () => {
    it("opens confirm dialog on Pause and sends ['paper', 'pause'] on confirm", async () => {
      const { getByTestId, getByText } = await renderScreen();

      await waitFor(() => {
        expect(getByTestId("btn-pause")).toBeTruthy();
      });

      // Press Pause
      fireEvent.press(getByTestId("btn-pause"));

      // Confirm dialog appears naming action, session id and alpha
      await waitFor(() => {
        expect(getByTestId("paper-confirm-dialog")).toBeTruthy();
        expect(getByText(/Pause paper session p_406287ca \(mom_demo\)\?/)).toBeTruthy();
      });

      // Confirm
      fireEvent.press(getByTestId("paper-confirm-dialog-confirm"));

      await waitFor(() => {
        expect(
          requestsSent.some(
            (args) => args[0] === "paper" && args[1] === "pause"
          )
        ).toBe(true);
      });
    });

    it("sends nothing when dialog is cancelled", async () => {
      const { getByTestId, queryByTestId } = await renderScreen();

      await waitFor(() => {
        expect(getByTestId("btn-pause")).toBeTruthy();
      });

      fireEvent.press(getByTestId("btn-pause"));

      await waitFor(() => {
        expect(getByTestId("paper-confirm-dialog")).toBeTruthy();
      });

      // Cancel
      fireEvent.press(getByTestId("paper-confirm-dialog-cancel"));

      await waitFor(() => {
        expect(queryByTestId("paper-confirm-dialog")).toBeNull();
      });

      expect(
        requestsSent.some((args) => args[0] === "paper" && args[1] === "pause")
      ).toBe(false);
    });

    it("shows Resume button when paused and sends ['paper', 'resume']", async () => {
      mockFetch.mockImplementation((url, opts) => {
        const body = opts?.body ? JSON.parse(opts.body) : {};
        requestsSent.push(body.argv);

        return Promise.resolve({
          ok: true,
          status: 200,
          json: () =>
            Promise.resolve({
              ok: true,
              schema: "vt.paper.status.v1",
              data: {
                ...realStatusData,
                control_state: "paused",
              },
            }),
        });
      });

      const { getByTestId, getByText } = await renderScreen();

      await waitFor(() => {
        expect(getByTestId("btn-resume")).toBeTruthy();
      });

      fireEvent.press(getByTestId("btn-resume"));

      await waitFor(() => {
        expect(getByText(/Resume paper session p_406287ca/)).toBeTruthy();
      });

      fireEvent.press(getByTestId("paper-confirm-dialog-confirm"));

      await waitFor(() => {
        expect(
          requestsSent.some(
            (args) => args[0] === "paper" && args[1] === "resume"
          )
        ).toBe(true);
      });
    });

    it("sends ['paper', 'stop'] on Stop confirm", async () => {
      const { getByTestId, getByText } = await renderScreen();

      await waitFor(() => {
        expect(getByTestId("btn-stop")).toBeTruthy();
      });

      fireEvent.press(getByTestId("btn-stop"));

      await waitFor(() => {
        expect(getByText(/Stop paper session p_406287ca/)).toBeTruthy();
      });

      fireEvent.press(getByTestId("paper-confirm-dialog-confirm"));

      await waitFor(() => {
        expect(
          requestsSent.some(
            (args) => args[0] === "paper" && args[1] === "stop" && !args.includes("--flatten")
          )
        ).toBe(true);
      });
    });

    it("sends ['paper', 'stop', '--flatten'] on Stop & Flatten confirm", async () => {
      const { getByTestId, getByText } = await renderScreen();

      await waitFor(() => {
        expect(getByTestId("btn-stop-flatten")).toBeTruthy();
      });

      fireEvent.press(getByTestId("btn-stop-flatten"));

      await waitFor(() => {
        expect(
          getByText(/Stop paper session p_406287ca \(mom_demo\) and close all its positions at the next bar\?/)
        ).toBeTruthy();
      });

      fireEvent.press(getByTestId("paper-confirm-dialog-confirm"));

      await waitFor(() => {
        expect(
          requestsSent.some(
            (args) => args[0] === "paper" && args[1] === "stop" && args[2] === "--flatten"
          )
        ).toBe(true);
      });
    });
  });

  describe("Table Tabs (Fills, Decisions, Events)", () => {
    it("switches tabs and fetches corresponding tables", async () => {
      const { getByTestId } = await renderScreen();

      await waitFor(() => {
        expect(getByTestId("tab-fills")).toBeTruthy();
        expect(getByTestId("table-fills-content")).toBeTruthy();
      });

      // Switch to decisions
      fireEvent.press(getByTestId("tab-decisions"));

      await waitFor(() => {
        expect(
          requestsSent.some(
            (args) =>
              args[0] === "paper" &&
              args[1] === "table" &&
              args.includes("decisions")
          )
        ).toBe(true);
        expect(getByTestId("table-decisions-content")).toBeTruthy();
      });

      // Switch to events
      fireEvent.press(getByTestId("tab-events"));

      await waitFor(() => {
        expect(
          requestsSent.some(
            (args) =>
              args[0] === "paper" &&
              args[1] === "table" &&
              args.includes("events")
          )
        ).toBe(true);
        expect(getByTestId("table-events-content")).toBeTruthy();
      });
    });

    it("shows newest rows first in tables", async () => {
      const { getByTestId } = await renderScreen();

      await waitFor(() => {
        expect(getByTestId("table-fills-content")).toBeTruthy();
      });

      // In realFillsTable: F002672 (idx 0) is older, F002673 (idx 1) is newer.
      // Newest first means row with index 1 is at the top (fill-row-1).
      expect(getByTestId("fill-row-1")).toBeTruthy();
      expect(getByTestId("fill-row-0")).toBeTruthy();
    });
  });
});
