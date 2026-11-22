import React from "react";
import { render, fireEvent, waitFor } from "@testing-library/react-native";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { ConnectionProvider } from "../../../connection/provider";
import { connectionStore } from "../../../connection/store";
import * as httpApi from "../../../api/http";
import type { Transport } from "../../../api/transport";
import { AlphasScreen } from "../AlphasScreen";
import { AlphaDetailScreen } from "../AlphaDetailScreen";
import { useRouter, useLocalSearchParams } from "expo-router";
import * as Clipboard from "expo-clipboard";

jest.mock("../../../connection/store");
jest.mock("expo-clipboard", () => ({
  setStringAsync: jest.fn().mockResolvedValue(true),
}));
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

describe("Alphas Features (Spec 30 Section 6.10.6)", () => {
  const mockRouter = {
    push: jest.fn(),
    replace: jest.fn(),
    back: jest.fn(),
  };

  const sampleLibraryRow = {
    name: "mom_demo",
    description: "Buy what rose, if the trend is up",
    file: "mom_demo.py",
    source_hash: "96786eea6d99ed9c",
    modified: "2026-11-22T04:59:14Z",
    error: null,
    data: null,
    params: [{ name: "lookback", type: "int", default: 20, choices: null }],
    runs: 5,
    succeeded: 4,
    last_run: null,
    metrics_run: "r_1",
    metrics: { total_return: -0.3169, sharpe_ratio: -2.75 },
    best_sharpe: -2.75,
    profiles: ["binance_spot"],
    datasets: ["sample_panel"],
  };

  const sampleErrorAlpha = {
    name: "broken_alpha",
    description: "Has import error",
    file: "broken.py",
    source_hash: null,
    modified: null,
    error: "ModuleNotFoundError: No module named 'scipy'",
    data: null,
    params: [],
    runs: 0,
    succeeded: 0,
    last_run: null,
    metrics_run: null,
    metrics: null,
    best_sharpe: null,
    profiles: [],
    datasets: [],
  };

  const sampleAlphaShow = {
    name: "mom_demo",
    description: "Buy what rose, if the trend is up",
    file: "/home/user/vt/alphas/mom_demo.py",
    source_hash: "96786eea6d99ed9c",
    data: null,
    params: [
      { name: "lookback", type: "int", default: 20, choices: null },
      { name: "trend_span", type: "int", default: 50, choices: null },
    ],
    path: "/home/user/vt/alphas/mom_demo.py",
    etag: "96786eea6d99ed9c",
  };

  const sampleAlphaSource = {
    name: "mom_demo",
    source: '"""mom_demo: time-series momentum."""\nfrom vector_trading import *',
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

  describe("AlphasScreen", () => {
    it("renders list with name, description, runs, Sharpe, total return", async () => {
      mockTransport.run.mockResolvedValueOnce({
        ok: true,
        schema: "vt.alphas.library.v1",
        data: { items: [sampleLibraryRow, sampleErrorAlpha] },
      });
      jest.spyOn(httpApi, "createHttpTransport").mockReturnValue(mockTransport);

      const screen = await renderWithProviders(<AlphasScreen />);

      await waitFor(() => {
        expect(screen.getByText("mom_demo")).toBeTruthy();
        expect(screen.getByText("Buy what rose, if the trend is up")).toBeTruthy();
        expect(screen.getByText("Runs: 5 (4 ok)")).toBeTruthy();
        expect(screen.getByText(/Return: -31.69%/)).toBeTruthy();
      });

      // Import error badge and text
      expect(screen.getByText("Import error")).toBeTruthy();
      expect(screen.getByText(/ModuleNotFoundError/)).toBeTruthy();

      // Tap navigates to /alphas/mom_demo
      fireEvent.press(screen.getByTestId("alpha-item-mom_demo"));
      expect(mockRouter.push).toHaveBeenCalledWith("/alphas/mom_demo");
    });

    it("renders empty state when no alphas exist", async () => {
      mockTransport.run.mockResolvedValueOnce({
        ok: true,
        schema: "vt.alphas.library.v1",
        data: { items: [] },
      });
      jest.spyOn(httpApi, "createHttpTransport").mockReturnValue(mockTransport);

      const screen = await renderWithProviders(<AlphasScreen />);

      await waitFor(() => {
        expect(screen.getByText("No alphas in this home.")).toBeTruthy();
      });
    });
  });

  describe("AlphaDetailScreen", () => {
    it("shows file name only (last component) and read-only monospace source with copy", async () => {
      (useLocalSearchParams as jest.Mock).mockReturnValue({ name: "mom_demo" });

      mockTransport.run
        .mockResolvedValueOnce({
          ok: true,
          schema: "vt.alphas.show.v1",
          data: sampleAlphaShow,
        })
        .mockResolvedValueOnce({
          ok: true,
          schema: "vt.alphas.source.v1",
          data: sampleAlphaSource,
        });
      jest.spyOn(httpApi, "createHttpTransport").mockReturnValue(mockTransport);

      const screen = await renderWithProviders(<AlphaDetailScreen />);

      await waitFor(() => {
        expect(screen.getByText("mom_demo")).toBeTruthy();
        // File name must be the last path component ONLY, never the full path!
        expect(screen.getByTestId("alpha-filename").props.children).toBe("mom_demo.py");
        expect(screen.queryByText("/home/user/vt/alphas/mom_demo.py")).toBeNull();
        expect(screen.getByTestId("alpha-source-text")).toBeTruthy();
      });

      // Copy source code
      fireEvent.press(screen.getByTestId("btn-copy-source"));
      expect(Clipboard.setStringAsync).toHaveBeenCalledWith(sampleAlphaSource.source);

      // Runs of this alpha button
      fireEvent.press(screen.getByTestId("btn-runs-of-alpha"));
      expect(mockRouter.push).toHaveBeenCalledWith({
        pathname: "/(tabs)/runs",
        params: { alpha: "mom_demo" },
      });
    });
  });
});
