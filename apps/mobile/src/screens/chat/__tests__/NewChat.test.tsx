import { useEffect, useState } from "react";
import { AppState } from "react-native";
import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react-native";
import { RemoteError } from "../../../api/errors";
import { pairedAs } from "../../../connection/__tests__/connected";
import { useConnection } from "../../../connection/provider";
import type { NewChatDefaults } from "../../../design/contract/appPrefs";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { setWidth } from "../../app-shell/__tests__/width";
import { BOTS, botsPc, harness, message, session, withStreams } from "../../shared/__tests__/botsPc";
import { failure, trackAppState } from "../../shared/__tests__/pc";
import { FixedAppPrefs } from "../../shared/appPrefs";
import { NowProvider } from "../../shared/clock";
import { ChatScreen } from "../ChatScreen";
import type { ChatAddress } from "../newChat";

// A new chat over a paired computer, in the place it opens in: what it asks for, what the first message names, and that one
// press makes one chat whose reply runs to its end.

const mockPlace = { go: (_address: string): void => undefined };
jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return {
    useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]),
    useRouter: jest.fn(),
  };
});
jest.mock("../../../connection/provider", () => ({ useConnection: jest.fn() }));
jest.mock("../../app-shell/AppShell", () => ({ useOpenAddress: () => (address: string) => mockPlace.go(address), useShell: jest.fn() }));

const MODELS: Record<string, object[]> = {
  claude: [
    { id: "sonnet", name: "Sonnet 5.5", description: "The everyday choice", is_default: true, reasoning_levels: ["low", "medium", "high"] },
    { id: "opus", name: "Opus 5.5", description: "The deepest reasoning", is_default: false, reasoning_levels: ["low", "medium", "high"] },
  ],
  gemini: [{ id: "pro", name: "Gemini Pro", description: "", is_default: true, reasoning_levels: [] }],
};

let pc: ReturnType<typeof botsPc>;
let streams: ReturnType<typeof withStreams>;
let gone: string[];
let device = 0;

beforeEach(() => {
  pc = botsPc({ "chat models": (argv: string[]) => ({ harness: argv.at(-1), items: MODELS[argv.at(-1) ?? ""] ?? [], source: "live", note: null }) });
  streams = withStreams(pc);
  gone = [];
  device += 1;
  setWidth(390);
});

afterEach(async () => {
  jest.restoreAllMocks();
  jest.useRealTimers();
  await cleanup();
});

function Place({ start }: { start: ChatAddress }) {
  const [address, setAddress] = useState(start);
  useEffect(() => {
    mockPlace.go = (to) => {
      gone.push(to);
      setAddress(Object.fromEntries(new URL(to, "http://app").searchParams));
    };
  }, []);
  return <ChatScreen address={address} />;
}

async function open(address: ChatAddress = { new: "1" }, defaults: Partial<NewChatDefaults> = {}, screens = 1) {
  (useConnection as jest.Mock).mockReturnValue({
    state: "connected",
    transport: streams.transport,
    server: null,
    ...pairedAs({ deviceId: `d_${device}`, deviceName: "Pixel 8", serverName: "workstation", host: "192.168.1.20", port: 8765, pairedAt: "2026-12-01T00:00:00Z" }),
  });
  const view = await renderIn(
    <NowProvider now={new Date()}>
      <FixedAppPrefs part={{ newChat: { agent: null, harness: null, model: null, ...defaults } }}>
        {Array.from({ length: screens }, (_, at) => (
          <Place key={at} start={address} />
        ))}
      </FixedAppPrefs>
    </NowProvider>,
  );
  await act(async () => undefined);
  return view;
}

const box = () => screen.findByLabelText("Message");
const writeAndSend = async (text: string) => {
  await fireEvent.changeText(await box(), text);
  await fireEvent.press(screen.getByRole("button", { name: "Send" }));
};
const MADE = session("s_made", { title: "Paper overnight", bot_id: "father", message_count: 1 });
/** The computer has made the chat: it is in its list, with the first message in it. */
const made = async (text = "Hello") => {
  pc.answers["chat sessions show"] = { session: MADE, messages: [message("m_first", "s_made", "user", text, 0)] };
  await act(async () => streams.emit({ event: "start", call_id: "c1", seq: 1, session: MADE as never }));
};
const reply = message("m_reply", "s_made", "assistant", "Paper made 0.4 percent.", 0);
const finished = async () => {
  pc.answers["chat sessions show"] = { session: MADE, messages: [message("m_first", "s_made", "user", "Hello", 0), reply] };
  await act(async () => {
    streams.emit({ event: "result", ok: true, seq: 9, data: { message: reply, session: MADE } } as never);
    streams.finish({ ok: true, schema: "vt.chat.send.v1", data: {} } as never);
  });
};

describe("sending the first message", () => {
  it("NEWCHAT-R1 makes one chat for two quick taps on Send, and none again by itself", async () => {
    await open();
    await fireEvent.changeText(await box(), "Hello");
    const button = screen.getByRole("button", { name: "Send" });
    jest.useFakeTimers();
    await act(async () => {
      // Both presses are handled before the screen is drawn again.
      button.props.onClick?.();
      button.props.onClick?.();
    });
    expect(streams.streamed()).toEqual([["chat", "send", "--ndjson", "--new", "--bot", "father", "--", "new", "Hello"]]);

    // The computer answers at once. Until a quick second tap is over, nothing under it is Stop.
    await made();
    await act(async () => jest.advanceTimersByTimeAsync(400));
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
    await act(async () => jest.advanceTimersByTimeAsync(600));
    expect(gone).toEqual(["/chat?session=s_made"]);

    // The connection drops: the app follows the same call and sends nothing.
    await act(async () => streams.fail(new RemoteError("NETWORK", "Connection lost")));
    await act(async () => jest.advanceTimersByTimeAsync(60_000));
    expect(streams.streamed()).toHaveLength(1);
    expect(pc.sent().filter((argv) => argv[1] === "send" || argv[2] === "new")).toEqual([]);
  });

  it("NEWCHAT-R1 makes one chat when New chat is open twice and Send is pressed in both at once", async () => {
    await open({ new: "1" }, {}, 2);
    for (const field of await screen.findAllByLabelText("Message")) {
      await fireEvent.changeText(field, "Hello");
    }
    const [first, second] = screen.getAllByRole("button", { name: "Send" });
    await act(async () => {
      first?.props.onClick?.();
      second?.props.onClick?.();
    });
    expect(streams.streamed()).toHaveLength(1);
  });

  it("NEWCHAT-R1 makes no second chat when the first is not confirmed, until the person sends again", async () => {
    await open();
    await writeAndSend("Hello");
    await act(async () => streams.fail(new RemoteError("NETWORK", "Connection lost")));
    expect(streams.streamed()).toHaveLength(1);
    await fireEvent.press(await screen.findByRole("button", { name: "Send" }, { timeout: 3_000 }));
    expect(streams.streamed()).toHaveLength(2);
  });

  it("NEWCHAT-R2 keeps what was written when the computer refuses, and says why", async () => {
    await open();
    await writeAndSend("Hello");
    expect((await box()).props.editable).toBe(false);
    await act(async () => {
      streams.emit({ event: "error", error: { code: "BOT_DISABLED", message: "Chief of staff is off." } });
      streams.finish({ ok: false, schema: "vt.error.v1", error: { code: "BOT_DISABLED", message: "Chief of staff is off." } } as never);
    });

    expect(await screen.findByText("The chat did not start")).toBeTruthy();
    expect(screen.getByText("Chief of staff is off.")).toBeTruthy();
    expect((await box()).props).toMatchObject({ editable: true, value: "Hello" });
    expect(gone).toEqual([]);
  });

  it.each(["NETWORK", "TIMEOUT", "SERVER", "BAD_RESPONSE"] as const)("NEWCHAT-R2 calls the chat not confirmed after %s, and keeps what was written", async (kind) => {
    await open();
    await writeAndSend("Hello");
    await act(async () => streams.fail(new RemoteError(kind, "No answer", kind === "SERVER" ? 502 : 0)));

    expect(await screen.findByText("The computer did not confirm the chat")).toBeTruthy();
    expect(screen.getByText("It may have started. Look in Chats before you send it again.")).toBeTruthy();
    expect(screen.queryByText("The chat did not start")).toBeNull();
    expect((await box()).props.value).toBe("Hello");
  });

  it("NEWCHAT-R2 calls it not started when the request never left for the command", async () => {
    await open();
    await writeAndSend("Hello");
    await act(async () => streams.fail(new RemoteError("TOO_MANY_CALLS", "Too many calls are running.")));
    expect(await screen.findByText("The chat did not start")).toBeTruthy();
    expect(screen.getByText("Too many calls are running.")).toBeTruthy();
  });

  it("NEWCHAT-R2 keeps the text and the reason for a person who went back to the list meanwhile", async () => {
    await open();
    await writeAndSend("Hello");
    await fireEvent.press(screen.getByRole("button", { name: "Chats" }));
    await act(async () => streams.fail(new RemoteError("NETWORK", "Connection lost")));
    await fireEvent.press(await screen.findByRole("button", { name: "New chat" }));

    expect((await box()).props.value).toBe("Hello");
    expect(screen.getByText("The computer did not confirm the chat")).toBeTruthy();
  });

  it("NEWCHAT-R3 opens the chat with the message, and its reply runs to the end", async () => {
    await open();
    await writeAndSend("Hello");
    await made();
    await act(async () => streams.emit({ event: "delta", text: "Paper made", seq: 2 }));

    expect(await screen.findByText("Paper made", undefined, { timeout: 3_000 })).toBeTruthy();
    expect(screen.getByText("Hello")).toBeTruthy();
    expect(gone).toEqual(["/chat?session=s_made"]);
    await finished();
    expect(await screen.findByText("Paper made 0.4 percent.")).toBeTruthy();
    expect(streams.cancels).not.toHaveBeenCalled();
    expect(streams.streamed()).toHaveLength(1);
  });

  it("NEWCHAT-R3 goes on while the person is at the list, and is in the chat when it opens again", async () => {
    await open();
    await writeAndSend("Hello");
    await made();
    await screen.findByRole("button", { name: "Stop" }, { timeout: 3_000 });
    await fireEvent.press(screen.getByRole("button", { name: "Chats" }));
    await act(async () => streams.emit({ event: "delta", text: "Paper made", seq: 2 }));
    expect(streams.cancels).not.toHaveBeenCalled();

    await act(async () => mockPlace.go("/chat?session=s_made"));
    expect(await screen.findByText("Paper made")).toBeTruthy();
    await finished();
    expect(await screen.findByText("Paper made 0.4 percent.")).toBeTruthy();
  });

  it("opens when the person is back, not while another app is in front", async () => {
    const app = trackAppState(AppState, jest.spyOn);
    await open();
    await writeAndSend("Hello");
    await act(async () => app.send("background"));
    await made();
    await act(async () => new Promise((resolve) => setTimeout(resolve, 900)));
    expect(gone).toEqual([]);

    await act(async () => app.send("active"));
    await waitFor(() => expect(gone).toEqual(["/chat?session=s_made"]));
  });

  it("does not pull the person back from the list: the chat waits there", async () => {
    await open();
    await writeAndSend("Hello");
    await fireEvent.press(screen.getByRole("button", { name: "Chats" }));
    pc.answers["chat sessions list"] = { items: [MADE] };
    await made();
    await waitFor(() => expect(screen.getByRole("button", { name: /Paper overnight/ })).toBeTruthy());
    expect(gone).toEqual(["/chat"]);
    // What was sent is not offered again.
    await fireEvent.press(screen.getByRole("button", { name: "New chat" }));
    expect((await box()).props.value).toBe("");
  });
});

describe("what the first message names", () => {
  it("a chat with a chosen model: harness, model and reasoning level", async () => {
    await open();
    await fireEvent.press(await screen.findByRole("button", { name: /^Sonnet 5\.5.*Model and permissions$/ }));
    await fireEvent.press(screen.getByRole("button", { name: /Opus 5\.5/ }));
    await fireEvent.press(screen.getByRole("button", { name: /Reasoning level/ }));
    await fireEvent.press(screen.getByRole("button", { name: /High/ }));
    await fireEvent.press(screen.getByText("Done"));
    expect(screen.getByRole("button", { name: "Opus 5.5, High. Model and permissions" })).toBeTruthy();
    await writeAndSend("Hello");

    expect(streams.streamed()).toEqual([["chat", "send", "--ndjson", "--new", "--bot", "father", "--harness", "claude", "--model", "opus", "--reasoning", "high", "--", "new", "Hello"]]);
  });

  it("another agent, and the text stays; a plain chat names the harness", async () => {
    await open();
    await fireEvent.changeText(await box(), "Hello");
    await fireEvent.press(screen.getByRole("button", { name: /Change who answers/ }));
    const sheet = within(screen.getByTestId("bottom-sheet"));
    expect(sheet.getByRole("button", { name: /Trader/ })).toBeDisabled();
    await fireEvent.press(sheet.getByRole("button", { name: /Scout/ }));
    expect(screen.queryByTestId("bottom-sheet")).toBeNull();
    expect(screen.getByRole("button", { name: "Scout. Change who answers" })).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: /Change who answers/ }));
    await fireEvent.press(screen.getByRole("button", { name: /Plain chat/ }));
    expect((await box()).props.value).toBe("Hello");
    await fireEvent.press(screen.getByRole("button", { name: "Send" }));

    expect(streams.streamed()).toEqual([["chat", "send", "--ndjson", "--new", "--harness", "claude", "--", "new", "Hello"]]);
  });

  it("the device's own defaults", async () => {
    await open({ new: "1" }, { agent: "analyst", harness: "gemini", model: "pro" });
    expect(await screen.findByRole("button", { name: "Analyst. Change who answers" })).toBeTruthy();
    await writeAndSend("Hello");
    expect(streams.streamed()[0]).toEqual(["chat", "send", "--ndjson", "--new", "--bot", "analyst", "--harness", "gemini", "--model", "pro", "--", "new", "Hello"]);
  });

  it("the agent and the words of the address, sent only by Send", async () => {
    await open({ new: "1", agent: "scout", draft: "How is paper?" });
    expect((await box()).props.value).toBe("How is paper?");
    expect(streams.streamed()).toEqual([]);
    await fireEvent.press(screen.getByRole("button", { name: "Send" }));
    expect(streams.streamed()[0]).toEqual(["chat", "send", "--ndjson", "--new", "--bot", "scout", "--", "new", "How is paper?"]);
  });

  it("nothing a flag could be hidden in", async () => {
    pc.answers["bots list"] = { items: [{ ...BOTS[0], id: "--harness" }], total: 1 };
    await open();
    await writeAndSend("Hello");
    expect(await screen.findByText("The chat did not start")).toBeTruthy();
    expect(streams.streamed()).toEqual([]);
  });
});

describe("what it reads", () => {
  it("the agents, the harnesses and the models of the one that answers; it makes nothing", async () => {
    await open();
    await box();
    expect(pc.sent().map((argv) => argv.join(" ")).sort()).toEqual(["bots list", "chat harnesses list", "chat models -- claude"]);
  });

  it("works with a computer whose models did not come: the harness answers with its own", async () => {
    pc.answers["chat models"] = failure("CONFIG", "no models");
    pc.answers["chat harnesses"] = { items: [harness("claude", { display_name: "Claude Code" })] };
    await open();
    expect(await screen.findByRole("button", { name: "Claude Code. Model and permissions" })).toBeTruthy();
    await writeAndSend("Hello");
    expect(streams.streamed()).toHaveLength(1);
  });

  it("knows a harness that is not signed in, and lets the person pick another", async () => {
    pc.answers["chat harnesses"] = { items: [harness("claude", { state: "needs-login" }), harness("gemini", { display_name: "Gemini" })] };
    await open();
    expect(await screen.findByText("Set up on your PC")).toBeTruthy();
    // The words name no command to type.
    expect(screen.queryByText(/vth |--/)).toBeNull();
    await fireEvent.press(screen.getByRole("button", { name: /Model and permissions$/ }));
    await fireEvent.press(screen.getByRole("button", { name: /Switch harness/ }));
    await fireEvent.press(screen.getByRole("button", { name: /Gemini/ }));
    expect(screen.queryByText("Set up on your PC")).toBeNull();
  });
});
