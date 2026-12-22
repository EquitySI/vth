import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";
import { Layout } from "../src/components/Layout";
import { askInDock } from "../src/components/dock/dockAsk";
import { DOCK_KEY, readDockState } from "../src/components/dock/useDockState";
import { I18nProvider } from "../src/lib/i18n";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";

// The Agent Dock beside the page (UX-08j, design dock), drawn by the workspace in its body (SH-01): 560 px by default, 360
// to 960 by its left edge, 16 px an arrow key and 64 px with Shift, the page keeps 640 px, Maximize and Escape, and "Ask
// now" that opens it on an agent with a draft. Below 1 024 px the app shell has no dock.

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const NOW = "2026-12-01T10:00:00Z";
const HOME = { id: "home-father", harness: "claude", model: "m1", reasoning: null, conversation_id: null, title: "Home", created_at: NOW, updated_at: NOW, message_count: 0, bot_id: "father", schedule_id: null, home: true, home_until: null };

const transport: Transport = {
  async run(argv) {
    const [a, b, c] = argv;
    if (a === "version") return ok({ version: "0", engine: "x", python: "3" });
    if (a === "bots" && b === "list") return ok(FIXTURE_BOTS_LIST);
    if (a === "chat" && b === "harnesses") return ok({ items: [{ name: "claude", display_name: "Claude", status: "ready", detected: true, path: "/bin/claude", version: "1", enabled: true, default_model: "m1", extra_args: [], provider_id: "claude", state: "ready" }] });
    if (a === "chat" && b === "models") return ok({ harness: c, items: [{ id: "m1", name: "M1", is_default: true }], source: "static" });
    if (a === "chat" && b === "reasoning") return ok({ harness: c, items: [], source: "static" });
    if (a === "chat" && b === "sessions" && c === "home") return ok({ session: { ...HOME, bot_id: argv[argv.indexOf("--bot") + 1], id: `home-${argv[argv.indexOf("--bot") + 1]}` }, created: false });
    if (a === "chat" && b === "sessions" && c === "list") return ok({ items: [HOME] });
    if (a === "chat" && b === "sessions" && c === "show") return ok({ session: HOME, messages: [] });
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream() {
    throw new Error("no stream");
  },
};

function renderApp(width: number) {
  Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: width });
  const router = createMemoryRouter([{ element: <Layout />, children: [{ path: "/", element: <div>page</div> }] }], { initialEntries: ["/"] });
  return render(
    <I18nProvider>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </I18nProvider>,
  );
}

const dock = () => screen.getByTestId("bot-dock");
const panel = () => screen.getByRole("complementary", { name: "Agent Dock" });
const widthOf = () => panel().style.width;
const OPEN = { open: true, width: 560, bot: "father", sessionByBot: {}, sendContext: true };
const edge = () => screen.getByRole("separator", { name: "Chat panel width" });

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem(DOCK_KEY, JSON.stringify(OPEN));
  setTransport(transport);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  setTransport(null);
  Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: 1024 });
});

describe("the dock's width", () => {
  it("ready: 560 px by default, 360 to 960", async () => {
    renderApp(1600);
    await waitFor(() => expect(dock()).toBeInTheDocument());
    expect(widthOf()).toBe("560px");
    expect(edge()).toHaveAttribute("aria-valuenow", "560");
    expect(edge()).toHaveAttribute("aria-valuemin", "360");
    expect(edge()).toHaveAttribute("aria-valuemax", "960");
    expect(readDockState().width).toBe(560);
  });

  it("handle-focused: 16 px an arrow key, 64 px with Shift, Home and End, a double press for the default; the width is kept", async () => {
    renderApp(1600);
    await waitFor(() => expect(dock()).toBeInTheDocument());
    edge().focus();
    fireEvent.keyDown(edge(), { key: "ArrowLeft" });
    expect(edge()).toHaveAttribute("aria-valuenow", "576");
    fireEvent.keyDown(edge(), { key: "ArrowLeft", shiftKey: true });
    expect(edge()).toHaveAttribute("aria-valuenow", "640");
    fireEvent.keyDown(edge(), { key: "ArrowRight" });
    expect(edge()).toHaveAttribute("aria-valuenow", "624");
    expect(JSON.parse(localStorage.getItem(DOCK_KEY) ?? "{}").width).toBe(624);
    fireEvent.keyDown(edge(), { key: "End" });
    expect(edge()).toHaveAttribute("aria-valuetext", "960 pixels, the widest");
    fireEvent.keyDown(edge(), { key: "Home" });
    expect(edge()).toHaveAttribute("aria-valuetext", "360 pixels, the narrowest");
    fireEvent.doubleClick(edge());
    expect(widthOf()).toBe("560px");
  });

  it("resized-wide in a narrow window: the page keeps 640 px", async () => {
    localStorage.setItem(DOCK_KEY, JSON.stringify({ ...OPEN, width: 900 }));
    // jsdom lays nothing out: the workspace's body (the room beside the sidebar) is measured 1 200 px wide.
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(1200);
    renderApp(1200);
    await waitFor(() => expect(dock()).toBeInTheDocument());
    expect(widthOf()).toBe("560px");
    expect(edge()).toHaveAttribute("aria-valuetext", "560 pixels, the widest that leaves the page 640 pixels");
    expect(readDockState().width).toBe(900);
  });

  it("maximized: fills the body beside the sidebar, and Escape gives the page back", async () => {
    renderApp(1600);
    await waitFor(() => expect(dock()).toBeInTheDocument());
    fireEvent.click(await screen.findByRole("button", { name: "Maximize" }));
    expect(dock()).toHaveAttribute("data-mode", "maximized");
    expect(panel()).toHaveAttribute("data-maximized");
    expect(widthOf()).toBe("");
    // The page under it is inert while the dock fills the body.
    expect(document.getElementById("view")).toHaveAttribute("inert");
    expect(screen.queryByRole("separator", { name: "Chat panel width" })).toBeNull();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(dock()).toHaveAttribute("data-mode", "beside"));
    expect(document.getElementById("view")).not.toHaveAttribute("inert");
    expect(screen.getByRole("button", { name: "Maximize" })).toBeInTheDocument();
  });

  it("closed by default: no panel until the top bar's toggle opens it", async () => {
    localStorage.clear();
    renderApp(1600);
    await screen.findByText("page");
    expect(screen.queryByRole("complementary", { name: "Agent Dock" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Open (Bot|Agent) Dock/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Agent Dock" }));
    await waitFor(() => expect(dock()).toBeInTheDocument());
    // The dock is in the workspace's body, under the top bar: the bar runs over it.
    const bar = screen.getByRole("banner");
    expect(bar.compareDocumentPosition(panel()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(panel().parentElement).toBe(document.getElementById("view")?.parentElement);
  });

  it("Ask now: the dock opens on that agent with the prompt in its composer", async () => {
    localStorage.setItem(DOCK_KEY, JSON.stringify({ ...OPEN, open: false }));
    renderApp(1600);
    await screen.findByText("page");
    act(() => askInDock({ bot: "analyst", draft: "Install a skill named fees with this SKILL.md:" }));
    await waitFor(() => expect(dock()).toBeInTheDocument());
    expect(readDockState()).toMatchObject({ open: true, bot: "analyst" });
    await waitFor(() => expect(screen.getByLabelText("Message")).toHaveValue("Install a skill named fees with this SKILL.md:"));
  });
});
