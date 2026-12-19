import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { UpdatingMark } from "../src/design/primitives";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { runsRoutes } from "../src/routes/runs";
import { createCompareApi, curveOf } from "../src/screens/compare/client";

// Compare (S-10, Spec 16 section 18.10), the dialog of `/research/runs`, on a fake PC: `runs compare --max-points 600`, the
// curves of both runs rebased to 1, the metrics table of the engine's answer, a run that is gone, the runs Add run offers,
// and the loading parts of D-135 (chart and metrics table).

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const LINE = { total_return: 0.1834, sharpe_ratio: 1.42, max_drawdown: -0.0912, fee_rate: 0.0042, turnover: 12.3, win_rate: 0.54, round_trips: 132 };

const run = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  kind: "backtest",
  alpha: "mom_demo",
  source_hash: "96786eea6d99ed9c",
  dataset: "sample_panel",
  profile: "binance_spot",
  state: "succeeded",
  created: "2026-12-06T04:59:14Z",
  duration_ms: 160,
  error: null,
  dataset_fingerprint: "0c632e6881ecf70c",
  request: {},
  metrics: { ...LINE, cagr: 0.2, trades: 214 },
  diagnostics: null,
  events: null,
  book: null,
  ...over,
});

interface Pc {
  rows: ReturnType<typeof run>[];
  calls: string[][];
  gate: (() => Promise<void>) | null;
}

let pc: Pc;
const key = (argv: string[]) => argv.slice(0, 2).join(" ");

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    if (key(argv) === "runs show") {
      const found = pc.rows.find((row) => row.id === argv[2]);
      return found ? ok({ run: found, book: null }) : fail("STORE_ERROR", `run '${argv[2]}' was not found. List them with: vth runs list.`);
    }
    if (key(argv) === "runs compare") {
      if (pc.gate) await pc.gate();
      const ids = argv.slice(2, argv.indexOf("--max-points"));
      const equity: Record<string, unknown> = { datetime: ["2024-01-01T00:00:00Z", "2024-02-01T00:00:00Z", "2024-03-01T00:00:00Z"] };
      const metrics: Record<string, unknown> = {};
      ids.forEach((id, index) => {
        equity[id] = index === 0 ? [10000, 10500, 11800] : [20000, 19000, 22000];
        metrics[id] = index === 0 ? { ...LINE, cagr: 0.2, trades: 214 } : { ...LINE, total_return: 0.1, sharpe_ratio: 0.9, max_drawdown: -0.2, cagr: 0.1, trades: 90 };
      });
      return ok({ equity, metrics });
    }
    if (key(argv) === "runs list") {
      return ok({ total: pc.rows.length, page: 1, page_size: 50, items: pc.rows });
    }
    if (key(argv) === "alphas list") return ok({ items: [{ name: "mom_demo" }] });
    return fail("offline", "not served");
  },
  stream() {
    return { cancel() {}, done: Promise.resolve(ok({})) };
  },
};

let router: ReturnType<typeof createMemoryRouter>;

function Probe() {
  const here = useLocation();
  return (
    <>
      <output data-testid="address">{here.pathname + here.search}</output>
      <Outlet />
    </>
  );
}

function open(address: string, rows: Pc["rows"] = [run("r_aaaaaaaa"), run("r_bbbbbbbb", { alpha: "rev_demo" }), run("r_cccccccc")], gate: Pc["gate"] = null) {
  pc = { rows, calls: [], gate };
  setTransport(transport);
  router = createMemoryRouter([{ element: <Probe />, children: [...runsRoutes, { path: "*", element: <p>another page</p> }] }], { initialEntries: [address] });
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

const text = (value: string | null) => (value ?? "").replace(/[  ]/g, " ");
const address = () => screen.getByTestId("address").textContent;
const compareCalls = () => pc.calls.filter((argv) => key(argv) === "runs compare");

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("the curve of a run", () => {
  it("is the engine's equity rebased so that its first value is 1", () => {
    const times = ["2024-01-01T00:00:00Z", "2024-02-01T00:00:00Z", "2024-03-01T00:00:00Z"];
    expect(curveOf(times, [10000, 10500, 11800], "r_a").points.map((point) => point.v)).toEqual([1, 1.05, 1.18]);
    // A hole is skipped, never drawn as a zero; a run that starts at 0 has no curve to rebase.
    expect(curveOf(times, [10000, null, 12000], "r_a").points).toHaveLength(2);
    expect(curveOf(times, [0, 1, 2], "r_a").points).toHaveLength(0);
  });
});

describe("Compare as the dialog of Runs", () => {
  it("asks `runs compare` for the ids of the address at 600 points and draws both curves", async () => {
    open("/research/runs?compare=r_aaaaaaaa,r_bbbbbbbb");
    const dialog = await screen.findByRole("dialog", { name: "Compare runs" });
    await within(dialog).findByText("Equity, rebased to 1.00");
    expect(compareCalls()).toEqual([["runs", "compare", "r_aaaaaaaa", "r_bbbbbbbb", "--max-points", "600"]]);
    // One line of the key for each run, and the pointer reads both.
    const key = within(dialog).getByRole("list", { name: "Runs in this chart" });
    expect(within(key).getByText("r_aaaaaaaa")).toBeInTheDocument();
    expect(within(key).getByText("r_bbbbbbbb")).toBeInTheDocument();
    const slider = within(dialog).getByRole("slider", { name: "Values of Equity of the runs" });
    fireEvent.keyDown(slider, { key: "End" });
    const reading = text(slider.parentElement?.querySelector('[aria-live="polite"]')?.textContent ?? "");
    expect(reading).toContain("r_aaaaaaaa mom_demo 1.18");
    expect(reading).toContain("r_bbbbbbbb rev_demo 1.10");
  });

  it("writes the metrics of the engine's answer in one table, a column for each run", async () => {
    open("/research/runs?compare=r_aaaaaaaa,r_bbbbbbbb");
    const dialog = await screen.findByRole("dialog", { name: "Compare runs" });
    const table = await within(dialog).findByRole("region", { name: "Metrics of the compared runs, one column per run" });
    const heads = within(table).getAllByRole("columnheader").map((cell) => text(cell.textContent));
    expect(heads).toEqual(["Metric", "r_aaaaaaaa", "r_bbbbbbbb"]);
    const row = (name: string) => within(table).getByText(name).closest("tr") as HTMLElement;
    expect([...row("Trades").querySelectorAll("td")].map((cell) => text(cell.textContent))).toEqual(["Trades", "214", "90"]);
    expect([...row("Dataset").querySelectorAll("td")].map((cell) => text(cell.textContent))).toEqual(["Dataset", "sample_panel", "sample_panel"]);
  });

  it("names the best of the runs from the figures the engine gave", async () => {
    open("/research/runs?compare=r_aaaaaaaa,r_bbbbbbbb");
    const dialog = await screen.findByRole("dialog", { name: "Compare runs" });
    const best = await within(dialog).findByLabelText("The best of these runs");
    expect(text(best.textContent)).toContain("+18.3 %");
    expect(text(best.textContent)).toContain("r_aaaaaaaa");
  });

  it("closes to the list and takes the ids out of the address", async () => {
    open("/research/runs?compare=r_aaaaaaaa,r_bbbbbbbb");
    const dialog = await screen.findByRole("dialog", { name: "Compare runs" });
    await within(dialog).findByText("Equity, rebased to 1.00");
    fireEvent.keyDown(dialog, { key: "Escape" });
    await waitFor(() => expect(address()).toBe("/research/runs"), { timeout: 4000 });
  });

  it("names a run that is gone and compares the others", async () => {
    open("/research/runs?compare=r_aaaaaaaa,r_bbbbbbbb,r_gone0000");
    const dialog = await screen.findByRole("dialog", { name: "Compare runs" });
    await within(dialog).findByText("Run r_gone0000 no longer exists");
    expect(compareCalls()[0]).toEqual(["runs", "compare", "r_aaaaaaaa", "r_bbbbbbbb", "--max-points", "600"]);
  });

  it("says an optimization has no equity curve, leaves it out and compares the backtests", async () => {
    const optimization = run("o_opt00000", { kind: "optimization", metrics: { combinations: 3, in_sample_only: false } });
    open("/research/runs?compare=r_aaaaaaaa,o_opt00000,r_bbbbbbbb", [run("r_aaaaaaaa"), optimization, run("r_bbbbbbbb", { alpha: "rev_demo" })]);
    const dialog = await screen.findByRole("dialog", { name: "Compare runs" });
    await within(dialog).findByText("Run o_opt00000 is an optimization");
    expect(within(dialog).getByText(/An optimization has no equity curve/)).toBeInTheDocument();
    expect(compareCalls()[0]).toEqual(["runs", "compare", "r_aaaaaaaa", "r_bbbbbbbb", "--max-points", "600"]);
    const key = await within(dialog).findByRole("list", { name: "Runs in this chart" });
    expect(within(key).queryByText("o_opt00000")).toBeNull();
    expect(within(key).getByText("r_aaaaaaaa")).toBeInTheDocument();
    // It can be taken out of the comparison from its notice.
    fireEvent.click(within(dialog).getByRole("button", { name: "Remove run o_opt00000" }));
    await waitFor(() => expect(within(dialog).queryByText("Run o_opt00000 is an optimization")).toBeNull());
  });

  it("an optimization picked with one backtest says so and asks for a second backtest, with no empty line", async () => {
    const optimization = run("o_opt00000", { kind: "optimization", metrics: { combinations: 3, in_sample_only: false } });
    open("/research/runs?compare=r_aaaaaaaa,o_opt00000", [run("r_aaaaaaaa"), optimization]);
    const dialog = await screen.findByRole("dialog", { name: "Compare runs" });
    await within(dialog).findByText("Run o_opt00000 is an optimization");
    expect(within(dialog).getByText(/An optimization has no equity curve/)).toBeInTheDocument();
    expect(within(dialog).getByText("Pick two runs to compare")).toBeInTheDocument();
    expect(within(dialog).queryByText(/ends at -/)).toBeNull();
    expect(compareCalls()).toHaveLength(0);
  });

  it("asks for a second run when only one is left", async () => {
    open("/research/runs?compare=r_aaaaaaaa,r_gone0000");
    const dialog = await screen.findByRole("dialog", { name: "Compare runs" });
    await within(dialog).findByText("Pick two runs to compare");
    expect(compareCalls()).toHaveLength(0);
  });

  it("opens `/research/runs/compare?ids=` as a page of its own, the address kept (UX11-18)", async () => {
    open("/research/runs/compare?ids=r_aaaaaaaa,r_bbbbbbbb");
    expect(await screen.findByText("Equity, rebased to 1.00")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Compare runs" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Compare runs" })).toBeNull();
    expect(address()).toBe("/research/runs/compare?ids=r_aaaaaaaa,r_bbbbbbbb");
  });
});

describe("Add run", () => {
  it("offers the finished backtests that are not in the chart, read with `runs list`", async () => {
    open("/research/runs?compare=r_aaaaaaaa,r_bbbbbbbb", [
      run("r_aaaaaaaa"),
      run("r_bbbbbbbb", { alpha: "rev_demo" }),
      run("r_cccccccc"),
      run("o_opt00000", { kind: "optimization", metrics: { combinations: 3, in_sample_only: false } }),
      run("r_failed00", { state: "failed", metrics: null }),
    ]);
    const dialog = await screen.findByRole("dialog", { name: "Compare runs" });
    await within(dialog).findByText("Equity, rebased to 1.00");
    fireEvent.click(within(dialog).getByRole("button", { name: /^Add run/ }));
    const picker = await screen.findByRole("dialog", { name: "Add runs to the comparison" });
    expect(pc.calls.find((argv) => key(argv) === "runs list" && argv.includes("--kind"))?.slice(2)).toEqual(expect.arrayContaining(["--state", "succeeded", "--kind", "backtest"]));
    expect(within(picker).getByRole("checkbox", { name: /r_cccccccc/ })).toBeInTheDocument();
    expect(within(picker).queryByText(/o_opt00000/)).toBeNull();
    expect(within(picker).queryByText(/r_failed00/)).toBeNull();
    fireEvent.click(within(picker).getByRole("checkbox", { name: /r_cccccccc/ }));
    fireEvent.click(within(picker).getByRole("button", { name: /^Add/ }));
    await waitFor(() => expect(compareCalls().at(-1)).toEqual(["runs", "compare", "r_aaaaaaaa", "r_bbbbbbbb", "r_cccccccc", "--max-points", "600"]));
  });
});

describe("loading (D-135)", () => {
  it("draws the chart, the runs and the metrics table as parts while the first read is on its way", async () => {
    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    open("/research/runs?compare=r_aaaaaaaa,r_bbbbbbbb", undefined, () => held);
    expect(await screen.findByLabelText("Loading the chart")).toBeInTheDocument();
    expect(screen.getByLabelText("Loading the metrics")).toBeInTheDocument();
    await act(async () => release());
    await screen.findByText("Equity, rebased to 1.00");
    expect(screen.queryByLabelText("Loading the chart")).toBeNull();
  });

  it("shows the error of a server that does not answer, and tries again", async () => {
    open("/research/runs?compare=r_aaaaaaaa,r_bbbbbbbb");
    await screen.findByText("Equity, rebased to 1.00");
    cleanup();
    const failing: Transport = { ...transport, async run(argv) { return key(argv) === "runs show" ? fail("offline", "The server did not answer.") : transport.run(argv); } };
    setTransport(failing);
    const api = createCompareApi();
    await expect(api.compare(["r_aaaaaaaa", "r_bbbbbbbb"], 600)).rejects.toMatchObject({ message: expect.stringContaining("did not answer") });
  });
});
