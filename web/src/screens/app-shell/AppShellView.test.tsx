import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider, type RouteObject } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setTransport, type Envelope, type Transport } from "../../api/transport";
import { Layout } from "../../components/Layout";
import { Screen } from "../../design/primitives";
import { I18nProvider } from "../../lib/i18n";
import { appAddressOf, AppShellView, connectionOf, RECONNECT_MS, type Connection } from "./AppShellView";

// The app shell below 1 024 px (SH-13 to SH-15, SH-17): Chat and Agents in a tab bar on a phone and a rail on a tablet,
// every other address lands on Chat, a banner and a host line tell the connection, and the menu has only the theme and
// the language.

vi.mock("../../api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const transport: Transport = {
  async run(argv) {
    if (argv[0] === "version") return ok({ version: "0.3.0", engine: "x", python: "3" });
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream() {
    return { cancel() {}, done: Promise.resolve(ok({})) };
  },
};

function setWidth(width: number) {
  Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: width });
  window.dispatchEvent(new Event("resize"));
}

const routes: RouteObject[] = ["/chat", "/agents", "/agents/:id", "/research", "/agents/schedules", "/settings"].map((path) => ({
  path,
  element: (
    <Screen title={`Title of ${path}`} large host>
      <p>page {path}</p>
    </Screen>
  ),
}));

function renderApp(initial: string) {
  const router = createMemoryRouter([{ element: <Layout />, children: routes }], { initialEntries: [initial] });
  render(
    <I18nProvider>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </I18nProvider>,
  );
  return router;
}

const nav = () => screen.getByRole("navigation", { name: "Main navigation" });

beforeEach(() => {
  localStorage.clear();
  setTransport(transport);
});
afterEach(() => {
  setTransport(null);
  setWidth(1024);
});

describe("SH-13: Chat and Agents in a tab bar or a rail", () => {
  it("a phone has the two destinations and the menu in one bottom tab bar", async () => {
    setWidth(390);
    const router = renderApp("/chat");
    expect(await screen.findByText("page /chat")).toBeInTheDocument();
    const bar = nav();
    expect(within(bar).getAllByRole("listitem")).toHaveLength(3);
    expect(within(bar).getByRole("button", { name: "Chat" })).toHaveAttribute("aria-current", "page");
    expect(within(bar).getByRole("button", { name: "Menu" })).toBeInTheDocument();
    expect(bar.closest("[data-platform='app']")).toHaveAttribute("data-width", "phone");
    fireEvent.click(within(bar).getByRole("button", { name: "Agents" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/agents"));
  });

  it("a tablet has them in a side rail with the menu at its foot", async () => {
    setWidth(800);
    renderApp("/agents/father");
    expect(await screen.findByText("page /agents/:id")).toBeInTheDocument();
    const rail = nav();
    expect(within(rail).getAllByRole("listitem")).toHaveLength(2);
    expect(within(rail).getByRole("button", { name: "Agents" })).toHaveAttribute("aria-current", "page");
    expect(within(rail).getByRole("button", { name: /Menu/ })).toBeInTheDocument();
    expect(rail.closest("[data-platform='app']")).toHaveAttribute("data-width", "tablet");
  });

  it("from 1 024 px the PC workspace is drawn, not the app", async () => {
    setWidth(1024);
    renderApp("/research");
    expect(await screen.findByText("page /research")).toBeInTheDocument();
    expect(document.querySelector("[data-platform='app'][data-width]")).toBeNull();
  });
});

describe("SH-14: every other address lands on Chat", () => {
  it.each(["/research", "/agents/schedules", "/settings"])("%s opens /chat", async (address) => {
    setWidth(600);
    const router = renderApp(address);
    expect(await screen.findByText("page /chat")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/chat");
  });

  it("keeps the app's own addresses", () => {
    expect(appAddressOf("/agents/father?tab=sessions")).toBe("/agents/father?tab=sessions");
    expect(appAddressOf("/pair")).toBe("/pair");
    expect(appAddressOf("/live?context=x")).toBe("/chat");
  });
});

describe("SH-15: the connection banner and the host line", () => {
  function view(connection: Connection, onRetry = vi.fn()) {
    render(
      <I18nProvider>
        <AppShellView address="/chat" onOpen={vi.fn()} connection={connection} serverName="desk" host="10.0.0.2:8765" onRetry={onRetry} shell={null} theme="auto" onTheme={vi.fn()}>
          <Screen title="Chat" large host>
            <p>body</p>
          </Screen>
        </AppShellView>
      </I18nProvider>,
    );
    return onRetry;
  }

  it("connected shows no banner and the PC's name with Connected under the title", () => {
    setWidth(390);
    view("connected");
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    expect(screen.getByText("desk")).toBeInTheDocument();
    expect(screen.getByText("Connected")).toBeInTheDocument();
  });

  it("reconnecting, unreachable with Retry, and no network each have their banner", () => {
    setWidth(390);
    view("reconnecting");
    expect(screen.getByText("Reconnecting to desk...")).toBeInTheDocument();
  });

  it("unreachable names the host and retries", () => {
    setWidth(390);
    const retry = view("unreachable");
    expect(screen.getByText("Cannot reach desk at 10.0.0.2:8765")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalledTimes(1);
  });

  it("offline says the phone has no network", () => {
    setWidth(390);
    view("offline");
    expect(screen.getByText("No network on this phone")).toBeInTheDocument();
    expect(screen.getByText("Offline")).toBeInTheDocument();
  });

  it("tells the state from the network, the first read and how long the server has been silent", () => {
    const now = 1_000_000;
    expect(connectionOf({ online: false, checking: false, downSince: null, now })).toBe("offline");
    expect(connectionOf({ online: true, checking: true, downSince: null, now })).toBe("checking");
    expect(connectionOf({ online: true, checking: false, downSince: null, now })).toBe("connected");
    expect(connectionOf({ online: true, checking: false, downSince: now - 1, now })).toBe("reconnecting");
    expect(connectionOf({ online: true, checking: false, downSince: now - RECONNECT_MS, now })).toBe("unreachable");
  });
});

describe("SH-17: the app's menu", () => {
  it("has the theme and the language and no page", () => {
    setWidth(390);
    render(
      <I18nProvider>
        <AppShellView address="/chat" onOpen={vi.fn()} connection="connected" serverName="desk" host="h" onRetry={vi.fn()} shell={null} theme="dark" onTheme={vi.fn()} menuOpen>
          <p>body</p>
        </AppShellView>
      </I18nProvider>,
    );
    const menu = screen.getByRole("menu");
    expect(within(menu).getByRole("menuitemcheckbox", { name: /Dark/ })).toBeInTheDocument();
    expect(within(menu).getByRole("menuitemcheckbox", { name: "Tiếng Việt" })).toBeInTheDocument();
    for (const page of ["Settings", "Devices", "Workers", "Plugin manager", "Tutorial", "Command palette"]) {
      expect(within(menu).queryByRole("menuitem", { name: page })).toBeNull();
      expect(within(menu).queryByText(page)).toBeNull();
    }
  });
});
