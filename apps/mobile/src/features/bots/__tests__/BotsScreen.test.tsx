import React from "react";
import { render, fireEvent, waitFor, cleanup } from "@testing-library/react-native";
import { BotsScreen } from "../BotsScreen";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import type { Transport } from "../../../api/transport";
import {
  mockBotsList,
  mockDepartmentsList,
  mockFatherBot,
} from "./fixtures";

const mockRouter = {
  push: jest.fn(),
  back: jest.fn(),
  setParams: jest.fn(),
};

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  useLocalSearchParams: () => ({}),
}));

const mockTransport: Transport = {
  run: jest.fn(),
  stream: jest.fn(),
};

jest.mock("../../../connection/provider", () => ({
  useConnection: () => ({
    transport: mockTransport,
    state: "connected",
    pairing: null,
    server: null,
    error: null,
    pair: jest.fn(),
    unpair: jest.fn(),
    retry: jest.fn(),
  }),
}));

async function renderWithTheme(component: React.ReactElement) {
  return await render(<ThemeProvider initialMode="light">{component}</ThemeProvider>);
}

describe("BotsScreen (Spec 31 Section 9.2)", () => {
  afterEach(() => {
    cleanup();
  });

  beforeEach(() => {
    jest.clearAllMocks();
    (mockTransport.run as jest.Mock).mockReset();
    mockRouter.push.mockReset();
  });

  it("shows loading indicator while fetching bots and departments", async () => {
    (mockTransport.run as jest.Mock).mockReturnValue(new Promise(() => {})); // Never resolves
    const { getByTestId } = await renderWithTheme(<BotsScreen />);
    expect(getByTestId("bots-loading")).toBeTruthy();
  });

  it("shows error state when transport fails", async () => {
    (mockTransport.run as jest.Mock).mockResolvedValueOnce({
      ok: false,
      error: { code: "SERVER_ERROR", message: "Failed to load bots" },
    });

    const { getByTestId, getByText } = await renderWithTheme(<BotsScreen />);
    await waitFor(() => {
      expect(getByTestId("bots-error-state")).toBeTruthy();
      expect(getByText("Failed to load bots")).toBeTruthy();
    });
  });

  it("renders Father card, departments, head badge, and unassigned section", async () => {
    (mockTransport.run as jest.Mock).mockImplementation((args: string[]) => {
      if (args[0] === "bots" && args[1] === "list") {
        return Promise.resolve({ ok: true, data: mockBotsList });
      }
      if (args[0] === "departments" && args[1] === "list") {
        return Promise.resolve({ ok: true, data: mockDepartmentsList });
      }
      return Promise.resolve({ ok: false, error: { message: "Unknown command" } });
    });

    const { getByTestId, getByText } = await renderWithTheme(<BotsScreen />);

    await waitFor(() => {
      // Chief of staff card
      expect(getByTestId("father-card")).toBeTruthy();
      expect(getByText("Manages every bot, department and schedule")).toBeTruthy();

      // Department headers
      expect(getByTestId("section-header-research")).toBeTruthy();
      expect(getByText("Research")).toBeTruthy();
      expect(getByText("Ideas and backtests.")).toBeTruthy();

      // Head bot
      expect(getByTestId("bot-row-analyst")).toBeTruthy();
      expect(getByTestId("head-badge-analyst")).toBeTruthy();
      expect(getByText("Analyst")).toBeTruthy();

      // Member bot
      expect(getByTestId("bot-row-scout")).toBeTruthy();
      expect(getByText("Scout")).toBeTruthy();

      // Unassigned section & disabled bot
      expect(getByTestId("section-header-no-department")).toBeTruthy();
      expect(getByTestId("bot-row-helper")).toBeTruthy();
      expect(getByTestId("disabled-badge-helper")).toBeTruthy();
    });
  });

  it("shows empty notice when only Father exists", async () => {
    (mockTransport.run as jest.Mock).mockImplementation((args: string[]) => {
      if (args[0] === "bots" && args[1] === "list") {
        return Promise.resolve({
          ok: true,
          data: { items: [mockFatherBot], total: 1 },
        });
      }
      if (args[0] === "departments" && args[1] === "list") {
        return Promise.resolve({
          ok: true,
          data: { items: [], unassigned: [] },
        });
      }
      return Promise.resolve({ ok: false });
    });

    const { getByTestId, getByText } = await renderWithTheme(<BotsScreen />);

    await waitFor(() => {
      expect(getByTestId("father-card")).toBeTruthy();
      expect(getByTestId("no-other-bots-notice")).toBeTruthy();
      expect(
        getByText(
          "No other bots yet. Create them on the PC: web app Bots page or pbt bots create."
        )
      ).toBeTruthy();
    });
  });

  it("navigates to bot detail on tap", async () => {
    (mockTransport.run as jest.Mock).mockImplementation((args: string[]) => {
      if (args[0] === "bots" && args[1] === "list") {
        return Promise.resolve({ ok: true, data: mockBotsList });
      }
      if (args[0] === "departments" && args[1] === "list") {
        return Promise.resolve({ ok: true, data: mockDepartmentsList });
      }
      return Promise.resolve({ ok: false });
    });

    const { getByTestId } = await renderWithTheme(<BotsScreen />);

    await waitFor(() => {
      expect(getByTestId("father-card")).toBeTruthy();
    });

    // Tap Father card
    fireEvent.press(getByTestId("father-card"));
    expect(mockRouter.push).toHaveBeenCalledWith({
      pathname: "/(tabs)/bots/[id]",
      params: { id: "father" },
    });

    // Tap Analyst row
    fireEvent.press(getByTestId("bot-row-analyst"));
    expect(mockRouter.push).toHaveBeenCalledWith({
      pathname: "/(tabs)/bots/[id]",
      params: { id: "analyst" },
    });
  });
});
