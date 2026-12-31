import { AppState, type AppStateStatus } from "react-native";
import { act, cleanup, fireEvent, renderRouter, screen, waitFor, within } from "expo-router/testing-library";
import * as Linking from "expo-linking";
import RootLayout from "../../../../app/_layout";
import TabsLayout from "../../../../app/(tabs)/_layout";
import FeedRoute from "../../../../app/(tabs)/index";
import ActivityRoute from "../../../../app/(tabs)/activity";
import AgentRoute from "../../../../app/(tabs)/agents/[id]";
import AgentsRoute from "../../../../app/(tabs)/agents/index";
import SchedulesRoute from "../../../../app/(tabs)/agents/schedules";
import SessionRoute from "../../../../app/(tabs)/chat/[session]";
import ChatRoute from "../../../../app/(tabs)/chat/index";
import ComputersRoute from "../../../../app/(tabs)/computers/index";
import LiveRoute from "../../../../app/(tabs)/live";
import SettingsPageRoute from "../../../../app/(tabs)/settings/[page]";
import UsageRoute from "../../../../app/(tabs)/usage";
import PairRoute from "../../../../app/pair";
import { networkOf as mockNetworkOf, newPc, pairingWith, secureItems, type FakePc } from "../../../connection/__tests__/pcs";
import { LIST_KEY, entryKey } from "../../../connection/store";
import { setWidth } from "../../app-shell/__tests__/width";
import { DRIFT, account, doctor, orders, snapshot } from "../../trading-shared/__tests__/pc";

// The computer the app is on ends the pairing while another one can still be used: every page says it once, in the banner with
// Pair it again, and none says that it did not load or offers to try again, over the real router, shell, screens and store.

const mockPcs: Record<string, FakePc> = {};
jest.mock("expo/fetch", () => ({ fetch: (url: string, init: object) => mockNetworkOf(mockPcs)(url, init) }));
jest.mock("expo-secure-store");

const ENDED = "desk does not accept this device any more";
let desk: FakePc;
let front: ((state: AppStateStatus) => void)[] = [];

const ROUTES = {
  _layout: RootLayout,
  pair: PairRoute,
  "(tabs)/_layout": TabsLayout,
  "(tabs)/index": FeedRoute,
  "(tabs)/activity": ActivityRoute,
  "(tabs)/agents/index": AgentsRoute,
  "(tabs)/agents/[id]": AgentRoute,
  "(tabs)/agents/schedules": SchedulesRoute,
  "(tabs)/chat/index": ChatRoute,
  "(tabs)/chat/[session]": SessionRoute,
  "(tabs)/live": LiveRoute,
  "(tabs)/settings/[page]": SettingsPageRoute,
  "(tabs)/computers/index": ComputersRoute,
  "(tabs)/usage": UsageRoute,
};

beforeEach(() => {
  desk = newPc("desk", "desk-token");
  const lab = newPc("lab", "lab-token");
  desk.data = {
    "connectors accounts": { accounts: [account("fake", "main", "SANDBOX")] },
    "connectors account": snapshot("fake:main"),
    "connectors orders": orders("fake:main"),
    "connectors fills": { key: "fake:main", fills: [], cursor: null },
    "connectors doctor": doctor("fake:main"),
    "live drift": DRIFT,
    "bots list": { items: [], total: 0 },
    "bots schedules list": { items: [], total: 0, scheduler: { enabled: true, running: true } },
    "activity list": { unread: 0, total: 0, items: [] },
    "alerts list": { unread: 0, worst: null, newest: null, total: 0, next: null, items: [] },
  };
  Object.assign(mockPcs, { "10.0.0.1:8765": desk, "10.0.0.2:8765": lab });
  front = [];
  jest.spyOn(AppState, "addEventListener").mockImplementation((_type, listener) => {
    front.push(listener as (state: AppStateStatus) => void);
    return { remove: () => (front = front.filter((one) => one !== listener)) } as never;
  });
  jest.spyOn(Linking, "getInitialURL").mockResolvedValue(null);
  const pairings = [pairingWith("desk", "10.0.0.1", "desk-token"), pairingWith("lab", "10.0.0.2", "lab-token")];
  const lines = pairings.map((one, slot) => ({
    id: one.deviceId, slot, device: one.deviceId, scheme: one.scheme, host: one.host, port: one.port, fp: null,
    serverName: one.serverName, serverVersion: one.serverVersion, name: null, pairedAt: one.pairedAt, revokedAt: null,
  }));
  secureItems({
    [LIST_KEY]: JSON.stringify({ v: 1, computers: lines, current: "d_desk", adding: [], dropping: [] }),
    ...Object.fromEntries(pairings.map((one, slot) => [entryKey(slot), JSON.stringify(one)])),
  });
});
afterEach(async () => {
  await cleanup();
  setWidth(390);
  jest.restoreAllMocks();
});

async function revokedOn(initialUrl: string) {
  const view = await renderRouter(ROUTES, { initialUrl });
  await screen.findByLabelText("Main navigation");
  await act(async () => undefined);
  desk.tokens.clear();
  desk.revokedAt = "2026-12-07T09:00:00Z";
  for (const state of ["background", "active"] as const) {
    await act(async () => front.forEach((listener) => listener(state)));
  }
  expect(await screen.findByText(ENDED)).toBeTruthy();
  await act(async () => undefined);
  return view;
}

describe.each([390, 1180])("a computer that ended the pairing, on a device %i points wide", (width) => {
  it.each([
    ["the Feed", "/", "Feed"],
    ["Agents", "/agents", "Agents"],
    ["an agent", "/agents/scout", "Agents"],
    ["Schedules", "/agents/schedules", "Schedules"],
    ["Chats", "/chat", "Chats"],
    ["a chat", "/chat?session=s_1", "Chats"],
    ["a chat by a link of before", "/chat/s_1", "Chats"],
    ["New chat", "/chat?new=1", "Chats"],
    ["Live", "/live", "Live"],
    ["an account", "/live?account=fake%3Amain", "Live"],
    ["Activity", "/activity", "Activity"],
    ["Usage", "/usage", "Usage"],
    ["New chats of Settings", "/settings/new-chat", "New chats"],
    ["About", "/settings/about", "About"],
    ["Troubleshooting", "/settings/troubleshooting", "Troubleshooting"],
  ])("is said once by %s, with the way to pair it again", async (_name, address, title) => {
    setWidth(width);
    const view = await revokedOn(address);

    expect(view.getPathname()).toBe(address.split("?")[0]);
    expect(screen.getAllByText(ENDED)).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Pair it again" })).toHaveLength(1);
    expect(screen.getAllByRole("header", { name: title }).length).toBeGreaterThan(0);
    expect(screen.queryByText(/Not paired with a PC|did not load|did not answer/)).toBeNull();
    expect(screen.queryByRole("button", { name: /^(Try again|Retry)/ })).toBeNull();
  });
});

it("the Feed keeps its card of the computers, so another one is a tap away", async () => {
  await revokedOn("/");
  const card = within(screen.getByLabelText("Computers"));
  expect(card.getAllByRole("button")).toHaveLength(2);
  expect(screen.queryByRole("button", { name: "Search or start new" })).toBeNull();
});

it("Pair it again leads to pairing", async () => {
  const view = await revokedOn("/activity");
  await fireEvent.press(screen.getByRole("button", { name: "Pair it again" }));
  await waitFor(() => expect(view.getPathname()).toBe("/computers"));
});
