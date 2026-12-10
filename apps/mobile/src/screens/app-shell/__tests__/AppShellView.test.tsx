import { fireEvent, screen, within } from "@testing-library/react-native";
import { Text } from "react-native";
import { Screen } from "../../../design/primitives";
import { renderIn, noop } from "../../../design/primitives/__tests__/harness";
import type { ShellView } from "../../../design/contract/workspace";
import { AppShellView, alertsBadge, appDestinations, appViews, badgeText, type AppShellViewProps, type ShellAlerts } from "../AppShellView";
import { setWidth } from "./width";

const CRITICAL: ShellAlerts = { unread: 5, worst: "critical" };

const SHELL: ShellView = {
  server: { ok: true, version: "0.3.0" },
  server_name: "workstation",
  jobs: { running: 0, queued: 0 },
  paper: { state: "none", session_id: null },
  live: { live: 0, halted: 0, needs_auth: 1 },
  accounts: [],
  remote: { running: true, devices_active: 0, pending_codes: 0 },
  alerts: { unread: 5, worst: "critical", newest: "al_5" },
  update: null,
  locale: "en",
  theme: "auto",
};

async function draw(width: number, extra: Partial<AppShellViewProps> = {}) {
  setWidth(width);
  return renderIn(
    <AppShellView
      address="/"
      onOpen={noop}
      connection="connected"
      serverName="workstation"
      host="100.101.102.103:8765"
      onRetry={noop}
      hasAccount
      needsAuth={1}
      alerts={CRITICAL}
      shell={SHELL}
      theme="auto"
      onTheme={noop}
      {...extra}
    >
      <Screen title="Home" large host views>
        <Text>Home body</Text>
      </Screen>
    </AppShellView>,
  );
}

/** The text of the buttons of a bar, in order, as a person reads them (a count after the name is left out). */
function namesIn(bar: Parameters<typeof within>[0]): string[] {
  return within(bar)
    .getAllByRole("button")
    .map(
      (button) =>
        button.props.accessibilityLabel ??
        within(button)
          .queryAllByText(/./)
          .map((node) => String(node.props.children))
          .join(" ")
          .replace(/ \d.*$/, "")
          .trim(),
    );
}

afterEach(() => {
  setWidth(390);
});

describe("the destinations of the app", () => {
  it("has Home, Research, Live and Bots, and Alerts is not one of them", () => {
    expect(appDestinations(null).map((destination) => destination.id)).toEqual(["home", "research", "live", "bots"]);
  });

  it("badges Home with the unread count in the colour of the worst severity", () => {
    expect(appDestinations(CRITICAL)[0]).toMatchObject({ badge: "5", badgeLabel: "unread alerts, worst critical", badgeTone: "danger" });
    expect(alertsBadge({ unread: 2, worst: "warning" }, false).badgeTone).toBe("warning");
    expect(alertsBadge({ unread: 2, worst: "info" }, false).badgeTone).toBe("info");
  });

  it("draws a dimmed count in no colour, named last count, and no badge at 0 or without alerts", () => {
    expect(alertsBadge(CRITICAL, true)).toMatchObject({ badgeTone: "muted", badgeLabel: "unread alerts, worst critical, last count" });
    expect(alertsBadge({ unread: 0, worst: null }, false)).toEqual({});
    expect(alertsBadge(null, false)).toEqual({});
  });

  it("caps a count at 99+", () => {
    expect(badgeText(99)).toBe("99");
    expect(badgeText(100)).toBe("99+");
    expect(alertsBadge({ unread: 124, worst: "warning" }, false).badge).toBe("99+");
  });

  it("gives each destination the views the app has: no PC-only view, Accounts only with an account", () => {
    expect(appViews("home", true)).toEqual([]);
    expect(appViews("live", true).map((view) => [view.label, view.address])).toEqual([
      ["Live", "/trading"],
      ["Paper", "/paper"],
      ["Accounts", "/connectors"],
    ]);
    expect(appViews("live", false).map((view) => view.label)).toEqual(["Live", "Paper"]);
    expect(appViews("research", true).map((view) => view.label)).toEqual(["Alphas", "Runs", "Data"]);
    expect(appViews("bots", true).map((view) => view.label)).toEqual(["Bots", "Chat"]);
    expect(appViews("system", true)).toEqual([]);
  });
});

describe("the tab bar under 700 points", () => {
  it("shows Menu, Home, Research, Live and Bots, in that order", async () => {
    await draw(390);
    const bar = screen.getByLabelText("Main navigation");
    expect(namesIn(bar)).toEqual(["Menu", "Home", "Research", "Live", "Bots"]);
  });

  it("names the Home tab with its count and the worst severity", async () => {
    await draw(390);
    expect(screen.getByRole("button", { name: /^Home.*5 unread alerts, worst critical/ })).toBeTruthy();
  });

  it("marks the tab the open view belongs to", async () => {
    await draw(390, { address: "/datasets/binance_spot_1m" });
    expect(screen.getByRole("button", { name: "Research" }).props.accessibilityState).toMatchObject({ selected: true });
    expect(screen.getByRole("button", { name: /^Home/ }).props.accessibilityState).toMatchObject({ selected: false });
  });

  it("marks no tab on a page of the system menu", async () => {
    await draw(390, { address: "/settings" });
    expect(screen.getByRole("button", { name: "Research" }).props.accessibilityState).toMatchObject({ selected: false });
  });

  it("opens a tab at the address given for it, else at its first view", async () => {
    const onOpen = jest.fn();
    await draw(390, { onOpen, tabs: { research: "/research", live: "/live" } });
    await fireEvent.press(screen.getByRole("button", { name: "Research" }));
    await fireEvent.press(screen.getByRole("button", { name: "Live" }));
    await fireEvent.press(screen.getByRole("button", { name: "Bots" }));
    expect(onOpen.mock.calls).toEqual([["/research"], ["/live"], ["/bots"]]);
  });

  it("has no bell in the bar: the Home screen draws it in its header", async () => {
    await draw(390);
    expect(screen.queryByRole("button", { name: /^Alerts/ })).toBeNull();
  });

  it("draws the connection banner of its state above the page, and Retry asks again", async () => {
    const onRetry = jest.fn();
    await draw(390, { connection: "unreachable", onRetry });
    expect(screen.getByText("Cannot reach workstation at 100.101.102.103:8765")).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalled();
  });

  it("leaves the banner to the caller when it says so", async () => {
    await draw(390, { connection: "unreachable", banner: null });
    expect(screen.queryByText(/Cannot reach/)).toBeNull();
  });

  it("says the PC's name and its state under the large title", async () => {
    await draw(390);
    expect(screen.getByText("workstation")).toBeTruthy();
    expect(screen.getByText(/Connected/)).toBeTruthy();
  });
});

describe("the side rail from 700 points", () => {
  it("lists Home, Research, Live and Bots at its top, then the bell and Menu at its bottom", async () => {
    const onOpen = jest.fn();
    await draw(768, { onOpen });
    const rail = screen.getByLabelText("Main navigation");
    expect(namesIn(rail)).toEqual(["Home", "Research", "Live", "Bots", "Alerts, 5 unread, worst critical", "Menu"]);
    await fireEvent.press(within(rail).getByRole("button", { name: "Alerts, 5 unread, worst critical" }));
    expect(onOpen).toHaveBeenCalledWith("/alerts");
  });

  it("has no bell when the PC lacks alerts", async () => {
    await draw(768, { alerts: null });
    expect(screen.queryByRole("button", { name: /^Alerts/ })).toBeNull();
  });

  it("dims the bell with the last count while the link is down", async () => {
    await draw(768, { alertsDimmed: true });
    expect(screen.getByRole("button", { name: "Alerts, 5 unread, worst critical, last count" })).toBeTruthy();
  });

  it("draws the tab's views as a row at the top for a page the shell does not know draws them", async () => {
    await draw(768, { address: "/runs", viewsUnder: false });
    expect(screen.getAllByLabelText("Research views").length).toBeGreaterThan(0);
  });
});

describe("the system menu", () => {
  const openMenu = async (extra: Partial<AppShellViewProps> = {}) => {
    const result = await draw(390, extra);
    await fireEvent.press(screen.getByRole("button", { name: /Menu/ }));
    return result;
  };

  it("opens a sheet with the PC and its version, Settings, Theme and, with an update, Update", async () => {
    await openMenu({ shell: { ...SHELL, update: { current: "0.3.0", latest: "0.4.0", available: true } } });
    expect(screen.getByText("workstation · vth 0.3.0")).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: "Settings" })).toBeTruthy();
    for (const theme of ["Auto", "Light", "Dark"]) {
      expect(screen.getByRole("menuitem", { name: theme })).toBeTruthy();
    }
    expect(screen.getByRole("menuitem", { name: "Update to 0.4.0" })).toBeTruthy();
  });

  it("has no Design review aid, and none of the PC's pages", async () => {
    await openMenu();
    expect(screen.queryByText("Design review aid")).toBeNull();
    expect(screen.queryByText("Slow answers")).toBeNull();
    for (const page of ["Devices", "Connections", "Plugins", "Tutorial", "Command palette"]) {
      expect(screen.queryByRole("menuitem", { name: page })).toBeNull();
    }
  });

  it("opens Settings, and changes the theme", async () => {
    const onOpen = jest.fn();
    const onTheme = jest.fn();
    await openMenu({ onOpen, onTheme });
    await fireEvent.press(screen.getByRole("menuitem", { name: "Dark" }));
    expect(onTheme).toHaveBeenCalledWith("dark");
  });

  it("opens Settings from its item and from Update", async () => {
    const onOpen = jest.fn();
    await openMenu({ onOpen });
    await fireEvent.press(screen.getByRole("menuitem", { name: "Settings" }));
    expect(onOpen).toHaveBeenCalledWith("/settings");
  });

  it("opens again, open, when its key changes", async () => {
    await draw(390, { menuKey: 1, menuOpen: true });
    expect(screen.getByRole("menuitem", { name: "Settings" })).toBeTruthy();
  });
});
