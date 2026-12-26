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

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

// S-24 on the phone and the tablet: the chats grouped by bot with a search, the open chat with its streamed answer,
// and New chat (Spec 16 section 18.24, Spec 30 section 6.10.9).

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

const open = (selected?: string, navigate = jest.fn()) =>
  renderIn(
    <NowProvider now={new Date()}>
      <Chat api={chatApiOf(streams.transport)} now={() => new Date().toISOString()} navigate={navigate} selected={selected} />
      <UpdatingMark />
    </NowProvider>,
  ).then(() => navigate);

describe("the chats", () => {
  it("groups the chats by bot with the name from `bots list`, the newest first, and the chats of no bot under Chats", async () => {
    await open();

    expect(await screen.findByRole("button", { name: /Ideas for Friday.*Open this chat$/ })).toBeTruthy();
    const headings = [...new Set(screen.getAllByText(/^(Scout|Analyst|Chats)$/).map((heading) => heading.props.children))];
    expect(headings).toEqual(["Scout", "Analyst", "Chats"]);
    // Newest group first, the newest chat first inside it, the chats of no bot last.
    const order = screen.getAllByText(/^(Ideas for Friday|Older ideas|Sharpe check|Plain question)$/).map((title) => title.props.children);
    expect(order).toEqual(["Ideas for Friday", "Older ideas", "Sharpe check", "Plain question"]);
    expect(screen.queryByText("Plain chats")).toBeNull();
  });

  it("reads the list, the bots and the harnesses, and opens no chat the person did not pick", async () => {
    await open();
    await screen.findByText("Ideas for Friday");

    expect(pc.sent().map((argv) => argv.slice(0, 3).join(" ")).sort()).toEqual(["bots list", "chat harnesses list", "chat sessions list"]);
  });

  it("draws the grouped skeleton while the list loads", async () => {
    (pc.run as jest.Mock).mockImplementation(() => new Promise(() => undefined));

    await open();

    expect(screen.getByLabelText("Loading the chats")).toBeTruthy();
  });

  it("says why the chats did not load and reads again on Try again", async () => {
    pc.answers["chat sessions list"] = failure("SERVER", "The chat store is locked.");
    await open();

    expect(await screen.findByText("The chat store is locked.")).toBeTruthy();
    pc.answers["chat sessions list"] = { items: [] };
    await fireEvent.press(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByText("No conversations yet")).toBeTruthy();
  });

  it("opens a chat from the list on a phone", async () => {
    const navigate = await open();

    await fireEvent.press(await screen.findByRole("button", { name: /Sharpe check.*Open this chat$/ }));

    expect(navigate).toHaveBeenCalledWith("/chat?session=s_analyst");
  });
});

describe("search", () => {
  it("searches the messages 300 ms after the last key, for two characters or more, and shows the hit", async () => {
    jest.useFakeTimers();
    await open();
    await act(async () => {
      await jest.advanceTimersByTimeAsync(10);
    });
    const search = screen.getByLabelText("Search chats");

    await fireEvent.changeText(search, "s");
    await act(async () => {
      await jest.advanceTimersByTimeAsync(1000);
    });
    expect(pc.sent().some((argv) => argv[1] === "search")).toBe(false);

    await fireEvent.changeText(search, "sh");
    await fireEvent.changeText(search, "sharpe");
    await act(async () => {
      await jest.advanceTimersByTimeAsync(299);
    });
    expect(pc.sent().some((argv) => argv[1] === "search")).toBe(false);
    await act(async () => {
      await jest.advanceTimersByTimeAsync(1);
    });

    expect(pc.sent().filter((argv) => argv[1] === "search")).toEqual([["chat", "search", "--limit", "50", "--", "sharpe"]]);
    expect(screen.getByText(/The sharpe ratio is 1\.4/)).toBeTruthy();
  });
});

describe("New chat", () => {
  it("starts a chat with a bot with one tap and opens it, with no picker", async () => {
    const navigate = await open();
    await screen.findByText("Ideas for Friday");

    await fireEvent.press(screen.getByRole("button", { name: "New chat" }));
    expect(await screen.findByText("No bot (plain chat)")).toBeTruthy();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.queryByLabelText(/^(Harness|Model|Reasoning)/)).toBeNull();
    await fireEvent.press(screen.getAllByText("Scout").at(-1) as never);

    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/chat?session=s_new"));
    expect(pc.sent().filter((argv) => argv[2] === "new")).toEqual([["chat", "sessions", "new", "--bot", "scout"]]);
  });

  it("starts a plain chat with the first ready harness", async () => {
    const navigate = await open();
    await screen.findByText("Ideas for Friday");

    await fireEvent.press(screen.getByRole("button", { name: "New chat" }));
    await fireEvent.press(await screen.findByText("No bot (plain chat)"));

    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/chat?session=s_new"));
    expect(pc.sent().filter((argv) => argv[2] === "new")).toEqual([["chat", "sessions", "new", "--harness", "claude"]]);
  });
});

describe("the open chat", () => {
  it("shows the messages of the chat that was asked for, with a way back to the list on a phone", async () => {
    const navigate = await open("s_scout_new");

    expect(await screen.findByText("What looks good this week?")).toBeTruthy();
    expect(screen.getByText("Momentum in the large caps.")).toBeTruthy();
    expect(pc.sent()).toContainEqual(["chat", "sessions", "show", "--", "s_scout_new"]);
    await fireEvent.press(screen.getByRole("button", { name: /Chats/ }));
    expect(navigate).toHaveBeenCalledWith("/chat");
  });

  it("shows the list beside the open chat on a tablet", async () => {
    setWidth(900);
    await open("s_scout_new");

    expect(await screen.findByText("Momentum in the large caps.")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Sharpe check.*Open this chat$/ })).toBeTruthy();
  });

  it("sends a message with no flag, streams the answer into the chat and reads it again when it is done", async () => {
    await open("s_scout_new");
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
    await open("s_scout_new");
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
    await open("s_scout_new");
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
    await open("s_scout_new");
    await screen.findByText("Momentum in the large caps.");

    await fireEvent.changeText(screen.getByLabelText("Message"), "  two  spaces\n ");
    await fireEvent.press(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => expect(streams.streamed()).toEqual([["chat", "send", "--ndjson", "--", "s_scout_new", "  two  spaces\n "]]));
  });

  it("stops the reply with Stop: the call is cancelled on the PC", async () => {
    await open("s_scout_new");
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
    await open("s_scout_new");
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
    await open("s_scout_new");
    await screen.findByText("Momentum in the large caps.");

    expect(screen.queryByLabelText(/^(Harness|Model|Reasoning|Engine)/)).toBeNull();
    expect(screen.queryByRole("button", { name: /Attach/ })).toBeNull();
  });
});

describe("a refresh", () => {
  it("keeps the list, says Updating after 250 ms when the person comes back, and says nothing for a poll", async () => {
    jest.useFakeTimers();
    await open();
    await act(async () => undefined);
    expect(screen.getAllByText(/Ideas for Friday/).length).toBeGreaterThan(0);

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

    expect(screen.getAllByText(/Ideas for Friday/).length).toBeGreaterThan(0);
    expect(screen.getByText("Updating")).toBeTruthy();
  });
});

describe("what runs in the background", () => {
  it("sends nothing on a timer, with the app in front or in the background", async () => {
    jest.useFakeTimers();
    await open("s_scout_new");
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
