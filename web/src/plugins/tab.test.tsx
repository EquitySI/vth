import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { missing, textsOf } from "../../tests/i18n-words";
import { ApiError } from "../api/cli";
import { installedTier, type JsItemSource } from "../api/plugins";
import { LanguageProvider, type Lang } from "../i18n";
import type { RunState } from "./host";
import { JsPluginPage } from "./JsPluginPage";
import { captionOf, iconOf, installCheckCommand, removeCommand } from "./TabChrome";

// The chrome of a JS plugin's tab, state by state as the design draws it: starting, did not open, not installed (with
// the command that checks it and installs nothing), broken, running (id, owner, version, origins, what it sends, the
// sandbox caption), disconnected, blocked host and crashed (with the command that removes it), and the way back.

const ITEM = {
  id: "equitysi/demo",
  name: "demo",
  title: "Demo",
  version: "1.0.0",
  commit: null,
  source: { kind: "catalog", id: "github", url: "https://github.com/EquitySI/vth-community", index_commit: "3f9a7c1" } as JsItemSource,
  entry: "index.html",
  icon: "plugin",
  host_api: 1,
  permissions: ["market.read"],
  connect: ["wss://stream.example.com"],
  sends: "The symbols you chart, to the stream.",
  status: "ok",
  error: null,
};

/** What the fake frame reports once it starts. */
let reported: { state: RunState; detail: string | null; origin?: string } = { state: "running", detail: null };
const starts = vi.fn();
/** What the fake frame does in place of reporting a run: nothing yet, its page shown, or its files not read. */
let does: "run" | "wait" | "show" | "fail" = "run";

vi.mock("./JsPluginFrame", async () => {
  const { useEffect } = await import("react");
  return {
    JsPluginFrame: ({ onRun, onShown, onFailed }: { onRun: (run: typeof reported) => void; onShown?: () => void; onFailed?: (message: string) => void }) => {
      useEffect(() => {
        starts();
        if (does === "run") onRun(reported);
        if (does === "show") onShown?.();
        if (does === "fail") onFailed?.("The plugin could not be read.");
      }, []);
      return <div>what the plugin draws</div>;
    },
  };
});

let items: unknown[] = [ITEM];
let answer: () => Promise<Response>;
beforeEach(() => {
  items = [ITEM];
  reported = { state: "running", detail: null };
  does = "run";
  starts.mockClear();
  answer = async () => new Response(JSON.stringify({ items }), { status: 200 });
  vi.stubGlobal("fetch", vi.fn(async () => answer()));
  Object.defineProperty(navigator, "clipboard", { value: { writeText: vi.fn(async () => undefined) }, configurable: true });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function Where() {
  const location = useLocation();
  return <p data-testid="where">{location.pathname}</p>;
}

function view(at = "/plugins/equitysi/demo", lang: Lang = "en") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <LanguageProvider initial={lang}>
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[at]}>
          <Routes>
            <Route path="/plugins/:owner/:name" element={<JsPluginPage />} />
            <Route path="*" element={<p>elsewhere</p>} />
          </Routes>
          <Where />
        </MemoryRouter>
      </QueryClientProvider>
    </LanguageProvider>,
  );
}

const bar = () => screen.getByRole("group", { name: "May connect to" }).parentElement as HTMLElement;

describe("the tab of a plugin", () => {
  it("shows the id and Loading with a starting frame while the installed plugins are read", () => {
    answer = () => new Promise<Response>(() => undefined);
    view();
    expect(screen.getByRole("heading", { level: 1, name: "equitysi/demo" })).toBeInTheDocument();
    expect(within(bar()).getByText("Loading")).toBeInTheDocument();
    expect(screen.getByText("Reading the manifest")).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Starting the plugin" })).toBeInTheDocument();
  });

  it("says the plugin did not open when the list cannot be read, and Try again reads it again", async () => {
    answer = async () => new Response(JSON.stringify({ error: { code: "INTERNAL", message: "The server failed." } }), { status: 500 });
    view();
    expect(await screen.findByText("The plugin did not open")).toBeInTheDocument();
    answer = async () => new Response(JSON.stringify({ items }), { status: 200 });
    fireEvent.click(screen.getByRole("button", { name: /^Try again/ }));
    expect(await screen.findByText("what the plugin draws")).toBeInTheDocument();
  });

  it("draws the bar of a running plugin: id, official owner, version, Running, origins, what it sends, the caption", async () => {
    view();
    expect(await screen.findByText("what the plugin draws")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Demo" })).toBeInTheDocument();
    const line = bar();
    expect(within(line).getByText("Official - EquitySI")).toBeInTheDocument();
    expect(within(line).getByText("v1.0.0")).toBeInTheDocument();
    expect(within(line).getByText("Running")).toBeInTheDocument();
    expect(within(line).getByText("wss://stream.example.com")).toBeInTheDocument();
    expect(within(line).getByText("The symbols you chart, to the stream.")).toBeInTheDocument();
    expect(screen.getByText(captionOf(ITEM))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry now" })).toBeNull();
  });

  it("names a community owner, and says No network for a plugin that connects nowhere", async () => {
    items = [{ ...ITEM, id: "kimnt93/demo", connect: [] }];
    view("/plugins/kimnt93/demo");
    await screen.findByText("what the plugin draws");
    expect(within(bar()).getByText("Community")).toBeInTheDocument();
    expect(within(bar()).getByText("No network")).toBeInTheDocument();
    expect(screen.getByText("Sandboxed plugin frame: reads market data through vth, nothing leaves this computer")).toBeInTheDocument();
  });

  it("shows an official plugin by its name alone beside the mark, also in Vietnamese, and keeps the full id in its command", async () => {
    reported = { state: "crashed", detail: null };
    for (const [lang, mark, reload] of [["en", "Official - EquitySI", "Reload demo"], ["vi", "Chính thức - EquitySI", "Tải lại demo"]] as const) {
      view(undefined, lang);
      await waitFor(() => expect(document.querySelector("[translate=no][dir=ltr]")).toHaveTextContent(/^demo$/));
      expect(screen.getByText(mark)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: reload })).toBeInTheDocument();
      expect(screen.getByText("vth plugins js-remove equitysi/demo")).toBeInTheDocument();
      cleanup();
    }
  });

  it.each([
    ["a folder", { kind: "folder", path: "x" }],
    ["another repository", { kind: "git", url: "https://example.com/x", commit: null, folder: "" }],
    ["no record", null],
  ])("is never Official by its name alone: an equitysi plugin from %s has its full id and Community", async (_from, source) => {
    items = [{ ...ITEM, source }];
    view();
    await screen.findByText("what the plugin draws");
    expect(bar().querySelector("[translate=no][dir=ltr]")).toHaveTextContent(/^equitysi\/demo$/);
    expect(within(bar()).getByText("Community")).toBeInTheDocument();
    expect(within(bar()).queryByText(/Official/)).toBeNull();
  });

  it("starts the frame again on Reload", async () => {
    view();
    await screen.findByText("what the plugin draws");
    expect(starts).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: /^Reload/ }));
    await waitFor(() => expect(starts).toHaveBeenCalledTimes(2));
  });

  it("greys the frame when disconnected, with Retry now", async () => {
    reported = { state: "disconnected", detail: null };
    view();
    await screen.findByText("what the plugin draws");
    expect(within(bar()).getByText("Disconnected")).toBeInTheDocument();
    expect(screen.getByText("The plugin's connection to wss://stream.example.com is down; it tries again by itself. What it drew stays, in grey.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry now" })).toBeInTheDocument();
    expect(document.querySelector("[data-dimmed]")).not.toBeNull();
  });

  it("says Blocked host when the sandbox stopped a request, and Retry now starts it again", async () => {
    reported = { state: "blocked", detail: "It tried https://evil.example.com." };
    view();
    await screen.findByText("what the plugin draws");
    expect(within(bar()).getByText("Blocked host")).toBeInTheDocument();
    expect(screen.getByText(/Nothing was sent\. It tried https:\/\/evil\.example\.com\./)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry now" }));
    await waitFor(() => expect(starts).toHaveBeenCalledTimes(2));
  });

  it("names the origin that the sandbox stopped a request to", async () => {
    reported = { state: "blocked", detail: null, origin: "https://evil.example.com" };
    view();
    expect(await screen.findByText("The plugin tried to reach https://evil.example.com, which its manifest does not list. The sandbox stopped it. Nothing was sent.")).toBeInTheDocument();
  });

  it("covers a starting frame with a skeleton that is slow after ten seconds, until its page is shown", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    does = "wait";
    view();
    const drawn = await screen.findByText("what the plugin draws");
    expect(drawn).not.toBeVisible();
    expect(screen.getByRole("status", { name: "Starting the plugin" })).toBeInTheDocument();
    expect(screen.queryByText("Still working...")).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(10_000));
    expect(screen.getByText("Still working...")).toBeInTheDocument();
    cleanup();
    // A plugin that never says hello is still seen once its page has loaded.
    does = "show";
    view();
    await waitFor(() => expect(screen.getByText("what the plugin draws")).toBeVisible());
    expect(screen.queryByRole("status", { name: "Starting the plugin" })).toBeNull();
  });

  it("says the plugin did not open when its files could not be read, and Try again starts it again", async () => {
    does = "fail";
    view();
    expect(await screen.findByText("The plugin did not open")).toBeInTheDocument();
    expect(screen.getByText("The plugin could not be read.")).toBeInTheDocument();
    expect(screen.getByText("The frame was not started.")).toBeInTheDocument();
    does = "run";
    fireEvent.click(screen.getByRole("button", { name: /^Try again/ }));
    expect(await screen.findByText("what the plugin draws")).toBeVisible();
    expect(screen.queryByText("The plugin did not open")).toBeNull();
  });

  it("shows the problems of the server when the installed plugins cannot be read", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new ApiError("INVALID", "The list is broken", ["plugins.json: line 3"]))));
    view();
    expect(await screen.findByText("The list is broken. plugins.json: line 3.")).toBeInTheDocument();
  });

  it("has the icon the manifest names, and a puzzle piece for any other", () => {
    expect(iconOf({ icon: "wallet" })).toBe("wallet");
    expect(iconOf({ icon: "constructor" })).toBe("puzzle");
  });

  it.each([
    [["market.read"], "reads market data through vth, nothing leaves this computer"],
    [["broker.read"], "reads the account through vth, read only, nothing leaves this computer"],
    [["market.read", "broker.read"], "reads market data and the account through vth, read only, nothing leaves this computer"],
    [["system.read"], "reads the numbers of this server, nothing leaves this computer"],
    [["usage.read"], "reads token and cost totals only, nothing leaves this computer"],
    [[], "it connects nowhere, nothing leaves this computer"],
  ])("says in the caption what a page with %j reads", (permissions, words) => {
    expect(captionOf({ permissions, connect: [] })).toBe(`Sandboxed plugin frame: ${words}`);
  });

  it("says the plugin crashed, makes Reload the main button and shows the command that removes it", async () => {
    reported = { state: "crashed", detail: "TypeError: x is undefined" };
    view();
    // What the plugin drew is gone: a sentence stands in its place.
    expect(await screen.findByText("The frame stopped. Nothing is drawn until it is reloaded.")).toBeInTheDocument();
    expect(screen.queryByText("what the plugin draws")).toBeNull();
    expect(within(bar()).getByText("Crashed")).toBeInTheDocument();
    expect(screen.getByText("The plugin crashed")).toBeInTheDocument();
    expect(screen.getByText(/TypeError: x is undefined/)).toBeInTheDocument();
    expect(screen.getByText(removeCommand(ITEM.id))).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Copy/ }));
    await waitFor(() => expect(navigator.clipboard.writeText).toHaveBeenCalledWith("vth plugins js-remove equitysi/demo"));
  });

  it("says a plugin of another id is not installed, with the check command and the way to Plugins", async () => {
    view("/plugins/someone/demo");
    expect(await screen.findByText("someone/demo is not installed")).toBeInTheDocument();
    expect(screen.getByText(installCheckCommand("someone/demo"))).toBeInTheDocument();
    expect(installCheckCommand("someone/demo")).toBe("vth plugins js-install someone/demo --dry-run");
    expect(starts).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Open the marketplace" }));
    expect(screen.getByTestId("where").textContent).toBe("/plugins/marketplace");
  });

  it("shows no command for an address that is no plugin id, so a link cannot put a shell command on the page", async () => {
    view("/plugins/a;rm%20-rf%20~/x$(id)");
    expect(await screen.findByText("This address names no plugin: an id is an owner and a name, in lower-case letters, digits and dashes.")).toBeInTheDocument();
    expect(screen.queryByText(/plugins js-install/)).toBeNull();
    expect(screen.queryByRole("button", { name: /^Copy/ })).toBeNull();
  });

  it("shows a broken plugin with its error, no frame, and the command that removes it", async () => {
    items = [{ ...ITEM, status: "broken", error: "vth-plugin.json is missing" }];
    view();
    expect(await screen.findByText("Installed, and its files cannot be read")).toBeInTheDocument();
    expect(within(bar()).getByText("Broken")).toBeInTheDocument();
    expect(screen.getByText("vth-plugin.json is missing")).toBeInTheDocument();
    expect(screen.getByText("The frame was not started.")).toBeInTheDocument();
    expect(screen.getByText(removeCommand(ITEM.id))).toBeInTheDocument();
    expect(starts).not.toHaveBeenCalled();
  });

  it("goes back to Plugins", async () => {
    view();
    await screen.findByText("what the plugin draws");
    fireEvent.click(screen.getByRole("button", { name: "Plugins" }));
    expect(screen.getByTestId("where").textContent).toBe("/plugins");
  });
});

describe("the tier of an installed plugin", () => {
  const { source } = ITEM;
  it("is the server's when it sends one", () => {
    expect(installedTier({ id: "equitysi/x", source, tier: "community" })).toBe("community");
    expect(installedTier({ id: "equitysi/x", source: null, tier: "official" })).toBe("official");
  });
  it("else is official only for an equitysi id from the catalog", () => {
    expect(installedTier({ id: "equitysi/x", source })).toBe("official");
    expect(installedTier({ id: "kimnt93/x", source })).toBe("community");
    expect(installedTier({ id: "equitysi/x", source: { kind: "folder", path: "x" } })).toBe("community");
    expect(installedTier({ id: "equitysi/x", source: { kind: "git", url: "https://example.com/x", commit: null, folder: "" } })).toBe("community");
    expect(installedTier({ id: "equitysi/x", source: null })).toBe("community");
    expect(installedTier({ id: "equitysi/x" })).toBe("community");
  });
});

describe("words", () => {
  it("every text of the chrome has a Vietnamese entry", async () => {
    const found = new Set<string>();
    const cases: [RunState, string, unknown[]][] = [
      ["running", "/plugins/equitysi/demo", [ITEM]],
      ["disconnected", "/plugins/equitysi/demo", [{ ...ITEM, connect: [] }]],
      ["blocked", "/plugins/equitysi/demo", [ITEM]],
      ["crashed", "/plugins/equitysi/demo", [ITEM]],
      ["running", "/plugins/someone/demo", [ITEM]],
      ["running", "/plugins/equitysi/demo", [{ ...ITEM, status: "broken", error: null }]],
    ];
    for (const [state, at, list] of cases) {
      reported = { state, detail: null };
      items = list;
      const { unmount } = view(at);
      await waitFor(() => expect(screen.queryByText("Reading the manifest")).toBeNull());
      for (const text of missing(textsOf(document.body))) found.add(text);
      unmount();
    }
    answer = () => new Promise<Response>(() => undefined);
    const { unmount } = view();
    for (const text of missing(textsOf(document.body))) found.add(text);
    unmount();
    const data = new Set(["Demo", "what the plugin draws", "The symbols you chart, to the stream.", "v1.0.0", "/plugins/equitysi/demo", "/plugins/someone/demo", "equitysi/demo", "someone/demo"]);
    expect([...found].filter((text) => !data.has(text)).sort()).toEqual([]);
  }, 30_000);
});
