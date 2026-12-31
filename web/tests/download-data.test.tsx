import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../src/api/cli";
import { workerOf } from "../src/api/nodes-map";
import type { Job } from "../src/api/jobs";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";
import { apiError } from "../src/design/contract/common";
import type { DatasetRow } from "../src/design/contract/datasets";
import type { JobAsk, PlacementOptions } from "../src/design/contract/workers";
import type { MarketSymbols } from "../src/design/contract/universe";
import { Download } from "../src/pages/Download";
import { DownloadData, type DownloadApi } from "../src/screens/download-data/DownloadData";
import { keepDates } from "../src/screens/download-data/format";
import { canStart, fieldErrors, listArgv, planRange, planSize, scopeOf, type DownloadPlan } from "../src/screens/download-data/listForm";
import { GPU } from "./fixtures/workers";

// The download form of a broker market's dataset (S-14, `?dataset=`): the dataset picked from the address, what its list
// lacks, Missing only, Check with the plan of `data download --check`, Start as a job, the buttons of each outcome, and
// a placement that blocks Start.

vi.setConfig({ testTimeout: 30_000 });

const NOW = "2026-12-10T00:00:00Z";
const FILE = { file: "x.parquet", size_bytes: 1_000, modified: NOW, fingerprint: "vt1:ab", rows: 10, memory_bytes: 1_000, cached: false };
const NOT_HELD = { file: null, size_bytes: null, modified: null, fingerprint: null, rows: null, start: null, end: null, symbols: [], memory_bytes: null, cached: false };

const market = (over: Partial<DatasetRow> & { id: string }): DatasetRow =>
  ({
    valid: true, problems: [], interval: "1d", start: "2024-01-01T00:00:00Z", end: "2024-06-30T00:00:00Z", refreshable: true, live: false,
    kind: "market", source: "binance", market: "spot-usdt", venues: [{ source: "binance", market: "spot-usdt" }], job: null, state: "downloaded",
    error: null, market_id: "binance_spot", broker: "binance", broker_name: "Binance", type: "spot", symbols: ["BTCUSDT", "ETHUSDT"],
    listed: ["BTCUSDT", "ETHUSDT", "SOLUSDT"], ...FILE, ...over,
  }) as DatasetRow;

const SPOT_1D = market({ id: "binance_spot_1d" });
const SPOT_1M = market({ id: "binance_spot_1m", interval: "1m", ...NOT_HELD, state: "not_downloaded" });
const VENUE = { ...market({ id: "majors_60m", interval: "60m" }), kind: "venue", market_id: null } as DatasetRow;

const LIST = { id: "binance_spot", broker: "binance", broker_name: "Binance", type: "spot", currency: "USDT", symbols: [], default_count: 100, added: ["TONUSDT"], removed: [], changed: null, downloaded: { "1d": [], "1m": [] } } as MarketSymbols;

const PLAN: DownloadPlan = {
  dataset_id: "binance_spot_1d", mode: "merge", missing_only: true, interval: "1d",
  held: [{ symbol: "BTCUSDT", start: "2024-01-01T00:00:00Z", end: "2024-06-30T00:00:00Z", rows: 5 }, { symbol: "ETHUSDT", start: "2024-01-01T00:00:00Z", end: "2024-06-30T00:00:00Z", rows: 5 }],
  missing: ["SOLUSDT"], requests: [{ source: "binance", market: "spot-usdt", symbols: ["SOLUSDT"], start: "2023-12-11T00:00:00Z", end: "2026-12-09T00:00:00Z", chunks: 2 }],
  chunks: 2, rows: 1096, warnings: [], refusals: [],
};

interface Fake {
  api: DownloadApi;
  checks: string[][];
  starts: string[][];
  cancels: string[];
  lives: string[];
  end: (state: Job["state"], extra?: Partial<Job>) => void;
}

function fake(rows: DatasetRow[] = [SPOT_1D, SPOT_1M, VENUE], plan: DownloadPlan | Error = PLAN): Fake {
  const done: ((job: Job) => void)[] = [];
  const self: Fake = {
    checks: [],
    starts: [],
    cancels: [],
    lives: [],
    end: (state, extra = {}) => done.splice(0).forEach((hook) => hook({ id: "j_1", kind: "download", label: "x", state, progress: 1, started: NOW, finished: NOW, result: null, error: null, meta: {}, view: {} as Job["view"], ...extra })),
    api: {
      list: async () => rows,
      markets: async () => [LIST],
      check: async (argv) => {
        self.checks.push(argv);
        if (plan instanceof Error) throw plan;
        return plan;
      },
      start: (argv, _id, onDone) => {
        self.starts.push(argv);
        done.push(onDone);
        return `j_test_${self.starts.length}`;
      },
      cancel: (id) => self.cancels.push(id),
      live: (id) => self.lives.push(id),
    },
  };
  return self;
}

function placementOptions(): PlacementOptions {
  const rows = [GPU, { ...GPU, id: "n_gpu0000000002", name: "gpu-two" }].map((node) => workerOf(node, []));
  return {
    main_name: "workstation",
    needs: { kind: "data_download", datasets: [], plugins: [], needs_login: false },
    workers: rows,
    fits: rows.map((one) => ({ worker_id: one.id, checked: true, missing_dataset: null, missing_plugin: null })),
    refused: false,
  };
}

let router: ReturnType<typeof createMemoryRouter>;

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
/** What the page itself reads, for the tests that open it whole. */
const transport: Transport = {
  async run(argv) {
    if (argv[0] === "data" && argv[1] === "list") return ok({ items: [VENUE, SPOT_1D, SPOT_1M] });
    return ok({ items: [] });
  },
  stream() {
    return { cancel() {}, done: new Promise(() => undefined) };
  },
};

type Read = (ask: JobAsk) => Promise<PlacementOptions>;

function Page({ f, read }: { f: Fake; read: Read | undefined }) {
  const navigate = useNavigate();
  const here = new URLSearchParams(useLocation().search);
  // One object for the page's life: a new `api` each render would read the workers again.
  const [wiring] = useState(() => (read ? { api: { options: read }, onOpenJob: () => undefined, copy: () => undefined } : undefined));
  return (
    <DownloadData
      navigate={(to) => navigate(to)}
      api={f.api}
      now={() => NOW}
      dataset={here.get("dataset") ?? ""}
      onDataset={(id) => navigate(`/research/datasets/download?dataset=${id}`, { replace: true })}
      placement={wiring}
    />
  );
}

function Probe() {
  const here = useLocation();
  return (
    <>
      <output data-testid="address">{here.pathname + here.search}</output>
      <Outlet />
    </>
  );
}

function open(address: string, f: Fake = fake(), read?: Read) {
  router = createMemoryRouter(
    [{ element: <Probe />, children: [{ path: "/research/datasets/download", element: <Page f={f} read={read} /> }, { path: "*", element: <p>elsewhere</p> }] }],
    { initialEntries: [address] },
  );
  setTransport(transport);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return f;
}

const address = () => screen.getByTestId("address").textContent;
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

afterEach(() => {
  cleanup();
  setTransport(null);
});

describe("the dataset the form downloads", () => {
  it("picks the dataset of `?dataset=`, says what its list lacks, and offers Missing only", async () => {
    open("/research/datasets/download?dataset=binance_spot_1d");
    expect(await screen.findByText("3 symbols of the list, 1 missing")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Dataset" })).toHaveTextContent("binance_spot_1d");
    expect(screen.getByRole("radio", { name: "Missing only" })).toBeChecked();
    // only a broker market's datasets are offered
    fireEvent.click(screen.getByRole("combobox", { name: "Dataset" }));
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual(["binance_spot_1d", "binance_spot_1m"]);
  });

  it("picks the first dataset when the address names none, and writes it to the address", async () => {
    open("/research/datasets/download");
    expect(await screen.findByText("3 symbols of the list, 1 missing")).toBeInTheDocument();
    await waitFor(() => expect(address()).toBe("/research/datasets/download?dataset=binance_spot_1d"));
  });

  it("downloads all of the list of a dataset not downloaded yet, with no Missing only", async () => {
    open("/research/datasets/download?dataset=binance_spot_1m");
    expect(await screen.findByText("Nothing is downloaded yet: all of the list is downloaded.")).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "Missing only" })).toBeNull();
  });

  it("opens this form on the page's own address, with its title, its subtitle and no form of a venue", async () => {
    setTransport(transport);
    router = createMemoryRouter([{ element: <Probe />, children: [{ path: "/research/datasets/download", element: <Download /> }, { path: "*", element: <p>elsewhere</p> }] }], { initialEntries: ["/research/datasets/download"] });
    render(<RouterProvider router={router} />);
    expect(await screen.findByRole("button", { name: "Check" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Download data" })).toBeInTheDocument();
    expect(screen.getByText("Download the symbols of a list into a dataset. The download runs as a job.")).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "Symbols of a venue" })).toBeNull();
    await waitFor(() => expect(address()).toBe("/research/datasets/download?dataset=binance_spot_1d"));
    press("Datasets");
    await waitFor(() => expect(address()).toBe("/research/datasets"));
  });

  it("says which plugin the dataset comes from, and its symbol list", async () => {
    open("/research/datasets/download?dataset=binance_spot_1d");
    expect(await screen.findByText("No plugin adds this dataset. Its bars come from a data source plugin.")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Symbol list: Top 100, 1 added" }));
    await waitFor(() => expect(address()).toBe("/research/datasets/lists/binance_spot"));
    cleanup();
    open("/research/datasets/download?dataset=binance_spot_1d", fake([{ ...SPOT_1D, plugin: "acme/vn-stock" } as DatasetRow]));
    expect(await screen.findByText("From plugin acme/vn-stock")).toBeInTheDocument();
  });

  it.each([
    ["official by the server", { plugin: "equitysi/vn30-1d", tier: "official" }, "From plugin vn30-1d", "Official - EquitySI"],
    ["official by its id, from an older server", { plugin: "equitysi/vn30-1d" }, "From plugin vn30-1d", "Official - EquitySI"],
    ["community by the server, whatever its id", { plugin: "equitysi/vn30-1d", tier: "community" }, "From plugin equitysi/vn30-1d", "Community"],
    ["community by its id, from an older server", { plugin: "kimnt93/vn30", tier: null }, "From plugin kimnt93/vn30", "Community"],
  ])("names its plugin with the mark: %s", async (_case, from, words, mark) => {
    open("/research/datasets/download?dataset=binance_spot_1d", fake([{ ...SPOT_1D, ...from } as DatasetRow]));
    expect(await screen.findByText(words)).toBeInTheDocument();
    expect(screen.getByText(mark)).toBeInTheDocument();
    expect(document.querySelectorAll("[data-tier]")).toHaveLength(1);
  });

  it("says when no dataset has a symbol list", async () => {
    open("/research/datasets/download", fake([VENUE]));
    expect(await screen.findByText("No dataset with a symbol list is known here. Install a dataset plugin to add one.")).toBeInTheDocument();
  });
});

describe("Check, then Start", () => {
  it("keeps Start off until Check says what the download would do, from `data download --check`", async () => {
    const f = open("/research/datasets/download?dataset=binance_spot_1d");
    await screen.findByText("3 symbols of the list, 1 missing");
    expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
    press("Check");
    expect(await screen.findByText("1 symbol, the missing ones")).toBeInTheDocument();
    // 100 bytes a row of the file it holds, for the rows of the plan
    expect(screen.getByText("At most 1,096 rows, about 110 kB")).toBeInTheDocument();
    expect(screen.getByText(keepDates("2023-12-11 to 2026-12-09"))).toBeInTheDocument();
    expect(screen.getByText("2 requests")).toBeInTheDocument();
    expect(f.checks).toEqual([["data", "download", "--id", "binance_spot_1d", "--start", "2023-12-11", "--missing-only", "--check"]]);
    expect(screen.getByRole("button", { name: "Start" })).toBeEnabled();
    // a change to the form needs a new Check
    fireEvent.click(screen.getByRole("radio", { name: "All of the list" }));
    expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
  });

  it("says a refusal of the plan and keeps Start off", async () => {
    open("/research/datasets/download?dataset=binance_spot_1d", fake(undefined, { ...PLAN, refusals: [{ field: "start", message: "start is after end." }] }));
    await screen.findByText("3 symbols of the list, 1 missing");
    press("Check");
    expect(await screen.findByText("The download would be refused")).toBeInTheDocument();
    expect(screen.getAllByText("start is after end.").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
  });

  it("says why the check did not run", async () => {
    open("/research/datasets/download?dataset=binance_spot_1d", fake(undefined, new ApiError("DATA_ERROR", "the PC says no")));
    await screen.findByText("3 symbols of the list, 1 missing");
    press("Check");
    expect(await screen.findByText("The check did not run")).toBeInTheDocument();
    expect(screen.getByText("the PC says no")).toBeInTheDocument();
  });

  it("starts `data download --id ID --start DAY --missing-only` as a job, and says what to do once it succeeded", async () => {
    const f = open("/research/datasets/download?dataset=binance_spot_1d");
    await screen.findByText("3 symbols of the list, 1 missing");
    fireEvent.change(screen.getByRole("textbox", { name: "From" }), { target: { value: "2025-01-01" } });
    fireEvent.click(screen.getByRole("checkbox", { name: /Keep it live/ }));
    press("Check");
    await screen.findByText("1 symbol, the missing ones");
    press("Start");
    expect(f.starts).toEqual([["data", "download", "--id", "binance_spot_1d", "--start", "2025-01-01", "--missing-only"]]);
    expect(await screen.findByText("Download job")).toBeInTheDocument();
    expect(screen.getByText("Missing only")).toBeInTheDocument();
    f.end("succeeded");
    expect(f.lives).toEqual(["binance_spot_1d"]);
  });
});

describe("the job", () => {
  const ended = async (state: "running" | "succeeded" | "failed" | "cancelled") => {
    const f = fake();
    const jobs = await import("../src/api/jobs");
    const view = { state, percent: state === "succeeded" ? 100 : 40, phase: "", label: "", info: {}, log: [], result: { rows: 300, symbols: ["SOLUSDT"], start: "2023-12-11", end: "2026-12-09", skipped: [] }, error: state === "failed" ? { kind: "x", message: "binance answered 418" } : null };
    vi.spyOn(jobs, "useJob").mockReturnValue({ id: "j_test_1", kind: "download", label: "x", state, progress: 1, started: NOW, finished: NOW, result: null, error: null, meta: {}, view } as Job);
    open("/research/datasets/download?dataset=binance_spot_1d", f);
    await screen.findByText("3 symbols of the list, 1 missing");
    press("Check");
    await screen.findByText("1 symbol, the missing ones");
    press("Start");
    return f;
  };

  afterEach(() => vi.restoreAllMocks());

  it("says when a running download started, and keeps Cancel busy once pressed", async () => {
    const f = await ended("running");
    const label = await screen.findByText("Started", { selector: "dt, dt *" });
    expect(label.closest("dt")?.nextElementSibling?.textContent).toMatch(/ago|now|\d/);
    const cancel = screen.getByRole("button", { name: "Cancel download" });
    fireEvent.click(cancel);
    expect(f.cancels).toEqual(["j_test_1"]);
    await waitFor(() => expect(screen.getByRole("button", { name: "Cancel download" })).toHaveAttribute("aria-busy", "true"));
  });

  it("a succeeded download opens the dataset, or goes back to the form", async () => {
    await ended("succeeded");
    expect(await screen.findByText("binance_spot_1d is ready")).toBeInTheDocument();
    expect(screen.getByText(keepDates("300 rows of 1 symbol, 2023-12-11 to 2026-12-09."))).toBeInTheDocument();
    press("Download more");
    expect(await screen.findByRole("button", { name: "Check" })).toBeInTheDocument();
    vi.restoreAllMocks();
  });

  it("Open dataset goes to its page", async () => {
    await ended("succeeded");
    press("Open dataset");
    await waitFor(() => expect(router.state.location.pathname).toBe("/research/datasets/binance_spot_1d"));
  });

  it("a failed download says why, and Try again sends what was asked again", async () => {
    const f = await ended("failed");
    expect(await screen.findByText("The download failed")).toBeInTheDocument();
    expect(screen.getByText("binance answered 418")).toBeInTheDocument();
    expect(screen.getByText("binance_spot_1d is as it was: nothing was written.")).toBeInTheDocument();
    press("Try again");
    expect(f.starts).toHaveLength(2);
    expect(f.starts[1]).toEqual(f.starts[0]);
  });

  it("a cancelled download offers Start again and Change the form", async () => {
    await ended("cancelled");
    expect(await screen.findByText("The download was cancelled")).toBeInTheDocument();
    press("Change the form");
    expect(await screen.findByRole("button", { name: "Check" })).toBeInTheDocument();
  });
});

describe("the placement blocks Start", () => {
  it("keeps Start off and says why while Run on waits for a choice", async () => {
    open("/research/datasets/download?dataset=binance_spot_1d", fake(), async () => placementOptions());
    await screen.findByText("3 symbols of the list, 1 missing");
    press("Check");
    await screen.findByText("1 symbol, the missing ones");
    expect(await screen.findByText("Choose a worker under Run on first.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
  });

  it("asks for a download of the dataset the form writes; one that does not travel runs here with no --on", async () => {
    const read = vi.fn(async (_ask: JobAsk): Promise<PlacementOptions> => Promise.reject(apiError("CONFIG_ERROR", "a broker market downloads on the main.")));
    const f = open("/research/datasets/download?dataset=binance_spot_1d", fake(), read);
    expect(await screen.findByText(/^The workers could not be read: a broker market downloads on the main\. It runs on this main\.$/)).toBeInTheDocument();
    expect(read.mock.calls.map(([ask]) => ask)).toEqual([{ kind: "download", alpha: null, dataset: "binance_spot_1d" }]);
    press("Check");
    await screen.findByText("1 symbol, the missing ones");
    press("Start");
    expect(f.starts).toHaveLength(1);
    expect(f.starts[0]).not.toContain("--on");
  });

  it("a download that needs a login stays on this main: the line, and no control", async () => {
    const needs = { kind: "data_download" as const, datasets: [], plugins: [], needs_login: true };
    open("/research/datasets/download?dataset=binance_spot_1d", fake(), async () => ({ ...placementOptions(), needs, workers: [], fits: [] }));
    expect(await screen.findByText(/^Stays on this main: this download needs your broker login\./)).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: /Run on/ })).toBeNull();
  });

  it("as pure functions", () => {
    const form = { draft: { dataset: "binance_spot_1d", scope: null, start: "", end: "", live: false }, check: { status: "ok" as const, plan: PLAN } };
    expect(canStart(form, null)).toBe(true);
    expect(canStart(form, "Choose a worker under Run on first.")).toBe(false);
    expect(scopeOf(form.draft, SPOT_1D)).toBe("missing");
    expect(scopeOf({ ...form.draft, scope: "all" }, SPOT_1D)).toBe("all");
    expect(listArgv({ ...form.draft, end: "2025-01-01" }, SPOT_1M, NOW, { on: ["--on", "auto"] })).toEqual(["data", "download", "--id", "binance_spot_1m", "--start", "2026-12-03", "--end", "2025-01-01", "--on", "auto"]);
    expect(fieldErrors({ ...form, draft: { ...form.draft, start: "2025-02-01", end: "2025-01-01" } }, NOW)).toEqual({ end: "To is before From." });
    expect(fieldErrors({ ...form, draft: { ...form.draft, start: "soon" } }, NOW)).toEqual({ start: "Write the day as YYYY-MM-DD." });
    expect(planRange(PLAN)).toEqual({ start: "2023-12-11T00:00:00Z", end: "2026-12-09T00:00:00Z" });
    expect(planRange({ requests: [] })).toBeNull();
    expect(planSize(PLAN, SPOT_1M)).toBeNull();
    expect(keepDates("2026-12-05")).not.toContain("-");
  });
});
