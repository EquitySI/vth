import { AppState } from "react-native";
import { act, cleanup, fireEvent, screen, within } from "@testing-library/react-native";
import FeedRoute from "../../../../app/(tabs)/index";
import { pairedAs } from "../../../connection/__tests__/connected";
import { useConnection } from "../../../connection/provider";
import { renderIn, wrap } from "../../../design/primitives/__tests__/harness";
import { FixedAppPrefs } from "../../shared/appPrefs";
import { useAlertCounts } from "../../../features/alerts/AlertCountsProvider";
import { useOpenAddress } from "../../app-shell/AppShell";
import { setWidth } from "../../app-shell/__tests__/width";
import { ago, botInfo, session } from "../../shared/__tests__/botsPc";
import { failure, type Answer, type Pc } from "../../shared/__tests__/pc";
import { textOf } from "../../shared/__tests__/states";
import { livePc, wordsOf } from "../../trading-shared/__tests__/pc";
import { CHATS_MS } from "../../chats/chats";
import { alert } from "./feedParts";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});
jest.mock("../../../connection/provider", () => ({ useConnection: jest.fn() }));
jest.mock("../../../features/alerts/AlertCountsProvider", () => ({ useAlertCounts: jest.fn() }));
jest.mock("../../app-shell/AppShell", () => ({ useOpenAddress: jest.fn(), useShell: jest.fn() }));

// The Feed over a paired computer: what it reads, how it leads to what waits, and what an older computer leaves out.

const open = jest.fn();
const work = (state: string, over: object = {}) => ({ state, activity: null, since: ago(3), needs: null, ...over });
const SESSIONS = [
  session("s_ask", { title: "Morning check", bot_id: "scout", work: work("waiting", { needs: { kind: "confirm", command: "vth jobs clear --all", at: ago(3) } }) as never }),
  session("s_run", { title: "Weekly sweep", bot_id: "scout", work: work("working", { activity: "command" }) as never }),
  session("s_old", { title: "Last week", bot_id: null, work: null }),
];
const BOTS = [
  botInfo("father", { name: "Chief of staff", kind: "father", avatar: { style: 1, tint: null, picture: null } as never }),
  botInfo("scout", { name: "Scout", replying: true, paused: false, avatar: { style: 3, tint: 2, picture: null } as never }),
];
const ALERTS = { unread: 1, worst: "critical", newest: "al_9", total: 1, next: null, items: [alert("al_9", "okx:main", 1, { severity: "critical" })] };

const pcOf = (answers: Record<string, Answer> = {}) => livePc({ "chat sessions": { items: SESSIONS }, "bots list": { items: BOTS }, "alerts list": ALERTS, ...answers });

const connect = (pc: Pc, state = "connected") =>
  (useConnection as jest.Mock).mockReturnValue({
    state,
    transport: pc.transport,
    server: null,
    ...pairedAs({ deviceId: "d_1", deviceName: "Pixel 8", serverName: "workstation", host: "100.101.102.103", port: 8765, pairedAt: ago(9000) }),
  });
const counts = (unread: number, newest: string | null) => (useAlertCounts as jest.Mock).mockReturnValue({ counts: { unread, worst: null, newest }, state: "ready", refresh: jest.fn() });

const draw = async (pc: Pc) => {
  connect(pc);
  const view = await renderIn(<FeedRoute />);
  await act(async () => undefined);
  return view;
};
const rowsOf = (label: string) => within(screen.getByLabelText(label)).getAllByRole("button");
const calls = (pc: Pc, words: string) => pc.sent().filter((argv) => wordsOf(argv) === words);

beforeEach(() => {
  jest.clearAllMocks();
  setWidth(390);
  jest.spyOn(AppState, "addEventListener").mockImplementation((() => ({ remove: () => undefined })) as never);
  (useOpenAddress as jest.Mock).mockReturnValue(open);
  counts(1, "al_9");
});

afterEach(async () => {
  jest.useRealTimers();
  await cleanup();
});

describe("the Feed", () => {
  it("leads to the chat that waits, and never shows the command it asks about", async () => {
    await draw(pcOf());
    const [need] = rowsOf("Waiting for you");
    expect(textOf(need!)).toContain("Asks for your approval");
    expect(screen.queryByText(/vth jobs/)).toBeNull();
    await fireEvent.press(need!);
    expect(open).toHaveBeenLastCalledWith("/chat?session=s_ask");
    await fireEvent.press(screen.getByRole("button", { name: "See all that waits for you" }));
    expect(open).toHaveBeenLastCalledWith("/chat?show=waiting");
  });

  it("shows what works, the agent at work first, and the one computer of this device", async () => {
    await draw(pcOf());
    expect(textOf(rowsOf("Active chats")[0]!)).toMatch(/Weekly sweep.*Running a command.*Scout/);
    expect(textOf(rowsOf("Agents")[0]!)).toMatch(/Scout.*1 working.*/);
    expect(rowsOf("Agents")).toHaveLength(2);
    expect(textOf(rowsOf("Computers")[0]!)).toMatch(/workstation.*Connected.*VPN/);
  });

  it.each(["chats", "settings"] as const)("opens an agent at its %s when the person chose that", async (agentView) => {
    connect(pcOf());
    await renderIn(
      <FixedAppPrefs part={{ agentView }}>
        <FeedRoute />
      </FixedAppPrefs>,
    );
    await act(async () => undefined);
    await fireEvent.press(rowsOf("Agents")[0]!);
    expect(open).toHaveBeenLastCalledWith(`/agents/scout?tab=${agentView}`);
  });

  it("asks for three unread alerts, and again only when the counts of the app say something else", async () => {
    const pc = pcOf();
    const view = await draw(pc);
    expect(calls(pc, "alerts list")).toEqual([["alerts", "list", "--unread", "--limit", "3"]]);
    await view.rerender(wrap(<FeedRoute />));
    expect(calls(pc, "alerts list")).toHaveLength(1);
    counts(2, "al_10");
    await view.rerender(wrap(<FeedRoute />));
    await act(async () => undefined);
    expect(calls(pc, "alerts list")).toHaveLength(2);
  });

  it("keeps the other cards when one part fails, and reads only that part again", async () => {
    const pc = pcOf({ "connectors accounts": failure("INTERNAL", "The accounts are busy.") });
    await draw(pc);
    expect(screen.getByText("The accounts did not load")).toBeTruthy();
    expect(rowsOf("Waiting for you")).toHaveLength(1);
    const before = pc.sent().length;
    await act(async () => void (await fireEvent.press(screen.getByRole("button", { name: "Try again" }))));
    expect(pc.sent().slice(before).map(wordsOf)).toEqual(["connectors accounts"]);
  });

  it("starts a chat with the words that were typed", async () => {
    await draw(pcOf());
    await fireEvent.press(screen.getByRole("button", { name: "Search or start new" }));
    await fireEvent.changeText(screen.getByLabelText("Search chats and agents"), "sweep & check");
    await fireEvent.press(screen.getByRole("button", { name: 'New chat with "sweep & check"' }));
    expect(open).toHaveBeenLastCalledWith("/chat?new=1&draft=sweep%20%26%20check");
    expect(screen.queryByTestId("bottom-sheet")).toBeNull();
  });

  it("reads the chats again every 15 seconds while it is open", async () => {
    jest.useFakeTimers();
    const pc = pcOf();
    await draw(pc);
    expect(calls(pc, "chat sessions")).toHaveLength(1);
    await act(async () => jest.advanceTimersByTimeAsync(CHATS_MS + 10));
    expect(calls(pc, "chat sessions")).toHaveLength(2);
    expect(calls(pc, "bots list")).toHaveLength(1);
  });

  it("reads everything again when the connection is back", async () => {
    const pc = pcOf();
    connect(pc, "unreachable");
    const { rerender } = await renderIn(<FeedRoute />);
    await act(async () => undefined);
    const before = pc.sent().length;
    connect(pc, "connected");
    await rerender(wrap(<FeedRoute />));
    await act(async () => undefined);
    expect(pc.sent().slice(before).map(wordsOf).sort()).toEqual(["alerts list", "bots list", "chat sessions", "connectors accounts"]);
  });

  it("leaves out what waits and what is active on a computer that does not say, and draws its own marks", async () => {
    const plain = SESSIONS.map(({ work: _work, ...rest }) => rest);
    const older = BOTS.map(({ avatar: _avatar, replying: _replying, paused: _paused, ...rest }) => rest);
    await draw(pcOf({ "chat sessions": { items: plain }, "bots list": { items: older }, "alerts list": failure("FORBIDDEN_COMMAND", "Not allowed.") }));
    for (const card of ["Waiting for you", "Active chats", "Alerts"]) {
      expect(screen.queryByText(card)).toBeNull();
    }
    expect(textOf(rowsOf("Agents").find((row) => textOf(row).includes("Scout"))!)).toContain("Morning check");
    expect(rowsOf("Computers")).toHaveLength(1);
  });
});
