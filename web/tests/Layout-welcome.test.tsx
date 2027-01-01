import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider, type RouteObject } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import manifest from "../../vector_trading/examples/manifest.json";
import { setTransport, type Envelope } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import type { ExampleStatus } from "../src/design/contract/settings";
import { Screen } from "../src/design/primitives";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { WelcomePage } from "../src/screens/generate-examples/WelcomePage";

// `/welcome` stands alone from the desktop width (1 024 px) up, in the browser and in the desktop app (FINAL-77): no left
// bar, no top bar and no dock; its ways out and the browser's Back work as before. Below that width nothing changes.

const desktop = vi.hoisted(() => ({ on: false }));
vi.mock("../src/api/desktop", async (load) => ({
  ...(await load<typeof import("../src/api/desktop")>()),
  isDesktop: () => desktop.on,
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });

/** The status of the example fund; every step is done in a fund that is set up, and one failed in a partial one. */
function fund(phase: ExampleStatus["phase"], over: Partial<ExampleStatus> = {}): ExampleStatus {
  const failed = (index: number) => phase === "partial" && index === 9;
  return {
    phase,
    job: phase === "not_set_up" ? null : { id: "ex_1", kind: "setup", started_at: "2026-12-30T10:00:00Z" },
    steps: manifest.steps.map((label, at) => ({ index: at + 1, label, state: phase === "not_set_up" ? "waiting" : failed(at + 1) ? "failed" : "done", reason: null, error: null })),
    items: [],
    total: manifest.steps.length,
    busy: false,
    finished_at: null,
    ...over,
  };
}

const listing = {
  ...manifest,
  datasets: manifest.datasets.map((row) => row.id),
  runs: manifest.runs.map((row) => row.id),
  accounts: manifest.accounts.map((row) => ({ ...row, fields: [], command: null })),
};

/** What `examples status` answers; null: it cannot be read. */
let status: ExampleStatus | null = fund("not_set_up");

function setWidth(width: number) {
  Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: width });
  act(() => void window.dispatchEvent(new Event("resize")));
}

const page = (path: string): RouteObject => ({ path, element: <Screen title={`Title of ${path}`}>page {path}</Screen> });
const pages: RouteObject[] = [{ path: "/welcome", element: <WelcomePage /> }, ...["/", "/chat", "/agents", "/tutorial", "/settings"].map(page)];

function open(address: string) {
  const router = createMemoryRouter([{ element: <Layout />, children: pages }], { initialEntries: [address] });
  render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
  const where = () => `${router.state.location.pathname}${router.state.location.search}`;
  return { router, where };
}

const title = () => screen.findByRole("heading", { level: 1, name: "Welcome to Vector Trading" });

/** The shell's own parts: the left bar, its System menu and the Agent Dock's button in the top bar. */
function shellParts() {
  return [screen.queryByRole("navigation", { name: "Main navigation" }), screen.queryByRole("button", { name: /^System/ }), screen.queryByRole("button", { name: /^Agent Dock/ })];
}

beforeEach(() => {
  localStorage.clear();
  desktop.on = false;
  status = fund("not_set_up");
  setWidth(1440);
  setTransport({
    async run(argv) {
      const command = argv.join(" ");
      if (command === "examples status" && status !== null) return ok({ generated: false, at: null, done: 0, failed: 0, running: false, guide: null, fund: status });
      if (command === "examples list") return ok(listing);
      return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
    },
    stream: () => ({ cancel() {}, done: Promise.resolve(ok({})) }),
  });
});
afterEach(() => {
  cleanup();
  setTransport(null);
  setWidth(1024);
});

describe("/welcome from the desktop width up", () => {
  it.each([
    [1024, false],
    [1440, false],
    [1440, true],
  ])("at %s px, in the desktop app: %s, stands alone with the product, its title and its three choices", async (width, inApp) => {
    desktop.on = inApp;
    setWidth(width);
    open("/welcome");
    await title();
    await screen.findByRole("button", { name: "Set up full example" });
    expect(screen.getByRole("button", { name: "Start empty" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Take the tutorial" })).toBeInTheDocument();
    expect(screen.getByText("Vector Trading")).toBeInTheDocument();
    expect(shellParts()).toEqual([null, null, null]);
    expect(document.title).toBe("Welcome to Vector Trading - Vector Trading");
  });

  it("also with a slash at its end", async () => {
    open("/welcome/");
    await title();
    expect(shellParts()).toEqual([null, null, null]);
  });

  it("leaves the shell around every other page", async () => {
    open("/agents");
    await screen.findByText("page /agents");
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBeInTheDocument();
  });

  it.each<[string, string, ExampleStatus | null, string]>([
    ["the offer", "Start empty", fund("not_set_up"), "/"],
    ["the offer", "Take the tutorial", fund("not_set_up"), "/tutorial"],
    ["a fund that is there", "Open Home", fund("set_up"), "/"],
    ["a fund that is there", "Meet the team", fund("set_up"), "/agents"],
    ["a fund that is there", "See what was made", fund("set_up"), "/settings?tab=examples"],
    ["a setup that failed in part", "Start with what exists", fund("partial"), "/"],
    ["a setup that runs elsewhere", "Open Home", fund("not_set_up", { busy: true }), "/"],
    ["a status that cannot be read", "Open Home", null, "/"],
  ])("goes on from %s with %s, and the browser's Back returns to the bare page", async (_, button, answer, lands) => {
    status = answer;
    const { router, where } = open("/welcome");
    fireEvent.click(await screen.findByRole("button", { name: button }));
    await vi.waitFor(() => expect(where()).toBe(lands));
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBeInTheDocument();
    await act(async () => void router.navigate(-1));
    await title();
    expect(where()).toBe("/welcome");
    expect(shellParts()).toEqual([null, null, null]);
  });
});

describe("/welcome below the desktop width", () => {
  it.each([390, 820, 1023])("at %s px lands on /chat, as before", async (width) => {
    setWidth(width);
    const { where } = open("/welcome");
    expect(await screen.findByText("page /chat")).toBeInTheDocument();
    expect(where()).toBe("/chat");
  });
});
