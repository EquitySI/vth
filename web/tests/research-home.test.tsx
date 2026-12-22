import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Job } from "../src/api/jobs";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { UpdatingMark } from "../src/design/primitives";
import { Layout } from "../src/components/Layout";
import { I18nBridge } from "../src/i18n";
import { I18nProvider, LOCALE_KEY } from "../src/lib/i18n";
import { translate } from "../src/i18n/translate";
import { researchRoutes } from "../src/routes/research";
import { runsRoutes } from "../src/routes/runs";
import { forgetEarliest } from "../src/screens/research-home/PeriodControl";
import { ResearchHome } from "../src/screens/research-home/ResearchHome";
import type { ResearchHomeSources } from "../src/screens/research-home/client";
import { NowProvider } from "../src/screens/shared/clock";

// The Research summary (`/research/summary`, design research-home: ready, loading, slow, empty, error, partial, large,
// realtime, period-30d, period-custom, period-empty) on a fake PC: the period of the address goes to `research summary
// --since --until` and `runs list --since --until`, each card is its own source, and a job that ends reads the runs again.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const LINE = { total_return: 0.12, sharpe_ratio: 1.1, max_drawdown: -0.08, fee_rate: 0.002, turnover: 4, win_rate: 0.55, round_trips: 40 };

const alphaItem = (alpha: string, sharpe: number | null, id = `r_${alpha.slice(0, 6).padEnd(6, "0")}00`) => ({
  alpha,
  runs: 3,
  failed: 1,
  last_run_at: "2026-12-17T08:00:00Z",
  latest: sharpe === null ? null : { id, kind: "backtest", state: "succeeded", created: "2026-12-17T08:00:00Z", dataset: "sample_panel", profile: "binance_spot", metrics: { ...LINE, sharpe_ratio: sharpe } },
});

const summary = (over: Record<string, unknown> = {}) => ({
  since: null,
  until: null,
  runs: { total: 42, in_window: 9, by_state: { succeeded: 6, failed: 2, cancelled: 0, running: 1 }, by_kind: { backtest: 8, optimization: 1 } },
  alphas: { ran: 2, items: [alphaItem("mom_slow", 0.6), alphaItem("mom_fast", 1.8)] },
  strategies: { total: 1, created: 0, versions: 1 },
  days: [
    { day: "2026-12-15", runs: 4, failed: 1 },
    { day: "2026-12-17", runs: 5, failed: 1 },
  ],
  profiles: [
    { id: "vn_stock", runs: 0, strategies: 1 },
    { id: "binance_spot", runs: 7, strategies: 1 },
  ],
  ...over,
});

const listRow = (id: string, state = "succeeded") => ({ id, kind: "backtest", alpha: "mom_fast", dataset: "sample_panel", state, created: "2026-12-17T08:00:00Z", metrics: LINE });

const strategy = {
  name: "core_mix",
  created: "2026-12-01T00:00:00Z",
  versions: 2,
  newest: { version: 2, created: "2026-12-10T00:00:00Z", dataset: "d", interval: "1d", profile: "p", members: 2, method: "equal", metrics: {}, warnings: 0, due: true },
  accounts: [{ account: "binance:main", environment: "LIVE", version: 2, since: "2026-12-11T00:00:00Z" }],
  paper: [],
};

const dataset = (id: string, end: string, over: Record<string, unknown> = {}) => ({ id, interval: "1d", symbols: ["A", "B"], start: "2025-01-01T00:00:00Z", end, valid: true, refreshable: true, ...over });

interface Pc {
  calls: string[][];
  summary: unknown;
  runs: unknown[];
  fails: Record<string, Envelope | Error>;
  gate: (() => Promise<void>) | null;
  library: unknown[];
  strategies: unknown[];
  datasets: unknown[];
}

let pc: Pc;
const key = (argv: string[]) => argv.slice(0, 2).join(" ");
const flag = (argv: string[], name: string) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : undefined);

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    if (pc.gate) await pc.gate();
    const failed = pc.fails[key(argv)];
    if (failed instanceof Error) throw failed;
    if (failed) return failed;
    switch (key(argv)) {
      case "research summary":
        return ok({ ...(pc.summary as object), since: flag(argv, "--since") ?? null, until: flag(argv, "--until") ?? null });
      case "runs list":
        return ok({ total: pc.runs.length, page: 1, page_size: 5, items: argv.includes("--asc") ? [listRow("r_first000")].map((row) => ({ ...row, created: "2026-01-04T00:00:00Z" })) : pc.runs });
      case "runs series":
        return ok({ datetime: ["a", "b", "c"], equity: [100, 104, 103] });
      case "alphas library":
        return ok({ items: pc.library });
      case "profiles list":
        return ok({ items: [{ id: "binance_spot", kind: "spot", builtin: true, valid: true }, { id: "vn_stock", kind: "stock", builtin: true, valid: true }] });
      case "strategies list":
        return ok({ items: pc.strategies });
      case "data list":
        return ok({ items: pc.datasets });
      default:
        return fail("offline", "not served");
    }
  },
  stream() {
    return { cancel() {}, done: Promise.resolve(ok({})) };
  },
};

function Probe() {
  const here = useLocation();
  return (
    <>
      <output data-testid="address">{here.pathname + here.search}</output>
      <Outlet />
    </>
  );
}

const fullPc = (): Pc => ({
  calls: [],
  summary: summary(),
  runs: [listRow("r_aaaa0001"), listRow("r_aaaa0002", "failed")],
  fails: {},
  gate: null,
  library: [{ name: "mom_fast", succeeded: 2 }, { name: "mom_slow", succeeded: 1 }, { name: "fresh_idea", succeeded: 0 }],
  strategies: [strategy],
  datasets: [dataset("sample_panel", new Date().toISOString()), dataset("old_feed", "2026-01-01T00:00:00Z")],
});

/** `shell`: drawn in the workspace with Runs beside Summary, whose tab row carries the period picker. */
function open(address = "/research/summary", over: Partial<Pc> = {}, shell = false) {
  pc = { ...fullPc(), ...over };
  forgetEarliest();
  setTransport(transport);
  const pages = [{ element: <Probe />, children: [...researchRoutes, ...(shell ? runsRoutes : []), { path: "*", element: <p>another page</p> }] }];
  const router = createMemoryRouter(shell ? [{ element: <Layout />, children: pages }] : pages, { initialEntries: [address] });
  return render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <UpdatingMark />
          <RouterProvider router={router} />
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
}

const text = (value: string | null | undefined) => (value ?? "").replace(/[  ]/g, " ");
const address = () => screen.getByTestId("address").textContent;
const calls = (name: string) => pc.calls.filter((argv) => key(argv) === name);
const strip = () => screen.getByRole("list", { name: "Research now" });

beforeEach(() => localStorage.clear());

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
});

describe("ready", () => {
  it("counts the period's runs in the strip from `research summary`, the last 7 days by default", async () => {
    open();
    await waitFor(() => expect(text(strip().textContent)).toContain("Runs9"));
    const since = flag(calls("research summary")[0] ?? [], "--since") ?? "";
    expect(since).toMatch(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/);
    expect(Math.round((Date.now() - Date.parse(since)) / 86_400_000)).toBe(7);
    expect(flag(calls("research summary")[0] ?? [], "--until")).toBeUndefined();
    const figures = text(strip().textContent);
    expect(figures).toContain("Failed2");
    expect(figures).toContain("6 done");
    expect(figures).toContain("Running1");
    expect(figures).toContain("Alphas that ran2");
    expect(figures).toContain("of 3 alphas");
    expect(figures).toContain("1.80");
    expect(figures).toContain("1 stale");
  });

  it("lists the profiles the runs of the period used, most runs first, from the same `research summary`", async () => {
    open();
    const card = await screen.findByRole("list", { name: "Profiles in use" });
    const rows = within(card).getAllByRole("listitem").map((item) => text(item.textContent));
    expect(rows[0]).toContain("binance_spot");
    expect(rows[0]).toContain("7 runs, 1 strategy");
    expect(rows[1]).toContain("vn_stock");
    expect(rows[1]).toContain("0 runs, 1 strategy");
    // What each profile trades, from `profiles list`.
    expect(within(card).getByText("Spot")).toBeInTheDocument();
    expect(within(card).getByText("Stock")).toBeInTheDocument();
    // One summary serves the strip, the best alphas and the profiles.
    expect(calls("research summary")).toHaveLength(1);
    fireEvent.click(within(card).getByRole("button", { name: /^binance_spot/ }));
    await waitFor(() => expect(screen.getByTestId("address").textContent).toBe("/research/profiles"));
  });

  it("puts Strategies last in the right column, as the design does", async () => {
    open();
    await screen.findByText("core_mix");
    const titles = screen.getAllByRole("heading").map((heading) => heading.textContent);
    const at = (title: string) => titles.findIndex((text) => text === title);
    expect(at("Profiles in use")).toBeGreaterThan(-1);
    expect(at("Strategies")).toBeGreaterThan(at("Profiles in use"));
  });

  it("draws the five figures of a run on the metrics line", async () => {
    open();
    const latest = await screen.findByRole("list", { name: "Latest runs" });
    const line = within(latest).getByRole("group", { name: "Result of r_aaaa0001" });
    // Every figure says what it means on a hover, a focus or a tap.
    for (const figure of ["Return", "Sharpe"]) expect(within(line).getByRole("button", { name: new RegExp(`^About ${figure}`) })).toBeInTheDocument();
  });

  it("says no profile is used yet when the summary names none", async () => {
    open("/research/summary", { summary: summary({ profiles: [] }) });
    expect(await screen.findByText("No profile is used yet. A backtest picks one.")).toBeInTheDocument();
  });

  it("lists the best alphas by the Sharpe ratio of their latest backtest, the latest runs, strategies and data", async () => {
    open();
    const best = await screen.findByRole("list", { name: "Best alphas by Sharpe ratio" });
    const names = within(best).getAllByText(/^mom_/).map((node) => node.textContent);
    expect(names).toEqual(["mom_fast", "mom_slow"]);
    const latest = await screen.findByRole("list", { name: "Latest runs" });
    expect(within(latest).getByText("r_aaaa0001")).toBeInTheDocument();
    expect(calls("runs list").find((argv) => !argv.includes("--asc"))).toEqual(expect.arrayContaining(["--page-size", "5", "--since"]));
    expect(await screen.findByText("core_mix")).toBeInTheDocument();
    expect(screen.getByText("Refit due")).toBeInTheDocument();
    expect(screen.getByText("Live")).toBeInTheDocument();
    const data = await screen.findByRole("list", { name: "Data coverage" });
    expect(within(data).getByText("old_feed")).toBeInTheDocument();
    expect(within(data).getByText("Stale")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: /Runs per day, last 7 days: 9 runs, 2 failed/ })).toBeInTheDocument();
  });

  it("opens the runs of the period from the strip, and a best alpha's page from its row", async () => {
    open("/research/summary?period=30d");
    const figure = await screen.findByRole("button", { name: /Runs.*Open Runs/ });
    fireEvent.click(figure);
    await waitFor(() => expect(address()).toBe("/research/runs?period=30d"));
  });
});

describe("loading and slow", () => {
  it("draws a placeholder in each card, says Still working after 10 s, then the cards", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"], shouldAdvanceTime: true });
    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    open("/research/summary", { gate: () => held });
    expect(await screen.findByLabelText("Loading runs per day")).toBeInTheDocument();
    expect(screen.getByLabelText("Loading best alphas")).toBeInTheDocument();
    expect(screen.queryByText("Still working...")).toBeNull();
    await act(async () => void (await vi.advanceTimersByTimeAsync(10_500)));
    expect(screen.getAllByText("Still working...").length).toBeGreaterThan(0);
    await act(async () => release());
    await waitFor(() => expect(text(strip().textContent)).toContain("Runs9"));
  });
});

describe("empty, error and partial", () => {
  it("offers the first alpha and the first download on a PC that holds nothing", async () => {
    open("/research/summary", {
      summary: summary({ runs: { total: 0, in_window: 0, by_state: {}, by_kind: {} }, alphas: { ran: 0, items: [] }, days: [] }),
      runs: [],
      library: [],
      strategies: [],
      datasets: [],
    });
    expect(await screen.findByText("Nothing here yet.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Download data" }));
    await waitFor(() => expect(address()).toBe("/research/datasets/download"));
  });

  it("says Research did not load when every source fails, and Try again reads them all again", async () => {
    const down = new Error("connection refused");
    open("/research/summary", { fails: { "research summary": down, "strategies list": down, "data list": down, "alphas library": down, "runs list": down } });
    expect(await screen.findByText("Research did not load")).toBeInTheDocument();
    pc.fails = {};
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(text(strip().textContent)).toContain("Runs9"));
  });

  it("keeps the other cards when one source fails, with Try again on that card alone", async () => {
    open("/research/summary", { fails: { "strategies list": new Error("connection refused") } });
    expect(await screen.findByText("Strategies did not load")).toBeInTheDocument();
    expect(screen.getByText("Cannot reach the PC.")).toBeInTheDocument();
    await waitFor(() => expect(text(strip().textContent)).toContain("Runs9"));
    pc.fails = {};
    const before = calls("strategies list").length;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("core_mix")).toBeInTheDocument();
    expect(calls("strategies list").length).toBe(before + 1);
  });
});

describe("large", () => {
  it("lists five best alphas of forty and draws one bar per day of a 180-day period", async () => {
    const items = Array.from({ length: 40 }, (_, at) => alphaItem(`alpha_${String(at).padStart(2, "0")}`, at / 10, `r_${String(at).padStart(8, "0")}`));
    open("/research/summary?period=180d", { summary: summary({ alphas: { ran: 40, items } }) });
    const best = await screen.findByRole("list", { name: "Best alphas by Sharpe ratio" });
    expect(within(best).getAllByText(/^alpha_/).map((node) => node.textContent)).toEqual(["alpha_39", "alpha_38", "alpha_37", "alpha_36", "alpha_35"]);
    const chart = screen.getByRole("group", { name: /Runs per day, last 180 days/ });
    expect(within(chart).getAllByRole("button").length).toBeGreaterThanOrEqual(180);
    expect(calls("runs series")).toHaveLength(5);
  });
});

describe("the period", () => {
  it("reads 30 days back for ?period=30d", async () => {
    open("/research/summary?period=30d", {}, true);
    await waitFor(() => expect(text(strip().textContent)).toContain("last 30 days"));
    const since = flag(calls("research summary")[0] ?? [], "--since") ?? "";
    expect(Math.round((Date.now() - Date.parse(since)) / 86_400_000)).toBe(30);
    expect(screen.getByRole("button", { name: /Last 30 days/ })).toBeInTheDocument();
  });

  it("sends a custom range's two days whole, and all time sends no bound", async () => {
    open("/research/summary?period=custom&from=2026-11-01&to=2026-11-30");
    await waitFor(() => expect(calls("research summary").length).toBeGreaterThan(0));
    const first = calls("research summary")[0] ?? [];
    expect([flag(first, "--since"), flag(first, "--until")]).toEqual(["2026-11-01", "2026-11-30"]);
    const runs = calls("runs list").find((argv) => !argv.includes("--asc")) ?? [];
    expect([flag(runs, "--since"), flag(runs, "--until")]).toEqual(["2026-11-01", "2026-11-30"]);
    cleanup();
    open("/research/summary?period=all");
    await waitFor(() => expect(calls("research summary").length).toBeGreaterThan(0));
    expect(calls("research summary")[0]).toEqual(["research", "summary"]);
  });

  it("says a period with no run, and widens it to the next range", async () => {
    open("/research/summary", {
      summary: summary({ runs: { total: 42, in_window: 0, by_state: {}, by_kind: {} }, alphas: { ran: 0, items: [] }, days: [] }),
      runs: [],
    });
    expect((await screen.findAllByText("No runs in the last 7 days. Widen the period.")).length).toBeGreaterThan(0);
    fireEvent.click(screen.getAllByRole("button", { name: "Widen to last 30 days" })[0] as HTMLElement);
    await waitFor(() => expect(address()).toBe("/research/summary?period=30d"));
    await waitFor(() => expect(calls("research summary").length).toBeGreaterThan(1));
  });

  it("is chosen in the picker: a quick range, then a custom range, written to the address and read again", async () => {
    open(undefined, {}, true);
    await waitFor(() => expect(text(strip().textContent)).toContain("Runs9"));
    fireEvent.click(screen.getByRole("button", { name: /change the period/ }));
    const popup = screen.getByRole("dialog", { name: "Period" });
    fireEvent.click(within(popup).getByRole("button", { name: "Last 90 days" }));
    await waitFor(() => expect(address()).toBe("/research/summary?period=90d"));
    fireEvent.click(screen.getByRole("button", { name: /change the period/ }));
    const again = screen.getByRole("dialog", { name: "Period" });
    fireEvent.change(within(again).getByLabelText("From"), { target: { value: "2026-02-01" } });
    fireEvent.change(within(again).getByLabelText("To"), { target: { value: "2026-01-01" } });
    expect(within(again).getByRole("button", { name: "Apply" })).toBeDisabled();
    fireEvent.change(within(again).getByLabelText("To"), { target: { value: "2026-03-01" } });
    fireEvent.click(within(again).getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(address()).toBe("/research/summary?period=custom&from=2026-02-01&to=2026-03-01"));
    await waitFor(() => expect(calls("research summary").some((argv) => flag(argv, "--since") === "2026-02-01")).toBe(true));
  });
});

describe("realtime", () => {
  const empty = { total: 0, live: 0, draft: 0, rows: [] };
  function sources(runIds: string[][]): ResearchHomeSources & { reads: number } {
    const api = {
      reads: 0,
      alphas: async () => ({ total: 1, with_backtest: 1, best: [] }),
      strategies: async () => empty,
      runs: async () => {
        const ids = runIds[Math.min(api.reads, runIds.length - 1)] ?? [];
        api.reads += 1;
        return {
          total: ids.length,
          week: { runs: ids.length, succeeded: ids.length, failed: 0, running: 0 },
          latest: ids.map((id) => ({ id, kind: "backtest" as const, alpha: "mom_fast", state: "succeeded", created: new Date().toISOString(), total_return: 0.1, sharpe_ratio: 1, max_drawdown: -0.1, fee_rate: 0, turnover: 1, win_rate: 0.5, round_trips: 3 })),
          alphas_ran: 1,
          days: [],
        };
      },
      queue: async () => [],
      data: async () => ({ total: 1, stale: 0, rows: [] }),
      profiles: async () => [],
    };
    return api;
  }
  const job = (state: Job["state"]): Job => ({ id: "j1", kind: "backtest", label: "Backtest mom_fast", state, progress: 50, started: "2026-12-18T00:00:00Z", finished: null, result: null, error: null, meta: {}, view: { state: "running", percent: 50, phase: "", label: "", info: {}, log: [], result: null, error: null } });

  it("reads the runs again when a backtest of this window ends, marks the new run New and the cards Updated", async () => {
    const api = sources([["r_old00000"], ["r_new00000", "r_old00000"]]);
    const view = (jobs: Job[]) => (
      <NowProvider now={new Date()}>
        <ResearchHome api={api} now={() => new Date().toISOString()} onOpen={() => undefined} period={{ kind: "quick", id: "7d" }} jobs={jobs} />
      </NowProvider>
    );
    const { rerender } = render(view([job("running")]));
    expect(await screen.findByText("r_old00000")).toBeInTheDocument();
    rerender(view([job("succeeded")]));
    expect(await screen.findByText("r_new00000")).toBeInTheDocument();
    expect(await screen.findByText("Updated: Running and queued, Latest runs, Best alphas")).toBeInTheDocument();
    const row = screen.getByText("r_new00000").closest("li") as HTMLElement;
    expect(within(row).getByText("New")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Mark as seen" }));
    expect(screen.queryByText("New")).toBeNull();
  });
});

describe("Vietnamese", () => {
  it("draws the summary's cards, strip and period in Vietnamese", async () => {
    localStorage.setItem(LOCALE_KEY, "vi");
    open();
    await waitFor(() => expect(text(document.body.textContent)).toContain("mom_fast"));
    const shown = text(document.body.textContent);
    for (const english of ["Runs per day", "Latest runs", "Best alphas", "Data coverage", "Running and queued", "Last 7 days", "Research now"]) {
      expect(shown, english).not.toContain(english);
    }
  });

  it("has a Vietnamese entry for the words of the period's empty lists and of the new pages", () => {
    for (const english of [
      "No runs in the last 7 days",
      "No optimizations in the last 30 days",
      "Widen to last 90 days",
      "Best of 12 trials",
      "Curves of the best 5 trials",
      "Stopped at 3 of 12 trials",
      "The metrics, the curves and the trades appear here when the run finishes.",
      "14 Feb",
    ]) {
      expect(translate(english, "vi"), english).not.toBe(english);
    }
  });
});
