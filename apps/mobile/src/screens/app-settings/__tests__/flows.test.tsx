import type { ReactNode } from "react";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { act, cleanup, fireEvent, renderRouter, screen, waitFor, within } from "expo-router/testing-library";
import * as Linking from "expo-linking";
import RootLayout from "../../../../app/_layout";
import TabsLayout from "../../../../app/(tabs)/_layout";
import SettingsPageRoute from "../../../../app/(tabs)/settings/[page]";
import SettingsListRoute from "../../../../app/(tabs)/settings/index";
import { newPc, networkOf as mockNetworkOf, pairingWith, secureItems, type FakePc } from "../../../connection/__tests__/pcs";
import { LIST_KEY, entryKey } from "../../../connection/store";
import { DEFAULT_TABS } from "../../../design/contract/appPrefs";
import { LOCALE_STORAGE_KEY } from "../../../i18n";
import { PREFS_STORAGE_KEY } from "../../../prefs/store";
import { setWidth } from "../../app-shell/__tests__/width";
import { textOf } from "../../shared/__tests__/states";

// Settings over the real router, shell and preferences: what is chosen is at work at once and is still there after a restart.

const mockPcs: Record<string, FakePc> = {};
jest.mock("expo/fetch", () => ({ fetch: (url: string, init: object) => mockNetworkOf(mockPcs)(url, init) }));
jest.mock("expo-secure-store");

const DESK = pairingWith("desk", "10.0.0.1", "desk-token");

async function start(initialUrl: string) {
  const map: Record<string, () => ReactNode> = {
    _layout: RootLayout,
    "(tabs)/_layout": TabsLayout,
    "(tabs)/index": () => null,
    "(tabs)/settings/index": SettingsListRoute,
    "(tabs)/settings/[page]": SettingsPageRoute,
  };
  return await renderRouter(map, { initialUrl });
}
const press = async (name: string | RegExp) => fireEvent.press(await screen.findByRole("button", { name }));
const choose = async (name: string | RegExp) => fireEvent.press(await screen.findByRole("radio", { name }));
const kept = async () => JSON.parse((await AsyncStorage.getItem(PREFS_STORAGE_KEY)) ?? "{}") as Record<string, unknown>;
/** Waits until the entry of the device says this. `waitFor` is for the screen: its checks must not wait themselves. */
async function keeps(wanted: Record<string, unknown>) {
  const said = async () => {
    const entry = await kept();
    return Object.fromEntries(Object.keys(wanted).map((name) => [name, entry[name]]));
  };
  for (let left = 50; left > 0 && JSON.stringify(await said()) !== JSON.stringify(wanted); left -= 1) {
    await act(async () => new Promise((resolve) => setTimeout(resolve, 10)));
  }
  expect(await said()).toEqual(wanted);
}
const bar = () => within(screen.getByLabelText(/^(Main navigation|Điều hướng chính)$/)).getAllByRole("button").map(textOf);

beforeEach(async () => {
  setWidth(390);
  await AsyncStorage.clear();
  Object.assign(mockPcs, { "10.0.0.1:8765": newPc("desk", "desk-token") });
  jest.spyOn(Linking, "getInitialURL").mockResolvedValue(null);
  const line = { id: "d_desk", slot: 0, device: "d_desk", scheme: "http", host: "10.0.0.1", port: 8765, fp: null, serverName: "desk", serverVersion: "0.3.0", name: null, pairedAt: DESK.pairedAt, revokedAt: null };
  secureItems({ [LIST_KEY]: JSON.stringify({ v: 1, computers: [line], current: "d_desk", adding: [], dropping: [] }), [entryKey(0)]: JSON.stringify(DESK) });
});
afterEach(async () => {
  await cleanup();
  jest.restoreAllMocks();
});

it("keeps every choice over a restart, and resets only what it says", async () => {
  await start("/settings/appearance");
  await choose("Dark");
  await choose("Teal");
  await choose(/^Compact/);
  await press("Tiếng Việt");
  expect(await screen.findByRole("button", { name: "Đặt lại giao diện" })).toBeEnabled();
  await keeps({ theme: "dark", accent: "teal", density: "compact" });
  expect(await AsyncStorage.getItem(LOCALE_STORAGE_KEY)).toBe("vi");
  // Nothing of it is for a computer.
  expect(JSON.stringify(mockPcs["10.0.0.1:8765"]!.sent)).not.toMatch(/teal|compact|dark/);
  await cleanup();

  await start("/settings/appearance");
  await waitFor(() => expect(screen.getByRole("radio", { name: "Tối" })).toBeChecked());
  expect(screen.getByRole("radio", { name: "Xanh mòng két" })).toBeChecked();
  await press("Đặt lại giao diện");
  await keeps({ theme: "auto", accent: "blue", density: "standard" });
  // The language is not a part of the look.
  expect(screen.getByRole("button", { name: "Đặt lại giao diện" })).toBeDisabled();
});

it("moves a tab in the bar at once, and it stays there", async () => {
  await start("/settings/tabs");
  await waitFor(() => expect(bar().join()).toMatch(/^Feed/));
  const before = bar();
  await press("Move Chats up");
  await waitFor(() => expect(bar()).not.toEqual(before));
  const after = bar();
  expect([...after].sort()).toEqual([...before].sort());
  await keeps({ tabs: ["feed", "chats", "agents", ...DEFAULT_TABS.slice(3)] });
  await cleanup();
  await start("/settings/tabs");
  await waitFor(() => expect(bar()).toEqual(after));
});

it("opens the page a tab of the web names, and leaves it for the list", async () => {
  const view = await start("/settings?tab=theme");
  expect(await screen.findByRole("radio", { name: "Dark" })).toBeTruthy();
  await press("Back to Settings");
  await waitFor(() => expect(screen.queryByRole("radio", { name: "Dark" })).toBeNull());
  expect(view.getPathname()).toBe("/settings");
  await press(/^Troubleshooting/);
  await waitFor(() => expect(view.getPathname()).toBe("/settings/troubleshooting"));
});

it("keeps the page, its question and what is beside it when the tablet is turned", async () => {
  setWidth(1280);
  await start("/settings/troubleshooting");
  await press("Reset everything");
  const question = () => screen.getAllByTestId("dialog", { includeHiddenElements: true });
  for (const width of [800, 1280]) {
    await act(async () => setWidth(width));
    expect(question()).toHaveLength(1);
  }
  await cleanup();

  // Beside the list stands the first page; upright the list alone is the page of this address.
  await start("/settings");
  expect(await screen.findByRole("radio", { name: "Dark" })).toBeTruthy();
  await act(async () => setWidth(800));
  expect(screen.queryByRole("radio", { name: "Dark" })).toBeNull();
  expect(screen.getByRole("button", { name: /^Troubleshooting/ })).toBeTruthy();
  await act(async () => setWidth(1280));
  expect(screen.getByRole("radio", { name: "Dark" })).toBeTruthy();
});

it("resets everything on this device after its question, and keeps the pairing and the language", async () => {
  await AsyncStorage.setItem(LOCALE_STORAGE_KEY, "vi");
  await AsyncStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify({ theme: "dark", agentView: "settings", newChat: { agent: "a", harness: null, model: null } }));
  await start("/settings/troubleshooting");
  await press("Đặt lại tất cả");
  expect(await kept()).toMatchObject({ theme: "dark" });
  await act(async () => undefined);
  await fireEvent.press(screen.getAllByRole("button", { name: "Đặt lại tất cả" }).at(-1)!);
  await keeps({ theme: "auto", agentView: "chats", newChat: { agent: null, harness: null, model: null } });
  expect(await AsyncStorage.getItem(LOCALE_STORAGE_KEY)).toBe("vi");
  expect(screen.getByText("Đã đặt lại tất cả trên thiết bị này")).toBeTruthy();
  expect(mockPcs["10.0.0.1:8765"]!.calls.some((call) => call.startsWith("unpair"))).toBe(false);
});
