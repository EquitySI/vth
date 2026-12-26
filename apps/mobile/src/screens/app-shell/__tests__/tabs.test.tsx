import { Text } from "react-native";
import { act, cleanup, renderRouter } from "expo-router/testing-library";
import { router } from "expo-router";
import type { ReactNode } from "react";
import TabsLayout from "../../../../app/(tabs)/_layout";
import { I18nProvider } from "../../../i18n";
import { ThemeProvider } from "../../../theme/ThemeProvider";

// The navigator of the app, the real one: every route opens by router.navigate, push and replace, although none of them is
// a tab of its bar. Under expo-router 58 a screen declared with `href: null` cannot be opened by any of
// the three; one with `tabBarButton: () => null` can, and draws no button either way (the navigator draws no bar).

jest.mock("../AppShell", () => ({ AppShell: ({ children }: { children: ReactNode }) => children }));
jest.mock("../../../connection/provider", () => ({ useConnection: () => ({ computer: "c1" }) }));
jest.mock("../updateNotice", () => ({ UpdateNoticeProvider: ({ children }: { children: ReactNode }) => children }));

const page = (name: string) =>
  function Page() {
    return <Text>{name}</Text>;
  };

const ROUTES: readonly (readonly [string, string, string])[] = [
  ["agents/index", "/agents", "agents"],
  ["agents/[id]", "/agents/analyst", "agent analyst"],
  ["agents/schedules", "/agents/schedules", "all schedules"],
  ["live", "/live", "live"],
  ["activity", "/activity", "activity"],
  ["usage", "/usage", "usage"],
  ["settings/index", "/settings", "settings"],
  ["settings/[page]", "/settings/look", "settings look"],
  ["computers/index", "/computers", "computers"],
  ["computers/[id]", "/computers/c1", "computer c1"],
  ["feed", "/feed", "feed address"],
  ["bots/index", "/bots", "bots"],
  ["research", "/research", "research"],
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
  };
  for (const [file, , text] of ROUTES) {
    map[`(tabs)/${file}`] = page(text);
  }
  return await renderRouter(map, { initialUrl });
}

afterEach(async () => {
  await cleanup();
});

describe("the routes inside the app's navigator", () => {
  it.each(ROUTES)("%s opens by router.navigate", async (_file, url, text) => {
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
