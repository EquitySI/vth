import React from "react";
import { render, fireEvent, waitFor } from "@testing-library/react-native";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { ConnectionProvider } from "../../../connection/provider";
import { connectionStore } from "../../../connection/store";
import * as httpApi from "../../../api/http";
import type { Transport } from "../../../api/transport";
import { DatasetsScreen } from "../DatasetsScreen";
import { DatasetDetailScreen } from "../DatasetDetailScreen";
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

describe("Datasets Features (Spec 30 Section 6.10.7)", () => {
  const mockRouter = {
    push: jest.fn(),
    replace: jest.fn(),
    back: jest.fn(),
  };

  const sampleDataset1 = {
    id: "sample_panel",
    file: "sample_panel.parquet",
    size_bytes: 293390,
    modified: "2026-11-22T04:59:09.381886+00:00",
    fingerprint: "0c632e6881ecf70c",
    rows: 7500,
    valid: true,
    problems: [],
    symbols: ["BNBUSDT", "BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"],
    interval: "60m",
    start: "2024-01-01T01:00:00Z",
    end: "2024-03-03T12:00:00Z",
    source: null,
    market: null,
    refreshable: false,
    live: false,
  };

  const sampleInvalidDataset = {
    id: "bad_panel",
    file: "bad.parquet",
    size_bytes: 1000,
    modified: "2026-11-22T00:00:00Z",
    fingerprint: "abc",
    rows: 10,
    valid: false,
    problems: ["Corrupted schema"],
    symbols: ["BTCUSDT"],
    interval: "1d",
    start: "2024-01-01T00:00:00Z",
    end: "2024-01-10T00:00:00Z",
    source: null,
    market: null,
    refreshable: false,
    live: false,
  };

  const sampleDatasetShow = {
    ...sampleDataset1,
    columns: [
      { name: "datetime", dtype: "Datetime(time_unit='us', time_zone='UTC')" },
      { name: "symbol", dtype: "String" },
      { name: "close", dtype: "Float64" },
    ],
    recipe: null,
  };

  const samplePreviewAll = {
    columns: ["datetime", "symbol", "close", "volume"],
    rows: [
      ["2024-01-01T01:00:00Z", "BTCUSDT", 144.02, 2971.48],
      ["2024-01-01T02:00:00Z", "BTCUSDT", 145.88, 2721.35],
    ],
    total: 7500,
  };

  const samplePreviewBtc = {
    columns: ["datetime", "symbol", "close", "volume"],
    rows: [
      ["2024-01-01T01:00:00Z", "BTCUSDT", 144.02, 2971.48],
    ],
    total: 1500,
  };

  const sampleStats = {
    dataset: "sample_panel",
    rows: 7500,
    columns: [
      {
        name: "close",
        dtype: "Float64",
        nulls: 0,
        mean: 272.2,
        std: 93.4,
        min: 113.21,
        max: 462.95,
      },
    ],
    per_symbol: [
      {
        symbol: "BTCUSDT",
        rows: 1500,
        start: "2024-01-01T01:00:00Z",
        end: "2024-03-03T12:00:00Z",
        first_close: 144.02,
        last_close: 145.88,
        min_close: 140.0,
        max_close: 150.0,
        mean_volume: 2500,
        avg_value_traded: 500000,
        zero_volume_bars: 0,
        volatility_per_bar: 0.01,
        max_drawdown: -0.15,
        gaps: 0,
        largest_gap_seconds: 3600,
        total_return: 0.12,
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

  describe("DatasetsScreen", () => {
    it("renders list with id, interval, symbol count, rows, and invalid badge", async () => {
      mockTransport.run.mockImplementation(async (args) => {
        if (args[0] === "data" && args[1] === "list") {
          return {
            ok: true,
            schema: "vt.data.list.v1",
            data: { items: [sampleDataset1, sampleInvalidDataset] },
          };
        }
        return { ok: true, schema: "vt.ok.v1", data: {} };
      });
      jest.spyOn(httpApi, "createHttpTransport").mockReturnValue(mockTransport);

      const screen = await renderWithProviders(<DatasetsScreen />);

      await waitFor(() => {
        expect(screen.getByText("sample_panel")).toBeTruthy();
        expect(screen.getByText(/60m • 5 symbols/)).toBeTruthy();
        expect(screen.getByText(/Rows: 7,500/)).toBeTruthy();
      });

      // Invalid badge on the bad dataset
      expect(screen.getByTestId("badge-invalid")).toBeTruthy();

      // Tap navigates to /datasets/sample_panel
      fireEvent.press(screen.getByTestId("dataset-item-sample_panel"));
      expect(mockRouter.push).toHaveBeenCalledWith("/datasets/sample_panel");
    });

    it("renders empty state when no datasets exist", async () => {
      mockTransport.run.mockImplementation(async (args) => {
        if (args[0] === "data" && args[1] === "list") {
          return {
            ok: true,
            schema: "vt.data.list.v1",
            data: { items: [] },
          };
        }
        return { ok: true, schema: "vt.ok.v1", data: {} };
      });
      jest.spyOn(httpApi, "createHttpTransport").mockReturnValue(mockTransport);

      const screen = await renderWithProviders(<DatasetsScreen />);

      await waitFor(() => {
        expect(screen.getByText("No datasets in this home.")).toBeTruthy();
      });
    });
  });

  describe("DatasetDetailScreen", () => {
    it("renders details, scrollable preview table, symbol filter re-sends preview, and stats", async () => {
      (useLocalSearchParams as jest.Mock).mockReturnValue({ id: "sample_panel" });

      mockTransport.run.mockImplementation(async (args) => {
        if (args[0] === "data" && args[1] === "show") {
          return {
            ok: true,
            schema: "vt.data.show.v1",
            data: sampleDatasetShow,
          };
        }
        if (args[0] === "data" && args[1] === "stats") {
          return {
            ok: true,
            schema: "vt.data.stats.v1",
            data: sampleStats,
          };
        }
        if (args[0] === "data" && args[1] === "preview") {
          const hasSymbol = args.includes("--symbol");
          return {
            ok: true,
            schema: "vt.data.preview.v1",
            data: hasSymbol ? samplePreviewBtc : samplePreviewAll,
          };
        }
        return { ok: true, schema: "vt.ok.v1", data: {} };
      });
      jest.spyOn(httpApi, "createHttpTransport").mockReturnValue(mockTransport);

      const screen = await renderWithProviders(<DatasetDetailScreen />);

      await waitFor(() => {
        expect(screen.getByText("sample_panel")).toBeTruthy();
        expect(screen.getByTestId("preview-table-scroll")).toBeTruthy();
        expect(screen.getByText("Column Statistics")).toBeTruthy();
        expect(screen.getByText("Per-Symbol Summary")).toBeTruthy();
      });

      // Choosing a symbol re-sends preview with --symbol
      fireEvent.press(screen.getByTestId("preview-symbol-BTCUSDT"));

      await waitFor(() => {
        expect(mockTransport.run).toHaveBeenCalledWith([
          "data",
          "preview",
          "--limit",
          "50",
          "--symbol",
          "BTCUSDT",
          "--",
          "sample_panel",
        ]);
      });
    });

    it("missing dataset shows error state with CLI message", async () => {
      (useLocalSearchParams as jest.Mock).mockReturnValue({ id: "non_existent" });

      mockTransport.run.mockImplementation(async (args) => {
        if (args[0] === "data" && args[1] === "show") {
          return {
            ok: false,
            schema: "vt.error.v1",
            error: {
              code: "DATA_ERROR",
              message: "dataset 'non_existent' does not exist",
            },
          };
        }
        return { ok: true, schema: "vt.ok.v1", data: {} };
      });
      jest.spyOn(httpApi, "createHttpTransport").mockReturnValue(mockTransport);

      const screen = await renderWithProviders(<DatasetDetailScreen />);

      await waitFor(() => {
        expect(screen.getByTestId("dataset-error-state")).toBeTruthy();
        expect(screen.getByText(/dataset 'non_existent' does not exist/)).toBeTruthy();
      });
    });
  });
});
