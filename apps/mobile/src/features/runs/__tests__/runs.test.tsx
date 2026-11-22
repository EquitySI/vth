import React from "react";
import { render, fireEvent, waitFor } from "@testing-library/react-native";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { ConnectionProvider } from "../../../connection/provider";
import { connectionStore } from "../../../connection/store";
import * as httpApi from "../../../api/http";
import type { Transport } from "../../../api/transport";
import { LatestRunsCard } from "../LatestRunsCard";
import { RunsScreen } from "../RunsScreen";
import { RunDetailScreen } from "../RunDetailScreen";
import { CompareScreen } from "../CompareScreen";
import { useRouter, useLocalSearchParams } from "expo-router";

jest.mock("../../../connection/store");
jest.mock("expo-router", () => {
  const ReactModule = jest.requireActual<typeof import("react")>("react");
  return {
    useRouter: jest.fn(),
    useLocalSearchParams: jest.fn(),
    useFocusEffect: (cb: any) => {
      ReactModule.useEffect(() => {
        return cb();
      }, [cb]);
    },
  };
});

describe("Runs Features (Spec 30 Section 6.10.2 - 6.10.5)", () => {
  const mockRouter = {
    push: jest.fn(),
    replace: jest.fn(),
    back: jest.fn(),
  };

  const sampleRunBacktest = {
    id: "r_67341871",
    kind: "backtest" as const,
    alpha: "mom_demo",
    source_hash: "96786eea6d99ed9c",
    dataset: "sample_panel",
    profile: "binance_spot",
    state: "succeeded" as const,
    created: "2026-11-22T04:59:14Z",
    duration_ms: 160,
    error: null,
    dataset_fingerprint: "0c632e6881ecf70c",
    request: { alpha: "mom_demo" },
    metrics: {
      total_return: -0.3169315,
      cagr: -0.890279,
      sharpe_ratio: -2.7496,
      max_drawdown: -0.33181,
      trades: 2094,
    },
    diagnostics: null,
    events: [],
  };

  const sampleRunOpt = {
    id: "o_9999",
    kind: "optimization" as const,
    alpha: "mom_demo",
    source_hash: "96786eea6d99ed9c",
    dataset: "sample_panel",
    profile: "binance_spot",
    state: "succeeded" as const,
    created: "2026-11-22T04:59:14Z",
    duration_ms: 500,
    error: null,
    dataset_fingerprint: "0c632e6881ecf70c",
    request: {},
    metrics: {
      objective: "sharpe_ratio",
      combinations: 6,
      best_train: 0.2985,
      best_test: -7.468,
      rank_correlation: 0.5,
      warning: "high overfit",
    },
    diagnostics: null,
    events: [],
  };

  const sampleEquityData = {
    datetime: ["2024-01-01T01:00:00Z", "2024-03-03T12:00:00Z"],
    cash: [10000.0, 13.51],
    positions_value: [-0.0, 6817.17],
    equity: [10000.0, 6830.68],
    drawdown: [0.0, -0.3449],
  };

  const sampleTradesPage1 = {
    total: 2094,
    page: 1,
    page_size: 50,
    columns: ["datetime", "symbol", "side", "qty", "price", "value", "fee", "pnl", "reason"],
    rows: [
      ["2024-01-03T03:00:00Z", "ETHUSDT", "BUY", 13.97, 238.61, 3335.0, 3.33, null, "REBALANCE"],
    ],
  };

  const sampleStepsPage = {
    total: 6,
    page: 1,
    page_size: 25,
    objective: "sharpe_ratio",
    steps: [
      {
        index: 5,
        params: { lookback: 30 },
        train: 0.2985,
        train_metrics: {},
        test: -7.468,
        test_metrics: {},
        trades: 1374,
        eligible: true,
        rank: 1,
      },
    ],
  };

  let mockTransport: jest.Mocked<Transport>;

  beforeEach(() => {
    jest.clearAllMocks();
    (useRouter as jest.Mock).mockReturnValue(mockRouter);
    (useLocalSearchParams as jest.Mock).mockReturnValue({});

    mockTransport = {
      run: jest.fn(),
      stream: jest.fn(),
    };

    (connectionStore.load as jest.Mock).mockResolvedValue({
      scheme: "http",
      host: "127.0.0.1",
      port: 8765,
      token: "tok_123",
      deviceId: "dev_1",
      deviceName: "Phone",
      serverName: "test-server",
      serverVersion: "0.1.0",
      homeLabel: "test",
      pairedAt: "2026-11-22T00:00:00Z",
    });
  });

  const renderWithProviders = async (component: React.ReactElement) => {
    return await render(
      <ThemeProvider>
        <ConnectionProvider>{component}</ConnectionProvider>
      </ThemeProvider>
    );
  };

  describe("LatestRunsCard", () => {
    it("renders loading, data, and navigates on tap", async () => {
      mockTransport.run.mockImplementation(async (args) => {
        if (args[0] === "runs" && args[1] === "list") {
          return {
            ok: true,
            schema: "vt.runs.list.v1",
            data: {
              total: 1,
              page: 1,
              page_size: 5,
              items: [sampleRunBacktest],
            },
          };
        }
        return { ok: true, schema: "vt.ok.v1", data: {} };
      });
      jest.spyOn(httpApi, "createHttpTransport").mockReturnValue(mockTransport);

      const screen = await renderWithProviders(<LatestRunsCard />);

      await waitFor(() => {
        expect(screen.getByText("mom_demo")).toBeTruthy();
        expect(screen.getByText(/r_67341871/)).toBeTruthy();
      });

      fireEvent.press(screen.getByTestId("latest-run-item-r_67341871"));
      expect(mockRouter.push).toHaveBeenCalledWith("/(tabs)/runs/r_67341871");
    });

    it("renders empty state when no runs exist", async () => {
      mockTransport.run.mockImplementation(async (args) => {
        if (args[0] === "runs" && args[1] === "list") {
          return { ok: true, schema: "vt.runs.list.v1", data: { total: 0, page: 1, page_size: 5, items: [] } };
        }
        return { ok: true, schema: "vt.ok.v1", data: {} };
      });
      jest.spyOn(httpApi, "createHttpTransport").mockReturnValue(mockTransport);

      const screen = await renderWithProviders(<LatestRunsCard />);

      await waitFor(() => {
        expect(screen.getByText("No runs yet. Run a backtest on the PC.")).toBeTruthy();
      });
    });

    it("renders error state when transport fails", async () => {
      mockTransport.run.mockRejectedValue(new Error("Connection lost"));
      jest.spyOn(httpApi, "createHttpTransport").mockReturnValue(mockTransport);

      const screen = await renderWithProviders(<LatestRunsCard />);

      await waitFor(() => {
        expect(screen.getByText("Connection lost")).toBeTruthy();
      });
    });
  });

  describe("RunsScreen", () => {
    it("renders runs list and filters with exact argv", async () => {
      mockTransport.run.mockImplementation(async (args) => {
        if (args[0] === "alphas" && args[1] === "list") {
          return {
            ok: true,
            schema: "vt.alphas.list.v1",
            data: { items: [{ name: "mom_demo" }] },
          };
        }
        if (args[0] === "runs" && args[1] === "list") {
          return {
            ok: true,
            schema: "vt.runs.list.v1",
            data: {
              total: 30,
              page: 1,
              page_size: 20,
              items: [sampleRunBacktest],
            },
          };
        }
        return { ok: true, schema: "vt.ok.v1", data: {} };
      });
      jest.spyOn(httpApi, "createHttpTransport").mockReturnValue(mockTransport);

      const screen = await renderWithProviders(<RunsScreen />);

      await waitFor(() => {
        expect(screen.getByTestId("run-item-r_67341871")).toBeTruthy();
      });

      // Filter state: click succeeded
      fireEvent.press(screen.getByTestId("filter-state-succeeded"));

      await waitFor(() => {
        expect(mockTransport.run).toHaveBeenCalledWith(
          expect.arrayContaining(["runs", "list", "--page", "1", "--page-size", "20", "--state", "succeeded"])
        );
      });
    });

    it("supports long press for selecting 2 runs and opening Compare", async () => {
      const run2 = { ...sampleRunBacktest, id: "r_2222" };
      mockTransport.run.mockImplementation(async (args) => {
        if (args[0] === "alphas") {
          return { ok: true, schema: "vt.alphas.list.v1", data: { items: [] } };
        }
        if (args[0] === "runs" && args[1] === "list") {
          return {
            ok: true,
            schema: "vt.runs.list.v1",
            data: { total: 2, page: 1, page_size: 20, items: [sampleRunBacktest, run2] },
          };
        }
        return { ok: true, schema: "vt.ok.v1", data: {} };
      });
      jest.spyOn(httpApi, "createHttpTransport").mockReturnValue(mockTransport);

      const screen = await renderWithProviders(<RunsScreen />);

      await waitFor(() => {
        expect(screen.getByTestId("run-item-r_67341871")).toBeTruthy();
        expect(screen.getByTestId("run-item-r_2222")).toBeTruthy();
      });

      // Long press run 1
      fireEvent(screen.getByTestId("run-item-r_67341871"), "longPress");

      await waitFor(() => {
        expect(screen.getByText(/Select 1 more run/)).toBeTruthy();
      });

      // Tap run 2
      fireEvent.press(screen.getByTestId("run-item-r_2222"));

      await waitFor(() => {
        expect(screen.getByTestId("btn-compare-now")).toBeTruthy();
      });

      fireEvent.press(screen.getByTestId("btn-compare-now"));
      expect(mockRouter.push).toHaveBeenCalledWith({
        pathname: "/(tabs)/runs/compare",
        params: { id1: "r_67341871", id2: "r_2222" },
      });
    });
  });

  describe("RunDetailScreen", () => {
    it("backtest shows metrics, chart, trades and loads page 2 of trades", async () => {
      (useLocalSearchParams as jest.Mock).mockReturnValue({ id: "r_67341871" });

      mockTransport.run.mockImplementation(async (args) => {
        if (args[0] === "runs" && args[1] === "show") {
          return {
            ok: true,
            schema: "vt.runs.show.v1",
            data: { run: sampleRunBacktest },
          };
        }
        if (args[0] === "runs" && args[1] === "series") {
          const whatIdx = args.indexOf("--what");
          const what = whatIdx >= 0 ? args[whatIdx + 1] : "";
          if (what === "equity") {
            return {
              ok: true,
              schema: "vt.runs.series.v1",
              data: sampleEquityData,
            };
          }
          if (what === "trades") {
            const pageIdx = args.indexOf("--page");
            const p = pageIdx >= 0 ? parseInt(args[pageIdx + 1], 10) : 1;
            return {
              ok: true,
              schema: "vt.runs.series.v1",
              data: { ...sampleTradesPage1, page: p },
            };
          }
        }
        return { ok: true, schema: "vt.ok.v1", data: {} };
      });
      jest.spyOn(httpApi, "createHttpTransport").mockReturnValue(mockTransport);

      const screen = await renderWithProviders(<RunDetailScreen />);

      await waitFor(() => {
        expect(screen.getByText("mom_demo")).toBeTruthy();
        expect(screen.getByTestId("backtest-equity-chart")).toBeTruthy();
        expect(screen.getByText("Trades (2094)")).toBeTruthy();
        expect(screen.getByTestId("metric-total_return")).toBeTruthy();
      });

      fireEvent.press(screen.getByTestId("btn-trades-next"));

      await waitFor(() => {
        expect(mockTransport.run).toHaveBeenCalledWith([
          "runs", "series", "--what", "trades", "--page", "2", "--page-size", "50", "--", "r_67341871"
        ]);
      });
    });

    it("optimization shows steps table, no chart, and NEVER calls runs series", async () => {
      (useLocalSearchParams as jest.Mock).mockReturnValue({ id: "o_9999" });

      mockTransport.run.mockImplementation(async (args) => {
        if (args[0] === "runs" && args[1] === "show") {
          return {
            ok: true,
            schema: "vt.runs.show.v1",
            data: { run: sampleRunOpt },
          };
        }
        if (args[0] === "runs" && args[1] === "steps") {
          return {
            ok: true,
            schema: "vt.runs.steps.v1",
            data: sampleStepsPage,
          };
        }
        return { ok: true, schema: "vt.ok.v1", data: {} };
      });
      jest.spyOn(httpApi, "createHttpTransport").mockReturnValue(mockTransport);

      const screen = await renderWithProviders(<RunDetailScreen />);

      await waitFor(() => {
        expect(screen.getByText("Optimization Steps (6)")).toBeTruthy();
        expect(screen.getByText("Warning: high overfit")).toBeTruthy();
      });

      // Verify runs series was NEVER called
      const calls = mockTransport.run.mock.calls.map((c) => c[0]);
      const seriesCalls = calls.filter((c) => c[0] === "runs" && c[1] === "series");
      expect(seriesCalls.length).toBe(0);
      expect(screen.queryByTestId("backtest-equity-chart")).toBeNull();
    });

    it("failed run shows its error text", async () => {
      (useLocalSearchParams as jest.Mock).mockReturnValue({ id: "r_fail" });
      const failedRun = {
        ...sampleRunBacktest,
        id: "r_fail",
        state: "failed" as const,
        error: "Panel index mismatch: symbol SOLUSDT has missing bars",
      };

      mockTransport.run.mockImplementation(async (args) => {
        if (args[0] === "runs" && args[1] === "show") {
          return {
            ok: true,
            schema: "vt.runs.show.v1",
            data: { run: failedRun },
          };
        }
        return { ok: true, schema: "vt.ok.v1", data: {} };
      });
      jest.spyOn(httpApi, "createHttpTransport").mockReturnValue(mockTransport);

      const screen = await renderWithProviders(<RunDetailScreen />);

      await waitFor(() => {
        expect(screen.getByTestId("run-error-banner")).toBeTruthy();
        expect(screen.getByText(/Panel index mismatch/)).toBeTruthy();
      });
    });
  });

  describe("CompareScreen", () => {
    it("renders dual curves on chart and metrics table with one col per run", async () => {
      (useLocalSearchParams as jest.Mock).mockReturnValue({ id1: "r_1", id2: "r_2" });

      mockTransport.run.mockImplementation(async (args) => {
        if (args[0] === "runs" && args[1] === "compare") {
          return {
            ok: true,
            schema: "vt.runs.compare.v1",
            data: {
              equity: {
                datetime: ["2024-01-01T01:00:00Z", "2024-03-03T12:00:00Z"],
                r_1: [10000.0, 6830.68],
                r_2: [10000.0, 9297.78],
              },
              metrics: {
                r_1: { total_return: -0.3169, sharpe_ratio: -2.7496 },
                r_2: { total_return: -0.0702, sharpe_ratio: -1.6162 },
              },
            },
          };
        }
        return { ok: true, schema: "vt.ok.v1", data: {} };
      });
      jest.spyOn(httpApi, "createHttpTransport").mockReturnValue(mockTransport);

      const screen = await renderWithProviders(<CompareScreen />);

      await waitFor(() => {
        expect(screen.getByTestId("compare-chart")).toBeTruthy();
        expect(screen.getByTestId("metric-r_1-total_return")).toBeTruthy();
        expect(screen.getByTestId("metric-r_2-total_return")).toBeTruthy();
      });
    });
  });
});
