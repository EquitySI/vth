import { AppState } from "react-native";
import { act, cleanup, fireEvent, screen, waitFor } from "@testing-library/react-native";
import { UpdatingMark } from "../../../design/primitives";
import { UPDATING_WAIT_MS } from "../../../design/primitives/updatingmark";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { setWidth } from "../../app-shell/__tests__/width";
import { MESSAGES, SESSIONS, botsPc, message, withStreams } from "../../bots/__tests__/pc";
import { failure, trackAppState } from "../../runs/__tests__/pc";
import { NowProvider } from "../../shared/clock";
import { Chat } from "../Chat";
import { chatApiOf } from "../ChatScreen";
import type { Reply } from "../chat";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

// The open chat on the phone and the tablet, with its streamed answer (Spec 16 section 18.24, Spec 30 section 6.10.9). The
// list it was opened from and a new chat have tests of their own.

let pc: ReturnType<typeof botsPc>;
let streams: ReturnType<typeof withStreams>;
let app: ReturnType<typeof trackAppState>;

beforeEach(() => {
  pc = botsPc();
  streams = withStreams(pc);
  app = trackAppState(AppState, jest.spyOn);
  setWidth(390);
});

afterEach(async () => {
  jest.restoreAllMocks();
  jest.useRealTimers();
  await cleanup();
});

const draw = (navigate = jest.fn(), replies = new Map<string, Reply>()) => {
  const { transport } = streams;
  return renderIn(
    <NowProvider now={new Date()}>
      <Chat api={chatApiOf(transport)} now={() => new Date().toISOString()} navigate={navigate} selected="s_scout_new" replies={replies} onBack={() => navigate("/chat")} />
      <UpdatingMark />
    </NowProvider>,
  );
};
const open = async () => {
  const navigate = jest.fn();
  await draw(navigate);
  return navigate;
};

describe("the open chat", () => {
  it("shows the messages of the chat that was asked for, with a way back to the list on a phone", async () => {
    const navigate = await open();

    expect(await screen.findByText("What looks good this week?")).toBeTruthy();
    expect(screen.getByText("Momentum in the large caps.")).toBeTruthy();
    expect(pc.sent()).toContainEqual(["chat", "sessions", "show", "--", "s_scout_new"]);
    await fireEvent.press(screen.getByRole("button", { name: /Chats/ }));
    expect(navigate).toHaveBeenCalledWith("/chat");
  });

  it("says why the chat did not open and reads again on Try again", async () => {
    const answer = pc.answers["chat sessions show"];
    pc.answers["chat sessions show"] = failure("SERVER", "The chat store is locked.");
    await open();

    expect(await screen.findByText("The chat store is locked.")).toBeTruthy();
    pc.answers["chat sessions show"] = answer;
    await fireEvent.press(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByText("Momentum in the large caps.")).toBeTruthy();
  });

  it("sends a message with no flag, streams the answer into the chat and reads it again when it is done", async () => {
    await open();
    await screen.findByText("Momentum in the large caps.");

    await fireEvent.changeText(screen.getByLabelText("Message"), "And the small caps?");
    await fireEvent.press(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => expect(streams.streamed()).toEqual([["chat", "send", "--ndjson", "--", "s_scout_new", "And the small caps?"]]));
    expect(screen.getByText("And the small caps?")).toBeTruthy();
    await act(async () => {
      streams.emit({ event: "start", call_id: "c1", seq: 1, session: { id: "s_scout_new" } });
      streams.emit({ event: "delta", text: "Less clear", seq: 2 });
    });
    expect(await screen.findByText(/Less clear/)).toBeTruthy();
    expect(await screen.findByRole("button", { name: "Stop" }, { timeout: 3_000 })).toBeTruthy();

    const reply = message("m_10", "s_scout_new", "assistant", "Less clear, but the trend is up.", 0);
    // The PC has the reply by now: the chat is read again when the turn is done.
    pc.answers["chat sessions show"] = () => ({ session: SESSIONS[0], messages: [...MESSAGES, reply] });
    await act(async () => {
      streams.emit({ event: "result", ok: true, seq: 3, data: { message: reply, session: { id: "s_scout_new" } } });
      streams.finish({ ok: true, schema: "vt.chat.send.v1", data: {} } as never);
    });

    expect(await screen.findByText("Less clear, but the trend is up.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  });

  it("SEND-R1 sends one message for two quick taps on Send, and its reply runs to the end", async () => {
    await open();
    await screen.findByText("Momentum in the large caps.");
    await fireEvent.changeText(screen.getByLabelText("Message"), "Go");

    const button = screen.getByRole("button", { name: "Send" });
    await act(async () => {
      // Both presses are handled before the screen is drawn again.
      button.props.onClick?.();
      button.props.onClick?.();
    });
    await fireEvent.press(screen.getByRole("button", { name: /^(Sending|Stop)$/ }));

    await waitFor(() => expect(streams.streamed()).toHaveLength(1));
    expect(streams.cancels).not.toHaveBeenCalled();
  });

  it("SEND-R2 sends the next message when the reply before it has ended", async () => {
    await open();
    await screen.findByText("Momentum in the large caps.");
    for (const text of ["One", "Two"]) {
      await fireEvent.changeText(screen.getByLabelText("Message"), text);
      await fireEvent.press(await screen.findByRole("button", { name: "Send" }, { timeout: 3_000 }));
      await act(async () => {
        streams.emit({ event: "result", ok: true, seq: 1, data: { message: message(`m_${text}`, "s_scout_new", "assistant", `Reply ${text}`, 0), session: { id: "s_scout_new" } } });
        streams.finish({ ok: true, schema: "vt.chat.send.v1", data: {} } as never);
      });
    }

    await waitFor(() => expect(streams.streamed()).toHaveLength(2));
  });

  it("sends the text the person typed unchanged, spaces and all", async () => {
    await open();
    await screen.findByText("Momentum in the large caps.");

    await fireEvent.changeText(screen.getByLabelText("Message"), "  two  spaces\n ");
    await fireEvent.press(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => expect(streams.streamed()).toEqual([["chat", "send", "--ndjson", "--", "s_scout_new", "  two  spaces\n "]]));
  });

  it("stops the reply with Stop: the call is cancelled on the PC", async () => {
    await open();
    await screen.findByText("Momentum in the large caps.");
    await fireEvent.changeText(screen.getByLabelText("Message"), "Go");
    await fireEvent.press(screen.getByRole("button", { name: "Send" }));
    await act(async () => {
      streams.emit({ event: "start", call_id: "c1", seq: 1, session: { id: "s_scout_new" } });
      streams.emit({ event: "delta", text: "Working", seq: 2 });
    });

    await fireEvent.press(await screen.findByRole("button", { name: "Stop" }, { timeout: 3_000 }));
    await act(async () => {
      streams.fail({ kind: "ABORTED" } as never);
    });

    await waitFor(() => expect(streams.cancels).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  });

  it("shows a failed turn word for word and offers to send it again", async () => {
    await open();
    await screen.findByText("Momentum in the large caps.");
    await fireEvent.changeText(screen.getByLabelText("Message"), "Go");
    await fireEvent.press(screen.getByRole("button", { name: "Send" }));

    await act(async () => {
      streams.emit({ event: "start", call_id: "c1", seq: 1, session: { id: "s_scout_new" } });
      streams.emit({ event: "error", seq: 2, error: { code: "HARNESS_FAILED", message: "The harness crashed." } });
      streams.finish({ ok: false, schema: "vt.error.v1", error: { code: "HARNESS_FAILED", message: "The harness crashed." } } as never);
    });

    expect(await screen.findByText("The harness crashed.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Send again" })).toBeTruthy();
  });

  it("has no harness, model or Attach control on the phone", async () => {
    await open();
    await screen.findByText("Momentum in the large caps.");

    expect(screen.queryByLabelText(/^(Harness|Model|Reasoning|Engine)/)).toBeNull();
    expect(screen.queryByRole("button", { name: /Attach/ })).toBeNull();
  });
});

describe("going back to the list", () => {
  it("does not stop a reply, and the chat shows it again when it opens", async () => {
    const replies = new Map<string, Reply>();
    const view = await draw(jest.fn(), replies);
    await screen.findByText("Momentum in the large caps.");
    await fireEvent.changeText(screen.getByLabelText("Message"), "Go");
    await fireEvent.press(screen.getByRole("button", { name: "Send" }));
    await act(async () => {
      streams.emit({ event: "start", call_id: "c1", seq: 1, session: { id: "s_scout_new" } });
      streams.emit({ event: "delta", text: "Working", seq: 2 });
    });

    await view.unmount();
    await act(async () => streams.emit({ event: "delta", text: " on it", seq: 3 }));
    expect(streams.cancels).not.toHaveBeenCalled();

    await draw(jest.fn(), replies);
    expect(await screen.findByText("Working on it")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Stop" })).toBeTruthy();
    // It still runs: what is written now waits.
    expect(screen.queryByRole("button", { name: "Send" })).toBeNull();
    expect(streams.streamed()).toHaveLength(1);
  });

  it("keeps why a reply failed meanwhile", async () => {
    const replies = new Map<string, Reply>();
    const view = await draw(jest.fn(), replies);
    await screen.findByText("Momentum in the large caps.");
    await fireEvent.changeText(screen.getByLabelText("Message"), "Go");
    await fireEvent.press(screen.getByRole("button", { name: "Send" }));
    await view.unmount();
    await act(async () => {
      streams.emit({ event: "start", call_id: "c1", seq: 1, session: { id: "s_scout_new" } });
      streams.emit({ event: "error", seq: 2, error: { code: "HARNESS_FAILED", message: "The harness crashed." } });
      streams.finish({ ok: false, schema: "vt.error.v1", error: { code: "HARNESS_FAILED", message: "The harness crashed." } } as never);
    });

    await draw(jest.fn(), replies);

    expect(await screen.findByText("The harness crashed.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Send again" })).toBeTruthy();
  });
});

describe("a refresh", () => {
  it("keeps the messages, and says Updating after 250 ms when the person comes back", async () => {
    jest.useFakeTimers();
    await open();
    await act(async () => undefined);
    expect(screen.getByText("Momentum in the large caps.")).toBeTruthy();

    (pc.run as jest.Mock).mockImplementationOnce(() => new Promise(() => undefined));
    await act(async () => {
      app.send("background");
    });
    await act(async () => {
      app.send("active");
    });
    await act(async () => {
      await jest.advanceTimersByTimeAsync(UPDATING_WAIT_MS - 50);
    });
    expect(screen.queryByText("Updating")).toBeNull();
    await act(async () => {
      await jest.advanceTimersByTimeAsync(100);
    });

    expect(screen.getByText("Momentum in the large caps.")).toBeTruthy();
    expect(screen.getByText("Updating")).toBeTruthy();
  });
});

describe("what runs in the background", () => {
  it("sends nothing on a timer, with the app in front or in the background", async () => {
    jest.useFakeTimers();
    await open();
    await act(async () => {
      await jest.advanceTimersByTimeAsync(10);
    });
    const first = pc.run.mock.calls.length;

    await act(async () => {
      await jest.advanceTimersByTimeAsync(10 * 60_000);
    });
    await act(async () => {
      app.send("background");
    });
    await act(async () => {
      await jest.advanceTimersByTimeAsync(10 * 60_000);
    });

    expect(pc.run.mock.calls.length).toBe(first);
    expect(streams.streamed()).toEqual([]);
  });
});
