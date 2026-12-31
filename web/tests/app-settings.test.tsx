import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState, type ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { resetInstall } from "../src/api/settings";
import { setTransport, type Envelope } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { DEFAULT_TABS, type AppPrefs } from "../src/design/contract/appPrefs";
import type { ErrorView, ScreenState } from "../src/design/contract/common";
import type { SettingsView, UpdateInfo } from "../src/design/contract/settings";
import { DeviceProvider, Screen } from "../src/design/primitives";
import { I18nBridge, translate } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { systemRoutes } from "../src/routes/system";
import { AboutPage } from "../src/screens/app-settings/AboutPage";
import { AppearancePage } from "../src/screens/app-settings/AppearancePage";
import { SettingsList } from "../src/screens/app-settings/SettingsList";
import { TabsPage } from "../src/screens/app-settings/TabsPage";
import { TroubleshootingPage, diagnosticsOf } from "../src/screens/app-settings/TroubleshootingPage";
import { AppShellView, type AppLink } from "../src/screens/app-shell/AppShellView";
import { initialSettingsUi, settingsUi, type SettingsAction } from "../src/screens/settings/settings";
import { AppPrefsProvider } from "../src/screens/shared/appPrefs";
import { NowProvider } from "../src/screens/shared/clock";
import { errorState, fullState, loadingState } from "../src/screens/shared/state";
import { missing, textsOf } from "./i18n-words";

// Settings of the web below 1 024 px (FINAL-6901): the list and its four pages in each of their drawn states, what each
// control does, what the copied diagnostics hold, and the Vietnamese of every text.

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

const AT = "2026-12-30T10:00:00Z";
const nothing = () => undefined;
const LINK: AppLink = { connection: "connected", serverName: "desk", host: "10.0.0.2:8765", version: "0.3.0", onRetry: nothing };
const VIEW: SettingsView = {
  theme: "auto",
  locale: "en",
  version: { version: "0.3.0", engine: "0.3.1", python: "3.12.3" },
  update: null,
  install: { state: "idle", message: null },
  device: null,
  harnesses: null,
  app: null,
};
const NEWER: UpdateInfo = { current_version: "0.3.0", latest_version: "0.3.1", update_available: true, install_mode: "pip_wheel", published_at: "2026-12-28T10:00:00Z", notes: "Fixes the drift report." };
const FAILURE: ErrorView = { code: "NETWORK", message: "Cannot reach the server.", problems: [], retryable: true, command: "version" };

/** A page on its own over preferences that change as the app's do. */
function draw(page: ReactNode, start: Partial<AppPrefs> = {}, widthClass: "phone" | "tablet" = "phone") {
  function Kept() {
    const [prefs, setPrefs] = useState<AppPrefs>({ tabs: DEFAULT_TABS, theme: "auto", ...start });
    return <AppPrefsProvider value={{ prefs, change: (part) => setPrefs((now) => ({ ...now, ...part })) }}>{page}</AppPrefsProvider>;
  }
  return render(
    <I18nProvider>
      <I18nBridge>
        <DeviceProvider value={{ platform: "app", widthClass }}>
          <NowProvider now={new Date(AT)}>
            <Kept />
          </NowProvider>
        </DeviceProvider>
      </I18nBridge>
    </I18nProvider>,
  );
}

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const press = (name: string | RegExp) => fireEvent.click(button(name));

const ACTIONS = { onCheck: vi.fn(), onAskInstall: vi.fn(), onInstall: vi.fn(), onCloseDialog: vi.fn(), onRefresh: vi.fn(), onRetry: vi.fn() };

const about = (state: ScreenState<SettingsView>, ...actions: SettingsAction[]) => {
  const start = state.data ? settingsUi(initialSettingsUi, { type: "loaded", view: state.data }) : initialSettingsUi;
  return <AboutPage state={state} ui={actions.reduce(settingsUi, start)} actions={ACTIONS} onBack={nothing} />;
};
const found: SettingsAction[] = [{ type: "check" }, { type: "checked", info: NEWER }];
const installing: SettingsAction[] = [...found, { type: "ask-install" }, { type: "install" }, { type: "install-event", event: { percent: 40, message: "Installing..." } }];
const trouble = (props: Partial<Parameters<typeof TroubleshootingPage>[0]> = {}) => (
  <TroubleshootingPage state={fullState(VIEW, AT)} link={LINK} trying={false} copied={false} onTry={nothing} onCopy={nothing} onRetry={nothing} onBack={nothing} {...props} />
);

/** Every drawn state, by its page: what it must say. */
const STATES: [name: string, says: string | RegExp, page: ReactNode, prefs?: Partial<AppPrefs>][] = [
  ["the list", "vth 0.3.0", <SettingsList link={LINK} onOpen={nothing} />],
  ["the list, the version not read yet", "Versions and the update", <SettingsList link={{ ...LINK, version: null, connection: "checking" }} onOpen={nothing} />],
  ["Appearance", "Kept in this browser only.", <AppearancePage onBack={nothing} />],
  ["Tabs", "Places", <TabsPage onBack={nothing} />],
  ["Tabs, changed", "Places", <TabsPage onBack={nothing} />, { tabs: ["settings", "chat", "agents"] }],
  ["Troubleshooting", "Copy diagnostics", trouble()],
  ["Troubleshooting, loading", "Loading the diagnostics", trouble({ state: loadingState<SettingsView>() })],
  ["Troubleshooting, an error", "The diagnostics did not load", trouble({ state: errorState<SettingsView>(FAILURE), link: { ...LINK, connection: "unreachable" } })],
  ["Troubleshooting, checking", "Checking", trouble({ trying: true })],
  ["Troubleshooting, copied", "Copied", trouble({ copied: true })],
  ["About", "Check for updates", about(fullState(VIEW, AT))],
  ["About, loading", "Loading the versions", about(loadingState<SettingsView>())],
  ["About, an error", "The versions did not load", about(errorState<SettingsView>(FAILURE))],
  ["About, slow", /Still working/, about(loadingState<SettingsView>(true))],
  ["About, long notes", "What is new in 0.3.1", about(fullState({ ...VIEW, update: { ...NEWER, notes: Array.from({ length: 40 }, () => "0.1").join("\n") } }, AT))],
  ["About, installing", /40 %/, about(fullState(VIEW, AT), ...installing)],
  ["About, up to date", "You have the newest release", about(fullState({ ...VIEW, update: { ...NEWER, update_available: false, latest_version: "0.3.0" } }, AT))],
  ["About, an update is there", "Update available: 0.3.1", about(fullState({ ...VIEW, update: NEWER }, AT))],
  ["About, the question before an install", "Install 0.3.1?", about(fullState(VIEW, AT), ...found, { type: "ask-install" })],
  ["About, installed", "Update installed", about(fullState(VIEW, AT), ...installing, { type: "installed", result: { version: "0.3.1", message: "Updated to 0.3.1" } })],
  ["About, not installed", "The update was not installed", about(fullState(VIEW, AT), ...installing, { type: "install-failed", error: FAILURE })],
];

/** What the server said, which is data: it is shown as it came. */
const DATA = ["desk", "10.0.0.2:8765", "Cannot reach the server.", "Fixes the drift report.", "Tiếng Việt", "Installing... (40 %)"];

beforeEach(() => {
  localStorage.clear();
  resetInstall();
  vi.clearAllMocks();
});
afterEach(() => {
  cleanup();
  setTransport(null);
  document.documentElement.removeAttribute("data-theme");
});

describe("each page in each of its drawn states", () => {
  it.each(STATES)("%s", (_name, says, page, prefs) => {
    for (const widthClass of ["phone", "tablet"] as const) {
      const { container } = draw(page, prefs, widthClass);
      expect(document.body.textContent + [...document.querySelectorAll("[aria-label]")].map((element) => element.getAttribute("aria-label")).join(" ")).toMatch(typeof says === "string" ? new RegExp(says.replace(/[.?]/g, "\\$&")) : says);
      const names = within(container).queryAllByRole("button").map((item) => item.getAttribute("aria-label") ?? item.textContent);
      expect(names.every(Boolean)).toBe(true);
      expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
      cleanup();
    }
  });

  it.each(STATES)("%s has a Vietnamese entry for every text", (_name, _says, page, prefs) => {
    for (const widthClass of ["phone", "tablet"] as const) {
      draw(page, prefs, widthClass);
      const names = [...document.querySelectorAll("[aria-label]")].map((element) => element.getAttribute("aria-label") ?? "");
      expect(missing([...textsOf(document.body), ...names]).filter((text) => !DATA.includes(text))).toEqual([]);
      cleanup();
    }
  });

  it("the shell with More open has a Vietnamese entry for every text", () => {
    for (const [width, name] of [[390, "More"], [820, "Arrange"]] as const) {
      window.innerWidth = width;
      window.dispatchEvent(new Event("resize"));
      draw(
        <AppShellView address="/settings" onOpen={nothing} connection="connected" serverName="desk" host="h" onRetry={nothing}>
          <Screen title="Settings">12</Screen>
        </AppShellView>,
      );
      press(name);
      press("Move Agents up");
      const names = [...document.querySelectorAll("[aria-label]")].map((element) => element.getAttribute("aria-label") ?? "");
      expect(missing([...textsOf(document.body), ...names])).toEqual([]);
      cleanup();
    }
    window.innerWidth = 1024;
    window.dispatchEvent(new Event("resize"));
    expect(translate("Reset the order", "vi")).toBe("Đặt lại thứ tự");
  });
});

describe("the list", () => {
  it("has the four pages and nothing else, each with what is chosen now", () => {
    const onOpen = vi.fn();
    draw(<SettingsList link={LINK} onOpen={onOpen} />, { theme: "dark", tabs: ["agents", "chat", "settings"] });
    const rows = screen.getAllByRole("button");
    expect(rows.map((row) => row.textContent)).toEqual(["AppearanceDark · English", "TabsAgents, Chat, Settings", "TroubleshootingConnected", "Aboutvth 0.3.0"]);
    expect(screen.queryByText("Not available yet")).toBeNull();
    for (const row of rows) {
      fireEvent.click(row);
    }
    expect(onOpen.mock.calls.flat()).toEqual(["appearance", "tabs", "troubleshooting", "about"]);
  });
});

describe("Appearance", () => {
  it("offers the theme and the language only, both at work at once", () => {
    draw(<AppearancePage onBack={nothing} />);
    expect(screen.getAllByRole("radio").map((radio) => radio.getAttribute("value"))).toEqual(["auto", "light", "dark"]);
    expect(screen.getByRole("radio", { name: "Auto" })).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: "Dark" }));
    expect(screen.getByRole("radio", { name: "Dark" })).toBeChecked();
    for (const gone of [/accent/i, /text size/i, /^Lists$/, /reset/i, /preview/i]) {
      expect(screen.queryByText(gone)).toBeNull();
    }
    press("Tiếng Việt");
    expect(screen.getByRole("heading", { level: 1, name: "Giao diện" })).toBeInTheDocument();
    expect(localStorage.getItem("vt-locale")).toBe("vi");
  });
});

describe("Tabs", () => {
  it("moves a place and puts the default order back; the Reset is off while there is nothing to put back", () => {
    draw(<TabsPage onBack={nothing} />);
    const rows = () => [...document.querySelectorAll("li[data-row]")].map((row) => row.getAttribute("data-row"));
    expect(button("Reset the order")).toBeDisabled();
    press("Move Chat down");
    expect(rows()).toEqual(["agents", "chat", "settings"]);
    press("Reset the order");
    expect(rows()).toEqual([...DEFAULT_TABS]);
    expect(button("Reset the order")).toBeDisabled();
  });
});

describe("Troubleshooting", () => {
  it("has the server's name, address and state, and says what to check when it does not answer", () => {
    draw(trouble());
    const row = within(screen.getByRole("list", { name: "Connection" })).getByRole("listitem");
    expect(row).toHaveTextContent("desk");
    expect(row).toHaveTextContent("Connected");
    expect(row).toHaveTextContent("10.0.0.2:8765");
    expect(screen.queryByText("Three things to check")).toBeNull();
    cleanup();
    draw(trouble({ link: { ...LINK, connection: "unreachable" } }));
    expect(screen.getByText("Three things to check")).toBeInTheDocument();
  });

  it("the diagnostics hold the versions, the name, the address and the state, and nothing else", () => {
    // Everything around them that must not leave: a key, a pairing code, the text of a chat and a path.
    const loaded = {
      ...VIEW,
      token: "tok_secret",
      pairing_code: "AB12-CD34",
      harnesses: [{ name: "claude", detected: true, path: "/opt/tools/claude", version: "9", enabled: true, default_model: null, extra_args: ["--key=abc"], login_hint: null, last_turn: { ok: false, at: AT, code: "X", message: "what was asked in a chat" }, models: [] }],
    } as SettingsView;
    expect(diagnosticsOf(loaded.version, LINK).split("\n")).toEqual([
      "server name: desk",
      "server address: 10.0.0.2:8765",
      "connection: Connected",
      "server version: 0.3.0",
      "engine: 0.3.1",
      "python: 3.12.3",
    ]);
    expect(diagnosticsOf(loaded.version, LINK)).not.toMatch(/secret|AB12|--key|\/opt|asked/);
  });
});

describe("Settings on a server", () => {
  const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
  const refused: Envelope = { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  const sent: string[] = [];
  const pc = { answers: true };
  let copied: string[];

  beforeEach(() => {
    sent.length = 0;
    pc.answers = true;
    copied = [];
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: async (text: string) => void copied.push(text) } });
    window.innerWidth = 390;
    window.dispatchEvent(new Event("resize"));
    setTransport({
      async run(argv) {
        sent.push(argv.join(" "));
        if (!pc.answers) return refused;
        if (argv[0] === "version") return ok(VIEW.version);
        if (argv.join(" ") === "remote status") return ok({ running: true, server: { name: "desk" }, devices: { active: 0 }, pending_codes: 1, code: "AB12-CD34", token: "tok_secret" });
        if (argv[0] === "update") return ok({ ...NEWER, release_url: null });
        return refused;
      },
      stream(argv: string[]) {
        sent.push(argv.join(" "));
        return { cancel() {}, done: Promise.resolve(ok({ updated: true, version: "0.3.1", message: "Updated to 0.3.1" })) };
      },
    } as Parameters<typeof setTransport>[0]);
  });
  afterEach(() => {
    Reflect.deleteProperty(navigator, "clipboard");
    window.innerWidth = 1024;
    window.dispatchEvent(new Event("resize"));
  });

  async function open(...addresses: string[]) {
    const pages = systemRoutes.filter((route) => route.path === "/settings");
    const router = createMemoryRouter([{ element: <Layout />, children: [{ path: "/chat", element: <Screen title="Chat">page</Screen> }, ...pages] }], { initialEntries: addresses, initialIndex: addresses.length - 1 });
    render(
      <I18nProvider>
        <I18nBridge>
          <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
            <RouterProvider router={router} />
          </QueryClientProvider>
        </I18nBridge>
      </I18nProvider>,
    );
    await screen.findByRole("heading", { level: 1 });
    return { back: () => act(async () => void (await router.navigate(-1))), where: () => router.state.location.pathname };
  }

  it("copies the diagnostics as text", async () => {
    await open("/settings/troubleshooting");
    await within(screen.getByRole("list", { name: "Connection" })).findByText("desk");
    fireEvent.click(await screen.findByRole("button", { name: "Copy diagnostics" }));
    expect(await screen.findByText("Copied")).toBeInTheDocument();
    expect(copied).toEqual([diagnosticsOf(VIEW.version, { ...LINK, host: window.location.host })]);
    expect(copied[0]).not.toMatch(/AB12|tok_secret/);
  });

  it("Check the connection repeats the reads of Retry, says Checking meanwhile, and reads the versions that failed", async () => {
    pc.answers = false;
    await open("/settings/troubleshooting");
    expect(await screen.findByText("The diagnostics did not load")).toBeInTheDocument();
    pc.answers = true;
    sent.length = 0;
    press("Check the connection");
    await screen.findByRole("button", { name: "Copy diagnostics" });
    const row = () => within(screen.getByRole("list", { name: "Connection" })).getByRole("listitem");
    await waitFor(() => expect(row()).toHaveTextContent("Connected"));
    expect(sent).toEqual(expect.arrayContaining(["version", "paper status", "remote status"]));
    // Reads alone: nothing is changed and nothing new is asked.
    expect(sent.filter((call) => /install|set|halt|--force/.test(call))).toEqual([]);
  });

  it("About shows the answer of the one check, asks before the install, and sends the commands of the PC page", async () => {
    await open("/settings/about");
    expect(await screen.findByText("Update available: 0.3.1")).toBeInTheDocument();
    expect(sent.filter((call) => call.startsWith("update"))).toEqual(["update check"]);
    // The harnesses are the PC's: the app does not read them.
    expect(sent).not.toContain("chat harnesses");
    press("Check again");
    await waitFor(() => expect(sent.filter((call) => call.startsWith("update"))).toEqual(["update check", "update check --force"]));
    fireEvent.click(await screen.findByRole("button", { name: "Install 0.3.1" }));
    const question = within(screen.getByRole("dialog", { name: "Install 0.3.1?" }));
    expect(sent.some((call) => call.startsWith("update install"))).toBe(false);
    fireEvent.click(question.getByRole("button", { name: "Install 0.3.1" }));
    expect(await screen.findByText("Update installed")).toBeInTheDocument();
    expect(sent.filter((call) => call.startsWith("update install"))).toHaveLength(1);
  });

  it("Back of a page returns to the list and leaves no step in the history behind it", async () => {
    const { back, where } = await open("/chat", "/settings");
    fireEvent.click(screen.getByRole("button", { name: /^Tabs/ }));
    await screen.findByRole("heading", { level: 1, name: "Tabs" });
    press("Back to Settings");
    await screen.findByRole("heading", { level: 1, name: "Settings" });
    await back();
    expect(where()).toBe("/chat");
  });

  it("Back of a page opened by its address returns to the list", async () => {
    const { back, where } = await open("/chat", "/settings/about");
    press("Back to Settings");
    await screen.findByRole("heading", { level: 1, name: "Settings" });
    await back();
    expect(where()).toBe("/chat");
  });
});
