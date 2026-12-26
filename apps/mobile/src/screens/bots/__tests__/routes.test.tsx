import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react-native";
import { useLocalSearchParams } from "expo-router";
import AgentsRoute from "../../../../app/(tabs)/agents/index";
import BotRoute from "../../../../app/(tabs)/bots/[id]/index";
import BotChatRoute from "../../../../app/(tabs)/bots/[id]/chat";
import BotMemoryRoute from "../../../../app/(tabs)/bots/[id]/memory";
import BotSchedulesRoute from "../../../../app/(tabs)/bots/[id]/schedules";
import ScheduleRoute from "../../../../app/(tabs)/bots/[id]/schedule/[sid]";
import ChatRoute from "../../../../app/(tabs)/chat/index";
import SessionRoute from "../../../../app/(tabs)/chat/[session]";
import { pairedAs } from "../../../connection/__tests__/connected";
import { useConnection } from "../../../connection/provider";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { setWidth } from "../../app-shell/__tests__/width";
import { NowProvider } from "../../shared/clock";
import { botsPc } from "./pc";

const mockOpen = jest.fn();
const mockRouter = { back: jest.fn(), canGoBack: jest.fn(() => true), navigate: jest.fn(), replace: jest.fn() };

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return {
    useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]),
    useRouter: () => mockRouter,
    useLocalSearchParams: jest.fn(),
    Stack: { Screen: () => null },
  };
});
jest.mock("../../../connection/provider", () => ({ useConnection: jest.fn() }));
jest.mock("../../app-shell/AppShell", () => ({
  AppShell: ({ children }: { children: unknown }) => children,
  useOpenAddress: () => mockOpen,
}));

// Every route of the Bots and Chat tabs of today still resolves (Spec 30 section 14.9): each opens its screen from
// its address.

let pc: ReturnType<typeof botsPc>;

beforeEach(() => {
  jest.clearAllMocks();
  pc = botsPc();
  (useConnection as jest.Mock).mockReturnValue({ state: "connected", transport: pc.transport, ...pairedAs({ deviceId: "d_1", deviceName: "Pixel 8", serverName: "workstation", host: "192.168.1.20", port: 8765, pairedAt: "2026-12-01T00:00:00Z" }) });
  (useLocalSearchParams as jest.Mock).mockReturnValue({});
  setWidth(390);
});

afterEach(async () => {
  await cleanup();
});

const show = (element: React.ReactElement) => renderIn(<NowProvider now={new Date()}>{element}</NowProvider>);
const params = (value: Record<string, string>) => (useLocalSearchParams as jest.Mock).mockReturnValue(value);

describe("the Bots tab", () => {
  it("/agents lists the bots, and a bot opens its page", async () => {
    await show(<AgentsRoute />);

    await fireEvent.press(await screen.findByRole("button", { name: /Open Scout$/ }));

    expect(mockOpen).toHaveBeenCalledWith("/bots/scout");
  });

  it("/bots/<id> opens the bot, and its Back goes to the list", async () => {
    params({ id: "analyst" });
    await show(<BotRoute />);

    expect(await screen.findByRole("button", { name: /^Chat/ })).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: /Bots/ }));
    expect(mockRouter.back).toHaveBeenCalled();
  });

  it("/bots/<id>/memory opens the bot's page with its memory files, read only", async () => {
    params({ id: "analyst" });
    await show(<BotMemoryRoute />);

    expect(await screen.findByText("notes.md")).toBeTruthy();
    expect(screen.queryByText(/Save|Edit/)).toBeNull();
  });

  it("/bots/<id>/schedules lists the bot's schedules", async () => {
    params({ id: "analyst" });
    await show(<BotSchedulesRoute />);

    expect(await screen.findByRole("button", { name: /Open Schedule morning$/ })).toBeTruthy();
  });

  it("/bots/<id>/schedule/<sid> opens the schedule", async () => {
    params({ id: "analyst", sid: "morning" });
    await show(<ScheduleRoute />);

    expect(await screen.findByText("Summarise the open positions.")).toBeTruthy();
  });

  it("/bots/<id>/chat opens the bot's latest chat in Chat, replacing itself", async () => {
    params({ id: "scout" });
    await show(<BotChatRoute />);

    await waitFor(() => expect(mockRouter.replace).toHaveBeenCalledWith("/chat?session=s_scout_new"));
  });

  it("/bots/<id>/chat starts a chat with a bot that has none", async () => {
    params({ id: "loner" });
    await show(<BotChatRoute />);

    await waitFor(() => expect(mockRouter.replace).toHaveBeenCalledWith("/chat?session=s_new"));
    expect(pc.sent().filter((argv) => argv[2] === "new")).toEqual([["chat", "sessions", "new", "--bot", "loner"]]);
  });
});

describe("the Chat routes", () => {
  it("/chat lists the chats", async () => {
    await show(<ChatRoute />);

    expect(await screen.findByText("Ideas for Friday")).toBeTruthy();
  });

  it("/chat?session=<id> opens that chat", async () => {
    params({ session: "s_scout_new" });
    await show(<ChatRoute />);

    expect(await screen.findByText("Momentum in the large caps.")).toBeTruthy();
  });

  it("/chat?new=1 starts a new one", async () => {
    params({ new: "1", draft: "How is paper?" });
    await show(<ChatRoute />);

    expect((await screen.findByLabelText("Message")).props.value).toBe("How is paper?");
  });

  it("/chat/<session> opens that chat too", async () => {
    params({ session: "s_scout_new" });
    await show(<SessionRoute />);

    expect(await screen.findByText("Momentum in the large caps.")).toBeTruthy();
  });
});

describe("no PC is paired", () => {
  it("says so on the list instead of failing", async () => {
    (useConnection as jest.Mock).mockReturnValue({ state: "unpaired", transport: null });

    await show(<AgentsRoute />);

    expect(await screen.findByText("Not paired with a PC.")).toBeTruthy();
  });
});
