import { AppState, Text, type AppStateStatus } from "react-native";
import { act, cleanup, fireEvent, renderRouter, waitFor } from "expo-router/testing-library";
import { router } from "expo-router";
import NetInfo from "@react-native-community/netinfo";
import * as Linking from "expo-linking";
import type { ReactNode } from "react";
import RootLayout from "../../../../app/_layout";
import TabsLayout from "../../../../app/(tabs)/_layout";
import PairRoute from "../../../../app/pair";
import { redirectSystemPath } from "../../../../app/+native-intent";
import { connectionStore } from "../../../connection/store";
import { appRouteOf } from "../../../features/alerts/links";
import { PAIRING, fetchOf as mockFetchOf, newPc, type Pc } from "./pc";

// The root layout with the real router, the real connection and the real Pair screen, over a PC that is a fake `fetch`.

let mockPc: Pc;
jest.mock("expo/fetch", () => ({ fetch: (url: string, init: { body?: string }) => mockFetchOf(mockPc)(url, init) }));
jest.mock("../../../connection/store", () => ({ connectionStore: { load: jest.fn(), save: jest.fn(), clear: jest.fn() } }));

jest.mock("../AppShell", () => ({ AppShell: ({ children }: { children: ReactNode }) => children }));
jest.mock("../updateNotice", () => ({ UpdateNoticeProvider: ({ children }: { children: ReactNode }) => children }));

const CODE_WRONG = "The code is wrong, used or expired. Make a new one on the PC.";
const UNPAIRED = "This phone was unpaired on the PC. Pair it again.";
const LINK = "vtpair://100.101.102.103:8765?name=other";

const store = connectionStore as jest.Mocked<typeof connectionStore>;
const netInfo: { listeners: ((state: { isConnected: boolean }) => void)[] } = { listeners: [] };
let appState: ((state: AppStateStatus) => void)[] = [];

const page = (name: string) =>
  function Page() {
    return <Text>{name}</Text>;
  };

async function mount(initialUrl = "/") {
  const map: Record<string, () => ReactNode> = {
    _layout: RootLayout,
    pair: PairRoute,
    "(tabs)/_layout": TabsLayout,
    "(tabs)/index": page("home"),
    "(tabs)/research": page("research"),
    "(tabs)/paper": page("paper"),
    "(tabs)/connectors": page("connectors"),
    "(tabs)/runs/[id]": page("run"),
    alerts: page("alerts"),
  };
  return await renderRouter(map, { initialUrl });
}

/** The person leaves the app and comes back to it. */
async function comeBack() {
  await act(async () => {
    appState.forEach((listener) => listener("background"));
  });
  await act(async () => {
    appState.forEach((listener) => listener("active"));
  });
}

beforeEach(() => {
  jest.clearAllMocks();
  mockPc = newPc();
  appState = [];
  jest.spyOn(AppState, "addEventListener").mockImplementation((_type, listener) => {
    appState.push(listener as (state: AppStateStatus) => void);
    return { remove: () => (appState = appState.filter((entry) => entry !== listener)) } as never;
  });
  netInfo.listeners = [];
  (NetInfo.addEventListener as jest.Mock).mockImplementation((listener) => {
    netInfo.listeners.push(listener);
    return () => (netInfo.listeners = netInfo.listeners.filter((entry) => entry !== listener));
  });
  jest.spyOn(Linking, "getInitialURL").mockResolvedValue(null);
  store.load.mockResolvedValue(PAIRING);
  store.save.mockResolvedValue(undefined);
  store.clear.mockResolvedValue(undefined);
});

afterEach(async () => {
  await cleanup();
  jest.useRealTimers();
  jest.restoreAllMocks();
});

type View = Awaited<ReturnType<typeof mount>>;

async function pairWith(view: View, code: string) {
  await fireEvent.changeText(view.getByLabelText("Code"), code);
  await fireEvent.press(view.getByRole("button", { name: "Next" }));
  await fireEvent.press(view.getByRole("button", { name: "Pair" }));
}

describe("a wrong code says so", () => {
  beforeEach(() => {
    store.load.mockResolvedValue(null);
    mockPc.codeIsRight = false;
  });

  it("PAIR-R1 when the address was typed", async () => {
    const view = await mount();
    await fireEvent.changeText(await view.findByLabelText("Address shown on your PC"), "127.0.0.1:8765");
    await pairWith(view, "ABCDEFGH");

    expect(await view.findByText(CODE_WRONG)).toBeTruthy();
    expect(view.getByLabelText("Code").props.value).toBe("");
    expect(view.queryByText(/ABCD-?EFGH(?!\.)/)).toBeNull();
  });

  it("PAIR-R1 when the address came from a link", async () => {
    (Linking.getInitialURL as jest.Mock).mockResolvedValue(LINK);
    const view = await mount(redirectSystemPath({ path: LINK, initial: true }));
    await waitFor(() => expect(view.getByLabelText("Address shown on your PC").props.value).toBe(LINK));
    await pairWith(view, "ABCDEFGH");

    expect(await view.findByText(CODE_WRONG)).toBeTruthy();
  });
});

describe("a phone the PC revoked lands on Pair and says why", () => {
  async function revoke(view: View) {
    mockPc.known = false;
    await comeBack();
    await waitFor(() => expect(view.getPathname()).toBe("/pair"));
    await waitFor(() => expect(store.clear).toHaveBeenCalled());
  }

  it("PAIR-R2 when it was paired before this start", async () => {
    const view = await mount();
    await view.findByText("home");
    await revoke(view);

    expect(await view.findByText(UNPAIRED)).toBeTruthy();
    expect(view.queryByText("home")).toBeNull();
  });

  it("PAIR-R2 when a poll of the open app is the first to be refused", async () => {
    jest.useFakeTimers();
    const view = await mount();
    const wait = (ms: number) => act(async () => jest.advanceTimersByTimeAsync(ms));
    await wait(100);
    expect(view.getByText("home")).toBeTruthy();
    mockPc.known = false;
    await wait(30_000);

    expect(view.getPathname()).toBe("/pair");
    expect(view.getByText(UNPAIRED)).toBeTruthy();
  });

  it("NAV-R2 and shows nothing of the PC from any screen that was open", async () => {
    for (const path of ["/research", "/alerts", `/pair?link=${encodeURIComponent(LINK)}`]) {
      mockPc = newPc();
      const view = await mount();
      await view.findByText("home");
      await act(async () => router.push(path as never));
      await revoke(view);

      expect(await view.findByText(UNPAIRED)).toBeTruthy();
      for (const text of ["home", "research", "alerts"]) {
        expect(view.queryByText(text, { includeHiddenElements: true })).toBeNull();
      }
      expect(router.canGoBack()).toBe(false);
      await cleanup();
    }
  });

  it("PAIR-R2 when the address was typed in this start", async () => {
    store.load.mockResolvedValue(null);
    const view = await mount();
    await fireEvent.changeText(await view.findByLabelText("Address shown on your PC"), "127.0.0.1:8765");
    await pairWith(view, "ABCD2345");
    await waitFor(() => expect(view.getPathname()).toBe("/"));
    store.load.mockResolvedValue(PAIRING);
    await revoke(view);

    expect(await view.findByText(UNPAIRED)).toBeTruthy();
  });

  it("PAIR-R2 when a link started the app", async () => {
    store.load.mockResolvedValue(null);
    (Linking.getInitialURL as jest.Mock).mockResolvedValue(LINK);
    const view = await mount(redirectSystemPath({ path: LINK, initial: true }));
    await waitFor(() => expect(view.getByLabelText("Address shown on your PC").props.value).toBe(LINK));
    await pairWith(view, "ABCD2345");
    await waitFor(() => expect(view.getPathname()).toBe("/"));
    store.load.mockResolvedValue(PAIRING);
    await revoke(view);

    expect(await view.findByText(UNPAIRED)).toBeTruthy();
  });
});

describe("the app comes back to the front", () => {
  it("NAV-R1 keeps the screen that was open", async () => {
    const view = await mount();
    await view.findByText("home");
    await act(async () => router.push("/research"));
    expect(view.getByText("research")).toBeTruthy();
    await comeBack();

    expect(await view.findByText("research")).toBeTruthy();
    expect(view.getPathname()).toBe("/research");
  });

  it.each(["before", "after"])("NAV-R1 opens Pair with the address when a pairing link came %s the app was in front", async (when) => {
    const view = await mount();
    await view.findByText("home");
    let go: () => void = () => undefined;
    mockPc.hold = new Promise((resolve) => (go = resolve));
    const openLink = () => act(async () => router.push(redirectSystemPath({ path: LINK, initial: false }) as never));
    if (when === "before") await openLink();
    await comeBack();
    if (when === "after") await openLink();
    await act(async () => go());

    await waitFor(() => expect(view.getPathname()).toBe("/pair"));
    await waitFor(() => expect(view.getByLabelText("Address shown on your PC").props.value).toBe(LINK));
  });

  it("NAV-R1 shows the loading shape at the first check only", async () => {
    let go: () => void = () => undefined;
    mockPc.hold = new Promise((resolve) => (go = resolve));
    const view = await mount();
    expect(view.queryByText("home")).toBeNull();
    await act(async () => go());

    expect(await view.findByText("home")).toBeTruthy();
  });
});

describe("the target of an alert opens its screen", () => {
  it.each([
    ["/", "home"],
    ["/paper", "paper"],
    ["/connectors?account=fake%3Ademo", "connectors"],
    ["/runs/run_1", "run"],
  ])("%s", async (link, screen) => {
    const view = await mount("/alerts");
    await view.findByText("alerts");

    await act(async () => router.push(appRouteOf(link) as never));

    expect(await view.findByText(screen)).toBeTruthy();
  });
});

describe("a phone without a pairing", () => {
  it("NAV-R2 opens on Pair and reads its connection once", async () => {
    store.load.mockResolvedValue(null);
    const view = await mount();

    expect(await view.findByLabelText("Address shown on your PC")).toBeTruthy();
    expect(view.getPathname()).toBe("/pair");
    expect(store.load).toHaveBeenCalledTimes(1);
  });

  it("NAV-R2 stays on Pair while it has no network", async () => {
    store.load.mockResolvedValue(null);
    const view = await mount();
    await view.findByLabelText("Address shown on your PC");

    await act(async () => netInfo.listeners.forEach((listener) => listener({ isConnected: false })));

    expect(view.getPathname()).toBe("/pair");
    expect(view.queryByText("home")).toBeNull();
  });
});
