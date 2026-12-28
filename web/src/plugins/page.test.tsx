import { render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation, useNavigationType } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { JsPluginItem } from "../api/plugins";
import { hasScreen, routeTableOf, withoutPlugins } from "../components/workspace/routeTable";
import { systemRoutes } from "../routes/system";
import { JsPluginPage, JsPluginRedirect, legacyTarget } from "./JsPluginPage";
import { JsPluginsPanel } from "./JsPluginsPanel";

const ITEM = {
  id: "equitysi/demo",
  name: "demo",
  title: "Demo",
  version: "1.0.0",
  commit: null,
  entry: "index.html",
  icon: "plugin",
  host_api: 1,
  permissions: ["market.read"],
  connect: [],
  sends: "Nothing leaves.",
  status: "ok",
  error: null,
};

vi.mock("./JsPluginFrame", async () => {
  const { useEffect } = await import("react");
  return {
    JsPluginFrame: ({ item, onRun, onLive }: { item: { permissions: string[] }; onRun: (run: { state: string; detail: string | null }) => void; onLive?: () => void }) => {
      useEffect(() => {
        onRun({ state: "crashed", detail: "boom" });
        // A plugin of host API 3 that read a LIVE account: the host calls onLive.
        if (item.permissions.includes("broker.read")) onLive?.();
      }, []);
      useEffect(() => {
        frames.push("frame");
      }, []);
      return <div>frame</div>;
    },
  };
});

vi.mock("./worker/WorkerPluginFrame", () => ({
  WorkerPluginFrame: ({ item }: { item: { entry: string } }) => <div>{`worker frame of ${item.entry}`}</div>,
}));

/** The iframe frames that were started: a crashed one is taken off the page. */
const frames: string[] = [];
let items: unknown[] = [ITEM];
beforeEach(() => {
  frames.length = 0;
  items = [ITEM];
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ items }), { status: 200 })));
});
afterEach(() => vi.unstubAllGlobals());

function Where() {
  const location = useLocation();
  const how = useNavigationType();
  return <p data-testid="where">{`${how} ${location.pathname}${location.search}`}</p>;
}

function view(ui: React.ReactElement, at = "/plugins/equitysi/demo") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[at]}>
        <Routes>
          <Route path="/plugins/js/:name" element={<JsPluginRedirect />} />
          <Route path="/plugins/:owner/:name" element={<>{ui}<Where /></>} />
          <Route path="*" element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const row = (id: string): JsPluginItem => {
  const [, name = ""] = id.split("/");
  return { ...(ITEM as JsPluginItem), id, name };
};

describe("a JS plugin tab on the PC", () => {
  it("shows the state of the plugin with Retry now", async () => {
    view(<JsPluginPage />);
    expect(await screen.findByText(/boom/)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Retry now" })).toBeInTheDocument();
    expect(screen.getByText("v1.0.0")).toBeInTheDocument();
    expect(screen.getByText("Crashed")).toBeInTheDocument();
  });
  it("opens only the plugin of the owner in the address", async () => {
    view(<JsPluginPage />, "/plugins/someone/demo");
    expect(await screen.findByText("someone/demo is not installed")).toBeInTheDocument();
  });
  it("lists the installed plugins the catalog does not list, by id, with Open", async () => {
    items = [ITEM, row("kimnt93/local")];
    view(<JsPluginsPanel exclude={new Set(["equitysi/demo"])} />, "/plugins");
    await screen.findByText("Installed from elsewhere");
    expect(document.querySelectorAll("[translate=no][dir=ltr]")).toHaveLength(1);
    expect(document.querySelector("[translate=no][dir=ltr]")).toHaveTextContent(/^kimnt93\/local$/);
    expect(screen.getByText("1.0.0")).toBeInTheDocument();
    expect(screen.getByText("Community")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open kimnt93/local" })).toBeInTheDocument();
  });
  it("marks one Official only when it came from the catalog, and names it in full otherwise", async () => {
    const source = { kind: "catalog" as const, id: "github", url: "https://github.com/EquitySI/vth-community", index_commit: "3f9a7c1" };
    items = [{ ...row("equitysi/gone"), title: "Gone", source }, { ...row("equitysi/hand"), title: "Hand", source: { kind: "folder", path: "x" } }];
    view(<JsPluginsPanel exclude={new Set()} />, "/plugins");
    const card = async (title: string) => (await screen.findByRole("heading", { name: title })).closest("[data-tone]") as HTMLElement;
    const gone = await card("Gone");
    expect(within(gone).getByText("gone")).toBeInTheDocument();
    expect(within(gone).getByText("Official - EquitySI")).toBeInTheDocument();
    const hand = await card("Hand");
    expect(hand.querySelector("[translate=no][dir=ltr]")).toHaveTextContent(/^equitysi\/hand$/);
    expect(within(hand).getByText("Community")).toBeInTheDocument();
  });
  it("shows nothing when the catalog lists every installed plugin", async () => {
    view(<JsPluginsPanel exclude={new Set(["equitysi/demo"])} />, "/plugins");
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(screen.queryByText("Installed from elsewhere")).toBeNull();
  });
});

describe("the runtime of a plugin, from its entry", () => {
  it("runs a .js entry in the worker host, never in the iframe frame", async () => {
    items = [{ ...ITEM, entry: "main.js", host_api: 4 }];
    view(<JsPluginPage />);
    expect(await screen.findByText("worker frame of main.js")).toBeInTheDocument();
    expect(screen.queryByText("frame")).toBeNull();
    expect(document.querySelector("iframe")).toBeNull();
  });
  it("runs a .html entry in the iframe frame, never in the worker host", async () => {
    view(<JsPluginPage />);
    expect(await screen.findByText(/boom/)).toBeInTheDocument();
    expect(frames).toEqual(["frame"]);
    expect(screen.queryByText(/worker frame/)).toBeNull();
  });
  it("runs nothing for an entry that is neither", async () => {
    items = [{ ...ITEM, entry: "main.JS" }];
    view(<JsPluginPage />);
    expect(await screen.findByText("This plugin does not load")).toBeInTheDocument();
    expect(frames).toEqual([]);
    expect(screen.queryByText(/worker frame/)).toBeNull();
  });
});

describe("a plugin that reads a broker account", () => {
  it("shows the banner LIVE account, read only once it read a LIVE account", async () => {
    items = [{ ...ITEM, host_api: 3, permissions: ["broker.read"] }];
    view(<JsPluginPage />);
    expect(await screen.findByText("LIVE account, read only")).toBeInTheDocument();
  });
  it("shows no banner for a plugin that reads no account", async () => {
    view(<JsPluginPage />);
    await screen.findByText(/boom/);
    expect(screen.queryByText("LIVE account, read only")).toBeNull();
  });
});

describe("the address before the owner", () => {
  it("replaces /plugins/js/<name> with /plugins/<owner>/<name> and keeps the query", async () => {
    view(<JsPluginPage />, "/plugins/js/demo?symbol=AAA");
    expect(await screen.findByTestId("where")).toHaveTextContent("REPLACE /plugins/equitysi/demo?symbol=AAA");
  });
  it("finds a plugin of another owner when it is the only one of that name", async () => {
    items = [{ ...ITEM, id: "kimnt93/demo" }];
    view(<JsPluginPage />, "/plugins/js/demo");
    expect(await screen.findByTestId("where")).toHaveTextContent("REPLACE /plugins/kimnt93/demo");
  });
  it("says at the old address that no plugin of that name is installed, with the way to the marketplace and no command", async () => {
    items = [row("kimnt93/chart")];
    view(<JsPluginPage />, "/plugins/js/demo");
    expect(await screen.findByText("demo is not installed")).toBeInTheDocument();
    expect(screen.getByText("No plugin of that name is installed on this PC. The marketplace lists the ones you can install.")).toBeInTheDocument();
    expect(screen.queryByText(/js-install/)).toBeNull();
    expect(screen.queryByTestId("where")).toBeNull();
  });
  it("says at the old address that the plugins could not be read, never that this one is not installed", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ error: { kind: "INTERNAL", message: "The store is locked." } }), { status: 500 })));
    view(<JsPluginPage />, "/plugins/js/demo");
    expect(await screen.findByText("The plugin did not open")).toBeInTheDocument();
    expect(screen.getByText("The store is locked.")).toBeInTheDocument();
    expect(screen.queryByText(/is not installed/)).toBeNull();
  });
  it("prefers the official owner, names it when several match, and nothing when none does", () => {
    expect(legacyTarget([row("kimnt93/demo"), row("equitysi/demo")], "demo")).toBe("equitysi/demo");
    expect(legacyTarget([row("kimnt93/demo"), row("other/demo")], "demo")).toBe("equitysi/demo");
    expect(legacyTarget([row("kimnt93/chart")], "demo")).toBeNull();
  });
});

describe("the routes of a plugin", () => {
  const table = routeTableOf(systemRoutes);
  it("has the owner route and the old one on the PC, and neither on a phone or a tablet", () => {
    for (const address of ["/plugins/equitysi/yahoo-chart", "/plugins/js/yahoo-chart", "/plugins/kimnt93/dnse-data?x=1"]) {
      expect(hasScreen(table, address)).toBe(true);
      expect(hasScreen(withoutPlugins(table), address)).toBe(false);
    }
  });
});
