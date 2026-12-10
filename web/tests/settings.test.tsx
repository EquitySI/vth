import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetInstall } from "../src/api/settings";
import { type CliEvent, type Envelope, type Transport, setTransport } from "../src/api/transport";
import { UPDATE_KEY, type UpdateInfo as ShellUpdate } from "../src/components/UpdateDialog";
import { pickValue } from "../src/design/primitives/testing";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";
import { I18nProvider } from "../src/lib/i18n";
import { Settings } from "../src/pages/Settings";
import { systemRoutes } from "../src/routes/system";
import { type UpdateFlow, canInstall, initialSettingsUi, settingsUi } from "../src/screens/settings/settings";
import type { UpdateInfo } from "../src/design/contract/settings";

// Settings (S-31, Spec 16 section 18.28) on a fake transport and a fake clock: the version, the theme and the language,
// the update from the shell's one check, Check for updates and Install, and the loading parts.

const desktop = vi.hoisted(() => ({
  on: false,
  install: vi.fn(),
  restart: vi.fn(async () => undefined),
}));
vi.mock("../src/api/desktop", () => ({
  isDesktop: () => desktop.on,
  appStatus: vi.fn(async () => ({ cli: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
  appCheckUpdate: vi.fn(async () => ({ current_version: "0.3.0", available: true, version: "0.4.0", date: "2026-12-05T00:00:00Z", body: "The app's notes." })),
  appInstallUpdate: desktop.install,
  appRestart: desktop.restart,
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const VERSION = { version: "0.3.0", engine: "0.3.0", python: "3.12.3" };
const CHECK = {
  current_version: "0.3.0",
  latest_version: "0.3.1",
  update_available: true,
  install_mode: "pip_wheel",
  release_url: "https://github.com/example/vth/releases/tag/v0.3.1",
  published_at: "2026-12-04T10:00:00Z",
  notes: "Fixes the drift report.",
};

const CACHE = {
  budget_bytes: 500_000_000, budget_from: "default", machine_bytes: 17_179_869_184, total_bytes: 0,
  processes: [{
    pid: 41822, kind: "server", answering: true, started: "2026-12-07T07:58:02Z", updated: "2026-12-07T07:58:02Z",
    budget_bytes: 500_000_000, used_bytes: 0, hits: 0, misses: 0, evictions: 0, too_large: 0, load_ms: 0, entries: [],
  }],
};
const CONFIG = {
  cache_budget_mb: 500, sql_memory_mb: 256, sql_timeout_s: 10,
  from: { cache_budget_mb: "default", sql_memory_mb: "default", sql_timeout_s: "default" },
};

/** What the shell's check found, as `useUpdateCheck` keeps it. */
const SHELL: ShellUpdate = {
  current: "0.3.0",
  latest: "0.3.1",
  available: true,
  notes: "Fixes the drift report.",
  published: "2026-12-04T10:00:00Z",
  url: null,
  mode: "pip_wheel",
};

interface Pc {
  sent: string[][];
  streamed: string[][];
  delay: number;
  failing: Record<string, Envelope>;
  check: Envelope;
  /** What `update install` streams, one event at a time, and how it ends. */
  progress: CliEvent[];
  end: Envelope;
  /** The install waits for this before it ends. */
  hold: Promise<void> | null;
}

function pc(partial: Partial<Pc> = {}): Pc {
  return {
    sent: [],
    streamed: [],
    delay: 0,
    failing: {},
    check: ok(CHECK),
    progress: [
      { event: "progress", stage: "downloading", percent: 40, label: "SHA256SUMS.txt" },
      { event: "progress", stage: "verifying", percent: 80, label: "signature" },
    ],
    end: ok({ updated: true, version: "0.3.1", restart_required: true, install_mode: "pip_wheel", message: "Installed vth 0.3.1" }),
    hold: null,
    ...partial,
  };
}

function install(state: Pc): void {
  const transport: Transport = {
    async run(argv) {
      state.sent.push(argv);
      const failing = state.failing[argv.join(" ")];
      if (state.delay > 0) await new Promise((done) => setTimeout(done, state.delay));
      if (failing) return failing;
      if (argv[0] === "version") return ok(VERSION);
      // The Data section (S-38) reads these two; its own cases are in data-settings.test.tsx.
      if (argv.join(" ") === "data cache status") return ok(CACHE);
      if (argv.join(" ") === "config show") return ok(CONFIG);
      if (argv[0] === "update" && argv[1] === "check") return state.check;
      return fail("UNEXPECTED", argv.join(" "));
    },
    stream(argv, onEvent) {
      state.streamed.push(argv);
      const done = (async () => {
        for (const event of state.progress) onEvent(event);
        if (state.hold) await state.hold;
        return state.end;
      })();
      return { cancel() {}, done };
    },
  };
  setTransport(transport);
}

async function pass(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

interface Shell {
  data?: ShellUpdate;
  /** The shell's check failed. */
  error?: string;
}

async function open(state: Pc, shell: Shell = { data: SHELL }, client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  install(state);
  if (shell.data) client.setQueryData(UPDATE_KEY, shell.data);
  if (shell.error) await client.fetchQuery({ queryKey: UPDATE_KEY, queryFn: () => Promise.reject(new Error(shell.error)), retry: false }).catch(() => undefined);
  const view = render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={client}>
          <MemoryRouter initialEntries={["/settings"]}><Settings /></MemoryRouter>
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
  await pass(state.delay + 50);
  return { client, view };
}

// Every text of the screen has a Vietnamese entry unless it is a quant, trading or platform term (src/i18n/terms.ts) or
// data: read from the page in English, each text looked up in the catalog as the Vietnamese page would look it up.
const NAMED = ["aria-label", "title", "placeholder", "alt", "data-label"];
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  const walker = document.createTreeWalker(root as Node, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (text !== "" && !node.parentElement?.closest("[translate=no], script, style")) found.add(text);
  }
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no]")) continue;
    for (const name of NAMED) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}

function missing(texts: readonly string[]): string[] {
  const exempt = (text: string) => {
    const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
    // A text the catalog keeps as it is (a name in both languages) has an entry.
    return !/\p{L}/u.test(rest) || text === "Tiếng Việt" || text in CATALOG || /^https?:\/\//.test(text);
  };
  return texts.filter((text) => !exempt(text) && translate(text, "vi") === text).sort();
}

const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const checksOf = (state: Pc) => state.sent.filter((argv) => argv[0] === "update" && argv[1] === "check");

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-06T10:00:00Z"));
  desktop.on = false;
  desktop.install.mockReset();
  desktop.restart.mockClear();
  resetInstall();
  localStorage.clear();
  document.documentElement.removeAttribute("data-theme");
});
afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
});

describe("the address", () => {
  it("serves /settings", () => {
    expect(systemRoutes.map((route) => route.path)).toContain("/settings");
  });
});

describe("loading", () => {
  it("draws the page as a detail and its update part as rows, with their names, then the page", async () => {
    install(pc({ delay: 500 }));
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={["/settings"]}><Settings /></MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.getByRole("status", { name: "Loading settings" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the update" })).toBeInTheDocument();
    await pass(600);
    expect(screen.queryByRole("status", { name: "Loading settings" })).toBeNull();
    expect(screen.getByRole("heading", { level: 3, name: "Update the PC" })).toBeInTheDocument();
  });

  it("says Still working after 10 s", async () => {
    install(pc({ delay: 12_000 }));
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={["/settings"]}><Settings /></MemoryRouter>
      </QueryClientProvider>,
    );
    await pass(10_100);
    expect(screen.getByText("Still working...")).toBeInTheDocument();
    await pass(2_000);
    expect(screen.getByRole("heading", { level: 3, name: "Update the PC" })).toBeInTheDocument();
  });

  it("a second read keeps the page and says Updating", async () => {
    // An install the PC started elsewhere shows Refresh, which reads the page again.
    const state = pc({ hold: new Promise(() => undefined) });
    install(state);
    const client = new QueryClient();
    client.setQueryData(UPDATE_KEY, SHELL);
    const first = render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={["/settings"]}><Settings /></MemoryRouter>
      </QueryClientProvider>,
    );
    await pass(50);
    press("Install 0.3.1");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Install 0.3.1" }));
    await pass(50);
    first.unmount();

    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={["/settings"]}><Settings /></MemoryRouter>
      </QueryClientProvider>,
    );
    await pass(50);
    expect(screen.getByText("An update is installing on the PC")).toBeInTheDocument();
    state.delay = 1_000;
    press("Refresh");
    await pass(400);
    expect(screen.getByText("Updating")).toBeInTheDocument();
    expect(screen.getByText("vth 0.3.0")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading settings" })).toBeNull();
    await pass(1_000);
    expect(screen.queryByText("Updating")).toBeNull();
  });

  it("shows the error of a version that did not load, with Try again", async () => {
    const state = pc({ failing: { version: fail("STORE_ERROR", "cannot read the home") } });
    await open(state);
    expect(screen.getByText("Settings did not load")).toBeInTheDocument();
    expect(screen.getByText(/cannot read the home/)).toBeInTheDocument();
    state.failing = {};
    press("Try again");
    await pass(50);
    expect(screen.getByText("vth 0.3.0")).toBeInTheDocument();
  });
});

describe("the version", () => {
  it("shows the version, the engine and Python", async () => {
    await open(pc());
    expect(screen.getByText("vth 0.3.0")).toBeInTheDocument();
    expect(screen.getByText("3.12.3")).toBeInTheDocument();
    expect(screen.getByText("Engine")).toBeInTheDocument();
  });

  it("sends version once and no update check of its own when it opens", async () => {
    const state = pc();
    await open(state);
    expect(state.sent.filter((argv) => argv[0] === "version")).toHaveLength(1);
    expect(checksOf(state)).toHaveLength(0);
    expect(state.streamed).toHaveLength(0);
  });

  it("shows the answer of the shell's check without asking again", async () => {
    const state = pc();
    await open(state);
    expect(screen.getByText("Update available: 0.3.1")).toBeInTheDocument();
    expect(screen.getByText("Fixes the drift report.")).toBeInTheDocument();
    expect(checksOf(state)).toHaveLength(0);
  });

  it("does not ask again when the shell's check failed, and keeps the installed version visible", async () => {
    const state = pc();
    await open(state, { error: "Cannot reach the release server" });
    expect(screen.getByText("The update check failed")).toBeInTheDocument();
    expect(screen.getByText(/Cannot reach the release server/)).toBeInTheDocument();
    expect(screen.getByText("The version that runs is shown above.")).toBeInTheDocument();
    expect(screen.getByText("vth 0.3.0")).toBeInTheDocument();
    expect(screen.getByText("Version")).toBeInTheDocument();
    expect(checksOf(state)).toHaveLength(0);
  });

  it("says nothing was checked while the shell's check has not answered", async () => {
    const state = pc();
    await open(state, {});
    expect(screen.getByText("Ask the PC whether a newer release is published.")).toBeInTheDocument();
    expect(checksOf(state)).toHaveLength(0);
  });
});

describe("the theme and the language", () => {
  it("switches the theme at once and keeps it", async () => {
    await open(pc());
    const themes = screen.getByRole("radiogroup", { name: "Theme" });
    expect(within(themes).getByRole("radio", { name: "Auto" })).toBeChecked();
    fireEvent.click(within(themes).getByRole("radio", { name: "Dark" }));
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    expect(localStorage.getItem("vt-theme")).toBe("dark");
    expect(within(screen.getByRole("radiogroup", { name: "Theme" })).getByRole("radio", { name: "Dark" })).toBeChecked();
  });

  it("starts from the theme this device kept", async () => {
    localStorage.setItem("vt-theme", "light");
    await open(pc());
    expect(within(screen.getByRole("radiogroup", { name: "Theme" })).getByRole("radio", { name: "Light" })).toBeChecked();
  });

  it("switches the language to Tiếng Việt, draws it in Vietnamese and keeps it", async () => {
    await open(pc());
    pickValue("Language", "vi");
    expect(localStorage.getItem("vt-locale")).toBe("vi");
    expect(document.documentElement.lang).toBe("vi");
    expect(screen.getByRole("heading", { level: 1, name: "Cài đặt" })).toBeInTheDocument();
    expect(screen.getByRole("radiogroup", { name: "Giao diện" })).toBeInTheDocument();
  });

  it("follows a language chosen elsewhere, as the system menu does", async () => {
    localStorage.setItem("vt-locale", "vi");
    await open(pc());
    expect(screen.getByRole("heading", { level: 1, name: "Cài đặt" })).toBeInTheDocument();
    expect(screen.getByLabelText("Ngôn ngữ")).toHaveTextContent("Tiếng Việt");
  });
});

describe("Check for updates", () => {
  it("sends update check --force once on a double press and shows the answer", async () => {
    const state = pc({ delay: 300, check: ok({ ...CHECK, latest_version: "0.3.2" }) });
    await open(state, { data: { ...SHELL, available: false, latest: "0.3.0" } });
    expect(screen.getByText("You have the newest release")).toBeInTheDocument();
    const button = screen.getByRole("button", { name: "Check again" });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(screen.getByRole("button", { name: "Checking..." })).toBeInTheDocument();
    await pass(400);
    expect(checksOf(state)).toEqual([["update", "check", "--force"]]);
    expect(screen.getByText("Update available: 0.3.2")).toBeInTheDocument();
  });

  it("puts the forced answer where the shell reads it", async () => {
    const state = pc({ check: ok({ ...CHECK, latest_version: "0.3.2" }) });
    const { client } = await open(state, { data: { ...SHELL, available: false, latest: "0.3.0" } });
    press("Check again");
    await pass(50);
    expect(client.getQueryData<ShellUpdate>(UPDATE_KEY)).toMatchObject({ latest: "0.3.2", available: true });
  });

  it("a failed check says why and keeps the installed version visible", async () => {
    const state = pc({ failing: { "update check --force": fail("NETWORK", "GitHub did not answer") } });
    await open(state);
    press("Check again");
    await pass(50);
    expect(screen.getByText("The update check failed")).toBeInTheDocument();
    expect(screen.getByText(/GitHub did not answer/)).toBeInTheDocument();
    expect(screen.getByText("vth 0.3.0")).toBeInTheDocument();
    expect(screen.getByText("Version")).toBeInTheDocument();
  });

  it("says there is no newer release", async () => {
    const state = pc({ check: ok({ ...CHECK, latest_version: "0.3.0", update_available: false }) });
    await open(state, {});
    press("Check for updates");
    await pass(50);
    expect(screen.getByText("You have the newest release")).toBeInTheDocument();
  });

  it("a source checkout shows Updated with git, not from here and offers no Install", async () => {
    await open(pc(), { data: { ...SHELL, mode: "editable_git" } });
    expect(screen.getByText("Updated with git, not from here")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
    expect(screen.getByText("A source checkout (git)")).toBeInTheDocument();
  });

  it("the bundled build of the desktop app offers no Install either", async () => {
    await open(pc(), { data: { ...SHELL, mode: "frozen_sidecar" } });
    expect(screen.getByText("The desktop app updates this build")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
  });
});

describe("Install", () => {
  it("asks first, streams update install without --force, shows the steps and says to restart", async () => {
    const state = pc({ hold: new Promise((release) => setTimeout(release as () => void, 1_000)) });
    await open(state);
    press("Install 0.3.1");
    expect(state.streamed).toHaveLength(0);
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText("Install 0.3.1?")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Install 0.3.1" }));
    await pass(10);
    expect(state.streamed).toEqual([["update", "install"]]);
    expect(screen.getByRole("progressbar", { name: "Installing 0.3.1" })).toBeInTheDocument();
    expect(screen.getByText("verifying: signature (80 %)")).toBeInTheDocument();
    await pass(1_100);
    expect(screen.getByText("Update installed")).toBeInTheDocument();
    expect(screen.getByText(/Installed vth 0.3.1\. Restart vth to run the new version\./)).toBeInTheDocument();
    expect(screen.getByText("Running version")).toBeInTheDocument();
    expect(checksOf(state)).toHaveLength(0);
  });

  it("cancelling the question installs nothing", async () => {
    const state = pc();
    await open(state);
    press("Install 0.3.1");
    press("Cancel");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(state.streamed).toHaveLength(0);
  });

  it("a failed install says why and keeps the version that runs", async () => {
    const state = pc({ end: fail("CONFIG_ERROR", "the signature does not match") });
    await open(state);
    press("Install 0.3.1");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Install 0.3.1" }));
    await pass(50);
    expect(screen.getByText("The update was not installed")).toBeInTheDocument();
    expect(screen.getByText("the signature does not match")).toBeInTheDocument();
    expect(screen.getByText("The version that runs is the one above.")).toBeInTheDocument();
    expect(screen.getByText("vth 0.3.0")).toBeInTheDocument();
  });

  it("an install that changed nothing is not shown as installed", async () => {
    const state = pc({ end: ok({ updated: false, version: "0.3.0", restart_required: false, install_mode: "pip_wheel", message: "0.3.0 is the newest release" }) });
    await open(state);
    press("Install 0.3.1");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Install 0.3.1" }));
    await pass(50);
    expect(screen.queryByText("Update installed")).toBeNull();
    expect(screen.getByText("The update was not installed")).toBeInTheDocument();
    expect(screen.getByText("0.3.0 is the newest release")).toBeInTheDocument();
  });

  it("a second install is not started while one runs", async () => {
    const state = pc({ hold: new Promise(() => undefined) });
    const { view } = await open(state);
    press("Install 0.3.1");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Install 0.3.1" }));
    await pass(10);
    view.unmount();
    // Back on Settings, the install that runs is shown and cannot be started again.
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={["/settings"]}><Settings /></MemoryRouter>
      </QueryClientProvider>,
    );
    await pass(50);
    expect(screen.getByText("An update is installing on the PC")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
    expect(state.streamed).toHaveLength(1);
  });
});

describe("the desktop app", () => {
  const appInfo: ShellUpdate = { current: "0.3.0", latest: "0.4.0", available: true, notes: "The app's notes.", published: "2026-12-05T00:00:00Z", url: null, mode: "desktop" };

  it("shows the app's own update and installs it with the app's updater, then offers a restart", async () => {
    desktop.on = true;
    desktop.install.mockImplementation(async (onEvent: (event: { event: string; content_length: number | null; downloaded: number }) => void) => {
      onEvent({ event: "progress", content_length: 4_194_304, downloaded: 1_048_576 });
      return { installed: true, version: "0.4.0", restart_required: true };
    });
    const state = pc();
    await open(state, { data: appInfo });
    expect(screen.getByText("Update available: 0.4.0")).toBeInTheDocument();
    expect(screen.getByText("The desktop app")).toBeInTheDocument();
    press("Install 0.4.0");
    expect(within(screen.getByRole("dialog")).getByText(/The app downloads 0\.4\.0/)).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Install 0.4.0" }));
    await pass(50);
    expect(desktop.install).toHaveBeenCalledTimes(1);
    expect(state.streamed).toHaveLength(0);
    expect(screen.getByText("Update installed")).toBeInTheDocument();
    expect(screen.getByText(/Restart the app to run the new version\./)).toBeInTheDocument();
    press("Restart the app");
    expect(desktop.restart).toHaveBeenCalledTimes(1);
    expect(checksOf(state)).toHaveLength(0);
  });

  it("Check for updates asks the app's updater, not update check", async () => {
    desktop.on = true;
    const state = pc();
    await open(state, { data: { ...appInfo, available: false, latest: "0.3.0" } });
    press("Check again");
    await pass(50);
    expect(checksOf(state)).toHaveLength(0);
    expect(screen.getByText("Update available: 0.4.0")).toBeInTheDocument();
  });
});

describe("what the reducer does", () => {
  const info = (patch: Partial<UpdateInfo> = {}): UpdateInfo => ({
    current_version: "0.3.0",
    latest_version: "0.3.1",
    update_available: true,
    install_mode: "pip_wheel",
    published_at: null,
    notes: "",
    ...patch,
  });

  it("only a wheel or the desktop app installs", () => {
    expect(canInstall(info())).toBe(true);
    expect(canInstall(info({ install_mode: "desktop_app" }))).toBe(true);
    expect(canInstall(info({ install_mode: "editable_git" }))).toBe(false);
    expect(canInstall(info({ install_mode: "frozen_sidecar" }))).toBe(false);
    expect(canInstall(info({ update_available: false }))).toBe(false);
  });

  it("the shell's answer does not replace a check or an install of this page's own", () => {
    const own: UpdateFlow = { step: "checking" };
    const ui = settingsUi({ ...initialSettingsUi, update: own }, { type: "shell", check: { status: "ready", info: info() } });
    expect(ui.update).toBe(own);
  });

  it("the question to install opens only for a version that can be installed", () => {
    const git = settingsUi({ ...initialSettingsUi, update: { step: "checked", info: info({ install_mode: "editable_git" }) } }, { type: "ask-install" });
    expect(git.dialog).toBeNull();
    const wheel = settingsUi({ ...initialSettingsUi, update: { step: "checked", info: info() } }, { type: "ask-install" });
    expect(wheel.dialog).toBe("install");
  });
});

describe("Vietnamese", () => {
  it("has an entry for every text of every state", async () => {
    const found = new Set<string>();
    const note = () => textsOf(document.body).forEach((text) => found.add(text));
    // Loading, then the page with an update to install, its question, its progress, its failure and its result.
    install(pc({ delay: 200 }));
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={["/settings"]}><Settings /></MemoryRouter>
      </QueryClientProvider>,
    );
    note();
    await pass(300);
    note();
    cleanup();
    const state = pc({ hold: new Promise((release) => setTimeout(release as () => void, 500)) });
    await open(state);
    note();
    press("Install 0.3.1");
    note();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Install 0.3.1" }));
    await pass(10);
    note();
    await pass(600);
    note();
    press("Check again");
    note();
    await pass(50);
    cleanup();
    resetInstall();
    // The other modes, a failed check, an install that failed, and the desktop app.
    for (const mode of ["editable_git", "frozen_sidecar"] as const) {
      await open(pc(), { data: { ...SHELL, mode } });
      note();
      cleanup();
    }
    await open(pc(), { data: { ...SHELL, available: false, latest: "0.3.0" } });
    note();
    cleanup();
    await open(pc(), { error: "offline" });
    note();
    cleanup();
    await open(pc({ end: fail("CONFIG_ERROR", "bad") }));
    press("Install 0.3.1");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Install 0.3.1" }));
    await pass(50);
    note();
    cleanup();
    desktop.on = true;
    desktop.install.mockResolvedValue({ installed: true, version: "0.4.0", restart_required: true });
    await open(pc(), { data: { current: "0.3.0", latest: "0.4.0", available: true, notes: "", published: null, url: null, mode: "desktop" } });
    press("Install 0.4.0");
    note();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Install 0.4.0" }));
    await pass(50);
    note();
    cleanup();
    install(pc({ failing: { version: fail("STORE_ERROR", "cannot read the home") } }));
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={["/settings"]}><Settings /></MemoryRouter>
      </QueryClientProvider>,
    );
    await pass(50);
    note();
    const own = /^(Fixes the drift report\.|The app's notes\.|bad|offline|cannot read the home|Installed vth 0\.3\.1|0\.3\.|3\.12\.3|Version|Engine|Python|verifying: |Server \d+ MB$)/;
    expect(missing([...found].filter((text) => !own.test(text)))).toEqual([]);
  });
});
