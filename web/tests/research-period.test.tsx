import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { Layout } from "../src/components/Layout";
import { I18nProvider } from "../src/lib/i18n";
import { runsRoutes } from "../src/routes/runs";
import { strategiesRoutes } from "../src/routes/strategies";
import type { StrategyRow } from "../src/design/contract/strategies";
import { strategyInPeriod } from "../src/screens/research-home/periodLists";

// The period of the Research lists (`?period=`, 7 days by default) on Runs and Strategies: the runs list is asked with
// `--since --until`, a period with no run says so and offers a wider one, an empty store still says it holds no run; the
// strategies list is asked with `--since --until`, keeps every strategy and says when none has a fit saved inside the period.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const NOW = Date.parse("2026-12-18T10:00:00Z");
const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });
const flag = (argv: string[], name: string) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : undefined);

const run = (id: string, created: string) => ({
  id,
  kind: "backtest",
  alpha: "mom_demo",
  source_hash: "96786eea6d99ed9c",
  dataset: "sample_panel",
  profile: "binance_spot",
  state: "succeeded",
  created,
  duration_ms: 160,
  error: null,
  dataset_fingerprint: "0c632e6881ecf70c",
  request: {},
  metrics: { total_return: 0.18, sharpe_ratio: 1.42, max_drawdown: -0.09, fee_rate: 0.004, turnover: 12.3, win_rate: 0.54, round_trips: 132, trades: 214 },
  diagnostics: null,
  events: null,
  book: null,
});

const strategy = (name: string, created: string): StrategyRow => ({
  name,
  created,
  versions: 1,
  newest: {
    version: 1,
    created,
    dataset: "majors_1d",
    interval: "1d",
    profile: "binance_spot",
    members: 2,
    method: "equal",
    metrics: { total_return: 0.4, sharpe_ratio: 1.1, annual_volatility: 0.14, max_drawdown: -0.16, fee_rate: 0.03, turnover: 9.8, cost_drag: 0.01, win_rate: 0.53, round_trips: 12 },
    warnings: 0,
    due: false,
  },
  accounts: [],
  paper: [],
});

interface Pc {
  runs: ReturnType<typeof run>[];
  strategies: ReturnType<typeof strategy>[];
  calls: string[][];
}

let pc: Pc;

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    if (argv[0] === "runs" && argv[1] === "list") {
      const since = flag(argv, "--since");
      const until = flag(argv, "--until");
      const size = Number(flag(argv, "--page-size") ?? 20);
      const rows = pc.runs.filter(
        (row) => (!since || Date.parse(row.created) >= Date.parse(since)) && (!until || row.created.slice(0, 10) <= until.slice(0, 10)),
      );
      return ok({ total: rows.length, page: 1, page_size: size, items: rows.slice(0, size) });
    }
    if (argv[0] === "strategies" && argv[1] === "list") {
      // As the server: each row's latest fit saved inside the period, or null.
      const since = flag(argv, "--since");
      const until = flag(argv, "--until");
      const inside = (created: string) => (!since || created >= since) && (!until || created.slice(0, 10) <= until.slice(0, 10));
      return ok({ items: pc.strategies.map((row) => ({ ...row, fit_in_window: inside(row.newest.created) ? row.newest : null })) });
    }
    if (argv[0] === "alphas" && argv[1] === "list") return ok({ items: [{ name: "mom_demo" }] });
    return fail("offline", "not served");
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

function open(address: string, data: Partial<Pc>) {
  pc = { runs: [], strategies: [], calls: [], ...data };
  setTransport(transport);
  // In the shell: the period picker is the shell's, at the end of the page's actions over the tabs of Research.
  const router = createMemoryRouter([{ element: <Layout />, children: [{ element: <Probe />, children: [...runsRoutes, ...strategiesRoutes] }] }], {
    initialEntries: [address],
  });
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

const address = () => screen.getByTestId("address").textContent ?? "";
/** The list's own reads: not the period control's read of the first run's day, not the count of the store. */
const listCalls = () => pc.calls.filter((argv) => argv[0] === "runs" && argv[1] === "list" && !argv.includes("--asc") && flag(argv, "--page-size") !== "1");

beforeEach(() => {
  localStorage.clear();
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("the period of Runs", () => {
  it("asks for the runs of the last 7 days by default, with no upper bound", async () => {
    open("/research/runs", { runs: [run("r_recent00", "2026-12-17T08:00:00Z"), run("r_older000", "2026-11-01T08:00:00Z")] });
    expect(await screen.findByText("r_recent00")).toBeInTheDocument();
    expect(screen.queryByText("r_older000")).toBeNull();
    const argv = listCalls()[0] ?? [];
    expect(flag(argv, "--since")).toBe("2026-12-11T10:00:00Z");
    expect(argv).not.toContain("--until");
    expect(screen.getByRole("button", { name: /Last 7 days/ })).toBeInTheDocument();
  });

  it("has one period picker, the shell's, at the end of the page's actions above the tabs, which keep the period", async () => {
    open("/research/runs?period=30d", { runs: [run("r_recent00", "2026-12-17T08:00:00Z")] });
    expect(await screen.findByText("r_recent00")).toBeInTheDocument();
    const picker = screen.getByRole("button", { name: /Last 30 days/ });
    expect(screen.getAllByRole("button", { name: /change the period/ })).toHaveLength(1);
    const title = screen.getByRole("heading", { level: 1, name: "Runs" });
    const tabs = screen.getByRole("navigation", { name: "Research views" });
    expect(title.compareDocumentPosition(picker) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(picker.compareDocumentPosition(tabs) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // The routes here are Runs, Optimize and Strategies: each tab keeps the period.
    const links = within(tabs).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual(expect.arrayContaining(["Runs", "Strategies"]));
    for (const link of links) {
      expect(link.getAttribute("href"), link.textContent ?? "").toContain("period=30d");
    }
  });

  it("draws no picker on a run's own page", async () => {
    open("/research/runs/r_recent00?period=30d", { runs: [run("r_recent00", "2026-12-17T08:00:00Z")] });
    await screen.findByRole("navigation", { name: "Research views" });
    expect(screen.queryByRole("button", { name: /change the period/ })).toBeNull();
  });

  it("asks for a custom range with both days, the last one whole", async () => {
    open("/research/runs?period=custom&from=2026-11-01&to=2026-11-30", { runs: [run("r_older000", "2026-11-01T08:00:00Z")] });
    expect(await screen.findByText("r_older000")).toBeInTheDocument();
    const argv = listCalls()[0] ?? [];
    expect(flag(argv, "--since")).toBe("2026-11-01");
    expect(flag(argv, "--until")).toBe("2026-11-30");
  });

  it("reads every run for all time", async () => {
    open("/research/runs?period=all", { runs: [run("r_older000", "2025-01-01T08:00:00Z")] });
    expect(await screen.findByText("r_older000")).toBeInTheDocument();
    const argv = listCalls()[0] ?? [];
    expect(argv).not.toContain("--since");
    expect(argv).not.toContain("--until");
  });

  it("says the period holds no run and widens it on a press, the page going back to the first", async () => {
    open("/research/runs?period=7d&page=2", { runs: [run("r_older000", "2026-11-25T08:00:00Z")] });
    expect(await screen.findByText("No runs in the last 7 days")).toBeInTheDocument();
    // The page stays whole: its search, its Filter and the period are still there to change.
    expect(screen.getByRole("searchbox", { name: "Search runs" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Filter/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Widen the period" }));
    await waitFor(() => expect(address()).toContain("period=30d"));
    expect(address()).not.toContain("page=");
    expect(await screen.findByText("r_older000")).toBeInTheDocument();
  });

  it("still says the store holds no run when it is empty, whatever the period", async () => {
    open("/research/runs", { runs: [] });
    expect(await screen.findByText("No runs yet")).toBeInTheDocument();
    expect(screen.queryByText("No runs in the last 7 days")).toBeNull();
  });
});

describe("the period of Strategies", () => {
  it("keeps every strategy when one has a fit saved inside the period, the others with No fit in this period", async () => {
    open("/research/strategies", { strategies: [strategy("fresh_one", "2026-12-16T08:00:00Z"), strategy("old_one", "2026-06-01T08:00:00Z")] });
    expect(await screen.findByRole("button", { name: /^fresh_one/ })).toBeInTheDocument();
    const old = screen.getByRole("button", { name: /^old_one/ }).closest("tr") as HTMLElement;
    expect(within(old).getByText("No fit in this period")).toBeInTheDocument();
    const asked = pc.calls.filter((argv) => argv[0] === "strategies");
    expect(asked).toHaveLength(1);
    expect(asked[0]?.slice(0, 3)).toEqual(["strategies", "list", "--since"]);
  });

  it("says no strategy fits the period and widens it on a press", async () => {
    open("/research/strategies", { strategies: [strategy("old_one", "2026-11-20T08:00:00Z")] });
    expect(await screen.findByText("No fits in the last 7 days")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Widen the period" }));
    await waitFor(() => expect(address()).toContain("period=30d"));
    expect(await screen.findByRole("button", { name: /^old_one/ })).toBeInTheDocument();
  });

  it("counts a strategy in by its newest version or by its first", () => {
    const row = { ...strategy("both", "2026-01-01T00:00:00Z"), newest: { ...strategy("both", "2026-12-17T00:00:00Z").newest } };
    expect(strategyInPeriod(row, { kind: "quick", id: "7d" }, NOW)).toBe(true);
    expect(strategyInPeriod(strategy("old", "2026-01-01T00:00:00Z"), { kind: "quick", id: "7d" }, NOW)).toBe(false);
    expect(strategyInPeriod(strategy("old", "2026-01-01T00:00:00Z"), { kind: "custom", from: "2026-01-01", to: "2026-01-01" }, NOW)).toBe(true);
  });
});
