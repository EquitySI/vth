import React from "react";
import { render, fireEvent, waitFor, cleanup } from "@testing-library/react-native";
import { BotScreen } from "../BotScreen";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import type { Transport } from "../../../api/transport";
import {
  mockAnalystBot,
  mockHelperBot,
  mockBotSession,
  mockScheduledSession,
} from "./fixtures";

const mockRouter = {
  push: jest.fn(),
  back: jest.fn(),
  setParams: jest.fn(),
};

let mockId = "analyst";

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  useLocalSearchParams: () => ({ id: mockId }),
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

describe("BotScreen (Spec 31 Section 9.2)", () => {
  afterEach(() => {
    cleanup();
  });

  beforeEach(() => {
    jest.clearAllMocks();
    (mockTransport.run as jest.Mock).mockReset();
    mockRouter.push.mockReset();
    mockId = "analyst";
  });

  it("shows loading indicator initially", async () => {
    (mockTransport.run as jest.Mock).mockReturnValue(new Promise(() => {}));
    const { getByTestId } = await renderWithTheme(<BotScreen />);
    expect(getByTestId("bot-loading")).toBeTruthy();
  });

  it("shows error state when bot is not found", async () => {
    (mockTransport.run as jest.Mock).mockResolvedValueOnce({
      ok: false,
      error: { code: "BOT_NOT_FOUND", message: "bot 'analyst' not found" },
    });

    const { getByTestId, getByText } = await renderWithTheme(<BotScreen />);
    await waitFor(() => {
      expect(getByTestId("bot-error-state")).toBeTruthy();
      expect(getByText("bot 'analyst' not found")).toBeTruthy();
    });
  });

  it("renders bot details, badges, and enables new chat button", async () => {
    (mockTransport.run as jest.Mock).mockImplementation((args: string[]) => {
      if (args[0] === "bots" && args[1] === "show") {
        return Promise.resolve({ ok: true, data: mockAnalystBot });
      }
      if (args[0] === "chat" && args[1] === "sessions" && args[2] === "list") {
        return Promise.resolve({ ok: true, data: [mockBotSession, mockScheduledSession] });
      }
      return Promise.resolve({ ok: false });
    });

    const { getByTestId, getByText, queryByTestId } = await renderWithTheme(<BotScreen />);

    await waitFor(() => {
      expect(getByTestId("bot-name")).toBeTruthy();
      expect(getByText("Analyst")).toBeTruthy();
      expect(getByTestId("bot-id")).toBeTruthy();
      expect(getByText("analyst")).toBeTruthy();
      expect(getByTestId("bot-description")).toBeTruthy();
      expect(getByText("Reads the runs and writes weekly notes.")).toBeTruthy();
      expect(getByTestId("badge-head")).toBeTruthy();
      expect(getByTestId("bot-department")).toBeTruthy();
      expect(getByText("research")).toBeTruthy();
      expect(getByTestId("bot-harness")).toBeTruthy();
      expect(getByText("claude · sonnet")).toBeTruthy();

      // Session row
      expect(getByTestId("session-row-s_bot_1")).toBeTruthy();
      expect(getByText("Weekly Alpha review")).toBeTruthy();
      expect(getByText("4 msg")).toBeTruthy();

      // A session started by a schedule carries the Scheduled badge
      expect(getByTestId("session-row-s_8f2a1c3d")).toBeTruthy();
      expect(getByTestId("badge-scheduled-s_8f2a1c3d")).toBeTruthy();
      expect(queryByTestId("badge-scheduled-s_bot_1")).toBeNull();
    });

    // Tap New chat button
    fireEvent.press(getByTestId("new-chat-button"));
    expect(mockRouter.push).toHaveBeenCalledWith({
      pathname: "/(tabs)/bots/[id]/chat",
      params: { id: "analyst" },
    });

    // Tap Memory button
    fireEvent.press(getByTestId("memory-button"));
    expect(mockRouter.push).toHaveBeenCalledWith({
      pathname: "/(tabs)/bots/[id]/memory",
      params: { id: "analyst" },
    });

    // Tap Schedules button
    fireEvent.press(getByTestId("schedules-button"));
    expect(mockRouter.push).toHaveBeenCalledWith({
      pathname: "/(tabs)/bots/[id]/schedules",
      params: { id: "analyst" },
    });

    // Tap session row
    fireEvent.press(getByTestId("session-row-s_bot_1"));
    expect(mockRouter.push).toHaveBeenCalledWith({
      pathname: "/(tabs)/bots/[id]/chat",
      params: { id: "analyst", session: "s_bot_1" },
    });
  });

  it("disables new chat and displays notice when bot is disabled", async () => {
    mockId = "helper";
    (mockTransport.run as jest.Mock).mockImplementation((args: string[]) => {
      if (args[0] === "bots" && args[1] === "show") {
        return Promise.resolve({ ok: true, data: mockHelperBot });
      }
      if (args[0] === "chat" && args[1] === "sessions" && args[2] === "list") {
        return Promise.resolve({ ok: true, data: [] });
      }
      return Promise.resolve({ ok: false });
    });

    const { getByTestId, getByText } = await renderWithTheme(<BotScreen />);

    await waitFor(() => {
      expect(getByTestId("badge-disabled")).toBeTruthy();
      expect(getByTestId("bot-disabled-notice")).toBeTruthy();
      expect(getByText("This bot is disabled on the PC.")).toBeTruthy();
      expect(getByTestId("no-sessions-card")).toBeTruthy();
    });

    // Pressing disabled button does nothing
    fireEvent.press(getByTestId("new-chat-button"));
    expect(mockRouter.push).not.toHaveBeenCalled();
  });
});
