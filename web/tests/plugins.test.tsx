import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CatalogListing, ChangeOffers } from "../src/api/plugins";
import { Layout } from "../src/components/Layout";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";
import { I18nProvider, LOCALE_KEY } from "../src/lib/i18n";
import { Marketplace, Plugins } from "../src/pages/Plugins";
import { systemRoutes } from "../src/routes/system";
import { changeFlow, reviewOf, type ChangeFlow, type Job } from "../src/screens/plugins/change";
import { ChangeDialog } from "../src/screens/plugins/ChangeDialog";
import { NowProvider } from "../src/screens/shared/clock";
import { EXEC, item, listing, offers, pairable, prepared, TIGHT, VN30, YAHOO } from "../src/screens/plugins/testing";

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ cli: "/usr/bin/vth" })),
}));

// The Plugins page as the app serves it: the route, the nav item, and every word in Vietnamese.

interface Server {
  catalog: CatalogListing;
  offers: ChangeOffers;
  calls: string[];
}

let server: Server;

// The detail's author text: a description, a changelog and two pictures.
const ENTRY = {
  id: YAHOO.id,
  kind: "js",
  title: YAHOO.title,
  description: "Draws candles.",
  changelog: "1.1.0: faster.",
  cover: YAHOO.cover,
  screenshots: [YAHOO.cover, YAHOO.cover],
};

function serve(over: Partial<Omit<Server, "calls">> = {}) {
  server = { catalog: listing(), offers: offers(), calls: [], ...over };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const argv = url === "/api/v1/cli" ? ` ${(JSON.parse(String(init?.body)) as { argv: string[] }).argv.join(" ")}` : "";
      server.calls.push(`${init?.method ?? "GET"} ${url}${argv}`);
      const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
      if (url.startsWith("/api/v1/plugins/catalog")) return json(server.catalog);
      if (url === "/api/v1/plugins/changes") return json(server.offers);
      if (url === "/api/v1/plugins/changes/prepare") return json(prepared(JSON.parse(String(init?.body))));
      if (url.startsWith("/api/v1/plugins/entry")) return json(ENTRY);
      if (url.startsWith("/api/v1/plugins-js")) return json({ items: [] });
      // A picture stays loading, as an `<img>` does in jsdom: its words are those of the list.
      if (url.startsWith("/api/v1/plugins/assets/")) return new Promise<Response>(() => undefined);
      return json({ code: "NOT_FOUND", message: "no route" }, 404);
    }),
  );
}

beforeEach(() => {
  localStorage.clear();
  serve();
});

afterEach(() => vi.unstubAllGlobals());

function page(at = "/plugins") {
  const router = createMemoryRouter([{ path: "/plugins", element: <Plugins />, children: [{ path: "marketplace", element: <Marketplace /> }] }], { initialEntries: [at] });
  return render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
}

const flush = () =>
  act(async () => {
    for (let i = 0; i < 20; i++) await Promise.resolve();
  });

describe("the Plugins page", () => {
  it("serves /plugins", () => {
    expect(systemRoutes.map((route) => route.path)).toContain("/plugins");
  });

  it("reads the catalog of every kind and the offers, and changes nothing on load", async () => {
    page("/plugins/marketplace");
    expect(await screen.findByText("Yahoo chart")).toBeInTheDocument();
    expect(server.calls).toContain("GET /api/v1/plugins/catalog?kind=all");
    expect(server.calls).toContain("GET /api/v1/plugins/changes");
    // The one POST is a read: the list of what is installed, for the number in the first line.
    expect(server.calls.filter((call) => call.startsWith("POST"))).toEqual(["POST /api/v1/cli plugins list --json"]);
  });

  it("sends the CSRF word with prepare, and never apply without the button", async () => {
    page("/plugins?change=install:equitysi/yahoo-chart@1.1.0");
    await screen.findByRole("dialog");
    await flush();
    const fetchSpy = vi.mocked(fetch);
    const prepare = fetchSpy.mock.calls.find(([url]) => String(url) === "/api/v1/plugins/changes/prepare");
    expect(prepare?.[1]?.headers).toMatchObject({ "X-Requested-By": "vth-ui", "Content-Type": "application/json" });
    expect(prepare?.[1]?.credentials).toBe("same-origin");
    expect(server.calls.some((call) => call.includes("/changes/apply"))).toBe(false);
  });
});

describe("a plugin's own address", () => {
  function plugin(at: string) {
    const router = createMemoryRouter(systemRoutes, { initialEntries: [at] });
    render(
      <I18nProvider>
        <I18nBridge>
          <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
            <RouterProvider router={router} />
          </QueryClientProvider>
        </I18nBridge>
      </I18nProvider>,
    );
    return router;
  }

  it("shows a dataset plugin's detail there", async () => {
    const router = plugin("/plugins/equitysi/vn30-1d");
    expect(await screen.findByRole("heading", { name: "vn30-1d" })).toBeInTheDocument();
    expect(server.calls).toContain("GET /api/v1/plugins/catalog?kind=all");
    expect(router.state.location.pathname).toBe("/plugins/equitysi/vn30-1d");
    expect(screen.queryByText(/is not installed/)).toBeNull();
  });

  it("keeps a change on the plugin's own address", async () => {
    serve({ offers: PAIRED });
    const router = plugin("/plugins/equitysi/vn30-1d?change=install:equitysi/vn30-1d@1.0.0");
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getAllByRole("button", { name: /^(Close|Cancel)$/ })[0]!);
    await flush();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(router.state.location.pathname + router.state.location.search).toBe("/plugins/equitysi/vn30-1d");
  });

  it("finds a package by its owner and name, whose id in the catalog has a dot", async () => {
    plugin("/plugins/equitysi/exec");
    expect(await screen.findByRole("heading", { name: "exec" })).toBeInTheDocument();
  });

  it("says a page plugin that is not here is not installed, and the same of an id nobody knows", async () => {
    plugin("/plugins/equitysi/yahoo-chart");
    expect(await screen.findByText(/not installed/i)).toBeInTheDocument();
    cleanup();
    plugin("/plugins/nobody/nothing");
    expect(await screen.findByText(/not installed/i)).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------- words

// Every text of the screen has a Vietnamese entry unless it is a quant, trading or platform term or data.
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

// Data of the fixtures, ids, versions, commits and commands: not words.
const DATA = /^(vth |https?:\/\/|wss?:\/\/)|^[0-9a-f]{7,40}$|^[\d.]+$|^[a-z0-9-]+(\/[a-z0-9.-]+)?$|^[a-z]+\.[a-z]+$/;
const FIXTURE = new Set([...listing().entries.flatMap((one) => [one.title, one.summary ?? "", one.cover?.alt ?? "", ...one.tags]), ENTRY.description, ENTRY.changelog, "MIT", "The symbols you chart, to the stream.", "x", "A", "B", "C", "tight_spot"]);

function missing(texts: readonly string[]): string[] {
  const exempt = (text: string) => {
    const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
    return !/\p{L}/u.test(rest) || text in CATALOG || DATA.test(text) || FIXTURE.has(text);
  };
  return texts.filter((text) => !exempt(text) && translate(text, "vi") === text).sort();
}

const NO_GIT: ChangeOffers = { ...offers(), git: null, kinds: { ...offers().kinds, js: { changes: "terminal", reason: "no_git", message: "x" } } };
const BUNDLE: ChangeOffers = { ...offers(), kinds: { ...offers().kinds, python: { changes: "none", reason: "frozen_bundle", message: "x" } } };
const WINDOWS: ChangeOffers = { ...offers(), kinds: { ...offers().kinds, python: { changes: "by_hand", reason: "windows_python", message: "x" } } };
const STATES: CatalogListing = listing([
  item({ installed: true, current: "1.1.0" }),
  item({ id: "equitysi/a", title: "A", installed: true, current: "1.0.0", update_available: true }),
  item({ id: "equitysi/b", title: "B", installed: true, current: "1.0.0", pinned: true }),
  item({ id: "equitysi/c", title: "C", installed: true, current: "1.0.0", versions: [{ version: "1.0.0", yanked: true, folder: "x", commit: null, built_in: null, installed: true }] }),
  ...listing().entries.slice(1),
]);

const job = (state: Job["state"], stage: Job["stage"], kind: Job["kind"] = "js"): Job => ({ id: "j", kind, request: { action: "install", id: YAHOO.id, version: "1.1.0" }, state, stage, error: state === "failed" ? "x" : null });
const PAIRED: ChangeOffers = {
  ...pairable(),
  kinds: { ...offers().kinds, python: { changes: "click", reason: null, message: null }, profile: { changes: "click", reason: null, message: null }, dataset: { changes: "click", reason: null, message: null } },
  ui_session: { paired: true, expires_at: new Date(Date.now() + 15 * 60_000).toISOString(), can_pair: true },
};

function dialogTexts(flow: ChangeFlow): string[] {
  const { unmount } = render(
    <I18nProvider>
      <NowProvider now={new Date("2026-12-15T09:00:00Z")}>
        <ChangeDialog
          flow={flow}
          address={{ action: "install", id: YAHOO.id, version: "1.1.0" }}
          current={null}
          tier="official"
          onClose={() => undefined}
          onTick={() => undefined}
          onApply={() => undefined}
          onReviewAgain={() => undefined}
         
          cli="vth plugins install equitysi/yahoo-chart --version 1.1.0"
          copied={null}
          onCopy={() => undefined}
          onConfirmCode={() => undefined}
          onAskCode={() => undefined}
          pairedUntil="2026-12-15T09:15:00Z"
        />
      </NowProvider>
    </I18nProvider>,
  );
  const texts = textsOf(document.body);
  unmount();
  return texts;
}

describe("words", () => {
  it("every text of the list has a Vietnamese entry", async () => {
    const found = new Set<string>();
    for (const [data, at] of [
      [{ offers: offers() }, "/plugins/marketplace"],
      [{ offers: offers(), catalog: STATES }, "/plugins"],
      [{ offers: offers({ local: false }) }, "/plugins/marketplace"],
      [{ offers: NO_GIT }, "/plugins"],
      [{ offers: BUNDLE }, "/plugins/marketplace?kind=source,execution,connector"],
      [{ offers: WINDOWS }, "/plugins/marketplace?kind=source,execution,connector"],
      [{ offers: offers(), catalog: listing([]) }, "/plugins/marketplace?kind=dataset"],
      [{ offers: offers() }, "/plugins/marketplace?kind=js,profile&source=community&installed=1&q=nothing"],
      [{ offers: offers() }, "/plugins/marketplace?source=official"],
      [{ offers: offers() }, "/plugins/marketplace?item=equitysi/yahoo-chart"],
      [{ offers: offers(), catalog: STATES }, "/plugins/marketplace?item=equitysi/yahoo-chart"],
      [{ offers: offers(), catalog: STATES }, "/plugins/marketplace?item=equitysi/b"],
      [{ offers: offers() }, "/plugins/marketplace?item=kimnt93/dnse-data&version=1.0.0"],
      [{ offers: offers() }, "/plugins/marketplace?item=kimnt93/dnse-data&version=9.9.9"],
      [{ offers: offers() }, "/plugins/marketplace?item=equitysi.exec"],
      [{ offers: offers() }, "/plugins/marketplace?item=equitysi/binance-spot"],
      [{ offers: offers() }, "/plugins/marketplace?item=equitysi/vn30-1d"],
      [{ offers: NO_GIT }, "/plugins/marketplace?item=equitysi/yahoo-chart"],
      [{ offers: offers() }, "/plugins/marketplace?item=nobody/nothing"],
      [{ offers: pairable() }, "/plugins/marketplace"],
      [{ offers: pairable() }, "/plugins/marketplace?item=equitysi.exec"],
      [{ offers: PAIRED }, "/plugins/marketplace"],
      [{ offers: PAIRED, catalog: listing([{ ...EXEC, installed: true, current: "0.1.0" }]) }, "/plugins/marketplace?item=equitysi.exec"],
    ] as const) {
      serve(data);
      const { unmount } = page(at);
      await flush();
      for (const text of missing(textsOf(document.body))) found.add(text);
      unmount();
    }
    expect([...found].sort()).toEqual([]);
    // Twenty-three pages in one test: more than the default 5 s on a loaded machine.
  }, 30_000);

  it("every text of the review, the job and a refusal has a Vietnamese entry", () => {
    const request = { kind: "js" as const, action: "update" as const, name: YAHOO.id, version: "1.1.0" };
    const loud = reviewOf(prepared(request, { from_version: "1.0.0", yanked: true, runs_code: true, widened: { permissions: ["system.read"], hosts: ["https://x.example.com"] } }, "2026-12-15T09:02:00Z"), "update", YAHOO.id);
    const reviewing = changeFlow(changeFlow(null, { type: "start", key: "k" }), { type: "prepared", review: loud }) as ChangeFlow;
    const remove = { ...reviewing, phase: { step: "review" as const, review: { ...loud, action: "remove" as const, widened: null }, ticks: { runs_code: false, yanked: false, widened: false } } };
    const applying = { ...reviewing, phase: { step: "applying" as const, review: loud, ticks: { runs_code: true, yanked: true, widened: true } } };
    const flows: ChangeFlow[] = [
      { key: "k", slow: true, phase: { step: "preparing" } },
      reviewing,
      remove,
      { ...reviewing, phase: { step: "review", review: { ...loud, expires_at: "2026-12-15T08:00:00Z" }, ticks: { runs_code: false, yanked: false, widened: false } } },
      ...(["running", "succeeded", "failed"] as const).map((state) => ({ ...applying, phase: { step: "job" as const, review: loud, job: job(state, "stage") } })),
      ...(["expired", "stale", "unpaired", "forbidden"] as const).map((kind) => ({ ...applying, phase: { step: "refused" as const, review: loud, refusal: { kind, message: "x" } } })),
      { key: "k", slow: false, phase: { step: "error", error: { code: "NETWORK", message: "x", problems: [], retryable: true, command: null } } },
      // An update of a chat harness, for every set of what is new, and one that cannot be compared.
      ...Array.from({ length: 32 }, (_, set) => {
        const has = (at: number, names: string[]) => (set & (1 << at) ? names : []);
        const harness = { programs: ["demo-agent"], environment: ["DEMO_HOME"], settings: { folder: ".demo", file: "settings.json", fields: ["model"] }, models_file: { folder: ".demo", file: "models.json", fields: ["id"] } };
        const widened = { permissions: [], hosts: [], credentials: [], programs: has(0, ["demo-agent"]), environment: has(1, ["DEMO_HOME", "DEMO_KEY"]), reads: has(2, ["~/.demo/settings.json: model"]), sends: set & 8 ? { old: set & 16 ? null : "Nothing.", new: "Your words." } : null };
        const asked = { kind: "python" as const, action: "update" as const, name: "kimnt93.demo", version: "1.1.0" };
        const review = reviewOf(prepared(asked, { kind: "harness", from_version: "1.0.0", runs_code: true, compared: (set & 16) === 0, manifest: { hosts: [], sends: "Your words.", harness } as never, widened }, "2026-12-15T09:02:00Z"), "update", "kimnt93.demo");
        return changeFlow(changeFlow(null, { type: "start", key: "k" }), { type: "prepared", review }) as ChangeFlow;
      }),
      // The pairing box, in every state.
      { key: "k", slow: false, phase: { step: "pairing", pairing: { state: "asking" } } },
      { key: "k", slow: false, phase: { step: "pairing", pairing: { state: "offered", expires_at: "2026-12-15T09:02:00Z", wrong: 0, checking: false } } },
      { key: "k", slow: false, phase: { step: "pairing", pairing: { state: "offered", expires_at: "2026-12-15T09:02:00Z", wrong: 3, checking: false } } },
      { key: "k", slow: false, phase: { step: "pairing", pairing: { state: "offered", expires_at: "2026-12-15T09:02:00Z", wrong: 4, checking: false } } },
      { key: "k", slow: false, phase: { step: "pairing", pairing: { state: "expired" } } },
      { key: "k", slow: false, phase: { step: "pairing", pairing: { state: "locked" } } },
      { key: "k", slow: false, phase: { step: "pairing", pairing: { state: "no_terminal", message: "x" } } },
      { key: "k", slow: false, phase: { step: "pairing", pairing: { state: "failed", error: { code: "BUSY", message: "x", problems: [], retryable: true, command: null } } } },
      // A package, a profile and a dataset: their review and their job.
      ...[EXEC, TIGHT, VN30].flatMap((one) => {
        const kind: Job["kind"] = one.kind === "execution" ? "python" : (one.kind as "profile" | "dataset");
        const asked = { kind, action: "install" as const, name: one.id, version: "1.0.0" };
        const manifest = one.kind === "profile" ? { market_id: "tight_spot" } : one.kind === "dataset" ? { hosts: ["https://api.dnse.com.vn"], sends: "The symbols." } : null;
        const review = reviewOf(prepared(asked, { kind: one.kind, runs_code: kind === "python", files: 0, size_bytes: 0, manifest: manifest as never, widened: { permissions: [], hosts: [] } }, "2026-12-15T09:02:00Z"), "install", one.id);
        const ready = changeFlow(changeFlow(null, { type: "start", key: "k" }), { type: "prepared", review }) as ChangeFlow;
        const removing = { ...ready, phase: { ...ready.phase, review: { ...review, action: "remove" as const } } } as ChangeFlow;
        return [ready, removing, ...(["running", "succeeded"] as const).map((state) => ({ ...ready, phase: { step: "job" as const, review, job: job(state, "check", kind) } }))];
      }),
    ];
    expect(flows.flatMap(dialogTexts).filter((text, at, all) => all.indexOf(text) === at && missing([text]).length > 0)).toEqual([]);
  });

  it("the page is in Vietnamese", async () => {
    localStorage.setItem(LOCALE_KEY, "vi");
    page();
    await flush();
    expect(screen.getByRole("button", { name: /Làm mới/ })).toBeInTheDocument();
  });
});

describe("the nav item", () => {
  it("sits after Connections in the System menu and opens /plugins", async () => {
    serve({ catalog: listing([item({ installed: true, current: "1.1.0" }), EXEC]) });
    const router = createMemoryRouter(
      [{ element: <Layout />, children: [{ path: "/", element: <p>home</p> }, { path: "/connections", element: <p>connections</p> }, { path: "/plugins", element: <Plugins /> }] }],
      { initialEntries: ["/"] },
    );
    render(
      <I18nProvider>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </I18nProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /^System/ }));
    const items = screen.getAllByRole("menuitem").map((one) => one.textContent);
    expect(items.findIndex((text) => text?.startsWith("Plugin manager"))).toBe(items.findIndex((text) => text?.startsWith("Connections")) + 1);
    fireEvent.click(screen.getByRole("menuitem", { name: "Plugin manager" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Plugins" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/plugins");
    await flush();
    // The page lists what is installed: a package that is not is in the marketplace.
    expect(within(document.body).getAllByText("Yahoo chart").length).toBeGreaterThan(0);
    expect(within(document.body).queryByText("Execution algorithms")).toBeNull();
  });
});
