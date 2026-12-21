import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createMemoryRouter, RouterProvider, useLocation } from "react-router-dom";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { setTransport, type Envelope, type Transport } from "../../api/transport";
import { I18nProvider } from "../../lib/i18n";
import { Layout } from "../Layout";
import { DOCK_KEY, readDockState } from "./useDockState";

// The Agent Dock's frame (P1b): closed by default with the top bar's toggle as the only way in, no floating button on any
// page (SH-19); its header's settings open the agent's page, not a popup (SH-20); it is never named Bot Dock (SH-22).

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

vi.mock("../../api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const NOW = "2026-12-01T10:00:00Z";
const HOME = { id: "home-father", harness: "claude", model: "m1", reasoning: null, conversation_id: null, title: "Home", created_at: NOW, updated_at: NOW, message_count: 0, bot_id: "father", schedule_id: null, home: true, home_until: null };
const FATHER = { id: "father", name: "Father", harness: "claude", model: "m1", enabled: true, department: null, role: "chief", skills: [], created_at: NOW, updated_at: NOW };

const transport: Transport = {
  async run(argv) {
    const [a, b, c] = argv;
    if (a === "version") return ok({ version: "0", engine: "x", python: "3" });
    if (a === "bots" && b === "list") return ok({ items: [FATHER], total: 1 });
    if (a === "bots" && b === "show") return ok(FATHER);
    if (a === "chat" && b === "harnesses") return ok({ items: [{ name: "claude", display_name: "Claude", status: "ready", detected: true, path: "/bin/claude", version: "1", enabled: true, default_model: "m1", extra_args: [], provider_id: "claude", state: "ready" }] });
    if (a === "chat" && b === "models") return ok({ harness: c, items: [{ id: "m1", name: "M1", is_default: true }], source: "static" });
    if (a === "chat" && b === "reasoning") return ok({ harness: c, items: [], source: "static" });
    if (a === "chat" && b === "sessions" && c === "home") return ok({ session: HOME, created: false });
    if (a === "chat" && b === "sessions" && c === "list") return ok({ items: [HOME] });
    if (a === "chat" && b === "sessions" && c === "show") return ok({ session: HOME, messages: [] });
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream() {
    throw new Error("no stream");
  },
};

function Where() {
  const location = useLocation();
  return <p>at {`${location.pathname}${location.search}`}</p>;
}

function renderApp(initial = "/") {
  Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: 1600 });
  const pages = ["/", "/research/alphas", "/chat", "/agents/:id"].map((path) => ({ path, element: <Where /> }));
  const router = createMemoryRouter([{ element: <Layout />, children: pages }], { initialEntries: [initial] });
  return render(
    <I18nProvider>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </I18nProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  setTransport(transport);
});
afterEach(() => {
  cleanup();
  setTransport(null);
  Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: 1024 });
});

describe("the dock's frame", () => {
  it("SH-19: starts closed, with no floating button on a page or on Chat; the top bar's toggle opens it", async () => {
    expect(readDockState().open).toBe(false);
    renderApp("/research/alphas");
    await screen.findByText("at /research/alphas");
    expect(screen.queryByTestId("bot-dock")).toBeNull();
    expect(screen.queryByRole("button", { name: /Open (Bot|Agent) Dock/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Agent Dock" }));
    expect(await screen.findByTestId("bot-dock")).toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem(DOCK_KEY) ?? "{}").open).toBe(true);
    cleanup();
    localStorage.clear();
    renderApp("/chat");
    await screen.findByText("at /chat");
    expect(screen.queryByRole("button", { name: /Dock/ })).toBeNull();
  });

  it("SH-20: the header's settings open the agent's page, not a popup", async () => {
    localStorage.setItem(DOCK_KEY, JSON.stringify({ open: true, width: 560, bot: "father", sessionByBot: {}, sendContext: true }));
    renderApp("/research/alphas");
    fireEvent.click(await screen.findByRole("button", { name: "Agent settings" }));
    expect(await screen.findByText("at /agents/father")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("SH-22: is called the Agent Dock, nowhere the Bot Dock", async () => {
    localStorage.setItem(DOCK_KEY, JSON.stringify({ open: true, width: 560, bot: "father", sessionByBot: {}, sendContext: true }));
    renderApp("/research/alphas");
    await screen.findByTestId("bot-dock");
    await waitFor(() => expect(screen.getByRole("complementary", { name: "Agent Dock" })).toBeInTheDocument());
    expect(document.body.textContent).not.toMatch(/Bot Dock|Bot settings/);
  });
});
