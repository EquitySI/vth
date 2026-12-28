import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, MemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Envelope, Transport } from "../src/api/transport";
import { setTransport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { I18nProvider, LOCALE_KEY } from "../src/lib/i18n";
import { en } from "../src/locales/en";
import { vi as viMessages } from "../src/locales/vi";
import { Settings } from "../src/pages/Settings";
import { Setup } from "../src/pages/Setup";

// The Tauri bridge: every updater command is a mock; nothing reaches a real updater.
const invoke = vi.hoisted(() => vi.fn());
vi.mock("@tauri-apps/api/core", () => ({
  invoke,
  Channel: class {
    onmessage: (e: unknown) => void = () => {};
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
}

function fakeBackend(check: () => Envelope): Fake {
  const runs: string[][] = [];
  const streams: string[][] = [];
  const transport: Transport = {
    async run(argv) {
      runs.push(argv);
      if (argv[0] === "version") return { ok: true, schema: "vt.version.v1", data: { version: "0.2.0", engine: "x", python: "3" } };
      if (argv[0] === "update" && argv[1] === "check") return check();
      if (argv[0] === "chat" && argv[1] === "harnesses") return { ok: true, schema: "vt.chat.harnesses.v1", data: { items: [] } };
      return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
    },
    stream(argv) {
      streams.push(argv);
      return { cancel() {}, done: new Promise<Envelope>(() => {}) };
    },
  };
  return { transport, runs, streams };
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
  const router = createMemoryRouter([{ element: <Layout />, children: [{ path: "/", element: <div /> }, { path: "/settings", element: <Settings /> }] }], { initialEntries: ["/"] });
  wrap(<RouterProvider router={router} />);
  return router;
}

// The update is an entry of the System menu at the bottom of the sidebar (Spec 16 section 13.1), not a pill in the top bar.
const openMenu = () => {
  const trigger = screen.getByRole("button", { name: /^System/ });
  if (trigger.getAttribute("aria-expanded") !== "true") fireEvent.click(trigger);
};
const updateItem = () => screen.findByRole("menuitem", { name: "Update to 0.3.0" });

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem(LOCALE_KEY, "en");
  invoke.mockReset();
  vi.stubGlobal("fetch", fetchSpy);
  fetchSpy.mockClear();
});

afterEach(() => {
  setTransport(null);
  vi.unstubAllGlobals();
  delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
});

// One update UI (Settings, General). Outside Settings the shell says that a newer version exists: a badge on System, at
// the bottom of the sidebar of every page, and "Update to <version>" in its menu, which opens Settings.

describe("a person who is not on Settings", () => {
  let fake: Fake;
  beforeEach(() => {
    fake = fakeBackend(() => ok(release));
    setTransport(fake.transport);
  });

  it("is told of the newer version by the System menu after one check, and nothing is installed", async () => {
    renderLayout();
    const trigger = await screen.findByRole("button", { name: /^System,? Update$/ });
    fireEvent.click(trigger);
    expect(await updateItem()).toBeInTheDocument();
    expect(fake.runs.filter((argv) => argv[0] === "update")).toEqual([["update", "check"]]);
    expect(fake.streams).toEqual([]);
    expect(invoke).not.toHaveBeenCalled();
    expect(otherFetches()).toEqual([]);
  });

  it("goes to Settings from there, which shows the same answer with Install and asks nobody again", async () => {
    const router = renderLayout();
    await screen.findByRole("button", { name: /^System,? Update$/ });
    openMenu();
    fireEvent.click(await updateItem());
    await waitFor(() => expect(router.state.location.pathname).toBe("/settings"));
    expect(await screen.findByText("Update available: 0.3.0", undefined, { timeout: 5_000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Install 0.3.0" })).toBeInTheDocument();
    expect(fake.runs.filter((argv) => argv[0] === "update")).toEqual([["update", "check"]]);
    expect(fake.streams).toEqual([]);
  });

  it("sees no mark when nothing newer is published", async () => {
    fake = fakeBackend(() => ok({ ...release, latest_version: "0.2.0", update_available: false }));
    setTransport(fake.transport);
    renderLayout();
    await waitFor(() => expect(fake.runs).toContainEqual(["update", "check"]));
    openMenu();
    expect(screen.queryByRole("menuitem", { name: /^Update to/ })).toBeNull();
  });

  it("is told in the desktop app too, by the app's own updater", async () => {
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    invoke.mockImplementation(async (cmd: string) => (cmd === "app_check_update" ? { current_version: "0.2.0", available: true, version: "0.3.0", date: "2026-11-20", body: "fixes" } : undefined));
    renderLayout();
    expect(await screen.findByRole("button", { name: /^System,? Update$/ })).toBeInTheDocument();
    expect(fake.runs.filter((argv) => argv[0] === "update")).toEqual([]);
    expect(invoke.mock.calls.some(([cmd]) => cmd === "app_install_update")).toBe(false);
  });
});

describe("Setup", () => {
  it.each([false, true])("holds the choice of the program only, no update card (desktop app: %s)", async (app) => {
    const fake = fakeBackend(() => ok(release));
    setTransport(fake.transport);
    if (app) (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    invoke.mockImplementation(async (cmd: string) => (cmd === "app_status" ? { pbt: "/usr/bin/vth", home: "/tmp/vt-home", version: "0.2.0" } : undefined));
    wrap(<MemoryRouter><Setup /></MemoryRouter>);
    expect(await screen.findByText(app ? "The vth program" : "Setup is in the desktop app")).toBeInTheDocument();
    expect(screen.queryByText("Updates")).toBeNull();
    expect(screen.queryByRole("button", { name: /Check for updates/ })).toBeNull();
    expect(fake.runs.filter((argv) => argv[0] === "update")).toEqual([]);
    expect(invoke.mock.calls.some(([cmd]) => cmd === "app_check_update")).toBe(false);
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
});
