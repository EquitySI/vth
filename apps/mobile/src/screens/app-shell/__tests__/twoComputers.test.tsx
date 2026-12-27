import type { ReactNode } from "react";
import { Animated, AppState, Text, type AppStateStatus } from "react-native";
import { act, cleanup, fireEvent, renderRouter, screen, waitFor, within } from "expo-router/testing-library";
import { router } from "expo-router";
import * as Linking from "expo-linking";
import RootLayout from "../../../../app/_layout";
import TabsLayout from "../../../../app/(tabs)/_layout";
import ChatRoute from "../../../../app/(tabs)/chat/index";
import FeedRoute from "../../../../app/(tabs)/index";
import LiveRoute from "../../../../app/(tabs)/live";
import PairRoute from "../../../../app/pair";
import { networkOf as mockNetworkOf, newPc, pairingWith, secureItems, type FakePc } from "../../../connection/__tests__/pcs";
import { LIST_KEY, entryKey } from "../../../connection/store";
import { account, haltChange } from "../../trading-shared/__tests__/pc";
import { setWidth } from "./width";

// Two paired computers that hold an account with the same key, over the real router, shell, Feed, connection and store: a halt
// reaches the one its question names, and a revoke ends the use of one of them only.

const mockPcs: Record<string, FakePc> = {};
jest.mock("expo/fetch", () => ({ fetch: (url: string, init: object) => mockNetworkOf(mockPcs)(url, init) }));
jest.mock("expo-secure-store");

const KEY = "fake:main";
const UNPAIRED = "This device was unpaired on the computer. Pair it again.";
let desk: FakePc;
let lab: FakePc;
let front: ((state: AppStateStatus) => void)[] = [];

const page = (name: string) =>
  function Page() {
    return <Text>{name}</Text>;
  };
async function start(initialUrl = "/") {
  const map: Record<string, () => ReactNode> = {
    _layout: RootLayout,
    pair: PairRoute,
    "(tabs)/_layout": TabsLayout,
    "(tabs)/index": FeedRoute,
    "(tabs)/chat/index": ChatRoute,
    "(tabs)/live": LiveRoute,
    "(tabs)/activity": page("activity of a computer"),
  };
  return await renderRouter(map, { initialUrl });
}
const comeBack = async () => {
  for (const state of ["background", "active"] as const) {
    await act(async () => front.forEach((listener) => listener(state)));
  }
};
const press = async (name: string | RegExp) => fireEvent.press(await screen.findByRole("button", { name }));
const halts = (pc: FakePc) => pc.sent.filter((argv) => argv[1] === "halt");
/** Opens the question of the row, and answers it. */
const ask = () => press(`Halt ${KEY}`);
const confirm = async () => fireEvent.press(screen.getAllByRole("button", { name: `Halt ${KEY}` }).at(-1)!);
const turnTo = async (from: string, to: RegExp) => {
  await press(new RegExp(`^${from}, `));
  await fireEvent.press(within(screen.getByTestId("bottom-sheet")).getByRole("button", { name: to }));
};

beforeEach(() => {
  setWidth(390);
  desk = newPc("desk", "desk-token");
  lab = newPc("lab", "lab-token");
  for (const pc of [desk, lab]) {
    pc.data = {
      "connectors accounts": { accounts: [account("fake", "main", "SANDBOX")] },
      "connectors halt": haltChange(KEY),
      "bots list": { items: [] },
      "alerts list": { unread: 0, worst: null, newest: null, total: 0, next: null, items: [] },
    };
  }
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
  jest.useRealTimers();
  jest.restoreAllMocks();
});

describe("Halt with two computers that hold the same account", () => {
  it("HALT-R3 names the computer in its question, and reaches that one only", async () => {
    await start();
    await ask();
    expect(screen.getByText(`Halt ${KEY} on desk?`)).toBeTruthy();
    expect([halts(desk).length, halts(lab).length]).toEqual([0, 0]);
    await confirm();
    await waitFor(() => expect(screen.getByText(`${KEY} is halted`)).toBeTruthy());
    expect([halts(desk).length, halts(lab).length]).toEqual([1, 0]);

    await turnTo("desk", /lab/);
    await waitFor(() => expect(screen.getByRole("button", { name: /^lab, / })).toBeTruthy());
    // The same key on the other computer is not halted.
    expect(await screen.findByRole("button", { name: `Halt ${KEY}` })).toBeEnabled();
    expect(screen.queryByText(`${KEY} is halted`)).toBeNull();
    await ask();
    expect(screen.getByText(`Halt ${KEY} on lab?`)).toBeTruthy();
    await confirm();
    await waitFor(() => expect(halts(lab)).toHaveLength(1));
    expect(halts(desk)).toHaveLength(1);
  });

  it("HALT-R3 SWITCH-R3 a switch while the question is open takes the question away at once: nothing is sent to either", async () => {
    await start();
    await ask();
    expect(screen.getByText(`Halt ${KEY} on desk?`)).toBeTruthy();
    let go = (): void => undefined;
    lab.hold = new Promise((resolve) => (go = resolve));
    await turnTo("desk", /lab/);
    expect(screen.getByRole("button", { name: "lab, Connecting" })).toBeTruthy();
    expect(screen.queryByText(/^Halt fake:main on/)).toBeNull();
    // The account of the desk goes with it, and the one of the lab comes when the lab answers.
    expect(screen.queryByRole("button", { name: `Halt ${KEY}` })).toBeNull();
    await act(async () => go());
    await ask();
    expect(screen.getByText(`Halt ${KEY} on lab?`)).toBeTruthy();
    expect([halts(desk).length, halts(lab).length]).toEqual([0, 0]);
  });

  it("HALT-R3 an ended pairing takes the question away while it still slides in, and leaves no window over the app", async () => {
    await start();
    await screen.findByRole("button", { name: `Halt ${KEY}` });
    // The motion never gets further than its first frame.
    const stop = jest.fn();
    jest.spyOn(Animated, "timing").mockReturnValue({ start: () => undefined, stop, reset: () => undefined } as unknown as Animated.CompositeAnimation);
    await ask();
    expect(screen.getByText(`Halt ${KEY} on desk?`)).toBeTruthy();
    expect(JSON.stringify(screen.toJSON())).toContain('"type":"Modal"');
    desk.tokens.clear();
    desk.revokedAt = "2026-12-07T09:00:00Z";
    await comeBack();
    expect(await screen.findByText("desk does not accept this device any more")).toBeTruthy();
    expect(JSON.stringify(screen.toJSON())).not.toContain('"type":"Modal"');
    expect(stop).toHaveBeenCalled();
    expect([halts(desk).length, halts(lab).length]).toEqual([0, 0]);
  });

  it("HALT-R3 a halt whose connection drops is not confirmed, goes nowhere else, and waits for the person", async () => {
    await start();
    await ask();
    desk.down = true;
    await confirm();
    expect(await screen.findByText(`The halt of ${KEY} is not confirmed`)).toBeTruthy();
    expect(screen.getByText(`Halt ${KEY} on desk?`)).toBeTruthy();
    expect([halts(desk).length, halts(lab).length]).toEqual([1, 0]);
    desk.down = false;
    await press("Try again");
    await waitFor(() => expect(halts(desk)).toHaveLength(2));
    expect(halts(lab)).toHaveLength(0);
  });
});

describe.each([
  ["on its side", 1_280, 800],
  ["held upright", 800, 1_280],
])("Halt on a tablet that is turned, %s first", (_name, from, to) => {
  const turn = async (width: number) => act(async () => setWidth(width));

  it("HALT-R3 the question stays, and one press reaches the computer it names once", async () => {
    setWidth(from);
    await start("/live");
    await ask();
    for (const width of [to, from, to]) {
      await turn(width);
      expect(screen.getAllByText(`Halt ${KEY} on desk?`)).toHaveLength(1);
    }
    expect([halts(desk).length, halts(lab).length]).toEqual([0, 0]);
    await confirm();
    expect(await screen.findByText(`${KEY} is halted`)).toBeTruthy();
    expect([halts(desk).length, halts(lab).length]).toEqual([1, 0]);
  });

  it("HALT-R2 HALT-R4 a halt that is on its way fails: it is told once, as not confirmed, and nothing is sent again", async () => {
    setWidth(from);
    await start("/live");
    await ask();
    let go = (): void => undefined;
    desk.hold = new Promise((resolve) => (go = resolve));
    await confirm();
    await waitFor(() => expect(halts(desk)).toHaveLength(1));
    await turn(to);
    desk.down = true;
    await act(async () => go());
    expect(await screen.findByText(`The halt of ${KEY} is not confirmed`)).toBeTruthy();
    await turn(from);
    expect(screen.getAllByText(/^The halt of/, { includeHiddenElements: true })).toHaveLength(1);
    expect([halts(desk).length, halts(lab).length]).toEqual([1, 0]);
    // The button is there again, for the person.
    desk.down = false;
    await press("Try again");
    await waitFor(() => expect(halts(desk)).toHaveLength(2));
    expect(halts(lab)).toHaveLength(0);
  });
});

describe("a halt that fails after its page is gone", () => {
  /** Presses Halt on the desk, whose answer waits; the answer is what the function that comes back lets through. */
  const haltThatWaits = async () => {
    await ask();
    let go = (): void => undefined;
    desk.hold = new Promise((resolve) => (go = resolve));
    await confirm();
    await waitFor(() => expect(halts(desk)).toHaveLength(1));
    return async () => act(async () => go());
  };

  it("HALT-R4 is told on the page of the other computer, with the account and its computer, and nothing is sent again", async () => {
    jest.useFakeTimers();
    const wait = (ms: number) => act(async () => jest.advanceTimersByTimeAsync(ms));
    await start();
    await wait(100);
    const answer = await haltThatWaits();
    let there = (): void => undefined;
    lab.hold = new Promise((resolve) => (there = resolve));
    await turnTo("desk", /lab/);
    lab.hold = null;
    await act(async () => there());
    await wait(100);
    expect(screen.getByRole("button", { name: /^lab, / })).toBeTruthy();
    expect(screen.queryByText(/^The halt of/)).toBeNull();

    desk.down = true;
    await answer();
    await wait(100);
    expect(screen.getByText(`The halt of ${KEY} on desk is not confirmed`)).toBeTruthy();
    expect(screen.getByText(/It may still be trading/)).toBeTruthy();
    // It offers no second halt: the page is the one of another computer.
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    desk.down = false;
    await wait(600_000);
    expect([halts(desk).length, halts(lab).length]).toEqual([1, 0]);

    // It stays on every page until the person has read it.
    await act(async () => router.push("/activity"));
    await wait(100);
    expect(screen.getByText(`The halt of ${KEY} on desk is not confirmed`)).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "Dismiss" }));
    await act(async () => router.back());
    await wait(100);
    expect(screen.queryByText(/^The halt of/, { includeHiddenElements: true })).toBeNull();
    expect([halts(desk).length, halts(lab).length]).toEqual([1, 0]);
  });

  it("HALT-R4 is told on the page that came over the one that sent it, once, and nothing is sent again", async () => {
    await start();
    const answer = await haltThatWaits();
    await act(async () => router.push("/activity"));
    expect(screen.queryByTestId("dialog", { includeHiddenElements: true })).toBeNull();
    desk.down = true;
    await answer();
    await waitFor(() => expect(screen.getByText(`The halt of ${KEY} on desk is not confirmed`)).toBeTruthy());
    desk.down = false;
    await fireEvent.press(screen.getByRole("button", { name: "Dismiss" }));
    await act(async () => router.back());
    expect(screen.queryByText(/^The halt of/, { includeHiddenElements: true })).toBeNull();
    expect(screen.queryByTestId("dialog", { includeHiddenElements: true })).toBeNull();
    expect([halts(desk).length, halts(lab).length]).toEqual([1, 0]);
  });

  it("HALT-R4 a failure that its sheet says goes to the page that comes over it; an open question ends, and sends nothing", async () => {
    await start();
    await ask();
    await act(async () => router.push("/activity"));
    await act(async () => router.back());
    expect(screen.queryByTestId("dialog", { includeHiddenElements: true })).toBeNull();
    expect(halts(desk)).toHaveLength(0);
    await ask();
    desk.down = true;
    await confirm();
    await screen.findByText(`The halt of ${KEY} is not confirmed`);
    await act(async () => router.push("/activity"));
    await waitFor(() => expect(screen.getByText(`The halt of ${KEY} on desk is not confirmed`)).toBeTruthy());
    desk.down = false;
    expect(halts(desk)).toHaveLength(1);
    await fireEvent.press(screen.getByRole("button", { name: "Dismiss" }));
  });

  it("HALT-R4 a failure that the person closed is not told a second time after a switch", async () => {
    await start();
    await ask();
    desk.down = true;
    await confirm();
    await screen.findByText(`The halt of ${KEY} is not confirmed`);
    await press("Cancel");
    await turnTo("desk", /lab/);
    await waitFor(() => expect(screen.getByRole("button", { name: /^lab, / })).toBeTruthy());
    expect(screen.queryByText(/^The halt of/)).toBeNull();
  });

  it("HALT-R4 is told on Pair when the only computer ended the pairing meanwhile", async () => {
    lab.tokens.clear();
    lab.revokedAt = "2026-12-07T09:00:00Z";
    const view = await start();
    await screen.findByRole("button", { name: `Halt ${KEY}` });
    const answer = await haltThatWaits();
    desk.tokens.clear();
    desk.revokedAt = "2026-12-07T09:00:00Z";
    await answer();
    await waitFor(() => expect(view.getPathname()).toBe("/pair"));
    expect(await screen.findByText(`${KEY} on desk was not halted`)).toBeTruthy();
    expect([halts(desk).length, halts(lab).length]).toEqual([1, 0]);
    await press("Dismiss");
    expect(screen.queryByText(`${KEY} on desk was not halted`)).toBeNull();
  });
});

it("SWITCH-R2 a text that waits in a chat of one computer never goes to the other, whose page shows nothing of the first", async () => {
  jest.useFakeTimers();
  const wait = (ms: number) => act(async () => jest.advanceTimersByTimeAsync(ms));
  const chat = (state: "working" | null) => ({
    id: "s_1", title: "Fees", bot_id: null, schedule_id: null, harness: "codex", model: "m", reasoning: null, conversation_id: null,
    created_at: "2026-12-06T08:00:00Z", updated_at: "2026-12-06T08:30:00Z", message_count: 0, work: state && { state, activity: null, since: null, needs: null },
  });
  // Both have a chat with this id, and only the one of the desk is at work: there the text has to wait.
  desk.chats = [chat("working")];
  lab.chats = [chat(null)];
  desk.data["chat sessions show"] = { session: chat("working"), messages: [], items: [] };
  lab.data["chat sessions show"] = { session: chat(null), messages: [], items: [] };
  await start("/chat?session=s_1");
  await wait(100);
  await fireEvent.changeText(screen.getByLabelText("Message"), "What did it cost?");
  await fireEvent.press(screen.getByRole("button", { name: "Queue" }));
  await wait(5_000);
  expect(screen.getByText("What did it cost?")).toBeTruthy();

  await act(async () => router.navigate("/chat"));
  await wait(100);
  await fireEvent.press(screen.getAllByRole("button", { name: /^desk, / })[0]!);
  await fireEvent.press(within(screen.getByTestId("bottom-sheet")).getByRole("button", { name: /lab/ }));
  await wait(1_000);
  expect(screen.getAllByRole("button", { name: /^lab, / })).not.toHaveLength(0);
  expect(screen.queryByText("What did it cost?", { includeHiddenElements: true })).toBeNull();
  await act(async () => router.navigate("/chat?session=s_1"));
  await wait(1_000);
  expect(screen.getByLabelText("Message").props.value).toBe("");
  expect(screen.queryByText("What did it cost?", { includeHiddenElements: true })).toBeNull();
  desk.chats = [chat(null)];
  await wait(120_000);
  for (const pc of [desk, lab]) {
    expect(pc.sent.filter((argv) => argv[1] === "send")).toEqual([]);
  }
  expect(lab.sent.some((argv) => JSON.stringify(argv).includes("What did it cost?"))).toBe(false);
});

describe("a revoke while another computer can still be used", () => {
  const revoke = (pc: FakePc) => {
    pc.tokens.clear();
    pc.revokedAt = "2026-12-07T09:00:00Z";
  };

  it("PAIR-R2 says it on the page that is open, not on Pair, and the other one can be used at once", async () => {
    const view = await start();
    await screen.findByRole("button", { name: `Halt ${KEY}` });
    revoke(desk);
    await comeBack();
    expect(await screen.findByText("desk does not accept this device any more")).toBeTruthy();
    expect(view.getPathname()).toBe("/");
    await turnTo("desk", /lab/);
    expect(await screen.findByRole("button", { name: `Halt ${KEY}` })).toBeEnabled();
    expect(screen.queryByText("desk does not accept this device any more")).toBeNull();
  });

  it("NAV-R2 has nothing of the revoked one on the page, and Pair is not forced on the person", async () => {
    const view = await start();
    await screen.findByRole("button", { name: `Halt ${KEY}` });
    await act(async () => router.push("/activity"));
    revoke(desk);
    await comeBack();
    expect(view.getPathname()).toBe("/activity");
    await act(async () => router.back());
    expect(view.getPathname()).toBe("/");
    await waitFor(() => expect(screen.queryByText(KEY, { includeHiddenElements: true })).toBeNull());
    // Nothing of what it was asked for goes to the other one.
    expect(halts(lab)).toHaveLength(0);
    expect(lab.sent.every((argv) => argv.slice(0, 3).join(" ") === "chat sessions list")).toBe(true);
  });

  it("NAV-R2 has no screen but Pair when the last one that could be used is revoked too", async () => {
    const view = await start();
    await screen.findByRole("button", { name: `Halt ${KEY}` });
    await act(async () => router.push("/activity"));
    revoke(desk);
    revoke(lab);
    await comeBack();
    await waitFor(() => expect(view.getPathname()).toBe("/pair"));
    expect(await screen.findByText(UNPAIRED)).toBeTruthy();
    expect(router.canGoBack()).toBe(false);
    for (const text of [KEY, "activity of a computer"]) {
      expect(screen.queryByText(text, { includeHiddenElements: true })).toBeNull();
    }
  });
});
