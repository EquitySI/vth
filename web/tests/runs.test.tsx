import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { runsRoutes } from "../src/routes/runs";
import { asScreenError, createRunsApi, pointsOf, runOf, tradesPageOf } from "../src/screens/runs/client";
import { runsAddressOf, runsPlaceOf } from "../src/screens/runs/address";
import { fiveTexts } from "../src/screens/runs/metrics";
import { IDLE_REREAD_MS } from "../src/screens/runs/Runs";
import { canCompare, compareBlock } from "../src/screens/runs/runsModel";
import { queryOf, pathOf, appAddress } from "../src/screens/runs/links";

// The Runs list (S-08, Spec 16 section 18.8) on a fake PC: the rows of `runs list`, the metrics line in the order of
// `metrics_line.KEYS`, the sort, filters and page in the address, Compare from 2 to 6 picked runs, delete after its
// question, a running row that is read again every 10 s, a failed row, a book row, the empty texts and the loading parts.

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
const NO_LINE = { total_return: null, sharpe_ratio: null, max_drawdown: null, fee_rate: null, turnover: null, win_rate: null, round_trips: null };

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
  metrics: { ...LINE, trades: 214 },
  diagnostics: null,
  events: null,
  book: null,
  ...over,
});

interface Pc {
  rows: ReturnType<typeof run>[];
  calls: string[][];
  fails: Record<string, Envelope>;
  /** Holds the answer of `runs list` until it is released: the read that is on its way. */
  gate: (() => Promise<void>) | null;
  /** The ids `runs delete` removed. */
  deleted: string[];
  /** What `paper status` answers; left out, no session was ever started. */
  paper?: Envelope;
}

let pc: Pc;
const key = (argv: string[]) => argv.slice(0, 2).join(" ");
const flag = (argv: string[], name: string) => (argv.includes(name) ? argv[argv.indexOf(name) + 1] : undefined);

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    const failed = pc.fails[key(argv)];
    if (failed) return failed;
    if (argv[0] === "runs" && argv[1] === "list") {
      if (pc.gate) await pc.gate();
      const size = Number(flag(argv, "--page-size") ?? 20);
      const page = Number(flag(argv, "--page") ?? 1);
      const alpha = flag(argv, "--alpha");
      const state = flag(argv, "--state");
      const query = flag(argv, "--query");
      const rows = pc.rows.filter((row) => (!alpha || row.alpha === alpha) && (!state || row.state === state) && (!query || `${row.id} ${row.alpha}`.includes(query)));
      return ok({ total: rows.length, page, page_size: size, items: rows.slice((page - 1) * size, page * size) });
    }
    if (argv[0] === "alphas" && argv[1] === "list") return ok({ items: [{ name: "mom_demo" }, { name: "rev_demo" }] });
    if (argv[0] === "paper" && argv[1] === "status") return pc.paper ?? fail("PAPER_ERROR", "there is no paper state");
    if (argv[0] === "runs" && argv[1] === "delete") {
      pc.deleted.push(argv[2] ?? "");
      pc.rows = pc.rows.filter((row) => row.id !== argv[2]);
      return ok({ deleted: argv[2] });
    }
    if (argv[0] === "runs" && argv[1] === "compare") {
      const ids = argv.slice(2, argv.indexOf("--max-points"));
      const equity: Record<string, unknown> = { datetime: ["2024-01-01T00:00:00Z", "2024-02-01T00:00:00Z", "2024-03-01T00:00:00Z"] };
      for (const id of ids) equity[id] = [10000, 10500, 11800];
      return ok({ equity, metrics: Object.fromEntries(ids.map((id) => [id, { ...LINE, cagr: 0.2, trades: 214 }])) });
    }
    if (argv[0] === "runs" && argv[1] === "show") {
      const found = pc.rows.find((row) => row.id === argv[2]);
      return found ? ok({ run: found, book: null }) : fail("STORE_ERROR", `run '${argv[2]}' was not found. List them with: vth runs list.`);
    }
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

function open(address = "/research/runs", rows: Pc["rows"] = [run("r_aaaaaaaa"), run("r_bbbbbbbb", { alpha: "rev_demo" })], gate: Pc["gate"] = null) {
  pc = { rows, calls: [], fails: {}, gate, deleted: [] };
  setTransport(transport);
  router = createMemoryRouter([{ element: <Probe />, children: [...runsRoutes, { path: "*", element: <p>another page</p> }] }], { initialEntries: [address] });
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

/** The text of a cell with its non-breaking spaces as plain ones. */
const text = (value: string | null) => (value ?? "").replace(/[\u00a0\u202f]/g, " ");
const address = () => screen.getByTestId("address").textContent;
const table = () => screen.findByRole("table", { name: "Runs" });
const rowOf = async (id: string) => within(await table()).getByRole("button", { name: `Open run ${id}` }).closest("tr") as HTMLElement;
/** The Filter menu of the toolbar: tick or untick one value. */
const filterBy = (value: string) => {
  fireEvent.click(screen.getByRole("button", { name: /^Filter/ }));
  fireEvent.click(screen.getByRole("menuitemcheckbox", { name: value }));
};
/** The cells of a row from the first of the five figures on. */
const figures = (line: HTMLElement) => {
  const cells = [...line.querySelectorAll("td, th")].map((cell) => text(cell.textContent));
  const headers = [...(line.closest("table") as HTMLElement).querySelectorAll("thead th")].map((cell) => text(cell.textContent));
  return cells.slice(headers.findIndex((header) => header.startsWith("Return")));
};
const press = (name: string | RegExp, scope: HTMLElement = document.body) => fireEvent.click(within(scope).getByRole("button", { name }));
// The list's own reads, without the period's bounds (a test of the period is in research-period.test.tsx) and without the
// period control's read of the first run's day.
const unbounded = (argv: string[]) => argv.filter((part, at) => !["--since", "--until"].includes(part) && !["--since", "--until"].includes(argv[at - 1] ?? ""));
const listCalls = () =>
  pc.calls.filter((argv) => key(argv) === "runs list" && argv.join(" ") !== "runs list --asc --page-size 1").map(unbounded);

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("the list and its metrics line", () => {
  it("reads `runs list` for the first page and draws the rows", async () => {
    open();
    await table();
    expect(listCalls()[0]).toEqual(["runs", "list", "--sort", "created", "--page", "1", "--page-size", "20"]);
    expect(screen.getByText("r_aaaaaaaa")).toBeInTheDocument();
    expect(screen.getByText("r_bbbbbbbb")).toBeInTheDocument();
  });

  it("shows the five items of the line in the order of the keys, a dash for a null", async () => {
    open("/research/runs", [run("r_aaaaaaaa"), run("r_nulls000", { metrics: { ...NO_LINE, trades: 0 } })]);
    expect(figures(await rowOf("r_aaaaaaaa")).slice(0, 5)).toEqual(["+18.3 %", "1.42", "-9.1 %", "0.42 % / 12.3x", "54 % of 132"]);
    const empty = await rowOf("r_nulls000");
    // Each of the five is a dash, never a 0, and says why on hover.
    expect(figures(empty).slice(0, 5)).toEqual(["-", "-", "-", "- / -", "-"]);
    expect(empty.querySelector("td[title='No trades']")).not.toBeNull();
    expect(fiveTexts(NO_LINE).sharpe).toBe("-");
  });

  it("names the run of a book run's row as `Book of 2 legs` and keeps its metrics like any run", async () => {
    open("/research/runs", [run("r_book0000", { alpha: "book", book: { name: "Cash and carry", legs: 2 } })]);
    const line = await rowOf("r_book0000");
    expect(within(line).getByText("Book of 2 legs")).toBeInTheDocument();
    expect([...line.querySelectorAll("td")].map((cell) => text(cell.textContent))).toContain("+18.3 %");
    expect(runOf(run("r_book0000", { book: { name: "Cash and carry", legs: 2 } }) as never).book).toEqual({ name: "Cash and carry", legs: 2 });
  });

  it("keeps the error of a failed run behind its status, in a popover, and shows no metrics", async () => {
    open("/research/runs", [run("r_failed00", { state: "failed", metrics: null, error: "AlphaError: lookback must be positive" })]);
    const line = await rowOf("r_failed00");
    expect(within(line).queryByText("AlphaError: lookback must be positive")).toBeNull();
    expect(within(line).queryByText("+18.3 %")).toBeNull();
    fireEvent.click(within(line).getByRole("button", { name: "Failed. Why" }));
    const why = await screen.findByRole("dialog", { name: "Why it failed" });
    expect(within(why).getByText("AlphaError: lookback must be positive")).toBeInTheDocument();
  });

  it("links the alpha of a row to its page", async () => {
    open();
    const line = await rowOf("r_bbbbbbbb");
    fireEvent.click(within(line).getByRole("button", { name: "Open alpha rev_demo" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/rev_demo"), { timeout: 4000 });
  });

  it("says why an optimization is not a result on the line, and counts its steps", async () => {
    open("/research/runs", [run("o_12345678", { kind: "optimization", metrics: { combinations: 60, in_sample_only: false } })]);
    const line = await rowOf("o_12345678");
    expect(within(line).getByText("Optimization, 60 steps")).toBeInTheDocument();
  });
});

describe("sort, filters and page live in the address", () => {
  it("pressing a header sorts by a column `runs list` takes, and the address says so", async () => {
    open();
    await table();
    press(/^Alpha/, screen.getByRole("table", { name: "Runs" }));
    await waitFor(() => expect(address()).toBe("/research/runs?sort=alpha"), { timeout: 4000 });
    await waitFor(() => expect(listCalls().some((argv) => argv.includes("alpha") && argv.includes("--asc"))).toBe(true));
    expect(listCalls().at(-1)).toEqual(["runs", "list", "--sort", "alpha", "--asc", "--page", "1", "--page-size", "20"]);
  });

  it("offers no sort on a column the command cannot sort", async () => {
    open();
    const region = await table();
    for (const header of ["Run", "Kind", "Status", "Fee rate / Turnover", "Win rate"]) {
      const cell = within(region).getAllByRole("columnheader").find((node) => node.textContent?.startsWith(header));
      expect(cell, header).toBeTruthy();
      expect(cell, header).not.toHaveAttribute("aria-sort");
      expect(cell?.querySelector("button") ?? null, header).toBeNull();
    }
  });

  // The first press goes to the end a person looks for (the highest figure, the deepest drawdown), the second turns it.
  it.each([
    ["Return", "total_return", false],
    ["Sharpe", "sharpe_ratio", false],
    ["MDD", "max_drawdown", true],
    ["Trades", "trades", false],
  ])("the heading %s sorts by its figure, and the address keeps the sort", async (header, sort, ascending) => {
    open();
    const region = await table();
    const cell = () => within(region).getAllByRole("columnheader").find((node) => node.textContent?.startsWith(header)) as HTMLElement;
    const asked = (asc: boolean) => ["runs", "list", "--sort", sort, ...(asc ? ["--asc"] : []), "--page", "1", "--page-size", "20"];
    const kept = (asc: boolean) => `/research/runs?sort=${sort}${asc ? "" : "&dir=desc"}`;
    expect(cell()).toHaveAttribute("aria-sort", "none");
    for (const asc of [ascending, !ascending]) {
      fireEvent.click(within(cell()).getByRole("button"));
      await waitFor(() => expect(address()).toBe(kept(asc)), { timeout: 4000 });
      await waitFor(() => expect(listCalls().at(-1)).toEqual(asked(asc)));
      await waitFor(() => expect(cell()).toHaveAttribute("aria-sort", asc ? "ascending" : "descending"));
    }
  });

  it.each([
    ["Best total return", "total_return", false],
    ["Worst total return", "total_return", true],
    ["Best Sharpe", "sharpe_ratio", false],
    ["Deepest drawdown", "max_drawdown", true],
  ])("the Sort menu has %s, and an address with it opens sorted", async (choice, sort, asc) => {
    open();
    await table();
    // Shown on a card narrower than the headings need; its style hides it here.
    fireEvent.click(screen.getByRole("button", { name: /^Sort/, hidden: true }));
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: choice, hidden: true }));
    const kept = `/research/runs?sort=${sort}${asc ? "" : "&dir=desc"}`;
    await waitFor(() => expect(address()).toBe(kept), { timeout: 4000 });
    const asked = ["runs", "list", "--sort", sort, ...(asc ? ["--asc"] : []), "--page", "1", "--page-size", "20"];
    await waitFor(() => expect(listCalls().at(-1)).toEqual(asked));
    cleanup();
    open(kept);
    await table();
    expect(listCalls()[0]).toEqual(asked);
  });

  it("draws a run without the figures as dashes, where the server put it", async () => {
    open("/research/runs?sort=trades&dir=desc", [
      run("r_aaaaaaaa"),
      run("r_bbbbbbbb", { request: { book: {} }, book: { name: "b", legs: 2 }, metrics: { ...LINE } }),
      run("r_cccccccc", { state: "failed", metrics: null }),
    ]);
    const region = await table();
    const ids = [...region.querySelectorAll("tbody tr")].map((row) => /r_[a-c]{8}/.exec(row.textContent ?? "")?.[0]).filter(Boolean);
    expect(ids).toEqual(["r_aaaaaaaa", "r_bbbbbbbb", "r_cccccccc"]);
    expect(figures(await rowOf("r_aaaaaaaa"))[5]).toBe("214");
    expect(figures(await rowOf("r_bbbbbbbb"))[5]).toBe("-");
    const failed = figures(await rowOf("r_cccccccc"));
    expect([failed[0], failed[1], failed[2], failed[5]]).toEqual(["-", "-", "-", "-"]);
  });

  it("opens an address of today as it was: alpha, dataset, state and page", async () => {
    open("/research/runs?alpha=mom_demo&dataset=sample_panel&state=succeeded&page=2", Array.from({ length: 45 }, (_, i) => run(`r_${String(i).padStart(8, "0")}`)));
    await table();
    expect(listCalls()[0]).toEqual(["runs", "list", "--alpha", "mom_demo", "--dataset", "sample_panel", "--state", "succeeded", "--sort", "created", "--page", "2", "--page-size", "20"]);
    expect(within(screen.getByRole("group", { name: "Pages" })).getByText("Rows 21 to 40 of 45")).toBeInTheDocument();
    expect(screen.getByText("Dataset: sample_panel")).toBeInTheDocument();
  });

  it("writes a filter and the page to the address and leaves a value at its default out", async () => {
    open("/research/runs", Array.from({ length: 45 }, (_, i) => run(`r_${String(i).padStart(8, "0")}`)));
    await table();
    press(/^Next/, screen.getByRole("group", { name: "Pages" }));
    await waitFor(() => expect(address()).toBe("/research/runs?page=2"), { timeout: 4000 });
    filterBy("Failed");
    await waitFor(() => expect(address()).toBe("/research/runs?state=failed"), { timeout: 4000 });
    filterBy("Failed");
    await waitFor(() => expect(address()).toBe("/research/runs"), { timeout: 4000 });
  });

  it("searches with `runs list --query` and keeps the search in the address", async () => {
    open();
    await table();
    fireEvent.change(screen.getByRole("searchbox", { name: "Search runs" }), { target: { value: "rev" } });
    await waitFor(() => expect(address()).toBe("/research/runs?query=rev"), { timeout: 4000 });
    await waitFor(() => expect(listCalls().at(-1)).toEqual(["runs", "list", "--query", "rev", "--sort", "created", "--page", "1", "--page-size", "20"]));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Open run r_aaaaaaaa" })).toBeNull());
    expect(screen.getByRole("button", { name: "Open run r_bbbbbbbb" })).toBeInTheDocument();
  });

  it("takes another page size from the footer", async () => {
    open("/research/runs", Array.from({ length: 45 }, (_, i) => run(`r_${String(i).padStart(8, "0")}`)));
    await table();
    fireEvent.click(within(screen.getByRole("group", { name: "Pages" })).getByRole("button", { name: /Rows per page$/ }));
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "50" }));
    await waitFor(() => expect(address()).toBe("/research/runs?size=50"), { timeout: 4000 });
    await waitFor(() => expect(listCalls().at(-1)).toEqual(["runs", "list", "--sort", "created", "--page", "1", "--page-size", "50"]));
  });

  it("hides a column with the Columns menu; the run id cannot be hidden", async () => {
    open();
    const region = await table();
    expect(within(region).getByRole("columnheader", { name: /^Dataset/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Columns/ }));
    expect(screen.getByRole("menuitemcheckbox", { name: /^Run/ })).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Dataset" }));
    await waitFor(() => expect(within(region).queryByRole("columnheader", { name: /^Dataset/ })).toBeNull());
  });

  it("round-trips the address of a view", () => {
    const place = runsPlaceOf(new URLSearchParams("alpha=mom_demo&state=failed&sort=alpha&dir=desc&page=3&kind=optimization&query=mom&size=50"));
    expect(runsAddressOf(place)).toBe("/research/runs?query=mom&alpha=mom_demo&state=failed&kind=optimization&sort=alpha&dir=desc&page=3&size=50");
    expect(runsPlaceOf(new URLSearchParams("size=7")).page_size).toBe(20);
    expect(runsAddressOf(runsPlaceOf(new URLSearchParams("sort=win_rate")))).toBe("/research/runs");
    expect(runsAddressOf(runsPlaceOf(new URLSearchParams("sort=sharpe_ratio&dir=desc")))).toBe("/research/runs?sort=sharpe_ratio&dir=desc");
    // The paper kind is an address too: Paper in an alpha's header and `/paper` open it.
    expect(runsAddressOf(runsPlaceOf(new URLSearchParams("kind=paper")))).toBe("/research/runs?kind=paper");
    expect(pathOf("/research/runs?a=1")).toBe("/research/runs");
    expect(queryOf("/research/runs?compare=a,b").get("compare")).toBe("a,b");
    expect(appAddress("/research/alphas?alpha=mom_demo")).toBe("/research/alphas?open=mom_demo");
  });
});

describe("picking runs for Compare", () => {
  const seven = Array.from({ length: 7 }, (_, i) => run(`r_0000000${i}`));

  it("enables Compare from 2 runs and stops at 6", async () => {
    open("/research/runs", seven);
    await table();
    const pick = (id: string) => fireEvent.click(screen.getByRole("checkbox", { name: `Select run ${id} for Compare` }));
    pick("r_00000000");
    expect(screen.getByRole("button", { name: /Compare/ })).toBeDisabled();
    expect(screen.getByText("Pick two runs to compare.")).toBeInTheDocument();
    pick("r_00000001");
    expect(screen.getByRole("button", { name: /Compare/ })).toBeEnabled();
    for (const id of ["r_00000002", "r_00000003", "r_00000004", "r_00000005"]) pick(id);
    expect(screen.getByText("6 selected")).toBeInTheDocument();
    expect(screen.getByText("That is the most Compare takes (6).")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Select run r_00000006 for Compare" })).toBeDisabled();
  });

  it("opens Compare as a page of its own, with `runs compare` at 600 points and a curve for each run", async () => {
    open();
    await table();
    fireEvent.click(screen.getByRole("checkbox", { name: "Select run r_aaaaaaaa for Compare" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select run r_bbbbbbbb for Compare" }));
    press(/Compare/);
    await waitFor(() => expect(decodeURIComponent(address() ?? "")).toBe("/research/runs/compare?ids=r_aaaaaaaa,r_bbbbbbbb"), { timeout: 4000 });
    expect(await screen.findByRole("heading", { level: 1, name: "Compare runs" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() => expect(pc.calls.some((argv) => key(argv) === "runs compare")).toBe(true));
    expect(pc.calls.find((argv) => key(argv) === "runs compare")).toEqual(["runs", "compare", "r_aaaaaaaa", "r_bbbbbbbb", "--max-points", "600"]);
    expect(await screen.findByText(/equity rebased to 1.00/)).toBeInTheDocument();
  });

  it("knows which runs Compare takes: a finished backtest with a result", () => {
    const base = { state: "succeeded", kind: "backtest", book: null, metrics: {} } as const;
    expect(canCompare(base)).toBe(true);
    expect(compareBlock({ ...base, state: "running" })).toBe("running");
    expect(compareBlock({ ...base, kind: "optimization" })).toBe("optimization");
    expect(compareBlock({ ...base, book: { name: "b", legs: 2 } })).toBe("book");
    expect(compareBlock({ ...base, metrics: null })).toBe("no-result");
  });
});

describe("delete", () => {
  it("asks first and sends one `runs delete --yes` for a double press on the confirmation", async () => {
    open();
    await table();
    fireEvent.click(screen.getByRole("checkbox", { name: "Select run r_aaaaaaaa for Compare" }));
    press(/^Delete/);
    const dialog = await screen.findByRole("dialog", { name: "Delete 1 run?" });
    expect(pc.deleted).toEqual([]);
    expect(pc.calls.some((argv) => key(argv) === "runs delete")).toBe(false);
    const confirm = within(dialog).getByRole("button", { name: /Delete 1 run/ });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(pc.calls.filter((argv) => key(argv) === "runs delete")).toEqual([["runs", "delete", "r_aaaaaaaa", "--yes"]]);
    await waitFor(() => expect(screen.queryByText("r_aaaaaaaa")).toBeNull());
  });

  it("deletes only the run of a row menu, and what is picked stays picked", async () => {
    open();
    await table();
    fireEvent.click(screen.getByRole("checkbox", { name: "Select run r_aaaaaaaa for Compare" }));
    fireEvent.click(screen.getByRole("button", { name: "Actions of r_bbbbbbbb" }));
    expect(screen.getAllByRole("menuitem").map((item) => item.textContent)).toEqual(expect.arrayContaining(["Compare with other runs", "Open its alpha", "Delete"]));
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete 1 run?" });
    expect(within(dialog).getByText("r_bbbbbbbb")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: /Delete 1 run/ }));
    await waitFor(() => expect(pc.deleted).toEqual(["r_bbbbbbbb"]));
    expect(screen.getByRole("checkbox", { name: "Select run r_aaaaaaaa for Compare" })).toBeChecked();
  });

  it("opens the alpha of a run and picks a run for Compare from its row menu", async () => {
    open();
    await table();
    fireEvent.click(screen.getByRole("button", { name: "Actions of r_aaaaaaaa" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Compare with other runs" }));
    expect(screen.getByRole("checkbox", { name: "Select run r_aaaaaaaa for Compare" })).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Actions of r_bbbbbbbb" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Open its alpha" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/rev_demo"), { timeout: 4000 });
  });

  it("keeps the runs and the list when the person cancels", async () => {
    open();
    await table();
    fireEvent.click(screen.getByRole("checkbox", { name: "Select run r_aaaaaaaa for Compare" }));
    press(/^Delete/);
    const dialog = await screen.findByRole("dialog");
    press("Cancel", dialog);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(pc.deleted).toEqual([]);
    expect(screen.getByText("r_aaaaaaaa")).toBeInTheDocument();
  });
});

describe("the header", () => {
  it("has New book backtest, which opens the book form", async () => {
    open();
    await table();
    press("New book backtest");
    await waitFor(() => expect(address()).toBe("/research/runs/book"), { timeout: 4000 });
  });
});

describe("the paper kind (`?kind=paper`)", () => {
  const session = (over: Record<string, unknown> = {}) =>
    ok({
      session: { id: "p_live0001", started_at: "2026-12-06T04:59:14Z", feed: "dataset:sample_panel:follow", profile: "binance_spot", alpha: "mom_demo", strategy: null },
      control_state: "paused",
      metrics: LINE,
      counts: { bars: 10, fills: 4, decisions: 10 },
      ...over,
    });

  it("shows the session `paper status` holds as a row, says it is not stored, and opens the alpha it runs", async () => {
    open("/research/runs?kind=paper&period=all");
    pc.paper = session();
    const line = await rowOf("p_live0001");
    expect(within(line).getByText("Paper")).toBeInTheDocument();
    expect(within(line).getByText("Paused")).toBeInTheDocument();
    expect(within(line).getByText("sample_panel")).toBeInTheDocument();
    expect(figures(line)[0]).toContain("+18.3 %");
    expect(screen.getByText("A paper session is not stored as a run yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Kind: Paper/ })).toBeInTheDocument();
    // It is no stored run: it cannot be compared, and its menu has no Delete.
    expect(screen.getByRole("checkbox", { name: "Select run p_live0001 for Compare" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Actions of p_live0001" }));
    expect(screen.queryByRole("menuitem", { name: "Delete" })).toBeNull();
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    fireEvent.click(within(line).getByRole("button", { name: "Open run p_live0001" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/mom_demo"), { timeout: 4000 });
  });

  it("is a value of the Filter menu, and a PC with no session has no run of that kind", async () => {
    open("/research/runs?period=all");
    await table();
    filterBy("Paper The session now");
    await waitFor(() => expect(address()).toContain("kind=paper"), { timeout: 4000 });
    expect(await screen.findByText("No runs match these filters")).toBeInTheDocument();
    expect(pc.calls.some((argv) => key(argv) === "paper status")).toBe(true);
  });
});

describe("the empty texts", () => {
  it("says No runs yet with a way to Alpha Studio when there are none", async () => {
    open("/research/runs", []);
    expect(await screen.findByText("No runs yet")).toBeInTheDocument();
    expect(screen.getByText(/Start a backtest from Alpha Studio/)).toBeInTheDocument();
    press("Open Alpha Studio");
    await waitFor(() => expect(address()).toBe("/research/alphas"), { timeout: 4000 });
  });

  it("says No runs match these filters when a filter leaves none", async () => {
    open("/research/runs?state=cancelled&period=all");
    expect(await screen.findByText("No runs match these filters")).toBeInTheDocument();
    fireEvent.click(within(screen.getByText("No runs match these filters").closest("div") as HTMLElement).getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(address()).toBe("/research/runs?period=all"), { timeout: 4000 });
  });
});

describe("a filter that leaves none inside a period", () => {
  it("offers both ways out: a wider period, and no filters", async () => {
    open("/research/runs?state=cancelled");
    const none = (await screen.findByText("No runs in the last 7 days")).closest("div") as HTMLElement;
    expect(within(none).getByRole("button", { name: "Widen the period" })).toBeInTheDocument();
    fireEvent.click(within(none).getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(address()).toBe("/research/runs"), { timeout: 4000 });
  });
});

describe("a running row", () => {
  const going = (progress: number | null) => run("r_going000", { state: "running", metrics: null, progress });

  it("shows its progress and is read again every 10 s until it ends", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"], shouldAdvanceTime: true });
    open("/research/runs", [going(40)]);
    const line = await rowOf("r_going000");
    expect(within(line).getByText("40 %")).toBeInTheDocument();
    expect(screen.getByText("1 run running. Progress updates every 10 s.")).toBeInTheDocument();
    const reads = () => listCalls().length;
    const first = reads();
    await act(async () => void (await vi.advanceTimersByTimeAsync(9_000)));
    expect(reads()).toBe(first);
    pc.rows = [going(70)];
    await act(async () => void (await vi.advanceTimersByTimeAsync(1_500)));
    await waitFor(() => expect(reads()).toBe(first + 1));
    expect(await screen.findByText("70 %")).toBeInTheDocument();
    // No "Updating" mark for a timed re-read.
    expect(screen.queryByText("Updating")).toBeNull();
    pc.rows = [run("r_going000")];
    await act(async () => void (await vi.advanceTimersByTimeAsync(10_500)));
    await waitFor(() => expect(within(screen.getByRole("table", { name: "Runs" })).getByText("Succeeded")).toBeInTheDocument());
    // It ended while the list was open: the row says so.
    expect(screen.getByText("Updated")).toBeInTheDocument();
    // With nothing going the list is read more slowly, so a run started elsewhere still shows, marked New.
    const done = reads();
    pc.rows = [run("r_elsewhere", { created: "2026-12-07T04:59:14Z" }), run("r_going000")];
    await act(async () => void (await vi.advanceTimersByTimeAsync(IDLE_REREAD_MS - 2_000)));
    expect(reads()).toBe(done);
    await act(async () => void (await vi.advanceTimersByTimeAsync(3_000)));
    await waitFor(() => expect(reads()).toBe(done + 1));
    expect(within(await rowOf("r_elsewhere")).getByText("New")).toBeInTheDocument();
    expect(within(await rowOf("r_going000")).queryByText("New")).toBeNull();
  });
});

describe("loading, updating and errors", () => {
  it("draws the loading parts with their names on the first read, then the rows", async () => {
    let release = (): void => undefined;
    open("/research/runs", [run("r_aaaaaaaa")], () => new Promise<void>((resolve) => (release = resolve)));
    expect(await screen.findByRole("table", { name: "Runs" })).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Loading the runs")).toBeInTheDocument();
    release();
    await rowOf("r_aaaaaaaa");
    expect(screen.getByRole("table", { name: "Runs" })).not.toHaveAttribute("aria-busy");
  });

  it("keeps the data on a second read and says Updating, then clears the mark", async () => {
    open("/research/runs", Array.from({ length: 45 }, (_, i) => run(`r_${String(i).padStart(8, "0")}`)));
    await table();
    let release = (): void => undefined;
    pc.gate = () => new Promise<void>((resolve) => (release = resolve));
    press(/^Next/, screen.getByRole("group", { name: "Pages" }));
    expect(await screen.findByText("Updating", {}, { timeout: 2000 })).toBeInTheDocument();
    expect(screen.getByText("r_00000000")).toBeInTheDocument();
    pc.gate = null;
    await act(async () => release());
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
    expect(await screen.findByText("r_00000020")).toBeInTheDocument();
  });

  it("says so, with Try again, when the list does not load", async () => {
    open();
    cleanup();
    pc.fails = { "runs list": fail("STORE_ERROR", "the PC says no") };
    router = createMemoryRouter([{ element: <Probe />, children: [...runsRoutes, { path: "*", element: <p>another page</p> }] }], { initialEntries: ["/research/runs"] });
    render(
      <I18nProvider>
        <I18nBridge>
          <QueryClientProvider client={new QueryClient()}>
            <RouterProvider router={router} />
          </QueryClientProvider>
        </I18nBridge>
      </I18nProvider>,
    );
    expect(await screen.findByText("The runs did not load")).toBeInTheDocument();
    expect(screen.getByText("the PC says no")).toBeInTheDocument();
    pc.fails = {};
    press("Try again");
    await table();
  });
});

describe("the adapter", () => {
  it("shapes a row of `runs list` and never turns a null metric into 0", () => {
    const row = runOf(run("r_x", { metrics: { ...NO_LINE }, kind: "optimize" }) as never);
    expect(row.kind).toBe("optimization");
    expect(row.metrics?.sharpe_ratio).toBeNull();
    expect(row.progress).toBeNull();
  });

  it("takes the points of a curve and leaves a row with no value out", () => {
    const points = pointsOf({ datetime: ["a", "b", "c"], equity: [1, null, 3] }, "equity");
    expect(points).toEqual([{ t: "a", v: 1 }, { t: "c", v: 3 }]);
  });

  it("reads the trades by the column names, not by place", () => {
    const page = tradesPageOf({
      total: 1,
      page: 1,
      page_size: 25,
      columns: ["datetime", "symbol", "side", "qty", "price", "value", "fee", "pnl", "reason", "fill_id", "client_id"],
      rows: [["2024-01-03T03:00:00Z", "ETHUSDT", "SELL", 2, 100, 200, 0.2, null, "REBALANCE", "F1", "O1"]],
    });
    expect(page.rows[0]).toMatchObject({ symbol: "ETHUSDT", side: "SELL", pnl: null, fill_id: "F1" });
  });

  it("calls a run that was deleted NOT_FOUND, and any other error by the command's own code", async () => {
    pc = { rows: [], calls: [], fails: {}, gate: null, deleted: [] };
    setTransport(transport);
    await expect(createRunsApi().show("r_gone0000")).rejects.toMatchObject({ view: { code: "NOT_FOUND" } });
    const view = asScreenError(new (await import("../src/api/cli")).ApiError("CONFIG_ERROR", "bad", ["x"]));
    expect(view).toMatchObject({ view: { code: "CONFIG_ERROR", problems: [{ field: "", message: "x" }] } });
  });
});
