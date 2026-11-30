import React from "react";
import { render, fireEvent, waitFor, act, cleanup } from "@testing-library/react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { ChatPickers } from "../pickers";
import { SessionScreen } from "../SessionScreen";
import { TurnStatus } from "../TurnStatus";
import { harnessItems, pickHarness, HARNESS_KEY } from "../harness";
import { idleTurn, initialTurn, reduce, stopTurn, failTransport } from "../reducer";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import type { CliEvent, Envelope, StreamHandle, Transport } from "../../../api/transport";
import type { HarnessInfo } from "../../../api/types";

const mockRouter = { push: jest.fn(), back: jest.fn(), setParams: jest.fn() };
let mockSearchParams: { session: string } = { session: "new" };

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  useLocalSearchParams: () => mockSearchParams,
}));

const mockTransport: Transport = { run: jest.fn(), stream: jest.fn() };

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

function harness(name: string, over: Partial<HarnessInfo> = {}): HarnessInfo {
  return {
    name,
    display_name: name.toUpperCase(),
    status: "ready",
    detected: true,
    path: `/bin/${name}`,
    version: "1.0",
    enabled: true,
    default_model: "m1",
    extra_args: [],
    login_hint: null,
    last_turn: null,
    ...over,
  };
}

/** The CLI's answers in the shapes of Spec 30 §6.10.9: every list is `{items}`. */
function answer(harnesses: HarnessInfo[]) {
  return (args: string[]): Promise<Envelope> => {
    if (args[0] === "chat" && args[1] === "harnesses") {
      return Promise.resolve({ ok: true, schema: "vt.chat.harnesses.v1", data: { items: harnesses } });
    }
    if (args[0] === "chat" && args[1] === "models") {
      return Promise.resolve({ ok: true, schema: "vt.chat.models.v1", data: { harness: args[args.length - 1], items: [], source: "static", note: null } });
    }
    if (args[0] === "chat" && args[1] === "sessions" && args[2] === "show") {
      return Promise.resolve({
        ok: true,
        schema: "vt.chat.sessions.show.v1",
        data: { session: { id: "s_new", harness: "claude", model: "m1", reasoning: null, title: "t" }, messages: [] },
      });
    }
    return Promise.resolve({ ok: true, schema: "vt.ok.v1", data: { items: [] } });
  };
}

async function renderWithTheme(component: React.ReactElement) {
  return await render(<ThemeProvider initialMode="light">{component}</ThemeProvider>);
}

beforeEach(() => {
  jest.clearAllMocks();
  (AsyncStorage.getItem as jest.Mock).mockResolvedValue(null);
  (mockTransport.run as jest.Mock).mockReset();
  (mockTransport.stream as jest.Mock).mockReset();
  mockSearchParams = { session: "new" };
});

afterEach(() => {
  cleanup();
});

describe("harness choice", () => {
  const list = [harness("agy", { status: "not_detected", detected: false }), harness("claude"), harness("codex")];

  it("takes the last used while it is ready, else the first ready one, else none", () => {
    expect(pickHarness(list, "codex")).toBe("codex");
    expect(pickHarness(list, "agy")).toBe("claude");
    expect(pickHarness(list, null)).toBe("claude");
    expect(pickHarness([harness("agy", { enabled: false, status: "disabled" })], "agy")).toBeNull();
  });

  it("reads the items of the harness list and nothing else", () => {
    expect(harnessItems({ items: list })).toEqual(list);
    expect(harnessItems(list)).toEqual([]);
    expect(harnessItems(null)).toEqual([]);
  });

  it("the picker chooses the stored harness while ready, never a not-ready default", async () => {
    (AsyncStorage.getItem as jest.Mock).mockImplementation((key: string) =>
      Promise.resolve(key === HARNESS_KEY ? "agy" : null)
    );
    (mockTransport.run as jest.Mock).mockImplementation(answer(list));
    const onHarnessChange = jest.fn();
    await renderWithTheme(
      <ChatPickers
        selectedHarness=""
        selectedModel=""
        selectedReasoning={null}
        onHarnessChange={onHarnessChange}
        onModelChange={jest.fn()}
        onReasoningChange={jest.fn()}
      />
    );
    await waitFor(() => expect(onHarnessChange).toHaveBeenCalledWith("claude"));
    expect(onHarnessChange).toHaveBeenCalledTimes(1);
  });

  it("with no ready harness the picker says so and chooses nothing", async () => {
    (mockTransport.run as jest.Mock).mockImplementation(
      answer([harness("agy", { status: "not_detected", detected: false, login_hint: null })])
    );
    const onHarnessChange = jest.fn();
    const { getByTestId, getByText } = await renderWithTheme(
      <ChatPickers
        selectedHarness=""
        selectedModel=""
        selectedReasoning={null}
        onHarnessChange={onHarnessChange}
        onModelChange={jest.fn()}
        onReasoningChange={jest.fn()}
      />
    );
    await waitFor(() => expect(getByTestId("no-ready-harness")).toBeTruthy());
    expect(getByText("No harness is ready. Set one up on your PC.")).toBeTruthy();
    expect(onHarnessChange).not.toHaveBeenCalled();
  });

  it("shows the last failure of a ready harness, which stays selectable", async () => {
    const failed = { ok: false, at: "2026-11-30T09:15:00Z", code: "CONFIG_ERROR", message: "Harness 'claude' exited with code 1" };
    (mockTransport.run as jest.Mock).mockImplementation(answer([harness("claude", { last_turn: failed })]));
    const { getByTestId, getByText } = await renderWithTheme(
      <ChatPickers
        selectedHarness="claude"
        selectedModel=""
        selectedReasoning={null}
        onHarnessChange={jest.fn()}
        onModelChange={jest.fn()}
        onReasoningChange={jest.fn()}
      />
    );
    await waitFor(() => expect(getByTestId("harness-picker-button").props.accessibilityState?.disabled ?? false).toBe(false));
    fireEvent.press(getByTestId("harness-picker-button"));
    await waitFor(() => expect(getByText("Last turn failed: Harness 'claude' exited with code 1")).toBeTruthy());
    expect(getByTestId("harness-option-claude").props.accessibilityState.disabled).toBe(false);
  });
});

describe("turn timing", () => {
  it("a turn ends with its time on result, error, cancel, stop and a lost connection", () => {
    const start = initialTurn(null, 1000);
    expect(reduce(start, { event: "delta", text: "a" }, 1500).endedAt).toBeNull();
    expect(reduce(start, { event: "result", ok: true, data: {} }, 4000).endedAt).toBe(4000);
    expect(reduce(start, { event: "error", error: { code: "CONFIG_ERROR", message: "x" } }, 5000)).toMatchObject({ phase: "failed", endedAt: 5000 });
    expect(reduce(start, { event: "cancelled" }, 6000)).toMatchObject({ phase: "cancelled", endedAt: 6000 });
    expect(stopTurn(start, 7000)).toMatchObject({ phase: "cancelled", endedAt: 7000 });
    expect(failTransport(start, undefined, 8000)).toMatchObject({ phase: "failed", endedAt: 8000 });
    const done = reduce(start, { event: "result", ok: true, data: {} }, 4000);
    expect(stopTurn(done, 9000)).toBe(done);
  });
});

describe("turn row", () => {
  it("shows nothing before a send", async () => {
    const { queryByTestId } = await renderWithTheme(<TurnStatus turn={idleTurn(null)} onRetry={jest.fn()} />);
    expect(queryByTestId("turn-status")).toBeNull();
  });

  it("says Sending until the first text arrives", async () => {
    const { getByText } = await renderWithTheme(<TurnStatus turn={initialTurn(null)} onRetry={jest.fn()} />);
    expect(getByText("Sending…")).toBeTruthy();
  });

  it("says Working for while the text streams", async () => {
    const streaming = reduce(initialTurn(null), { event: "delta", text: "a" });
    const { getByText } = await renderWithTheme(<TurnStatus turn={streaming} onRetry={jest.fn()} />);
    expect(getByText(/^Working for \d+s$/)).toBeTruthy();
  });

  it("says Worked for when the turn is done", async () => {
    const done = reduce(initialTurn(null, 1000), { event: "result", ok: true, data: {} }, 13_000);
    const { getByText } = await renderWithTheme(<TurnStatus turn={done} onRetry={jest.fn()} />);
    expect(getByText("Worked for 12s")).toBeTruthy();
  });

  it("a failed turn says Not sent with the error as given and Retry", async () => {
    const onRetry = jest.fn();
    const failed = reduce(initialTurn(null, 1000), { event: "error", error: { code: "CONFIG_ERROR", message: "Harness 'claude' exited with code 1" } }, 3000);
    const { getByText, getByTestId } = await renderWithTheme(<TurnStatus turn={failed} onRetry={onRetry} />);
    expect(getByText("Not sent")).toBeTruthy();
    expect(getByText("Harness 'claude' exited with code 1")).toBeTruthy();
    expect(getByText("Worked for 2s")).toBeTruthy();
    fireEvent.press(getByTestId("retry-button"));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});

describe("SessionScreen with the harness list", () => {
  it("a new session sends with the first ready harness and stores it; Send waits for a harness", async () => {
    (mockTransport.run as jest.Mock).mockImplementation(
      answer([harness("agy", { status: "not_detected", detected: false }), harness("claude")])
    );
    let onEvent: (e: CliEvent) => void = () => {};
    let finish: (e: Envelope) => void = () => {};
    (mockTransport.stream as jest.Mock).mockImplementation((_args: string[], cb: (e: CliEvent) => void) => {
      onEvent = cb;
      return {
        callId: Promise.resolve("c_1"),
        cancel: jest.fn(),
        done: new Promise<Envelope>((resolve) => {
          finish = resolve;
        }),
      } as StreamHandle;
    });

    const { getByTestId, getByText } = await renderWithTheme(<SessionScreen />);
    fireEvent.changeText(getByTestId("chat-input"), "hello");
    await waitFor(() => expect(getByTestId("send-message-button").props.accessibilityState.disabled).toBe(false));
    fireEvent.press(getByTestId("send-message-button"));

    expect(mockTransport.stream).toHaveBeenCalledWith(
      ["chat", "send", "--ndjson", "--new", "--harness", "claude", "--", "new", "hello"],
      expect.any(Function)
    );
    expect(AsyncStorage.setItem).toHaveBeenCalledWith(HARNESS_KEY, "claude");
    await waitFor(() => expect(getByText("Sending…")).toBeTruthy());

    await act(async () => {
      onEvent({ event: "start", session: { id: "s_new" } });
      onEvent({ event: "delta", text: "hi" });
      onEvent({ event: "result", ok: true, data: { session: { id: "s_new" } } });
      finish({ ok: true, schema: "vt.chat.send.v1", data: {} });
    });
    await waitFor(() => expect(getByText(/^Worked for \d+s$/)).toBeTruthy());
  });

  it("with no ready harness a new session cannot send", async () => {
    (mockTransport.run as jest.Mock).mockImplementation(answer([harness("agy", { status: "not_detected", detected: false })]));
    const { getByTestId } = await renderWithTheme(<SessionScreen />);
    fireEvent.changeText(getByTestId("chat-input"), "hello");
    await waitFor(() => expect(getByTestId("no-ready-harness")).toBeTruthy());
    expect(getByTestId("send-message-button").props.accessibilityState.disabled).toBe(true);
  });
});
