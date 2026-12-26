import { AppState } from "react-native";
import { act, cleanup, fireEvent, screen } from "@testing-library/react-native";
import { pairedAs } from "../../../connection/__tests__/connected";
import { useConnection } from "../../../connection/provider";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { setWidth } from "../../app-shell/__tests__/width";
import { ago, botInfo, session } from "../../shared/__tests__/botsPc";
import { failure, makePc, type Answer, type Pc } from "../../shared/__tests__/pc";
import { textOf } from "../../shared/__tests__/states";
import { Chats, type ChatsProps } from "../Chats";
import { CHATS_MS } from "../chats";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]) };
});
jest.mock("../../../connection/provider", () => ({ useConnection: jest.fn() }));

// The Chats list over a paired computer: the chats of every agent, newest news read out, the search and the filters kept.

const work = (state: string, activity: string | null = null) => ({ state, activity, since: ago(3), needs: null }) as never;
const SESSIONS = [
  session("s_run", { title: "Weekly sweep", bot_id: "scout", work: work("working", "web") }),
  session("s_ask", { title: "Morning check", bot_id: "scout", work: work("waiting") }),
  session("s_done", { title: "Last week", bot_id: "gone", work: work("done") }),
  session("s_new", { title: "Not started", bot_id: null, work: null, updated_at: ago(30) }),
];

let device = 0;
const draw = async (pc: Pc, props: Partial<ChatsProps> = {}, id = `d_${(device += 1)}`) => {
  (useConnection as jest.Mock).mockReturnValue({
    state: "connected",
    transport: pc.transport,
    server: null,
    ...pairedAs({ deviceId: id, deviceName: "Pixel 8", serverName: "workstation", host: "192.168.1.20", port: 8765, pairedAt: ago(9000) }),
  });
  const view = await renderIn(<Chats onOpen={jest.fn()} onNew={jest.fn()} {...props} />);
  await act(async () => undefined);
  return view;
};
const pcOf = (answers: Record<string, Answer> = {}) => makePc({ "chat sessions": { items: SESSIONS }, "bots list": { items: [botInfo("scout")] }, ...answers });
const rows = () => screen.getAllByRole("button", { name: /Weekly|Morning|Last|Not started/ }).map(textOf);

beforeEach(() => {
  setWidth(390);
  jest.spyOn(AppState, "addEventListener").mockImplementation((() => ({ remove: () => undefined })) as never);
});
afterEach(async () => {
  jest.useRealTimers();
  await cleanup();
});

describe("the Chats list", () => {
  it("has what waits first, then what works, then the newest, with who answers", async () => {
    const onOpen = jest.fn();
    await draw(pcOf(), { onOpen });
    expect(rows()).toEqual([
      expect.stringMatching(/Morning check.*Asks for your approval.*Scout/),
      expect.stringMatching(/Weekly sweep.*Looking on the web.*Scout/),
      expect.stringMatching(/Last week.*Done.*gone/),
      expect.stringMatching(/Not started.*Plain chat/),
    ]);
    await fireEvent.press(screen.getByRole("button", { name: /Morning check/ }));
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ id: "s_ask" }));
  });

  it("opens with what waits when the address asks for it", async () => {
    await draw(pcOf(), { show: "waiting" });
    expect(rows()).toHaveLength(1);
    expect(screen.getByText("1 of 4 chats")).toBeTruthy();
  });

  it("says when a chat starts to wait", async () => {
    jest.useFakeTimers();
    const pc = pcOf();
    await draw(pc);
    expect(screen.queryByText(/ waits for you\.$/)).toBeNull();
    pc.answers["chat sessions"] = { items: SESSIONS.map((one) => (one.id === "s_run" ? { ...one, work: work("waiting") } : one)) };
    await act(async () => jest.advanceTimersByTimeAsync(CHATS_MS + 10));
    expect(screen.getByText("Weekly sweep waits for you.")).toBeTruthy();
  });

  it("keeps the search and the filters of a computer, and starts afresh on another", async () => {
    const first = await draw(pcOf(), {}, "d_kept");
    await fireEvent.changeText(screen.getByLabelText("Search chats"), "week");
    expect(rows()).toHaveLength(2);
    await first.unmount();
    const second = await draw(pcOf(), {}, "d_kept");
    expect(rows()).toHaveLength(2);
    await second.unmount();
    await draw(pcOf(), {}, "d_other");
    expect(rows()).toHaveLength(4);
  });

  it("lists the chats without names when the agents do not load, and says when the chats do not", async () => {
    const view = await draw(pcOf({ "bots list": failure("INTERNAL", "Busy.") }));
    expect(rows()).toHaveLength(4);
    await view.unmount();
    const pc = pcOf({ "chat sessions": failure("INTERNAL", "The chats are busy.") });
    await draw(pc);
    expect(screen.getByText("The chats are busy.")).toBeTruthy();
    pc.answers["chat sessions"] = { items: SESSIONS };
    await act(async () => void (await fireEvent.press(screen.getByRole("button", { name: "Try again" }))));
    expect(rows()).toHaveLength(4);
  });
});
