import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, MemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CliEvent, Envelope, Transport } from "../src/api/transport";
import { setTransport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { failureText, resetUpdateState, safeReleaseUrl, UpdateDialog } from "../src/components/UpdateDialog";
import { I18nProvider, LOCALE_KEY } from "../src/lib/i18n";
import { en } from "../src/locales/en";
import { vi as viMessages } from "../src/locales/vi";
import { Setup } from "../src/pages/Setup";

// The Tauri bridge: every updater command is a mock; nothing reaches a real updater.
const invoke = vi.hoisted(() => vi.fn());
const channels = vi.hoisted(() => [] as { onmessage: (e: unknown) => void }[]);
vi.mock("@tauri-apps/api/core", () => ({
  invoke,
  Channel: class {
    onmessage: (e: unknown) => void = () => {};
    constructor() { channels.push(this); }
  },
}));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: vi.fn(async () => null) }));

// No test may touch the network: the browser flow goes through the fake transport below.
const fetchSpy = vi.fn(async (_url?: unknown) => { throw new Error("network is off in tests"); });
// The sidebar reads the installed JS plugins from the server itself (`/api/v1/plugins-js`), and the shell asks the same
// server who looks (`/api/v1/remote/me`, UX11-25); no other call may leave the page.
const SAME_SERVER = ["/api/v1/plugins-js", "/api/v1/remote/me"];
const otherFetches = () => fetchSpy.mock.calls.filter(([url]) => !SAME_SERVER.some((path) => String(url).startsWith(path)));

const release = {
  current_version: "0.2.0",
  latest_version: "0.3.0",
  update_available: true,
  install_mode: "pip_wheel",
  release_url: "https://github.com/EquitySI/vth-oss/releases/tag/v0.3.0",
  published_at: "2026-11-20T10:00:00Z",
  notes: "## Changes\n<img src=x onerror=alert(1)> **bold**\n[click](javascript:alert(1))",
};

interface Fake {
  transport: Transport;
  runs: string[][];
  streams: string[][];
  finish: (envelope: Envelope) => void;
  emit: (event: CliEvent) => void;
}

function fakeBackend(check: () => Envelope): Fake {
  const runs: string[][] = [];
  const streams: string[][] = [];
  let finish: (e: Envelope) => void = () => {};
  let emit: (e: CliEvent) => void = () => {};
  const transport: Transport = {
    async run(argv) {
      runs.push(argv);
      if (argv[0] === "version") return { ok: true, schema: "vt.version.v1", data: { version: "0.2.0", engine: "x", python: "3" } };
      if (argv[0] === "update" && argv[1] === "check") return check();
      return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
    },
    stream(argv, onEvent) {
      streams.push(argv);
      emit = onEvent;
      const done = new Promise<Envelope>((resolve) => { finish = resolve; });
      return { cancel() {}, done };
    },
  };
  return { transport, runs, streams, finish: (e) => finish(e), emit: (e) => emit(e) };
}

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.update.check.v1", data });

function wrap(node: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <I18nProvider>
      <QueryClientProvider client={client}>{node}</QueryClientProvider>
    </I18nProvider>,
  );
}

function renderLayout() {
  const router = createMemoryRouter([{ element: <Layout />, children: [{ path: "/", element: <div /> }] }], { initialEntries: ["/"] });
  return wrap(<RouterProvider router={router} />);
}

const dialog = () => screen.getByRole("dialog");

// The update is an entry of the System menu at the bottom of the sidebar (Spec 16 section 13.1), not a pill in the top bar.
const openMenu = () => {
  const trigger = screen.getByRole("button", { name: /^System/ });
  if (trigger.getAttribute("aria-expanded") !== "true") fireEvent.click(trigger);
};
const updateItem = () => screen.findByRole("menuitem", { name: "Update to 0.3.0" });
const openUpdate = async () => {
  await screen.findByRole("button", { name: /^System,? Update$/ });
  openMenu();
  fireEvent.click(await updateItem());
};

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem(LOCALE_KEY, "en");
  invoke.mockReset();
  channels.length = 0;
  resetUpdateState();
  vi.stubGlobal("fetch", fetchSpy);
  fetchSpy.mockClear();
});

afterEach(() => {
  setTransport(null);
  vi.unstubAllGlobals();
  delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
});

describe("the browser flow (vth update on the server)", () => {
  let fake: Fake;
  beforeEach(() => {
    fake = fakeBackend(() => ok(release));
    setTransport(fake.transport);
  });

  afterEach(async () => {
    // Finish any job a case left running, then drop it, so the next case starts clean.
    await act(async () => fake.finish({ ok: true, schema: "vt.update.install.v1", data: { updated: false, version: "0.2.0", restart_required: false, install_mode: "pip_wheel", message: "x" } }));
  });

  it("checks once, marks the System menu with the newer version and installs nothing", async () => {
    renderLayout();
    const trigger = await screen.findByRole("button", { name: /^System,? Update$/ });
    fireEvent.click(trigger);
    expect(await updateItem()).toBeInTheDocument();
    expect(fake.runs).toContainEqual(["update", "check"]);
    expect(fake.streams).toEqual([]);
    expect(invoke).not.toHaveBeenCalled();
    expect(otherFetches()).toEqual([]);
  });

  it("shows the current version when nothing newer is published", async () => {
    fake = fakeBackend(() => ok({ ...release, latest_version: "0.2.0", update_available: false }));
    setTransport(fake.transport);
    renderLayout();
    await waitFor(() => expect(fake.runs).toContainEqual(["update", "check"]));
    openMenu();
    expect(screen.queryByRole("menuitem", { name: /^Update to/ })).toBeNull();
    cleanup();
    // With nothing newer there is no menu item: the dialog, opened from Settings, says so.
    wrap(<UpdateDialog onClose={() => {}} />);
    expect(await within(dialog()).findByText("You have the latest version.")).toBeInTheDocument();
    expect(within(dialog()).queryByRole("button", { name: /Download & Install/ })).toBeNull();
  });

  it("shows current and latest versions and the notes as plain text with a safe link", async () => {
    renderLayout();
    await openUpdate();
    // The header's backdrop blur would clip a fixed overlay rendered inside it.
    expect(document.querySelector("header")?.contains(dialog())).toBe(false);
    expect(within(dialog()).getByTestId("update-current")).toHaveTextContent("0.2.0");
    expect(within(dialog()).getByTestId("update-latest")).toHaveTextContent("0.3.0");
    const notes = within(dialog()).getByTestId("update-notes");
    expect(notes.textContent).toBe(release.notes);
    expect(notes.querySelector("img")).toBeNull();
    expect(notes.querySelector("a")).toBeNull();
    const link = within(dialog()).getByRole("link", { name: "Open the release page" });
    expect(link).toHaveAttribute("href", release.release_url);
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("installs only on a click, once for a double click, shows progress and the server restart guidance", async () => {
    renderLayout();
    await openUpdate();
    expect(fake.streams).toEqual([]);
    const install = within(dialog()).getByRole("button", { name: /Download & Install/ });
    fireEvent.click(install);
    fireEvent.click(install);
    await waitFor(() => expect(fake.streams).toEqual([["update", "install"]]));
    expect(install).toBeDisabled();

    await act(async () => {
      fake.emit({ event: "start", call_id: "c1" });
      fake.emit({ event: "progress", stage: "downloading", percent: 42, label: "vth-0.3.0.whl" });
    });
    const bar = within(dialog()).getByRole("progressbar");
    expect(bar).toHaveAttribute("aria-valuenow", "42");
    expect(within(dialog()).getByText(/You can close this window/)).toBeInTheDocument();

    await act(async () => fake.finish({ ok: true, schema: "vt.update.install.v1", data: { updated: true, version: "0.3.0", restart_required: true, install_mode: "pip_wheel", message: "Installed 0.3.0." } }));
    expect(await within(dialog()).findByText(/Version 0.3.0 is installed. Restart the vth server/)).toBeInTheDocument();
    expect(within(dialog()).queryByRole("button", { name: /Download & Install/ })).toBeNull();
    expect(fake.streams).toHaveLength(1);
    expect(invoke).not.toHaveBeenCalled();
    expect(otherFetches()).toEqual([]);
  });

  it("keeps the install running when the dialog closes and shows it again on reopen", async () => {
    renderLayout();
    await openUpdate();
    fireEvent.click(within(dialog()).getByRole("button", { name: /Download & Install/ }));
    await waitFor(() => expect(fake.streams).toHaveLength(1));
    await act(async () => fake.emit({ event: "progress", stage: "verifying", percent: 70, label: "checking the download" }));
    fireEvent.click(within(dialog()).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();

    openMenu();
    fireEvent.click(await updateItem());
    expect(within(dialog()).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "70");
    expect(within(dialog()).getByRole("button", { name: /Download & Install/ })).toBeDisabled();
    expect(fake.streams).toHaveLength(1);
  });

  it("shows a failed install and lets the user try again", async () => {
    wrap(<UpdateDialog onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: /Download & Install/ }));
    await waitFor(() => expect(fake.streams).toHaveLength(1));
    await act(async () => fake.finish({ ok: false, schema: "vt.error.v1", error: { code: "DATA_ERROR", message: "checksum mismatch" } }));
    expect(await screen.findByText("The update failed: checksum mismatch")).toBeInTheDocument();
    const again = screen.getByRole("button", { name: /Download & Install/ });
    expect(again).toBeEnabled();
    fireEvent.click(again);
    await waitFor(() => expect(fake.streams).toHaveLength(2));
  });

  it("shows a check that errors and checks again on a click with --force", async () => {
    let calls = 0;
    fake = fakeBackend(() => (++calls === 1 ? { ok: false, schema: "vt.error.v1", error: { code: "DATA_ERROR", message: "GitHub cannot be reached" } } : ok(release)));
    setTransport(fake.transport);
    wrap(<UpdateDialog onClose={() => {}} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not check for updates: GitHub cannot be reached");
    expect(screen.queryByRole("button", { name: /Download & Install/ })).toBeNull();
    const check = screen.getByRole("button", { name: /Check for updates/ });
    fireEvent.click(check);
    fireEvent.click(check);
    expect(await screen.findByText("Version 0.3.0 is available.")).toBeInTheDocument();
    expect(fake.runs.filter((a) => a[0] === "update")).toEqual([["update", "check"], ["update", "check", "--force"]]);
    expect(fake.streams).toEqual([]);
  });

  it("explains an editable dev checkout and offers no install", async () => {
    fake = fakeBackend(() => ok({ ...release, install_mode: "editable_git" }));
    setTransport(fake.transport);
    wrap(<UpdateDialog onClose={() => {}} />);
    expect(await screen.findByText(/runs from a developer checkout/)).toBeInTheDocument();
    expect(screen.getByText("git pull").tagName).toBe("CODE");
    expect(screen.queryByRole("button", { name: /Download & Install/ })).toBeNull();
    expect(fake.streams).toEqual([]);
  });

  it("sends a bundled copy to the desktop app and offers no install", async () => {
    fake = fakeBackend(() => ok({ ...release, install_mode: "frozen_sidecar" }));
    setTransport(fake.transport);
    wrap(<UpdateDialog onClose={() => {}} />);
    expect(await screen.findByText(/ships inside the desktop app/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Download & Install/ })).toBeNull();
  });

  it("drops a release link that is not an https GitHub page", async () => {
    fake = fakeBackend(() => ok({ ...release, release_url: "javascript:alert(1)" }));
    setTransport(fake.transport);
    wrap(<UpdateDialog onClose={() => {}} />);
    await screen.findByText("Version 0.3.0 is available.");
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("opens the dialog from the Setup page", async () => {
    wrap(<MemoryRouter><Setup /></MemoryRouter>);
    expect(await screen.findByText("Version 0.3.0 is available.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Check for updates" }));
    expect(within(dialog()).getByRole("heading", { name: "Updates" })).toBeInTheDocument();
    expect(fake.streams).toEqual([]);
  });
});

describe("the desktop flow (the app's updater, mocked Tauri)", () => {
  const status = { current_version: "0.2.0", available: true, version: "0.3.0", date: "2026-11-20", body: "<script>alert(1)</script> fixes" };

  beforeEach(() => {
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    setTransport(fakeBackend(() => ok(release)).transport);
  });

  it("checks with app_check_update and does not install", async () => {
    invoke.mockImplementation(async (cmd: string) => (cmd === "app_check_update" ? status : undefined));
    wrap(<UpdateDialog onClose={() => {}} />);
    expect(await screen.findByText("Version 0.3.0 is available.")).toBeInTheDocument();
    expect(screen.getByTestId("update-notes").textContent).toBe(status.body);
    expect(screen.getByTestId("update-notes").querySelector("script")).toBeNull();
    expect(invoke.mock.calls.map(([c]) => c)).toEqual(["app_check_update"]);
    expect(screen.queryByRole("button", { name: "Restart to apply" })).toBeNull();
  });

  it("installs once on a double click, streams progress, and restarts only on a click", async () => {
    let resolveInstall: (v: unknown) => void = () => {};
    invoke.mockImplementation((cmd: string) => {
      if (cmd === "app_check_update") return Promise.resolve(status);
      if (cmd === "app_install_update") return new Promise((r) => { resolveInstall = r; });
      return Promise.resolve(undefined);
    });
    wrap(<UpdateDialog onClose={() => {}} />);
    const install = await screen.findByRole("button", { name: /Download & Install/ });
    fireEvent.click(install);
    fireEvent.click(install);
    await waitFor(() => expect(channels).toHaveLength(1));
    expect(invoke.mock.calls.filter(([c]) => c === "app_install_update")).toHaveLength(1);
    expect(invoke).toHaveBeenCalledWith("app_install_update", { onEvent: channels[0] });

    await act(async () => channels[0]!.onmessage({ event: "progress", chunk_length: 10, content_length: 4_194_304, downloaded: 1_048_576 }));
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "25");
    expect(screen.getByText(/1.0 of 4.0 MB/)).toBeInTheDocument();

    await act(async () => resolveInstall({ installed: true, version: "0.3.0", restart_required: true }));
    expect(await screen.findByText("Version 0.3.0 is installed. Restart the app to use it.")).toBeInTheDocument();
    expect(invoke.mock.calls.some(([c]) => c === "app_restart")).toBe(false);

    const restart = screen.getByRole("button", { name: "Restart to apply" });
    fireEvent.click(restart);
    fireEvent.click(restart);
    await waitFor(() => expect(invoke.mock.calls.filter(([c]) => c === "app_restart")).toHaveLength(1));
    expect(otherFetches()).toEqual([]);
  });

  it("shows an updater error from the check", async () => {
    invoke.mockImplementation(async (cmd: string) => {
      if (cmd === "app_check_update") throw { code: "MISSING_PUBKEY", message: "Updater public key is not configured for this build." };
      return undefined;
    });
    wrap(<UpdateDialog onClose={() => {}} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Updater public key is not configured for this build. (MISSING_PUBKEY)");
    expect(screen.queryByRole("button", { name: /Download & Install/ })).toBeNull();
  });

  it("shows a failed install and a failed restart", async () => {
    let installs = 0;
    invoke.mockImplementation(async (cmd: string) => {
      if (cmd === "app_check_update") return status;
      if (cmd === "app_install_update") {
        if (++installs === 1) throw { code: "UNTRUSTED_DOWNLOAD_URL", message: "The update manifest names a download outside the public core releases." };
        return { installed: true, version: "0.3.0", restart_required: true };
      }
      if (cmd === "app_restart") throw { code: "INSTALL_IN_PROGRESS", message: "Cannot restart now." };
      return undefined;
    });
    wrap(<UpdateDialog onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: /Download & Install/ }));
    expect(await screen.findByText(/The update failed: The update manifest names a download outside/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Download & Install/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Restart to apply" }));
    expect(await screen.findByText("The app did not restart: Cannot restart now. (INSTALL_IN_PROGRESS)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Restart to apply" })).toBeEnabled();
  });

  it("keeps the install when the dialog closes", async () => {
    invoke.mockImplementation((cmd: string) => (cmd === "app_check_update" ? Promise.resolve(status) : new Promise(() => {})));
    const first = wrap(<UpdateDialog onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: /Download & Install/ }));
    await waitFor(() => expect(channels).toHaveLength(1));
    first.unmount();
    wrap(<UpdateDialog onClose={() => {}} />);
    expect(await screen.findByRole("button", { name: /Download & Install/ })).toBeDisabled();
    expect(screen.getByRole("progressbar")).toBeInTheDocument();
    expect(invoke.mock.calls.filter(([c]) => c === "app_install_update")).toHaveLength(1);
  });
});

describe("helpers", () => {
  it("accepts only https GitHub release links", () => {
    expect(safeReleaseUrl("https://github.com/EquitySI/vth-oss/releases/tag/v1")).toBe("https://github.com/EquitySI/vth-oss/releases/tag/v1");
    expect(safeReleaseUrl("http://github.com/x")).toBeNull();
    expect(safeReleaseUrl("https://github.com.evil.test/x")).toBeNull();
    expect(safeReleaseUrl("https://user:pw@github.com/x")).toBeNull();
    expect(safeReleaseUrl("javascript:alert(1)")).toBeNull();
    expect(safeReleaseUrl("not a url")).toBeNull();
    expect(safeReleaseUrl(null)).toBeNull();
  });

  it("reads the updater's { code, message } rejection and plain errors", () => {
    expect(failureText({ code: "X", message: "bad" })).toBe("bad (X)");
    expect(failureText(new Error("boom"))).toBe("boom");
    expect(failureText("plain")).toBe("plain");
  });
});

describe("en and vi strings", () => {
  const keys = (o: object) => Object.keys(o).filter((k) => k.startsWith("update.") || k.startsWith("setup.updates")).sort();
  const holes = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort();
  const ticks = (s: string) => (s.match(/`/g) ?? []).length;

  it("have the same update keys, each translated, with the same placeholders and code spans", () => {
    expect(keys(en).length).toBeGreaterThan(20);
    expect(keys(viMessages)).toEqual(keys(en));
    for (const k of keys(en) as (keyof typeof en)[]) {
      expect(viMessages[k], k).toBeTruthy();
      expect(holes(viMessages[k]), k).toEqual(holes(en[k]));
      expect(ticks(viMessages[k]), k).toBe(ticks(en[k]));
    }
  });

  it("show the dialog in Vietnamese", async () => {
    localStorage.setItem(LOCALE_KEY, "vi");
    setTransport(fakeBackend(() => ok(release)).transport);
    wrap(<UpdateDialog onClose={() => {}} />);
    expect(await screen.findByText("Đã có phiên bản 0.3.0.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Tải về và cài đặt/ })).toBeInTheDocument();
  });
});
