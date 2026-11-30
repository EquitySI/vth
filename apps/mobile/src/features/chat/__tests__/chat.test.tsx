import React from "react";
import { render, fireEvent, waitFor, act, cleanup } from "@testing-library/react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { ChatScreen } from "../ChatScreen";
import { SessionScreen } from "../SessionScreen";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { argv } from "../../../api/argv";
import type { Transport, StreamHandle, CliEvent, Envelope } from "../../../api/transport";

const mockRouter = {
  push: jest.fn(),
  back: jest.fn(),
  setParams: jest.fn(),
};

let mockSearchParams = { session: "new" };

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  useLocalSearchParams: () => mockSearchParams,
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

/** One `vt.chat.harnesses.v1` item, the shape of Spec 30 §6.10.9. */
const AGY_READY = {
  name: "agy",
  display_name: "Antigravity",
  status: "ready",
  detected: true,
  path: "/bin/agy",
  version: "1.0",
  enabled: true,
  default_model: "gemini-3.8-flash-low",
  extra_args: [],
  login_hint: null,
  last_turn: null,
};

async function renderWithTheme(component: React.ReactElement) {
  return await render(<ThemeProvider initialMode="light">{component}</ThemeProvider>);
}

describe("Chat Screens and Features (Spec 30 Section 6.10.9)", () => {
  afterEach(() => {
    cleanup();
    jest.useRealTimers();
  });

  beforeEach(() => {
    jest.clearAllMocks();
    (AsyncStorage.getItem as jest.Mock).mockResolvedValue(null);
    (mockTransport.run as jest.Mock).mockReset();
    (mockTransport.stream as jest.Mock).mockReset();
    mockRouter.push.mockReset();
    mockRouter.back.mockReset();
    mockRouter.setParams.mockReset();
    jest.useRealTimers();
    mockSearchParams = { session: "new" };
  });

  describe("Argv table tests (Spec 30 Section 6.10.9)", () => {
    const testCases = [
      "hello",
      "new",
      "--new",
      "-",
      "- item",
      "  spaced  ",
      "a".repeat(2000),
      "line1\nline2",
    ];

    test.each(testCases)(
      "new session argv passes text '%s' unchanged after '-- new'",
      (text) => {
        const generated = argv.chatSendNew(text, {
          harness: "agy",
          model: "gemini-3.8-flash-low",
          reasoning: "low",
        });
        expect(generated).toEqual([
          "chat",
          "send",
          "--ndjson",
          "--new",
          "--harness",
          "agy",
          "--model",
          "gemini-3.8-flash-low",
          "--reasoning",
          "low",
          "--",
          "new",
          text,
        ]);
        // The text positional is strictly equal to original text
        expect(generated[generated.length - 1]).toBe(text);
      }
    );

    test.each(testCases)(
      "existing session argv passes text '%s' unchanged after '-- <session>'",
      (text) => {
        const generated = argv.chatSendExisting("s_123", text, {
          harness: "agy",
          model: "gemini-3.8-flash-low",
        });
        expect(generated).toEqual([
          "chat",
          "send",
          "--ndjson",
          "--harness",
          "agy",
          "--model",
          "gemini-3.8-flash-low",
          "--",
          "s_123",
          text,
        ]);
        expect(generated[generated.length - 1]).toBe(text);
      }
    );
  });

  describe("ChatScreen (Sessions list and search)", () => {
    const mockSessions = [
      {
        id: "s_1",
        harness: "agy",
        model: "gemini-3.8-flash-low",
        reasoning: null,
        conversation_id: "conv_1",
        title: "Alpha Research Session",
        created_at: "2026-11-22T04:00:00Z",
        updated_at: "2026-11-22T05:00:00Z",
        message_count: 4,
      },
      {
        id: "s_2",
        harness: "claude",
        model: "haiku",
        reasoning: null,
        conversation_id: "conv_2",
        title: "- dash session",
        created_at: "2026-11-22T03:00:00Z",
        updated_at: "2026-11-22T04:30:00Z",
        message_count: 2,
      },
    ];

    it("renders session list and navigates on tap", async () => {
      (mockTransport.run as jest.Mock).mockResolvedValue({
        ok: true,
        schema: "vt.chat.sessions.list.v1",
        data: { items: mockSessions },
      });

      const { getByText, getByTestId } = await renderWithTheme(<ChatScreen />);

      await waitFor(() => {
        expect(getByText("Alpha Research Session")).toBeTruthy();
        expect(getByText("- dash session")).toBeTruthy();
      });

      // Tap on first session
      fireEvent.press(getByTestId("session-card-s_1"));
      expect(mockRouter.push).toHaveBeenCalledWith({
        pathname: "/(tabs)/chat/[session]",
        params: { session: "s_1" },
      });
    });

    it("navigates to new session when New Session button is tapped", async () => {
      (mockTransport.run as jest.Mock).mockResolvedValue({
        ok: true,
        schema: "vt.chat.sessions.list.v1",
        data: { items: [] },
      });

      const { getByTestId } = await renderWithTheme(<ChatScreen />);

      await waitFor(() => {
        expect(getByTestId("new-session-button")).toBeTruthy();
      });

      fireEvent.press(getByTestId("new-session-button"));
      expect(mockRouter.push).toHaveBeenCalledWith({
        pathname: "/(tabs)/chat/[session]",
        params: { session: "new" },
      });
    });

    it("searches messages with debounce", async () => {
      (mockTransport.run as jest.Mock).mockImplementation((args: string[]) => {
        if (args[0] === "chat" && args[1] === "sessions") {
          return Promise.resolve({
            ok: true,
            schema: "vt.chat.sessions.list.v1",
            data: { items: mockSessions },
          });
        }
        if (args[0] === "chat" && args[1] === "search") {
          return Promise.resolve({
            ok: true,
            schema: "vt.chat.search.v1",
            data: {
              query: args[4],
              items: [
                {
                  message_id: "m_hit_1",
                  session_id: "s_1",
                  session_title: "Alpha Research Session",
                  harness: "agy",
                  model: "gemini-3.8-flash-low",
                  role: "user",
                  content: "Found matching query text",
                  created_at: "2026-11-22T04:10:00Z",
                },
              ],
            },
          });
        }
        return Promise.resolve({ ok: true, data: { items: [] } });
      });

      const { getByTestId, getByText } = await renderWithTheme(<ChatScreen />);

      await waitFor(() => {
        expect(getByTestId("chat-search-input")).toBeTruthy();
      });

      const searchInput = getByTestId("chat-search-input");
      fireEvent.changeText(searchInput, "matching");

      await waitFor(
        () => {
          expect(getByText("Found matching query text")).toBeTruthy();
        },
        { timeout: 3000 }
      );

      // Tapping search hit navigates to session
      fireEvent.press(getByTestId("search-hit-m_hit_1"));
      expect(mockRouter.push).toHaveBeenCalledWith({
        pathname: "/(tabs)/chat/[session]",
        params: { session: "s_1" },
      });
    });

    it("renames a session", async () => {
      (mockTransport.run as jest.Mock).mockImplementation((args: string[]) => {
        if (args[0] === "chat" && args[1] === "sessions" && args[2] === "rename") {
          return Promise.resolve({
            ok: true,
            schema: "vt.chat.sessions.rename.v1",
            data: { ...mockSessions[0], title: "Renamed Title" },
          });
        }
        return Promise.resolve({
          ok: true,
          schema: "vt.chat.sessions.list.v1",
          data: { items: mockSessions },
        });
      });

      const { getByTestId } = await renderWithTheme(<ChatScreen />);

      await waitFor(() => {
        expect(getByTestId("rename-session-s_1")).toBeTruthy();
      });

      fireEvent.press(getByTestId("rename-session-s_1"));

      await waitFor(() => {
        expect(getByTestId("rename-session-input")).toBeTruthy();
      });

      const renameInput = getByTestId("rename-session-input");
      fireEvent.changeText(renameInput, "Renamed Title");
      await waitFor(() => {
        expect(getByTestId("save-rename-button").props.accessibilityState?.disabled ?? false).toBe(false);
      });
      fireEvent.press(getByTestId("save-rename-button"));

      await waitFor(() => {
        expect(mockTransport.run).toHaveBeenCalledWith([
          "chat",
          "sessions",
          "rename",
          "--",
          "s_1",
          "Renamed Title",
        ]);
      });
    });

    it("deletes a session after confirm dialog", async () => {
      (mockTransport.run as jest.Mock).mockImplementation((args: string[]) => {
        if (args[0] === "chat" && args[1] === "sessions" && args[2] === "delete") {
          return Promise.resolve({
            ok: true,
            schema: "vt.chat.sessions.delete.v1",
            data: { id: "s_1", deleted: true },
          });
        }
        return Promise.resolve({
          ok: true,
          schema: "vt.chat.sessions.list.v1",
          data: { items: mockSessions },
        });
      });

      const { getByTestId, getByText, getAllByText } = await renderWithTheme(<ChatScreen />);

      await waitFor(() => {
        expect(getByTestId("delete-session-s_1")).toBeTruthy();
      });

      fireEvent.press(getByTestId("delete-session-s_1"));

      // Confirm dialog opens
      await waitFor(() => {
        expect(getByText(/Are you sure you want to delete session/)).toBeTruthy();
      });
      const deleteButtons = getAllByText("Delete");
      fireEvent.press(deleteButtons[deleteButtons.length - 1]);

      await waitFor(() => {
        expect(mockTransport.run).toHaveBeenCalledWith([
          "chat",
          "sessions",
          "delete",
          "--",
          "s_1",
        ]);
      });
    });
  });

  describe("SessionScreen (Streaming, sending, stop, retry)", () => {
    it("sends untrimmed text unchanged and streams deltas", async () => {
      mockSearchParams = { session: "new" };

      let onEventCallback: (ev: CliEvent) => void = () => {};
      let resolveDone: (res: Envelope) => void = () => {};
      const donePromise = new Promise<Envelope>((resolve) => {
        resolveDone = resolve;
      });

      const mockCancel = jest.fn().mockResolvedValue(undefined);

      (mockTransport.stream as jest.Mock).mockImplementation(
        (args: string[], onEvent: (ev: CliEvent) => void) => {
          onEventCallback = onEvent;
          return {
            callId: Promise.resolve("c_test_call"),
            cancel: mockCancel,
            done: donePromise,
          } as StreamHandle;
        }
      );

      const showCreated = {
        ok: true,
        schema: "vt.chat.sessions.show.v1",
        data: {
          session: {
            id: "s_created_1",
            harness: "agy",
            model: "gemini-3.8-flash-low",
            reasoning: null,
            title: "  spaced text  ",
            created_at: "2026-11-22T05:00:00Z",
            updated_at: "2026-11-22T05:00:00Z",
            message_count: 2,
          },
          messages: [],
        },
      };
      (mockTransport.run as jest.Mock).mockImplementation((args: string[]) => {
        if (args[0] === "chat" && args[1] === "harnesses") {
          return Promise.resolve({ ok: true, schema: "vt.chat.harnesses.v1", data: { items: [AGY_READY] } });
        }
        if (args[0] === "chat" && args[1] === "models") {
          return Promise.resolve({ ok: true, schema: "vt.chat.models.v1", data: { harness: "agy", items: [], source: "static", note: null } });
        }
        return Promise.resolve(showCreated);
      });

      const { getByTestId, getByText } = await renderWithTheme(<SessionScreen />);

      await waitFor(() => {
        expect(getByTestId("chat-input")).toBeTruthy();
      });
      const input = getByTestId("chat-input");
      const untrimmedText = "  spaced text  ";
      fireEvent.changeText(input, untrimmedText);

      await waitFor(() => {
        expect(getByTestId("send-message-button").props.accessibilityState.disabled).toBe(false);
      });
      fireEvent.press(getByTestId("send-message-button"));

      // Verify stream called with untrimmed text
      expect(mockTransport.stream).toHaveBeenCalledWith(
        [
          "chat",
          "send",
          "--ndjson",
          "--new",
          "--harness",
          "agy",
          "--",
          "new",
          untrimmedText,
        ],
        expect.any(Function)
      );

      // Simulate streaming events
      act(() => {
        onEventCallback({
          event: "start",
          call_id: "c_test_call",
        });
        onEventCallback({
          event: "start",
          session: { id: "s_created_1" },
        });
        onEventCallback({
          event: "delta",
          text: "Hello from agent",
        });
      });

      // Shows notice while streaming
      await waitFor(() => {
        expect(getByText("Keep the app open until the reply finishes")).toBeTruthy();
        expect(getByText(/Hello from agent/)).toBeTruthy();
      });

      // Stop button visible during streaming
      const stopBtn = getByTestId("stop-reply-button");
      expect(stopBtn).toBeTruthy();

      // Finish stream
      await act(async () => {
        onEventCallback({
          event: "result",
          ok: true,
          schema: "vt.chat.send.v1",
          data: {
            session: { id: "s_created_1" },
            message: {
              id: "m_1",
              session_id: "s_created_1",
              role: "assistant",
              content: "Hello from agent",
              created_at: "2026-11-22T05:00:00Z",
              usage: null,
            },
          },
        });
        resolveDone({ ok: true, schema: "vt.chat.send.v1" });
      });

      // Session reloads after completion
      await waitFor(() => {
        expect(mockTransport.run).toHaveBeenCalledWith([
          "chat",
          "sessions",
          "show",
          "--",
          "s_created_1",
        ]);
      });
    });

    it("cancels running turn when Stop button is pressed", async () => {
      mockSearchParams = { session: "s_exist" };

      let onEventCallback: (ev: CliEvent) => void = () => {};
      let resolveDone: (res: any) => void = () => {};
      const donePromise = new Promise<any>((resolve) => {
        resolveDone = resolve;
      });

      const mockCancel = jest.fn().mockImplementation(() => {
        onEventCallback({ event: "cancelled" });
        resolveDone({ ok: false, error: { code: "CANCELLED", message: "Chat send was cancelled" } });
        return Promise.resolve();
      });

      (mockTransport.run as jest.Mock).mockResolvedValue({
        ok: true,
        data: {
          session: { id: "s_exist", harness: "agy", model: "flash", title: "Existing" },
          messages: [],
        },
      });

      (mockTransport.stream as jest.Mock).mockImplementation(
        (_args: string[], onEvent: (ev: CliEvent) => void) => {
          onEventCallback = onEvent;
          return {
            callId: Promise.resolve("c_call_stop"),
            cancel: mockCancel,
            done: donePromise,
          };
        }
      );

      const { getByTestId, getByText } = await renderWithTheme(<SessionScreen />);

      await waitFor(() => {
        expect(getByTestId("chat-input")).toBeTruthy();
      });

      const input = getByTestId("chat-input");
      fireEvent.changeText(input, "Stop this message");

      await waitFor(() => {
        expect(getByTestId("send-message-button").props.accessibilityState.disabled).toBe(false);
      });
      fireEvent.press(getByTestId("send-message-button"));

      expect(mockTransport.stream).toHaveBeenCalled();

      act(() => {
        onEventCallback({ event: "start", call_id: "c_call_stop" });
        onEventCallback({ event: "start", session: { id: "s_exist" } });
        onEventCallback({ event: "delta", text: "Started generating..." });
      });

      await waitFor(() => {
        expect(getByText(/Started generating.../)).toBeTruthy();
      });

      const stopBtn = getByTestId("stop-reply-button");
      fireEvent.press(stopBtn);

      expect(mockCancel).toHaveBeenCalled();
      await waitFor(() => {
        expect(getByText("(stopped)")).toBeTruthy();
      });
      await waitFor(() => {
        expect(mockTransport.run).toHaveBeenCalledWith([
          "chat",
          "sessions",
          "show",
          "--",
          "s_exist",
        ]);
      });
    });

    it("displays CLI error verbatim on failure and resends exact text on Retry", async () => {
      mockSearchParams = { session: "s_fail" };

      let onEventCallback: (ev: CliEvent) => void = () => {};

      let resolveDone: (res: any) => void = () => {};
      const donePromise = new Promise<any>((resolve) => {
        resolveDone = resolve;
      });

      (mockTransport.run as jest.Mock).mockResolvedValue({
        ok: true,
        data: {
          session: { id: "s_fail", harness: "claude", model: "haiku", title: "Failing" },
          messages: [],
        },
      });

      (mockTransport.stream as jest.Mock).mockImplementation(
        (_args: string[], onEvent: (ev: CliEvent) => void) => {
          onEventCallback = onEvent;
          return {
            callId: Promise.resolve("c_call_fail"),
            cancel: jest.fn(),
            done: donePromise,
          };
        }
      );

      const { getByTestId, getByText } = await renderWithTheme(<SessionScreen />);

      await waitFor(() => {
        expect(getByTestId("chat-input")).toBeTruthy();
      });

      const promptText = "Triggers an error";
      fireEvent.changeText(getByTestId("chat-input"), promptText);
      await waitFor(() => {
        expect(getByTestId("send-message-button").props.accessibilityState?.disabled ?? false).toBe(false);
      });
      fireEvent.press(getByTestId("send-message-button"));

      const errorMessage = "Harness 'claude' exited with code 1: model unavailable";
      await act(async () => {
        onEventCallback({
          event: "error",
          ok: false,
          schema: "vt.error.v1",
          error: {
            code: "CONFIG_ERROR",
            message: errorMessage,
          },
        });
        resolveDone({ ok: false, error: { code: "CONFIG_ERROR", message: errorMessage } });
      });

      // Error shown verbatim
      expect(getByText(errorMessage)).toBeTruthy();

      // Retry button resends the exact prompt text
      const retryBtn = getByTestId("retry-button");
      fireEvent.press(retryBtn);

      expect(mockTransport.stream).toHaveBeenLastCalledWith(
        [
          "chat",
          "send",
          "--ndjson",
          "--harness",
          "claude",
          "--model",
          "haiku",
          "--",
          "s_fail",
          promptText,
        ],
        expect.any(Function)
      );
    });
  });
});
