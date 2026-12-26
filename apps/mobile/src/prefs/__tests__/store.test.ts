import AsyncStorage from "@react-native-async-storage/async-storage";
import { DEFAULT_PREFS, DEFAULT_TABS } from "../../design/contract/appPrefs";
import { PREFS_STORAGE_KEY, PrefsStore, THEME_STORAGE_KEY } from "../store";

const kept = async () => JSON.parse((await AsyncStorage.getItem(PREFS_STORAGE_KEY)) ?? "null") as Record<string, unknown> | null;
const settled = () => new Promise((resolve) => setTimeout(resolve, 0));

beforeEach(() => AsyncStorage.clear());

it("starts with the defaults and writes nothing until something is chosen", async () => {
  const store = new PrefsStore();
  await store.load();
  expect(store.snapshot()).toEqual(DEFAULT_PREFS);
  expect(await kept()).toBeNull();
});

it("keeps the order of the places for the next start of the app", async () => {
  const store = new PrefsStore();
  await store.load();
  store.change({ tabs: ["feed", "usage", ...DEFAULT_TABS.filter((id) => id !== "feed" && id !== "usage")] });
  await settled();
  const next = new PrefsStore();
  await next.load();
  expect(next.snapshot().tabs.slice(0, 3)).toEqual(["feed", "usage", "agents"]);
});

it("reads the theme of the app before this entry existed, until one is chosen here", async () => {
  await AsyncStorage.setItem(THEME_STORAGE_KEY, "dark");
  const store = new PrefsStore();
  await store.load();
  expect(store.snapshot().theme).toBe("dark");
  store.change({ theme: "auto" });
  await settled();
  const next = new PrefsStore();
  await next.load();
  expect(next.snapshot().theme).toBe("auto");
});

it("reads the entry before a change made early is laid over it", async () => {
  await AsyncStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify({ accent: "pink", density: "roomy" }));
  const store = new PrefsStore();
  void store.load();
  store.change({ density: "compact" });
  expect(store.snapshot().density).toBe("compact");
  await store.load();
  await settled();
  expect(store.snapshot()).toMatchObject({ accent: "pink", density: "compact" });
  expect(await kept()).toMatchObject({ accent: "pink", density: "compact" });
});

it("keeps the last of two quick changes", async () => {
  const store = new PrefsStore();
  await store.load();
  store.change({ accent: "teal" });
  store.change({ accent: "violet" });
  await settled();
  expect(await kept()).toMatchObject({ accent: "violet" });
});

it("falls back to the defaults for an entry that is damaged", async () => {
  await AsyncStorage.setItem(PREFS_STORAGE_KEY, "{");
  const store = new PrefsStore();
  await store.load();
  expect(store.snapshot()).toEqual(DEFAULT_PREFS);
});

it("puts back what is named, or everything", async () => {
  const store = new PrefsStore();
  await store.load();
  store.change({ accent: "teal", density: "roomy" });
  store.reset("accent");
  expect(store.snapshot()).toMatchObject({ accent: "blue", density: "roomy" });
  store.reset();
  expect(store.snapshot()).toEqual(DEFAULT_PREFS);
});

it("says so only when something changed", async () => {
  const store = new PrefsStore();
  const heard = jest.fn();
  store.subscribe(heard);
  await store.load();
  store.change({ accent: "blue" });
  expect(heard).not.toHaveBeenCalled();
  store.change({ accent: "teal" });
  expect(heard).toHaveBeenCalledTimes(1);
});
