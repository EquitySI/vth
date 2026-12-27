import { AccessibilityInfo, AppState, type AppStateStatus } from "react-native";
import { router } from "expo-router";
import { act, cleanup, screen } from "expo-router/testing-library";
import { onlyReads } from "../../../api/reads";
import type { ConnectionContextValue } from "../../../connection/provider";
import { networkOf as mockNetworkOf, type FakePc } from "../../../connection/__tests__/pcs";
import { world } from "../../agents/__tests__/world";
import { botInfo, schedule, session } from "../../shared/__tests__/botsPc";
import { account, livePc } from "../../trading-shared/__tests__/pc";
import { openApp, pairedWith, pcOf, settle } from "./wholeApp";

// When a page reads, over the real router, shell, connection and calls: once as it is built in front of the person, and again
// each time it comes to the front, also the first time when it was built while nobody looked: under another page, by a switch,
// a pairing or a computer that was forgotten, or while the app was in the background.

const mockPcs: Record<string, FakePc> = {};
jest.mock("expo/fetch", () => ({ fetch: (url: string, init: object) => mockNetworkOf(mockPcs)(url, init) }));
jest.mock("expo-secure-store");
const mockApp: { now?: ConnectionContextValue } = {};
jest.mock("../../../connection/provider", () => {
  const real = jest.requireActual("../../../connection/provider");
  return { ...real, useConnection: () => (mockApp.now = real.useConnection()) };
});

const LIVE = "connectors accounts";
let desk: FakePc;
let lab: FakePc;
let halted: boolean;
let front: ((state: AppStateStatus) => void)[] = [];
const appState = Object.getOwnPropertyDescriptor(AppState, "currentState")!;

function computer(name: string): FakePc {
  const made = world({
    bots: [botInfo("scout", { name: "Scout" })],
    schedules: [schedule("morning", { bot_id: "scout", name: "Morning note" })],
    chats: [session("s_home", { title: "Home", bot_id: "scout", home: true }), session("s_idea", { title: "Ideas", bot_id: "scout" })],
  });
  made.answers.set("chat sessions show", ({ argv }) => ({ session: made.chats.find((entry) => argv.includes(entry.id)), messages: [], items: [] }));
  const live = livePc({ [LIVE]: () => ({ accounts: [account("fake", "main", "SANDBOX", { halted })] }) });
  const pc = pcOf(made, name);
  const { run } = pc;
  return { ...pc, run: (argv, options) => (/^(connectors|live)/.test(argv[0]!) ? live.transport.run(argv, options) : run!(argv, options)) };
}

const pass = async (ms: number) => {
  await act(async () => jest.advanceTimersByTimeAsync(ms));
  await settle();
};
const go = async (address: string) => {
  await act(async () => router.navigate(address as never));
  await settle();
};
/** The whole app goes to the background, or comes back. */
const appIs = async (state: AppStateStatus) => {
  Object.defineProperty(AppState, "currentState", { ...appState, value: state });
  await act(async () => front.forEach((listener) => listener(state)));
  await settle();
};
/** The reads that reach a computer while something is done, in order. */
async function readsOf(pc: FakePc, what: () => Promise<unknown>): Promise<string[]> {
  const from = pc.sent.length;
  await what();
  return pc.sent.slice(from).filter(onlyReads).map((argv) => argv.join(" "));
}
/** The engines and their models are a list to choose from, and are read when a page is built only. */
const ages = (read: string): boolean => !/^chat (harnesses|models) /.test(read);
const accountsRead = async (pc: FakePc, what: () => Promise<unknown>) => (await readsOf(pc, what)).filter((read) => read.startsWith(LIVE)).length;
const updated = () => screen.getByText(/^Updated \d\d:\d\d:\d\d UTC$/).props.children as string;

beforeEach(() => {
  jest.useFakeTimers({ now: new Date("2026-12-27T09:45:00Z") });
  jest.spyOn(AccessibilityInfo, "isReduceMotionEnabled").mockResolvedValue(true);
  front = [];
  jest.spyOn(AppState, "addEventListener").mockImplementation((_type, listener) => {
    front.push(listener as (state: AppStateStatus) => void);
    return { remove: () => (front = front.filter((one) => one !== listener)) } as never;
  });
  halted = false;
  desk = computer("desk");
  lab = computer("lab");
  pairedWith(mockPcs, desk, lab);
});
afterEach(async () => {
  await cleanup();
  Object.defineProperty(AppState, "currentState", appState);
  jest.useRealTimers();
  jest.restoreAllMocks();
});

/** Every page that reads again when the person comes back to it. */
const PAGES: [string, string][] = [
  ["the Feed", "/"],
  ["Agents", "/agents"],
  ["an agent", "/agents/scout?tab=settings"],
  ["Schedules", "/agents/schedules"],
  ["a schedule", "/agents/schedules?schedule=scout%3Amorning"],
  ["Chats", "/chat"],
  ["a chat", "/chat?session=s_idea"],
  ["Live", "/live"],
  ["an account", "/live?account=fake%3Amain"],
  ["Activity", "/activity"],
];

describe.each([["a phone", 390], ["a tablet in landscape", 1180]] as const)("on %s", (_size, width) => {
  it.each(PAGES)("%s reads once when it opens, and once when it is opened after a switch that built it out of sight", async (_name, address) => {
    await openApp("/settings", width);
    const first = (await readsOf(desk, () => go(address))).filter(ages);
    expect(first.length).toBeGreaterThan(0);
    // Beside a list, the list and what is open in it each have their own read.
    const halves = width > 1_000 && address.includes("?") ? 2 : 1;
    expect(first.filter((read) => first.filter((other) => other === read).length > halves)).toEqual([]);

    await go("/settings");
    await act(async () => void mockApp.now!.open("d_lab"));
    await settle();
    await pass(65_000);
    const again = await readsOf(lab, () => go(address));
    expect(again.filter(ages).sort()).toEqual([...first].sort());
  });
});

describe("Live out of sight while the app turns to another computer", () => {
  it("reads as it opens, and says the time of what it shows until the answer is there", async () => {
    await openApp("/live", 390);
    await go("/");
    await act(async () => void mockApp.now!.open("d_lab"));
    await settle();
    await pass(65_000);
    halted = true;
    let answer = (): void => undefined;
    lab.hold = new Promise((resolve) => (answer = resolve));
    expect(await accountsRead(lab, () => go("/live"))).toBe(1);
    expect(updated()).toBe("Updated 09:45:00 UTC");
    expect(screen.getByRole("button", { name: "Halt fake:main" })).toBeTruthy();

    lab.hold = null;
    await act(async () => answer());
    await settle();
    expect(updated()).toBe("Updated 09:46:05 UTC");
    expect(screen.queryByRole("button", { name: "Halt fake:main" })).toBeNull();
    // From here on every 30 s, as before.
    expect(await accountsRead(lab, () => pass(29_000))).toBe(0);
    expect(await accountsRead(lab, () => pass(2_000))).toBe(1);
  });

  it("reads as it opens after the computer was forgotten, and after another one was paired", async () => {
    await openApp("/live", 390);
    await go("/computers");
    await act(async () => void mockApp.now!.open("d_lab"));
    await settle();
    await act(async () => void mockApp.now!.forget("d_lab"));
    await settle();
    await act(async () => void mockApp.now!.open("d_desk"));
    await settle();
    await pass(65_000);
    expect(await accountsRead(desk, () => go("/live"))).toBe(1);

    await go("/computers");
    await act(async () => {
      const made = await mockApp.now!.pair({ scheme: "http", host: "10.0.0.2", port: 8765 } as never, "ABCD2345", "Pixel 8", "android");
      await mockApp.now!.open(made.id);
    });
    await settle();
    await pass(65_000);
    expect(await accountsRead(lab, () => go("/live"))).toBe(1);
  });
});

describe("Live and the background of the app", () => {
  it("reads once as the person comes back, whether it was built before or meanwhile", async () => {
    await openApp("/live", 390);
    await appIs("background");
    expect(await accountsRead(desk, () => pass(65_000))).toBe(0);
    expect(await accountsRead(desk, () => appIs("active"))).toBe(1);

    await appIs("background");
    await act(async () => void mockApp.now!.open("d_lab"));
    await settle();
    await pass(65_000);
    expect(await accountsRead(lab, () => appIs("active"))).toBe(1);
  });

  it("reads once when the app starts on it, also when the system says active a moment later", async () => {
    Object.defineProperty(AppState, "currentState", { ...appState, value: "inactive" });
    expect(
      await accountsRead(desk, async () => {
        await openApp("/live", 390);
        await appIs("active");
      }),
    ).toBe(1);
  });
});
