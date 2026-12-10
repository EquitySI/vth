import { Text } from "react-native";
import { act, cleanup, renderRouter } from "expo-router/testing-library";
import { router } from "expo-router";
import type { ReactNode } from "react";
import TabsLayout from "../../../../app/(tabs)/_layout";
import { I18nProvider } from "../../../i18n";
import { ThemeProvider } from "../../../theme/ThemeProvider";

// The navigator of the app, the real one: every route of today opens by router.navigate, push and replace, although
// none of them is a tab of the bar. Under expo-router 58 a screen declared with `href: null` cannot be opened by any of
// the three; one with `tabBarButton: () => null` can, and draws no button either way (the navigator draws no bar).

jest.mock("../AppShell", () => ({ AppShell: ({ children }: { children: ReactNode }) => children }));
jest.mock("../updateNotice", () => ({ UpdateNoticeProvider: ({ children }: { children: ReactNode }) => children }));

const page = (name: string) =>
  function Page() {
    return <Text>{name}</Text>;
  };

const LEGACY: readonly (readonly [string, string, string])[] = [
  ["runs/index", "/runs", "runs"],
  ["runs/[id]", "/runs/abc", "run abc"],
  ["runs/compare", "/runs/compare", "compare"],
  ["paper", "/paper", "paper"],
  ["connectors", "/connectors", "connectors"],
  ["bots/[id]/index", "/bots/analyst", "bot analyst"],
  ["bots/[id]/memory", "/bots/analyst/memory", "memory"],
  ["bots/[id]/schedules", "/bots/analyst/schedules", "schedules"],
  ["bots/[id]/schedule/[sid]", "/bots/analyst/schedule/s1", "schedule s1"],
  ["bots/[id]/chat", "/bots/analyst/chat", "bot chat"],
  ["chat/index", "/chat", "chat"],
  ["chat/[session]", "/chat/s1", "conversation s1"],
  ["menu", "/menu", "menu"],
  ["settings", "/settings", "settings"],
];

async function mount(initialUrl = "/") {
  const map: Record<string, () => ReactNode> = {
    "(tabs)/_layout": () => (
      <ThemeProvider initialMode="light">
        <I18nProvider initialLocale="en">
          <TabsLayout />
        </I18nProvider>
      </ThemeProvider>
    ),
    "(tabs)/index": page("home"),
    "(tabs)/research": page("research"),
    "(tabs)/live": page("live"),
    "(tabs)/bots/index": page("bots"),
  };
  for (const [file, , text] of LEGACY) {
    map[`(tabs)/${file}`] = page(text);
  }
  return await renderRouter(map, { initialUrl });
}

afterEach(async () => {
  await cleanup();
});

describe("the routes of today inside the app's navigator", () => {
  it.each(LEGACY)("%s opens by router.navigate", async (_file, url, text) => {
    const view = await mount();
    expect(view.getByText("home")).toBeTruthy();

    await act(async () => router.navigate(url as never));

    expect(await view.findByText(text)).toBeTruthy();
  });

  it("opens by router.push and by router.replace too", async () => {
    const view = await mount();

    await act(async () => router.push("/runs/abc" as never));
    expect(await view.findByText("run abc")).toBeTruthy();

    await act(async () => router.replace("/bots/analyst/schedule/s1" as never));
    expect(await view.findByText("schedule s1")).toBeTruthy();
  });

  it("opens a route it is started on", async () => {
    const view = await mount("/runs/compare");

    expect(await view.findByText("compare")).toBeTruthy();
  });
});
