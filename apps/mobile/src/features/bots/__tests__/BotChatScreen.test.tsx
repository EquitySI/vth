import React from "react";
import { render, fireEvent, waitFor, cleanup, act } from "@testing-library/react-native";
import { BotChatScreen } from "../BotChatScreen";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import type { Transport, StreamHandle, CliEvent } from "../../../api/transport";
import {
  mockAnalystBot,
  mockHelperBot,
  mockBotSession,
} from "./fixtures";

const mockRouter = {
  push: jest.fn(),
  back: jest.fn(),
  setParams: jest.fn(),
};

let mockParams: { id: string; session?: string } = { id: "analyst" };

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  useLocalSearchParams: () => mockParams,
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

describe("BotChatScreen (Spec 31 Section 9.2)", () => {
  afterEach(() => {
    cleanup();
  });

  beforeEach(() => {
    jest.clearAllMocks();
    (mockTransport.run as jest.Mock).mockReset();
    (mockTransport.stream as jest.Mock).mockReset();
    mockRouter.push.mockReset();
    mockRouter.setParams.mockReset();
    mockParams = { id: "analyst" };
  });

  it("shows loading indicator initially", async () => {
    (mockTransport.run as jest.Mock).mockReturnValue(new Promise(() => {}));
    const { getByTestId } = await renderWithTheme(<BotChatScreen />);
    expect(getByTestId("chat-loading")).toBeTruthy();
  });

  it("renders header with bot name and harness · model and no pickers", async () => {
    (mockTransport.run as jest.Mock).mockResolvedValueOnce({
      ok: true,
      data: mockAnalystBot,
    });

    const { getByTestId, queryByTestId, getByText } = await renderWithTheme(<BotChatScreen />);

    await waitFor(() => {
      expect(getByTestId("bot-chat-title")).toBeTruthy();
      expect(getByText("Analyst")).toBeTruthy();
      expect(getByTestId("bot-chat-harness")).toBeTruthy();
      expect(getByText("claude · sonnet")).toBeTruthy();
      // Ensure NO pickers
      expect(queryByTestId("harness-picker")).toBeNull();
      expect(queryByTestId("model-picker")).toBeNull();
      expect(getByTestId("bot-chat-input")).toBeTruthy();
      expect(getByTestId("send-button")).toBeTruthy();
    });
  });

  it("shows banner and hides input when bot is disabled", async () => {
    mockParams = { id: "helper" };
    (mockTransport.run as jest.Mock).mockResolvedValueOnce({
      ok: true,
      data: mockHelperBot,
    });

    const { getByTestId, queryByTestId, getByText } = await renderWithTheme(<BotChatScreen />);

    await waitFor(() => {
      expect(getByTestId("bot-disabled-banner")).toBeTruthy();
      expect(getByText("This bot is disabled on the PC.")).toBeTruthy();
      expect(queryByTestId("bot-chat-input")).toBeNull();
    });
  });

  it("shows banner and hides input when bot was deleted", async () => {
    (mockTransport.run as jest.Mock).mockResolvedValueOnce({
      ok: false,
      error: { code: "BOT_NOT_FOUND", message: "bot 'deleted_bot' not found" },
    });

    const { getByTestId, queryByTestId, getByText } = await renderWithTheme(<BotChatScreen />);

    await waitFor(() => {
      expect(getByTestId("bot-deleted-banner")).toBeTruthy();
      expect(getByText("This bot was deleted on the PC.")).toBeTruthy();
      expect(queryByTestId("bot-chat-input")).toBeNull();
    });
  });

  it("streams new chat with exact argv and updates route param session on result", async () => {
    (mockTransport.run as jest.Mock).mockImplementation((args: string[]) => {
      if (args[0] === "bots" && args[1] === "show") {
        return Promise.resolve({ ok: true, data: mockAnalystBot });
      }
      if (args[0] === "chat" && args[1] === "sessions" && args[2] === "show") {
        return Promise.resolve({
          ok: true,
          data: { session: mockBotSession, messages: [] },
        });
      }
      return Promise.resolve({ ok: false });
    });

    let eventCallback: (event: CliEvent) => void = () => {};
    let doneResolve: (value: any) => void;
    const donePromise = new Promise((resolve) => {
      doneResolve = resolve;
    });

    const mockCancel = jest.fn().mockResolvedValue(undefined);
    const mockHandle: StreamHandle = {
      callId: Promise.resolve("c_123"),
      done: donePromise as Promise<any>,
      cancel: mockCancel,
    };

    (mockTransport.stream as jest.Mock).mockImplementation((argv: string[], onEvent: (e: CliEvent) => void) => {
      eventCallback = onEvent;
      return mockHandle;
    });

    const { getByTestId, getByText } = await renderWithTheme(<BotChatScreen />);

    await waitFor(() => {
      expect(getByTestId("bot-chat-input")).toBeTruthy();
    });

    const input = getByTestId("bot-chat-input");
    fireEvent.changeText(input, "hello analyst");

    await waitFor(() => {
      expect(getByTestId("send-button").props.accessibilityState.disabled).toBe(false);
    });

    fireEvent.press(getByTestId("send-button"));

    // Verify stream was called with EXACT argv
    expect(mockTransport.stream).toHaveBeenCalledWith(
      ["chat", "send", "--ndjson", "--new", "--bot", "analyst", "--", "new", "hello analyst"],
      expect.any(Function)
    );

    // Emit start with call_id and session
    act(() => {
      eventCallback({ event: "start", call_id: "c_123", command: "chat send" });
      eventCallback({
        event: "start",
        session: { id: "s_new_123" } as any,
      });
    });

    // Check router.setParams
    expect(mockRouter.setParams).toHaveBeenCalledWith({ session: "s_new_123" });

    // Emit delta
    act(() => {
      eventCallback({ event: "delta", text: "Analyzing markets..." });
    });

    await waitFor(() => {
      expect(getByText(/Analyzing markets\.\.\./)).toBeTruthy();
      expect(getByText("Keep the app open until the reply finishes")).toBeTruthy();
    });

    // Emit result
    await act(async () => {
      eventCallback({
        event: "result",
        ok: true,
        schema: "vt.chat.send.v1",
        data: {
          session: { id: "s_new_123" } as any,
          message: {
            id: "m_1",
            session_id: "s_new_123",
            role: "assistant",
            content: "Analyzing markets... Done.",
            created_at: "2026-11-22T05:00:00Z",
            usage: null,
          },
        },
      });
      doneResolve({ ok: true });
    });
  });

  it("streams existing session with exact argv without --bot or --new", async () => {
    mockParams = { id: "analyst", session: "s_bot_1" };
    (mockTransport.run as jest.Mock).mockImplementation((args: string[]) => {
      if (args[0] === "bots" && args[1] === "show") {
        return Promise.resolve({ ok: true, data: mockAnalystBot });
      }
      if (args[0] === "chat" && args[1] === "sessions" && args[2] === "show") {
        return Promise.resolve({
          ok: true,
          data: { session: mockBotSession, messages: [] },
        });
      }
      return Promise.resolve({ ok: false });
    });

    const mockHandle = {
      callId: Promise.resolve("c_test"),
      done: Promise.resolve({ ok: true, schema: "vt.chat.send.v1" }),
      cancel: jest.fn().mockResolvedValue(undefined),
    } as StreamHandle;
    (mockTransport.stream as jest.Mock).mockReturnValue(mockHandle);

    const { getByTestId } = await renderWithTheme(<BotChatScreen />);

    await waitFor(() => {
      expect(getByTestId("bot-chat-input")).toBeTruthy();
    });

    fireEvent.changeText(getByTestId("bot-chat-input"), "how is momentum?");

    await waitFor(() => {
      expect(getByTestId("send-button").props.accessibilityState.disabled).toBe(false);
    });

    fireEvent.press(getByTestId("send-button"));

    expect(mockTransport.stream).toHaveBeenCalledWith(
      ["chat", "send", "--ndjson", "--", "s_bot_1", "how is momentum?"],
      expect.any(Function)
    );
  });
});
