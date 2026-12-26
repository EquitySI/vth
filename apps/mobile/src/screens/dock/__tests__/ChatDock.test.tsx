import { act, cleanup, fireEvent, screen, waitFor } from "@testing-library/react-native";
import { Text } from "react-native";
import { useConnection } from "../../../connection/provider";
import { Screen } from "../../../design/primitives";
import { noop, renderIn, wrap } from "../../../design/primitives/__tests__/harness";
import { setWidth } from "../../app-shell/__tests__/width";
import { AppShellView } from "../../app-shell/AppShellView";
import { MESSAGES, SESSIONS, botsPc, message, session, withStreams } from "../../bots/__tests__/pc";
import { NowProvider } from "../../shared/clock";
import { useChatPanel } from "../useChatPanel";

let mockPath = "/bots";
const mockNavigate = jest.fn();

jest.mock("expo-router", () => ({ usePathname: () => mockPath, useRouter: jest.fn() }));
jest.mock("../../../connection/provider", () => ({ useConnection: jest.fn() }));
jest.mock("../../app-shell/AppShell", () => ({ useOpenAddress: () => mockNavigate }));

// S-25: the chat side panel from 1 100 pt on every view but Chat (Spec 39 section 9.3). The shell draws it from its
// own `chatPanel` slot; the panel is the bot's chat with the same `chat send` as Chat, no page and no picker.

const FATHER_CHAT = session("s_father", { title: "Morning brief", bot_id: "father", updated_at: new Date().toISOString() });

let pc: ReturnType<typeof botsPc>;
let streams: ReturnType<typeof withStreams>;

beforeEach(() => {
  jest.clearAllMocks();
  mockPath = "/bots";
  pc = botsPc({
    "chat sessions list": () => ({ items: [FATHER_CHAT, ...SESSIONS] }),
    "chat sessions show": (argv: string[]) => ({ session: FATHER_CHAT, messages: argv[argv.length - 1] === "s_father" ? [message("m_f1", "s_father", "assistant", "Good morning. Three things need you.", 3)] : MESSAGES }),
  });
  streams = withStreams(pc);
  (useConnection as jest.Mock).mockReturnValue({ state: "connected", transport: streams.transport });
  setWidth(390);
});

afterEach(async () => {
  await cleanup();
  setWidth(390);
});

function Shell() {
  const panel = useChatPanel();
  return (
    <NowProvider now={new Date()}>
      <AppShellView
        address={mockPath}
        onOpen={noop}
        connection="connected"
        serverName="workstation"
        host="100.101.102.103:8765"
        onRetry={noop}
        hasAccount
        needsAuth={0}
        alerts={null}
        shell={{
          server: { ok: true, version: "0.3.0" },
          server_name: "workstation",
          jobs: { running: 0, queued: 0 },
          paper: { state: "none", session_id: null },
          live: { live: 0, halted: 0, needs_auth: 0 },
          accounts: [],
          remote: { running: true, devices_active: 0, pending_codes: 0 },
          alerts: { unread: 0, worst: null, newest: null },
          update: null,
          locale: "en",
          theme: "auto",
        }}
        theme="auto"
        onTheme={noop}
        chatPanel={panel}
      >
        <Screen title="Bots" large host views>
          <Text>Bots body</Text>
        </Screen>
      </AppShellView>
    </NowProvider>
  );
}

const draw = (width: number, path = "/bots") => {
  mockPath = path;
  setWidth(width);
  return renderIn(<Shell />);
};

describe("where the panel shows", () => {
  it("shows from 1 100 pt with the chief of staff's newest chat", async () => {
    await draw(1100);

    expect(await screen.findByText("Good morning. Three things need you.")).toBeTruthy();
    expect(screen.getByLabelText("Chat")).toBeTruthy();
    expect(screen.getByText("Chief of staff")).toBeTruthy();
  });

  it("shows nothing below 1 100 pt, and asks the PC for nothing", async () => {
    await draw(1099);

    expect(screen.getByText("Bots body")).toBeTruthy();
    expect(screen.queryByLabelText("Chat")).toBeNull();
    expect(screen.queryByText("Good morning. Three things need you.")).toBeNull();
    expect(pc.run).not.toHaveBeenCalled();
    await cleanup();
    await draw(390);
    expect(screen.queryByLabelText("Chat")).toBeNull();
    expect(pc.run).not.toHaveBeenCalled();
  });

  it("shows on a view of Bots and not on Chat", async () => {
    await draw(1200, "/bots/scout");
    expect(await screen.findByText("Good morning. Three things need you.")).toBeTruthy();
    await cleanup();
    pc.run.mockClear();

    await draw(1200, "/chat");
    expect(screen.getByText("Bots body")).toBeTruthy();
    expect(screen.queryByLabelText("Chat")).toBeNull();
    expect(pc.run).toHaveBeenCalledTimes(0);
  });

  it("shows nothing while no PC is paired", async () => {
    (useConnection as jest.Mock).mockReturnValue({ state: "unpaired", transport: null });

    await draw(1200);

    expect(screen.queryByLabelText("Chat")).toBeNull();
  });

  it("hides on Close until another view opens", async () => {
    const view = await draw(1200);
    await screen.findByText("Good morning. Three things need you.");

    await fireEvent.press(screen.getByRole("button", { name: "Close the dock" }));
    expect(screen.queryByLabelText("Chat")).toBeNull();

    mockPath = "/live";
    view.rerender(wrap(<Shell />));
    expect(await screen.findByText("Good morning. Three things need you.")).toBeTruthy();
  });
});

describe("the chat in the panel", () => {
  it("sends the same `chat send` as Chat: no page, no harness, model or reasoning flag", async () => {
    await draw(1200);
    await screen.findByText("Good morning. Three things need you.");

    await fireEvent.changeText(screen.getByLabelText("Message"), "What first?");
    await fireEvent.press(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => expect(streams.streamed()).toEqual([["chat", "send", "--ndjson", "--", "s_father", "What first?"]]));
    expect(screen.queryByLabelText(/^(Harness|Model|Reasoning|Engine|Attach)/)).toBeNull();
    expect(streams.streamed()[0]?.some((word) => /context|harness|model|reasoning/.test(word))).toBe(false);
    await act(async () => {
      streams.emit({ event: "start", call_id: "c1", seq: 1, session: { id: "s_father" } });
      streams.emit({ event: "delta", text: "The alerts.", seq: 2 });
    });
    expect(await screen.findByText(/The alerts\./)).toBeTruthy();
    await act(async () => {
      streams.emit({ event: "result", ok: true, seq: 3, data: { message: message("m_f3", "s_father", "assistant", "The alerts first.", 0), session: { id: "s_father" } } });
      streams.finish({ ok: true, schema: "vt.chat.send.v1", data: {} } as never);
    });
    expect(await screen.findByText("The alerts first.")).toBeTruthy();
  });

  it("SEND-R1 sends one message for two quick taps on Send, and stops nothing", async () => {
    await draw(1200);
    await screen.findByText("Good morning. Three things need you.");
    await fireEvent.changeText(screen.getByLabelText("Message"), "What first?");

    const button = screen.getByRole("button", { name: "Send" });
    await act(async () => {
      // Both presses are handled before the panel is drawn again.
      button.props.onClick?.();
      button.props.onClick?.();
    });
    await fireEvent.press(screen.getByRole("button", { name: /^(Sending|Stop)$/ }));

    expect(streams.streamed()).toHaveLength(1);
    expect(streams.cancels).not.toHaveBeenCalled();
  });

  it("opens the chat in Chat", async () => {
    await draw(1200);
    await screen.findByText("Good morning. Three things need you.");

    await fireEvent.press(screen.getByRole("button", { name: "Open in Chat" }));

    expect(mockNavigate).toHaveBeenCalledWith("/chat?session=s_father");
  });
});
