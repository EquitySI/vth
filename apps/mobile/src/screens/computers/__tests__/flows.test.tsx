import type { ReactNode } from "react";
import { Text } from "react-native";
import { act, cleanup, fireEvent, renderRouter, screen, waitFor, within } from "expo-router/testing-library";
import * as Linking from "expo-linking";
import RootLayout from "../../../../app/_layout";
import TabsLayout from "../../../../app/(tabs)/_layout";
import ChatRoute from "../../../../app/(tabs)/chat/index";
import ComputerRoute from "../../../../app/(tabs)/computers/[id]";
import ComputersListRoute from "../../../../app/(tabs)/computers/index";
import PairRoute from "../../../../app/pair";
import { LIST_KEY, entryKey, type Pairing } from "../../../connection/store";
import { setWidth } from "../../app-shell/__tests__/width";
import { textOf } from "../../shared/__tests__/states";
import { networkOf as mockNetworkOf, newPc, pairingWith, secureItems, type FakePc } from "../../../connection/__tests__/pcs";

// Several computers from the first press to the last one, over the real router, shell, connection and store. The computers
// are a fake `fetch`, the secure store an object.

const mockPcs: Record<string, FakePc> = {};
jest.mock("expo/fetch", () => ({ fetch: (url: string, init: object) => mockNetworkOf(mockPcs)(url, init) }));
jest.mock("expo-secure-store");

const DESK = pairingWith("desk", "10.0.0.1", "desk-token");
const LAB = pairingWith("lab", "10.0.0.2", "lab-token");
const chat = (id: string, title: string) => ({ id, title, bot_id: null, schedule_id: null, harness: "codex", model: "m", reasoning: null, conversation_id: null, created_at: "2026-12-06T08:00:00Z", updated_at: "2026-12-06T08:30:00Z", message_count: 2 });

let items: Record<string, string>;
let desk: FakePc;
let lab: FakePc;
let extra: FakePc;

const kept = (...pairings: Pairing[]): Record<string, string> => ({
  [LIST_KEY]: JSON.stringify({
    v: 1,
    computers: pairings.map((pairing, slot) => ({
      id: pairing.deviceId, slot, device: pairing.deviceId, scheme: pairing.scheme, host: pairing.host, port: pairing.port, fp: null,
      serverName: pairing.serverName, serverVersion: pairing.serverVersion, name: null, pairedAt: pairing.pairedAt, revokedAt: null,
    })),
    current: pairings[0]?.deviceId ?? null,
    adding: [],
    dropping: [],
  }),
  ...Object.fromEntries(pairings.map((pairing, slot) => [entryKey(slot), JSON.stringify(pairing)])),
});

const Home = () => <Text>home</Text>;

async function start(initialUrl: string) {
  const map: Record<string, () => ReactNode> = {
    _layout: RootLayout,
    pair: PairRoute,
    "(tabs)/_layout": TabsLayout,
    "(tabs)/index": Home,
    "(tabs)/settings/index": Home,
    "(tabs)/chat/index": ChatRoute,
    "(tabs)/computers/index": ComputersListRoute,
    "(tabs)/computers/[id]": ComputerRoute,
  };
  return await renderRouter(map, { initialUrl });
}

const press = async (name: string | RegExp) => fireEvent.press(await screen.findByRole("button", { name }));
const sheet = () => within(screen.getByTestId("bottom-sheet"));
const pressIn = async (name: string | RegExp) => fireEvent.press(sheet().getByRole("button", { name }));

beforeEach(() => {
  setWidth(390);
  desk = newPc("desk", "desk-token");
  lab = newPc("lab", "lab-token");
  extra = newPc("extra");
  desk.chats = [chat("s_desk", "Fees on the desk")];
  lab.chats = [chat("s_lab", "Slippage in the lab")];
  Object.assign(mockPcs, { "10.0.0.1:8765": desk, "10.0.0.2:8765": lab, "10.0.0.3:8765": extra });
  jest.spyOn(Linking, "getInitialURL").mockResolvedValue(null);
  items = secureItems(kept(DESK, LAB));
});

afterEach(async () => {
  await cleanup();
  jest.restoreAllMocks();
});

it("a switch keeps the open place and shows the chats of that computer only", async () => {
  const view = await start("/chat");
  expect(await screen.findByText("Fees on the desk")).toBeTruthy();
  const before = desk.sent.length;

  await press("desk, Connected");
  await pressIn(/lab/);
  expect(await screen.findByText("Slippage in the lab")).toBeTruthy();

  expect(view.getPathname()).toBe("/chat");
  expect(screen.queryByText("Fees on the desk")).toBeNull();
  expect(screen.queryByTestId("bottom-sheet")).toBeNull();
  expect(screen.getByRole("button", { name: "lab, Connected" })).toBeTruthy();
  // The pages of the computer before ask it nothing more.
  expect(desk.sent.length).toBe(before);
  await waitFor(() => expect(JSON.parse(items[LIST_KEY]!).current).toBe("d_lab"));
});

it("pairs one more computer: nothing is sent before the address is checked, and nothing to the others", async () => {
  const view = await start("/computers");
  await press("Pair a computer");
  expect(view.getSearchParams()).toMatchObject({ pair: "1" });
  await fireEvent.changeText(sheet().getByLabelText("Address"), "10.0.0.3:8765");
  await fireEvent.changeText(sheet().getByLabelText("Code"), "ABCD-2345");
  await pressIn("Next");
  expect(sheet().getByText("10.0.0.3:8765")).toBeTruthy();
  expect(extra.calls).toEqual([]);

  await pressIn("Pair");
  await waitFor(() => expect(sheet().getByText("Paired with extra")).toBeTruthy());
  expect(extra.calls.filter((call) => call.startsWith("pair"))).toHaveLength(1);
  expect([desk, lab].some((pc) => pc.calls.some((call) => call.startsWith("pair") || call.startsWith("unpair")))).toBe(false);
  // It is added; the app stays where it is until the person turns to it.
  expect(textOf(screen.getByRole("button", { name: /desk/, includeHiddenElements: true }))).toContain("The app is on it");

  await pressIn("Use it now");
  await waitFor(() => expect(view.getPathname()).toMatch(/^\/computers\/d_extra/));
  await waitFor(() => expect(screen.getByText("The app is on this computer: every place shows its data.")).toBeTruthy());
  expect(screen.queryByTestId("bottom-sheet")).toBeNull();
  // Back in the list the sheet stays closed.
  await press("Back to Computers");
  await waitFor(() => expect(view.getPathname()).toBe("/computers"));
  expect(screen.queryByTestId("bottom-sheet")).toBeNull();
  expect(textOf(screen.getByRole("button", { name: /extra/ }))).toContain("The app is on it");
});

it("closes the pair sheet for good, and opens it again when it is asked for", async () => {
  const view = await start("/computers?pair=1");
  await waitFor(() => expect(sheet().getByLabelText("Address")).toBeTruthy());
  await pressIn("Close");
  await waitFor(() => expect(screen.queryByTestId("bottom-sheet")).toBeNull());
  expect(view.getPathname()).toBe("/computers");
  await press("Pair a computer");
  await waitFor(() => expect(sheet().getByLabelText("Address")).toBeTruthy());
});

it("calls a computer something else on this device only", async () => {
  await start("/computers/d_lab");
  await press(/^Rename/);
  await fireEvent.changeText(sheet().getByLabelText("Name on this device"), "Test bench");
  await pressIn("Save");
  expect(await screen.findByRole("header", { name: "Test bench" })).toBeTruthy();
  expect(JSON.parse(items[LIST_KEY]!).computers[1].name).toBe("Test bench");
  expect(lab.calls.every((call) => /^(me|chat sessions list) /.test(call))).toBe(true);
});

it.each(["/computers", "/computers/d_desk"])("keeps the name that is being typed when the tablet is turned, on %s", async (address) => {
  setWidth(1280);
  await start(address);
  await press(/^Rename/);
  await fireEvent.changeText(sheet().getByLabelText("Name on this device"), "Test bench");
  for (const width of [800, 1280, 800]) {
    await act(async () => setWidth(width));
    const field = within(screen.getByTestId("bottom-sheet", { includeHiddenElements: true })).getByLabelText("Name on this device", { includeHiddenElements: true });
    expect(field.props.value).toBe("Test bench");
  }
  // Upright the address says which of the two is in front.
  expect(screen.queryByRole("button", { name: "Pair a computer" }) !== null).toBe(address === "/computers");
});

it("forgets a computer after the question, and the last one leads to Pair", async () => {
  const view = await start("/computers/d_lab");
  await press("Forget this computer");
  expect(screen.getByText("Forget lab?")).toBeTruthy();
  expect(lab.calls.some((call) => call.startsWith("unpair"))).toBe(false);
  await press("Forget lab");
  await waitFor(() => expect(view.getPathname()).toBe("/computers"));
  await waitFor(() => expect(lab.calls).toContain("unpair lab-token"));
  expect(JSON.stringify(items)).not.toContain("lab-token");
  expect(screen.queryByRole("button", { name: /lab/ })).toBeNull();

  await press(/desk.*The app is on it/);
  await press("Forget this computer");
  await press("Forget desk");
  await waitFor(() => expect(view.getPathname()).toBe("/pair"));
  expect(JSON.stringify(items)).not.toContain("desk-token");
  expect(screen.queryByText("desk", { includeHiddenElements: true })).toBeNull();
});
