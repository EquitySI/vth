import type { ShellView } from "../../../design/contract/workspace";
import { systemMenu, systemPick } from "../systemMenu";

const shell = (overrides: Partial<ShellView> = {}): ShellView => ({
  server: { ok: true, version: "0.3.0" },
  server_name: "workstation",
  jobs: { running: 0, queued: 0 },
  paper: { state: "none", session_id: null },
  live: { live: 0, halted: 0, needs_auth: 0 },
  accounts: [],
  remote: { running: true, devices_active: 1, pending_codes: 0 },
  alerts: { unread: 0, worst: null, newest: null },
  update: { current: "0.3.0", latest: "0.4.0", available: true },
  locale: "en",
  theme: "auto",
  ...overrides,
});

const ids = (menu: ReturnType<typeof systemMenu>) => menu.groups.flatMap((group) => group.items.map((item) => item.id));

describe("the system menu", () => {
  it("holds the system pages, the palette, the theme and the update on the PC", () => {
    const menu = systemMenu(shell(), "auto", "en", "pc");
    expect(menu.header).toBe("workstation · vth 0.3.0");
    expect(ids(menu)).toEqual([
      "open:/settings",
      "open:/devices",
      "open:/connections",
      "open:/tutorial",
      "palette",
      "theme:auto",
      "theme:light",
      "theme:dark",
      "language:en",
      "language:vi",
      "update",
    ]);
    expect(menu.badge).toBe("Update");
  });

  it("keeps to what the app has: Settings, the theme, the language and the update", () => {
    expect(ids(systemMenu(shell(), "dark", "en", "app"))).toEqual([
      "open:/settings",
      "theme:auto",
      "theme:light",
      "theme:dark",
      "language:en",
      "language:vi",
      "update",
    ]);
  });

  it("never lists Plugins, on the PC menu or the app's", () => {
    for (const platform of ["pc", "app"] as const) {
      expect(ids(systemMenu(shell(), "auto", "en", platform))).not.toContain("open:/plugins");
      const labels = systemMenu(shell(), "auto", "en", platform).groups.flatMap((group) => group.items.map((item) => item.label));
      expect(labels).not.toContain("Plugins");
    }
  });

  it("names the update only when a check found one", () => {
    const none = systemMenu(shell({ update: null }), "auto", "en", "app");
    expect(ids(none)).not.toContain("update");
    expect(none.badge).toBeUndefined();
    const found = systemMenu(shell({ update: { current: "0.3.0", latest: "0.4.0", available: true } }), "auto", "en", "app");
    expect(found.groups.flatMap((group) => group.items).find((item) => item.id === "update")?.label).toBe("Update to 0.4.0");
  });

  it("checks the theme and the language in use", () => {
    const items = systemMenu(shell(), "dark", "vi", "pc").groups.flatMap((group) => group.items);
    expect(items.filter((item) => item.checked).map((item) => item.id)).toEqual(["theme:dark", "language:vi"]);
  });

  it("has no design review aid unless a review asks for one", () => {
    const labels = systemMenu(shell(), "auto", "en", "app").groups.flatMap((group) => [group.label, ...group.items.map((item) => item.label)]);
    expect(labels).not.toContain("Design review aid");
  });

  it("says what it does not know yet", () => {
    expect(systemMenu(null, "auto", "en", "app").header).toBe("Reading the PC's state");
    expect(systemMenu(shell({ server: { ok: false, version: null } }), "auto", "en", "app").header).toBe("workstation · not answering");
  });

  it("reads a pick", () => {
    expect(systemPick("open:/settings")).toEqual({ type: "open", address: "/settings" });
    expect(systemPick("update")).toEqual({ type: "open", address: "/settings" });
    expect(systemPick("theme:light")).toEqual({ type: "theme", theme: "light" });
    expect(systemPick("language:vi")).toEqual({ type: "language", lang: "vi" });
    expect(systemPick("nothing")).toBeNull();
  });
});
