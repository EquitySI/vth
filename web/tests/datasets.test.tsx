import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { dismissJob, useJobs } from "../src/api/jobs";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import type { DatasetRow } from "../src/design/contract/datasets";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { datasetsRoutes } from "../src/routes/datasets";
import { redirectRoutes } from "../src/routes/redirects";
import { countsLine } from "../src/screens/datasets/DatasetsView";
import { actionsOf, downloadAddress, rowMenuOf } from "../src/screens/datasets/entries";
import { countsOf, pageOf, shown, sortChoice, sortOf, LIST_DEFAULTS } from "../src/screens/datasets/list";
import { formatMegabytes, venueLabel } from "../src/screens/datasets/format";
import { defaultStart, startError } from "../src/screens/datasets/start";
import { importErrors, venueOf } from "../src/screens/datasets/importForm";

// The datasets list (S-12, Spec 16 section 18.12): the rows of `data list --all` on a fake transport, the four states of a
// row and their actions, the start dialog, the filters and the sort in the address, the memory column, the `/ohlcv`
// redirect, the loading parts and the import form.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code: "DATA_ERROR", message } });

const FILE = { file: "x.parquet", size_bytes: 1_840_221, modified: "2026-12-06T09:00:00Z", fingerprint: "vt1:ab", rows: 8736 };
const NOT_HELD = { file: null, size_bytes: null, modified: null, fingerprint: null, rows: null, start: null, end: null, symbols: [] };
const NO_MARKET = { market_id: null, broker: null, broker_name: null, type: null, listed: [] as string[] };

const row = (over: Partial<DatasetRow> & { id: string }): DatasetRow =>
  ({
    ...FILE, valid: true, problems: [], symbols: ["BTCUSDT", "ETHUSDT"], interval: "60m", start: "2024-01-01T01:00:00Z",
    end: "2024-06-30T00:00:00Z", source: "binance", market: "spot-usdt", refreshable: true, live: false, kind: "venue",
    venues: [{ source: "binance", market: "spot-usdt" }], job: null, state: "downloaded", memory_bytes: 978_432, cached: true,
    error: null, ...NO_MARKET, ...over,
  }) as DatasetRow;

const SAMPLE = row({
  id: "sample_panel", kind: "sample", source: null, market: null, venues: [], refreshable: false, memory_bytes: 112_000, cached: false,
  symbols: ["ALPHA"], size_bytes: 293_390,
});
const MAJORS = row({ id: "majors_60m" });
const SPOT_1D = row({
  id: "binance_spot_1d", kind: "market", interval: "1d", market_id: "binance_spot", broker: "binance", broker_name: "Binance", type: "spot",
  symbols: ["BTCUSDT", "ETHUSDT"], listed: ["BTCUSDT", "ETHUSDT", "SOLUSDT"], memory_bytes: 1_200_000, cached: false,
});
const SPOT_1M = row({
  id: "binance_spot_1m", kind: "market", interval: "1m", ...NOT_HELD, market_id: "binance_spot", broker: "binance", broker_name: "Binance",
  type: "spot", listed: [], state: "not_downloaded", refreshable: false, memory_bytes: null, cached: false,
});
const OKX_1D = row({
  id: "okx_spot_1d", kind: "market", interval: "1d", ...NOT_HELD, source: "okx", venues: [{ source: "okx", market: "spot-usdt" }],
  market_id: "okx_spot", broker: "okx", broker_name: "OKX", type: "spot", listed: ["BTC-USDT", "ETH-USDT"], state: "not_downloaded",
  refreshable: false, memory_bytes: null, cached: false,
});
const DNSE_1D = row({
  id: "dnse_stock_1d", kind: "market", interval: "1d", ...NOT_HELD, source: "dnse", market: null,
  venues: [{ source: "dnse", market: "hose" }, { source: "dnse", market: "hnx" }, { source: "dnse", market: "upcom" }],
  market_id: "dnse_stock", broker: "dnse", broker_name: "DNSE", type: "stock", listed: ["ACB", "FPT"], state: "failed",
  error: "cannot reach api.dnse.com.vn: timed out. Check the network and retry.", refreshable: false, memory_bytes: null, cached: false,
});
const BYBIT_1D = row({
  id: "bybit_spot_1d", kind: "market", interval: "1d", source: "bybit", venues: [{ source: "bybit", market: "spot-usdt" }],
  market_id: "bybit_spot", broker: "bybit", broker_name: "Bybit", type: "spot", listed: ["BTCUSDT"], symbols: ["BTCUSDT"],
  state: "downloading", job: { id: "j_server", percent: 37, label: "BTCUSDT" },
});
const IMPORTED = row({ id: "mine", kind: "import", source: null, market: null, venues: [], refreshable: false });

const ALL = [SAMPLE, MAJORS, SPOT_1D, BYBIT_1D, SPOT_1M, OKX_1D, DNSE_1D, IMPORTED];
/** A dataset a community plugin installed: its row carries the tier, the owner and the plugin (`services/dataset_tier.py`). */
const COMMUNITY = { ...row({ id: "acme.vn_stock_1d", interval: "1d" }), tier: "community", owner: "acme", plugin: "acme/vn-stock" } as DatasetRow;

const CACHE = {
  budget_bytes: 500_000_000, budget_from: "default", machine_bytes: 17_179_869_184, total_bytes: 146_000_000,
  processes: [{
    pid: 41822, kind: "server", answering: true, started: "2026-12-07T07:58:02Z", updated: "2026-12-07T07:58:02Z",
    budget_bytes: 500_000_000, used_bytes: 146_000_000, hits: 12, misses: 3, evictions: 0, too_large: 0, load_ms: 40,
    entries: [{ dataset: "majors_60m", bytes: 146_000_000, loaded: "2026-12-07T08:00:00Z", used: "2026-12-07T08:10:00Z", hits: 12 }],
  }],
};
const CONFIG = { cache_budget_mb: 500, sql_memory_mb: 256, sql_timeout_s: 10, from: { cache_budget_mb: "default", sql_memory_mb: "default", sql_timeout_s: "default" } };

interface Pc {
  rows: DatasetRow[];
  calls: string[][];
  streamed: string[][];
  /** Ends the streams that are open (a download that runs). */
  finish: (() => void)[];
  /** Holds the answer of `data list` until it is released: the read that is on its way. */
  gate: (() => Promise<void>) | null;
  fails: Record<string, string>;
}

let pc: Pc;
const key = (argv: string[]) => argv.slice(0, 2).join(" ");

const transport: Transport = {
  async run(argv, stdin) {
    pc.calls.push(stdin ? [...argv, `<stdin ${stdin.length}>`] : argv);
    if (pc.fails[key(argv)]) return fail(pc.fails[key(argv)]!);
    if (argv[0] === "data" && argv[1] === "list") {
      if (pc.gate) await pc.gate();
      return ok({ items: pc.rows });
    }
    if (argv[0] === "data" && argv[1] === "delete") return ok({ deleted: argv[2] });
    if (argv.join(" ") === "data cache status") return ok(CACHE);
    if (argv.join(" ") === "config show") return ok(CONFIG);
    if (argv.join(" ") === "data cache clear") return ok({ cleared: 1 });
    if (argv.slice(0, 3).join(" ") === "data cache set") return ok({ saved: true });
    if (argv[0] === "data" && argv[1] === "sample") return ok({ id: "sample_panel" });
    if (argv[0] === "data" && argv[1] === "import") return ok({ id: argv[argv.indexOf("--id") + 1] });
    if (argv[0] === "data" && argv[1] === "export") {
      return ok({ id: argv[2], format: "parquet", files: [{ name: `${argv[2]}.parquet`, bytes: 3 }], fingerprint: "vt1:ab", content: "AAEC" });
    }
    return fail("not served");
  },
  stream(argv) {
    pc.streamed.push(argv);
    return { cancel() {}, done: new Promise((resolve) => pc.finish.push(() => resolve(ok({ dataset_id: argv[3], symbols: ["BTCUSDT"] })))) };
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

function open(address = "/research/datasets", rows: DatasetRow[] = ALL, gate: Pc["gate"] = null) {
  pc = { rows, calls: [], streamed: [], finish: [], gate, fails: {} };
  setTransport(transport);
  router = createMemoryRouter([{ element: <Probe />, children: [...datasetsRoutes, ...redirectRoutes] }], { initialEntries: [address] });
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

const address = () => screen.getByTestId("address").textContent;
const table = () => screen.findByRole("table", { name: "Datasets" });
const rowOfIn = (list: HTMLElement, id: string) => within(list).getByRole("button", { name: `Open ${id}` }).closest("tr") as HTMLElement;
const rowOf = async (id: string) => rowOfIn(await table(), await screen.findByRole("button", { name: `Open ${id}` }).then(() => id));
const press = (name: string | RegExp, scope: HTMLElement = document.body) => fireEvent.click(within(scope).getByRole("button", { name }));
/** Opens the row menu of a dataset and gives its items' words. */
const menuOf = async (id: string) => {
  fireEvent.click(within(await rowOf(id)).getByRole("button", { name: `Actions of ${id}` }));
  return (await screen.findAllByRole("menuitem")).map((item) => (item.textContent ?? "").replace(/Enter$/, "").trim());
};
const pick = (name: string) => fireEvent.click(screen.getByRole("menuitem", { name: new RegExp(`^${name}( Enter)?$`) }));

beforeEach(() => {
  localStorage.clear();
});

afterEach(async () => {
  cleanup();
  // The jobs of this window outlive a screen: end the ones a case started and clear them.
  pc.finish.forEach((end) => end());
  const jobs = renderHook(() => useJobs());
  await waitFor(() => expect(jobs.result.current.every((job) => job.state !== "running" && job.state !== "queued")).toBe(true));
  jobs.result.current.forEach((job) => dismissJob(job.id));
  jobs.unmount();
  setTransport(null);
  vi.restoreAllMocks();
});

describe("the list's first read", () => {
  it("draws the table busy while the rows load, then the rows of `data list --all`", async () => {
    let release = (): void => undefined;
    open("/research/datasets", ALL, () => new Promise<void>((resolve) => (release = resolve)));
    expect(await screen.findByRole("table", { name: "Datasets" })).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Loading datasets")).toBeInTheDocument();
    release();
    await waitFor(() => expect(screen.getByRole("table", { name: "Datasets" })).not.toHaveAttribute("aria-busy"));
    expect(await rowOf("majors_60m")).toBeInTheDocument();
    expect(pc.calls[0]).toEqual(["data", "list", "--all"]);
  });

  it("says so, with Try again, when the list does not load", async () => {
    open("/research/datasets", ALL, null);
    cleanup();
    pc.fails = { "data list": "the PC says no" };
    render(
      <I18nProvider>
        <I18nBridge>
          <QueryClientProvider client={new QueryClient()}>
            <RouterProvider router={createMemoryRouter([{ element: <Probe />, children: datasetsRoutes }], { initialEntries: ["/research/datasets"] })} />
          </QueryClientProvider>
        </I18nBridge>
      </I18nProvider>,
    );
    expect(await screen.findByText("The datasets did not load")).toBeInTheDocument();
    expect(screen.getByText("the PC says no")).toBeInTheDocument();
    pc.fails = {};
    press("Try again");
    expect(await table()).toBeInTheDocument();
  });
});

describe("the four states of a row and its row menu", () => {
  it("a market row not downloaded offers Download and its symbol list, which opens it", async () => {
    open();
    const line = await rowOf("okx_spot_1d");
    expect(within(line).getByText("Not downloaded")).toBeInTheDocument();
    expect(within(line).getByText("okx spot-usdt")).toBeInTheDocument();
    expect(within(line).getByText("0 of 2")).toBeInTheDocument();
    expect(await menuOf("okx_spot_1d")).toEqual(["Open", "Download", "Open its symbol list", "Copy id"]);
    pick("Open its symbol list");
    await waitFor(() => expect(address()).toBe("/research/datasets/lists/okx_spot"));
  });

  it("a downloaded row offers Update (when refreshable), Export and Delete", async () => {
    open();
    expect(await menuOf("majors_60m")).toEqual(["Open", "Update", "Export", "Delete", "Copy id"]);
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    expect(await menuOf("sample_panel")).toEqual(["Open", "Export", "Delete", "Copy id"]);
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    // a market dataset: what its list lacks is said beside its symbols
    const market = await rowOf("binance_spot_1d");
    expect(within(market).getByText("2 of 3")).toBeInTheDocument();
    expect(within(market).getByText("1 missing")).toBeInTheDocument();
  });

  it("a downloading row shows its percent and offers Cancel download only", async () => {
    open();
    const line = await rowOf("bybit_spot_1d");
    expect(within(line).getByText("Downloading 37 %")).toBeInTheDocument();
    expect(await menuOf("bybit_spot_1d")).toEqual(["Open", "Cancel download", "Copy id"]);
  });

  it("a failed row says why on its State and offers Download again", async () => {
    open();
    const line = await rowOf("dnse_stock_1d");
    expect(within(line).getByText("Failed")).toBeInTheDocument();
    expect(screen.getByText(/cannot reach api.dnse.com.vn/)).toBeInTheDocument();
    expect(within(line).getByText("dnse hose, hnx, upcom")).toBeInTheDocument();
    expect(await menuOf("dnse_stock_1d")).toContain("Download again");
  });

  it("says a market's list is not made yet, and names the venue of every kind", async () => {
    open();
    const line = await rowOf("binance_spot_1m");
    expect(within(line).getByText("No list yet")).toBeInTheDocument();
    expect(within(line).getByTitle("List not made yet: it is made at the first download")).toBeInTheDocument();
    expect(await screen.findByText("Generated sample")).toBeInTheDocument();
    expect(screen.getByText("Unknown venue")).toBeInTheDocument();
  });

  it("offers each action by the rules of the table", () => {
    expect(actionsOf(MAJORS)).toEqual(["open", "refresh", "export", "delete"]);
    expect(actionsOf(SPOT_1D)).toEqual(["open", "refresh", "symbols", "export", "delete"]);
    expect(actionsOf(SPOT_1M)).toEqual(["download", "symbols"]);
    expect(actionsOf(BYBIT_1D)).toEqual(["cancel"]);
    expect(actionsOf(DNSE_1D)).toEqual(["download", "symbols"]);
    expect(actionsOf(IMPORTED)).toEqual(["open", "export", "delete"]);
    expect(rowMenuOf(COMMUNITY)).toEqual(["refresh", "plugin", "export", "delete"]);
  });

  it("opens the plugin of a community dataset in the marketplace", async () => {
    open("/research/datasets", [MAJORS, COMMUNITY]);
    await menuOf("acme.vn_stock_1d");
    pick("Open its plugin");
    await waitFor(() => expect(router.state.location.pathname + router.state.location.search).toBe("/plugins/marketplace?item=acme/vn-stock"));
  });
});

describe("the counts line, the Kind and the memory column", () => {
  it("counts the datasets downloaded of all (the sample apart), the size on disk and where they come from", async () => {
    open();
    expect(await screen.findByText("4 of 7 downloaded, 7.7 MB on disk · 7 Official, 0 Community")).toBeInTheDocument();
    expect(countsOf(ALL)).toEqual({ downloaded: 5, notDownloaded: 3, bytes: 4 * 1_840_221 + 293_390 });
    expect(countsLine([MAJORS, COMMUNITY, SAMPLE])).toBe("2 of 2 downloaded, 4.0 MB on disk · 1 Official, 1 Community");
  });

  it("names each row's kind", async () => {
    open();
    expect(within(await rowOf("okx_spot_1d")).getByText("Market")).toBeInTheDocument();
    expect(within(await rowOf("majors_60m")).getByText("Venue")).toBeInTheDocument();
    expect(within(await rowOf("mine")).getByText("Import")).toBeInTheDocument();
  });

  it("shows the memory estimate in MB, with a dot when the data cache holds the dataset", async () => {
    open();
    const cached = await rowOf("majors_60m");
    expect(within(cached).getByText("0.98 MB")).toBeInTheDocument();
    expect(within(cached).getByText("In the data cache")).toBeInTheDocument();
    const cold = await rowOf("binance_spot_1d");
    expect(within(cold).getByText("1.20 MB")).toBeInTheDocument();
    expect(within(cold).queryByText("In the data cache")).toBeNull();
    expect(formatMegabytes(146_000_000)).toBe("146 MB");
  });
});

describe("Download opens the download form with the dataset picked", () => {
  it("goes to /research/datasets/download?dataset=<id>", async () => {
    open();
    await menuOf("okx_spot_1d");
    pick("Download");
    await waitFor(() => expect(address()).toBe("/research/datasets/download?dataset=okx_spot_1d"));
    expect(downloadAddress(null)).toBe("/research/datasets/download");
    expect(defaultStart("1d", "2026-12-10T00:00:00Z")).toBe("2023-12-11");
    expect(defaultStart("1m", "2026-12-10T00:00:00Z")).toBe("2026-12-03");
    expect(startError("2999-01-01", "2026-12-10T00:00:00Z")).toBe("The start is in the future.");
  });

  it("starts an Update as a job of `data refresh ID`", async () => {
    open();
    await menuOf("majors_60m");
    pick("Update");
    await waitFor(() => expect(pc.streamed).toEqual([["data", "refresh", "majors_60m"]]));
  });

});

describe("the pager, the Sort menu and the Columns menu", () => {
  const many = Array.from({ length: 25 }, (_, n) => row({ id: `set_${String(n).padStart(2, "0")}`, size_bytes: 1000 + n }));
  const named = async () => within(await table()).getAllByRole("button", { name: /^Open set_/ }).map((button) => button.textContent);

  it("pages the list by the address's page and size, and a filter goes back to the first page", async () => {
    open("/research/datasets?size=20&page=2", many);
    expect(await named()).toEqual(["set_20", "set_21", "set_22", "set_23", "set_24"]);
    expect(screen.getByText("Rows 21 to 25 of 25")).toBeInTheDocument();
    press("Previous page");
    await waitFor(() => expect(address()).toBe("/research/datasets?size=20"));
    expect(await named()).toHaveLength(20);
    press("Next page");
    await waitFor(() => expect(address()).toBe("/research/datasets?size=20&page=2"));
    fireEvent.change(screen.getByRole("searchbox", { name: "Search datasets" }), { target: { value: "set_2" } });
    await waitFor(() => expect(address()).toBe("/research/datasets?size=20&q=set_2"));
  });

  it("sorts from the Sort menu, and says a column header's sort there", async () => {
    open("/research/datasets", many);
    await table();
    // The column headers sort a wide list; the Sort menu shows on a narrow one.
    fireEvent.click(screen.getByRole("button", { name: /^Sort: /, hidden: true }));
    fireEvent.click(await screen.findByRole("menuitemcheckbox", { name: "Largest first", hidden: true }));
    await waitFor(() => expect(address()).toBe("/research/datasets?sort=size&dir=desc"));
    expect((await named())[0]).toBe("set_24");
    expect(sortChoice({ sort: "bar", dir: "desc" }).options.at(-1)).toEqual({ value: "bar:desc", label: "Bar, largest first" });
    expect(sortOf("end:desc")).toEqual({ sort: "end", dir: "desc" });
    expect(sortOf("")).toEqual({ sort: "", dir: "asc" });
    expect(pageOf([1, 2, 3], { page: 9, size: 2 })).toEqual({ page: 2, rows: [3] });
  });

  it("hides a column from the Columns menu, and keeps the dataset's name", async () => {
    open();
    await table();
    expect(screen.getByRole("columnheader", { name: "Memory" })).toBeInTheDocument();
    press(/^Columns/);
    expect(screen.getByRole("menuitemcheckbox", { name: "Dataset" })).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Memory" }));
    await waitFor(() => expect(screen.queryByRole("columnheader", { name: "Memory" })).toBeNull());
  });

  it("lists the symbol lists of the broker markets, each once, and opens one", async () => {
    open();
    await table();
    press("Symbol lists");
    const items = (await screen.findAllByRole("menuitem")).map((item) => item.textContent);
    expect(items).toHaveLength(4);
    fireEvent.click(screen.getByRole("menuitem", { name: /^okx_spot/ }));
    await waitFor(() => expect(address()).toBe("/research/datasets/lists/okx_spot"));
  });
});

describe("Open, Delete, Export", () => {
  it("Open goes to /datasets/<id>", async () => {
    open();
    press("Open majors_60m", await rowOf("majors_60m"));
    await waitFor(() => expect(address()).toBe("/research/datasets/majors_60m"));
    cleanup();
    open();
    await menuOf("majors_60m");
    pick("Open");
    await waitFor(() => expect(address()).toBe("/research/datasets/majors_60m"));
  });

  it("Delete asks once, then runs `data delete ID` and reads the list again", async () => {
    open();
    await menuOf("majors_60m");
    pick("Delete");
    const dialog = await screen.findByRole("dialog", { name: "Delete the data of majors_60m?" });
    pc.rows = ALL.filter((entry) => entry.id !== "majors_60m");
    press("Delete data", dialog);
    await waitFor(() => expect(pc.calls).toContainEqual(["data", "delete", "majors_60m"]));
    expect(await screen.findByText("The data of majors_60m was deleted.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Open majors_60m" })).toBeNull());
  });

  it("keeps the dataset when Delete is refused, and says why", async () => {
    open();
    await menuOf("majors_60m");
    pick("Delete");
    const dialog = await screen.findByRole("dialog");
    pc.fails["data delete"] = "majors_60m is in use by a live feed";
    press("Delete data", dialog);
    expect(await within(dialog).findByText("majors_60m is in use by a live feed")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("Export runs `data export ID --stdout --base64` and hands the file to the browser", async () => {
    const created = vi.fn(() => "blob:x");
    Object.assign(URL, { createObjectURL: created, revokeObjectURL: vi.fn() });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    open();
    await menuOf("majors_60m");
    pick("Export");
    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(pc.calls).toContainEqual(["data", "export", "majors_60m", "--stdout", "--base64"]);
    expect(created).toHaveBeenCalled();
  });
});

describe("filters and sort are kept in the address", () => {
  it("reads state, venue, interval, kind and q from the address and shows the rows that match", async () => {
    open("/research/datasets?state=not_downloaded&venue=okx");
    await table();
    expect(screen.getByText("okx_spot_1d")).toBeInTheDocument();
    expect(screen.queryByText("majors_60m")).toBeNull();
    expect(screen.queryByText("binance_spot_1m")).toBeNull();
  });

  it("writes a change of a filter to the address and leaves a value at its default out", async () => {
    open();
    await table();
    fireEvent.change(screen.getByRole("searchbox", { name: "Search datasets" }), { target: { value: "okx" } });
    await waitFor(() => expect(address()).toBe("/research/datasets?q=okx"));
    expect(screen.queryByText("majors_60m")).toBeNull();
    fireEvent.change(screen.getByRole("searchbox", { name: "Search datasets" }), { target: { value: "" } });
    await waitFor(() => expect(address()).toBe("/research/datasets"));
    expect(screen.getByText("majors_60m")).toBeInTheDocument();
  });

  it("picks states from the Filter menu, more than one, and keeps them in the address", async () => {
    open();
    await table();
    press(/^Filter( \d+)?$/);
    fireEvent.click(await screen.findByRole("menuitemcheckbox", { name: "Failed" }));
    await waitFor(() => expect(address()).toBe("/research/datasets?state=failed"));
    expect(screen.getByText("dnse_stock_1d")).toBeInTheDocument();
    expect(screen.queryByText("okx_spot_1d")).toBeNull();
    press(/^Filter( \d+)?$/);
    fireEvent.click(await screen.findByRole("menuitemcheckbox", { name: "Not downloaded" }));
    await waitFor(() => expect(address()).toBe("/research/datasets?state=failed%2Cnot_downloaded"));
    expect(screen.getByText("okx_spot_1d")).toBeInTheDocument();
    expect(screen.queryByText("majors_60m")).toBeNull();
  });

  it("says where a dataset comes from by its tier, and filters by it", async () => {
    open("/research/datasets", [MAJORS, COMMUNITY, SAMPLE]);
    const list = await table();
    expect(within(rowOfIn(list, "majors_60m")).getByText("Official")).toBeInTheDocument();
    expect(within(rowOfIn(list, "acme.vn_stock_1d")).getByText("Community")).toBeInTheDocument();
    expect(within(rowOfIn(list, "acme.vn_stock_1d")).getByRole("button", { name: /^acme/ })).toBeInTheDocument();
    expect(within(rowOfIn(list, "sample_panel")).getByText("Generated")).toBeInTheDocument();
    cleanup();
    open("/research/datasets?source=community", [MAJORS, COMMUNITY, SAMPLE]);
    await table();
    expect(screen.getByText("acme.vn_stock_1d")).toBeInTheDocument();
    expect(screen.queryByText("majors_60m")).toBeNull();
  });

  it("opens the Storage panel in place from the address, with the cache in memory, and closes it", async () => {
    open("/research/datasets?panel=storage");
    expect(await screen.findByText("Data in memory: 146 MB of 500 MB per process")).toBeInTheDocument();
    expect(pc.calls).toContainEqual(["data", "cache", "status"]);
    expect(pc.calls).toContainEqual(["config", "show"]);
    press("Clear");
    const dialog = await screen.findByRole("dialog", { name: "Clear the cache?" });
    press("Clear the cache", dialog);
    await waitFor(() => expect(pc.calls).toContainEqual(["data", "cache", "clear"]));
    press("Close Storage");
    await waitFor(() => expect(address()).toBe("/research/datasets"));
    expect(screen.queryByText(/^Data in memory/)).toBeNull();
    press("Storage");
    await waitFor(() => expect(address()).toBe("/research/datasets?panel=storage"));
  });

  it("sorts by a column, smallest first, and `dir=desc` turns it", async () => {
    open();
    const names = async () => within(await table()).getAllByRole("button", { name: /^Open / }).map((button) => button.textContent);
    await table();
    fireEvent.click(screen.getByRole("button", { name: "Dataset" }));
    await waitFor(() => expect(address()).toBe("/research/datasets?sort=dataset"));
    expect((await names())[0]).toBe("binance_spot_1d");
    fireEvent.click(screen.getByRole("button", { name: "Dataset" }));
    await waitFor(() => expect(address()).toBe("/research/datasets?sort=dataset&dir=desc"));
    expect((await names())[0]).toBe("sample_panel");
  });

  it("keeps a row in view for ?q=<dataset id>, downloaded or not", async () => {
    open("/research/datasets?q=binance_spot_1m");
    await table();
    expect(screen.getByText("binance_spot_1m")).toBeInTheDocument();
    expect(screen.queryByText("majors_60m")).toBeNull();
  });

  it("opens the whole list for a value it does not know", async () => {
    open("/research/datasets?state=bogus&sort=nothing");
    await table();
    expect(screen.getByText("majors_60m")).toBeInTheDocument();
    expect(screen.getByText("okx_spot_1d")).toBeInTheDocument();
  });

  it("says what is empty, with a way back to the whole list", async () => {
    open("/research/datasets?q=nothing-like-this");
    expect(await screen.findByText("No dataset matches these filters.")).toBeInTheDocument();
    press("Show every dataset");
    await waitFor(() => expect(address()).toBe("/research/datasets"));
    open("/research/datasets?state=downloaded", [SPOT_1M, OKX_1D]);
    expect(await screen.findByText("No dataset is downloaded yet. Pick one below and Download it.")).toBeInTheDocument();
  });

  it("filters and sorts as pure functions", () => {
    const view = { ...LIST_DEFAULTS };
    expect(shown(ALL, { ...view, kind: ["market"] }).map((entry) => entry.id)).toEqual(["binance_spot_1d", "bybit_spot_1d", "binance_spot_1m", "okx_spot_1d", "dnse_stock_1d"]);
    expect(shown(ALL, { ...view, interval: ["1m"] }).map((entry) => entry.id)).toEqual(["binance_spot_1m"]);
    expect(shown(ALL, { ...view, interval: ["1m", "60m"] }).map((entry) => entry.id)).toEqual(["sample_panel", "majors_60m", "binance_spot_1m", "mine"]);
    expect(shown(ALL, { ...view, sort: "memory", dir: "desc" }).map((entry) => entry.id).slice(0, 2)).toEqual(["binance_spot_1d", "majors_60m"]);
    // a row without a value goes last either way
    expect(shown(ALL, { ...view, sort: "size" }).at(-1)?.size_bytes).toBeNull();
    expect(shown(ALL, { ...view, sort: "size", dir: "desc" }).at(-1)?.size_bytes).toBeNull();
  });
});

describe("the venue label", () => {
  it("names a venue, a market, a panel (or how many venues it has), a sample and an unknown venue", () => {
    expect(venueLabel(MAJORS)).toBe("binance spot-usdt");
    expect(venueLabel(DNSE_1D)).toBe("dnse hose, hnx, upcom");
    expect(venueLabel({ ...MAJORS, kind: "panel", venues: [{ source: "dnse", market: "index" }, { source: "dnse", market: "futures" }] })).toBe("Panel: dnse index, dnse futures");
    expect(venueLabel({ ...MAJORS, kind: "panel", venues: [1, 2, 3].map((n) => ({ source: "s", market: `m${n}` })) })).toBe("Panel: 3 venues");
    expect(venueLabel(SAMPLE)).toBe("Generated sample");
    expect(venueLabel(IMPORTED)).toBe("Unknown venue");
  });
});

describe("`/ohlcv`", () => {
  it("redirects to /research/datasets?state=downloaded, which lists only what is downloaded", async () => {
    open("/ohlcv");
    await table();
    expect(address()).toBe("/research/datasets?state=downloaded");
    expect(screen.getByText("majors_60m")).toBeInTheDocument();
    expect(screen.queryByText("okx_spot_1d")).toBeNull();
  });
});

describe("a second read", () => {
  it("keeps the data on the page and says Updating", async () => {
    open();
    await table();
    let release = (): void => undefined;
    pc.gate = () => new Promise<void>((resolve) => (release = resolve));
    press("Sample data");
    expect(await screen.findByText("Updating", {}, { timeout: 2000 })).toBeInTheDocument();
    expect(screen.getByText("majors_60m")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading datasets" })).toBeNull();
    pc.gate = null;
    await act(async () => release());
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
    expect(screen.getByText("majors_60m")).toBeInTheDocument();
  });
});

describe("Download new data", () => {
  it("opens the form for a venue that is no broker market", async () => {
    open();
    await table();
    press("Download new data");
    await waitFor(() => expect(address()).toMatch(/^\/research\/datasets\/download/));
  });
});

describe("the import form", () => {
  const pick = (name: string) => {
    const input = screen.getByLabelText("File") as HTMLInputElement;
    const file = new File([new Uint8Array([1, 2, 3])], name, { type: "application/octet-stream" });
    fireEvent.change(input, { target: { files: [file] } });
  };

  it("sends `--source` and `--market` only when filled", async () => {
    open();
    await table();
    press("Import a file");
    let dialog = await screen.findByRole("dialog", { name: "Import a file" });
    pick("My prices.csv");
    expect(within(dialog).getByRole("textbox", { name: "Dataset id" })).toHaveValue("My_prices");
    press("Import", dialog);
    await waitFor(() => expect(pc.calls.some((argv) => argv[1] === "import")).toBe(true));
    const empty = pc.calls.find((argv) => argv[1] === "import")!;
    expect(empty).not.toContain("--source");
    expect(empty).not.toContain("--market");
    expect(empty.slice(0, 8)).toEqual(["data", "import", "-", "--id", "My_prices", "--filename", "My prices.csv", "--base64"]);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    pc.calls = [];
    press("Import a file");
    dialog = await screen.findByRole("dialog", { name: "Import a file" });
    pick("btc.parquet");
    fireEvent.change(within(dialog).getByRole("textbox", { name: "Source" }), { target: { value: " binance " } });
    fireEvent.change(within(dialog).getByRole("textbox", { name: "Market" }), { target: { value: "spot-usdt" } });
    press("Import", dialog);
    await waitFor(() => expect(pc.calls.some((argv) => argv[1] === "import")).toBe(true));
    const filled = pc.calls.find((argv) => argv[1] === "import")!;
    expect(filled).toContain("--source");
    expect(filled[filled.indexOf("--source") + 1]).toBe("binance");
    expect(filled[filled.indexOf("--market") + 1]).toBe("spot-usdt");
  });

  it("validates before it sends: a file, an id, and the source and the market together", async () => {
    open();
    await table();
    press("Import a file");
    const dialog = await screen.findByRole("dialog", { name: "Import a file" });
    press("Import", dialog);
    expect(await within(dialog).findByText("Pick a .parquet or .csv file.")).toBeInTheDocument();
    pick("a.csv");
    fireEvent.change(within(dialog).getByRole("textbox", { name: "Source" }), { target: { value: "binance" } });
    press("Import", dialog);
    expect(await within(dialog).findByText("Give the source and the market together, or leave both empty.")).toBeInTheDocument();
    expect(pc.calls.some((argv) => argv[1] === "import")).toBe(false);
    expect(importErrors({ id: "ok_1", source: "", market: "" }, true)).toEqual({});
    expect(importErrors({ id: "-bad", source: "", market: "" }, true).id).toBeDefined();
    expect(venueOf({ id: "x", source: "binance", market: "" })).toEqual({});
  });

  it("shows the refusal of the command verbatim and keeps the dialog", async () => {
    open();
    await table();
    press("Import a file");
    const dialog = await screen.findByRole("dialog", { name: "Import a file" });
    pick("a.csv");
    pc.fails["data import"] = "'a' already exists as a dataset";
    press("Import", dialog);
    expect(await within(dialog).findByText("'a' already exists as a dataset")).toBeInTheDocument();
  });
});
