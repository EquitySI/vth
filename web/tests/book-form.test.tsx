import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import type { BookConfig } from "../src/design/contract/overview";
import { UpdatingMark } from "../src/design/primitives";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { runsRoutes } from "../src/routes/runs";
import { MAX_LEGS, blankForm, bookReducer, canCheck, canStart, configOf, describeField, formOf, initialModel, localProblems, placedFields, problemsByField, serialize, weightTotal, type BookModel } from "../src/screens/book-form/book";
import { alphaChoice, checkOf, datasetChoice, profileChoice } from "../src/screens/book-form/client";

// The book backtest form (S-36, Spec 16 section 18.33) on a fake PC: the pickers from `profiles list`, `data list` and
// `alphas library`, Check as `backtest --book-json JSON --validate`, Start as one job that opens the new run, the hedge
// leg, the problems under their fields and the loading parts of D-135.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const profileRow = (id: string, kind: string, currency: string, over: Record<string, unknown> = {}) => ({
  id,
  builtin: false,
  file: `profiles/${id}.yaml`,
  profile: { currency },
  valid: true,
  problems: [],
  kind,
  profile_hash: "0123456789abcdef",
  settlement_days: kind === "stock" ? 2 : null,
  ...over,
});

const datasetRow = (id: string, symbols: string[], over: Record<string, unknown> = {}) => ({
  id,
  file: `data/${id}.parquet`,
  symbols,
  interval: "1d",
  start: "2023-01-03T00:00:00Z",
  end: "2025-12-31T00:00:00Z",
  valid: true,
  problems: [],
  ...over,
});

const libraryRow = (name: string, params: { name: string; type: string; default: unknown }[] = [], over: Record<string, unknown> = {}) => ({
  name,
  error: null,
  params: params.map((param) => ({ ...param, choices: null })),
  ...over,
});

interface Pc {
  profiles: unknown[];
  datasets: unknown[];
  alphas: unknown[];
  /** The answer of `--validate`. */
  check: (book: Record<string, unknown>) => Envelope;
  calls: string[][];
  /** `stream` calls: one for each job. */
  jobs: string[][];
  /** The reads held back until the test lets them go. */
  gate: Promise<void> | null;
  job: Envelope;
  fails: Record<string, Envelope>;
}

let pc: Pc;
const key = (argv: string[]) => argv.slice(0, 2).join(" ");

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    const failed = pc.fails[key(argv)];
    if (failed) {
      return failed;
    }
    if (key(argv) === "profiles list") {
      if (pc.gate) {
        await pc.gate;
      }
      return ok({ items: pc.profiles });
    }
    if (key(argv) === "data list") {
      return ok({ items: pc.datasets });
    }
    if (key(argv) === "alphas library") {
      return ok({ items: pc.alphas });
    }
    if (argv[0] === "backtest" && argv.includes("--validate")) {
      return pc.check(JSON.parse(argv[2] ?? "{}") as Record<string, unknown>);
    }
    return fail("offline", "not served");
  },
  stream(argv) {
    pc.jobs.push(argv);
    return { cancel() {}, done: Promise.resolve(pc.job) };
  },
};

const PASS = ok({ ok: true, problems: [] });

function fakePc(over: Partial<Pc> = {}): Pc {
  return {
    profiles: [profileRow("vn_stock", "stock", "VND"), profileRow("vn_future", "future", "VND"), profileRow("binance_spot", "spot", "USDT"), profileRow("broken", "spot", "VND", { valid: false })],
    datasets: [datasetRow("vn30_1d", ["AAA", "BBB", "VN30F1M"]), datasetRow("vn30f_1d", ["VN30F1M"])],
    alphas: [libraryRow("vn_momentum", [{ name: "lookback", type: "int", default: 20 }]), libraryRow("vn_value", [], { name: "vn_value" })],
    check: () => PASS,
    calls: [],
    jobs: [],
    gate: null,
    job: ok({ run_id: "r_book0001" }),
    fails: {},
    ...over,
  };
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

function open(over: Partial<Pc> = {}, address = "/research/runs/book") {
  pc = fakePc(over);
  setTransport(transport);
  const router = createMemoryRouter([{ element: <Probe />, children: [...runsRoutes, { path: "*", element: <p>another page</p> }] }], { initialEntries: [address] });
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

const address = () => screen.getByTestId("address").textContent;
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const bookCalls = () => pc.calls.filter((argv) => argv[0] === "backtest");
const sentBook = (): Record<string, any> => JSON.parse(bookCalls().at(-1)?.[2] ?? "{}");

/** Picks an option of the `index`-th control of that name. */
async function pick(name: string | RegExp, option: string | RegExp, index = 0) {
  fireEvent.click(screen.getAllByRole("combobox", { name })[index] as HTMLElement);
  fireEvent.click(await screen.findByRole("option", { name: option }));
}

const type = (label: string | RegExp, value: string, index = 0) => fireEvent.change(screen.getAllByLabelText(label)[index] as HTMLElement, { target: { value } });

async function ready() {
  await screen.findByRole("heading", { level: 1, name: "New book backtest" });
  await screen.findByLabelText("Name");
}

/** The first leg: a stock profile, a dataset and an alpha; the book: a name and its cash. */
async function fillFirstLeg() {
  type("Name", "vn_hedged");
  type("Initial cash", "1,000,000,000");
  type("Start", "2024-01-02");
  type("End", "2025-12-31");
  await pick(/^Profile/, /^vn_stock/);
  await pick(/^Dataset/, /^vn30_1d/);
  await pick(/^Alpha/, "vn_momentum");
}

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.restoreAllMocks();
});

describe("loading the pickers", () => {
  it("draws the loading parts with their names on the first read, then the form", async () => {
    let release = (): void => undefined;
    open({ gate: new Promise<void>((resolve) => (release = resolve)) });
    expect(await screen.findByRole("status", { name: "Loading the profiles, datasets and alphas" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the leg" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the limits" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the check" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Name")).toBeNull();
    release();
    await ready();
    expect(screen.queryByRole("status", { name: "Loading the leg" })).toBeNull();
  });

  it("reads the profiles, the datasets and the alphas of the PC and nothing else", async () => {
    open();
    await ready();
    expect(pc.calls.map((argv) => argv.join(" ")).sort()).toEqual(["alphas library", "data list", "profiles list"]);
  });

  it("says why the pickers did not load and reads them again on Try again", async () => {
    open({ fails: { "profiles list": fail("STORE_ERROR", "the profiles folder cannot be read") } });
    expect(await screen.findByText("The profiles, datasets and alphas did not load")).toBeInTheDocument();
    expect(screen.getByText(/the profiles folder cannot be read/)).toBeInTheDocument();
    pc.fails = {};
    fireEvent.click(button(/Try again/));
    await ready();
    expect(pc.calls.filter((argv) => key(argv) === "profiles list")).toHaveLength(2);
  });

  it("keeps the form and says Updating when the window comes back, then reads the new dataset", async () => {
    open();
    await ready();
    type("Name", "my_book");
    let release = (): void => undefined;
    pc.gate = new Promise<void>((resolve) => (release = resolve));
    pc.datasets = [...pc.datasets, datasetRow("fresh_1d", ["ZZZ"])];
    const visible = vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    act(() => void document.dispatchEvent(new Event("visibilitychange")));
    expect((await screen.findAllByText("Updating", {}, { timeout: 2000 })).length).toBeGreaterThan(0);
    expect(screen.getByLabelText("Name")).toHaveValue("my_book");
    expect(screen.queryByRole("status", { name: "Loading the leg" })).toBeNull();
    await act(async () => release());
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
    fireEvent.click(screen.getAllByRole("combobox", { name: /^Dataset/ })[0] as HTMLElement);
    expect(await screen.findByRole("option", { name: /^fresh_1d/ })).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveValue("my_book");
    visible.mockRestore();
  });

  it("says Download data first, with a link to the download form, when there is no dataset", async () => {
    open({ datasets: [] });
    await ready();
    expect(screen.getByText("Download data first")).toBeInTheDocument();
    expect(button("Check")).toBeDisabled();
    fireEvent.click(button("Download data"));
    await waitFor(() => expect(address()).toBe("/research/datasets/download"));
  });

  it("lists each profile with its kind and currency, leaves out a profile that does not load and a dataset that is not valid", async () => {
    open({ datasets: [datasetRow("vn30_1d", ["AAA"]), datasetRow("torn", ["AAA"], { valid: false })] });
    await ready();
    fireEvent.click(screen.getAllByRole("combobox", { name: /^Profile/ })[0] as HTMLElement);
    expect(await screen.findByRole("option", { name: /vn_stock.*stock, VND/ })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /vn_future.*future, VND/ })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /binance_spot.*spot, USDT/ })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /broken.*has problems/ })).toHaveAttribute("aria-disabled", "true");
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    fireEvent.click(screen.getAllByRole("combobox", { name: /^Dataset/ })[0] as HTMLElement);
    expect(await screen.findByRole("option", { name: /^vn30_1d/ })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /^torn/ })).toBeNull();
  });

  it("puts the profile of the address on the first leg, with its currency", async () => {
    open({}, "/research/runs/book?profile=binance_spot");
    await ready();
    await waitFor(() => expect(screen.getAllByRole("combobox", { name: /^Profile/ })[0]).toHaveTextContent("binance_spot"));
    expect(screen.getByRole("combobox", { name: /^Currency/ })).toHaveTextContent("USDT");
  });
});

describe("Check", () => {
  it("sends the book with --validate, shows that it is working and keeps Start off until it passes, then Start is on", async () => {
    let answer = (): void => undefined;
    open({
      check: () => PASS,
    });
    const slow = transport.run;
    vi.spyOn(transport, "run").mockImplementation(async (argv, stdin) => {
      if (argv.includes("--validate")) {
        await new Promise<void>((resolve) => (answer = resolve));
      }
      return slow.call(transport, argv, stdin);
    });
    await ready();
    expect(button("Check")).toBeDisabled();
    await fillFirstLeg();
    expect(button("Start")).toBeDisabled();
    expect(screen.getByText("Not checked yet")).toBeInTheDocument();
    const check = button("Check");
    expect(check).toBeEnabled();
    fireEvent.click(check);
    expect(await screen.findByRole("status", { name: "Checking the book" })).toBeInTheDocument();
    // The button keeps its place and takes no second press while the check is out.
    fireEvent.click(button("Check"));
    expect(button("Start")).toBeDisabled();
    await act(async () => answer());
    expect(await screen.findByText("Check passed")).toBeInTheDocument();
    expect(button("Start")).toBeEnabled();
    expect(bookCalls()).toHaveLength(1);
    const argv = bookCalls()[0] ?? [];
    expect(argv[0]).toBe("backtest");
    expect(argv[1]).toBe("--book-json");
    expect(argv[3]).toBe("--validate");
    expect(argv).toHaveLength(4);
    expect(sentBook()).toEqual({
      name: "vn_hedged",
      currency: "VND",
      initial_cash: 1000000000,
      interval: "1d",
      start: "2024-01-02",
      end: "2025-12-31",
      fill_at: "NEXT_OPEN",
      legs: [{ id: "leg_1", profile: "vn_stock", dataset: "vn30_1d", alpha: "vn_momentum", params: { lookback: 20 }, hedge: null, weight: 1, risk: {} }],
      risk: { max_net_exposure: null, max_gross_leverage: null, max_drawdown_pct: null },
    });
  });

  it("puts each problem under its field, with a summary at the top, and keeps Start off", async () => {
    open({
      check: () =>
        ok({
          ok: false,
          problems: [
            { field: "legs[0].dataset", message: "Dataset 'vn30_1d' covers 2023-01-03 to 2025-12-31, not the whole book period." },
            { field: "start", message: "Start must be before end." },
            { field: "legs[0].weird", message: "A field the form has no control for." },
          ],
        }),
    });
    await ready();
    await fillFirstLeg();
    fireEvent.click(button("Check"));
    expect(await screen.findByText("The check found 3 problems")).toBeInTheDocument();
    // A problem with a control is said under it; one with none is said in full in the summary.
    expect(screen.getAllByText(/Dataset 'vn30_1d' covers 2023-01-03 to 2025-12-31/).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Start must be before end.").length).toBeGreaterThan(0);
    expect(screen.getByText(/Leg leg_1: dataset, Start, Leg leg_1: weird\./)).toBeInTheDocument();
    expect(screen.getByText("Leg leg_1: weird: A field the form has no control for.")).toBeInTheDocument();
    expect(screen.getByText("3 problems found")).toBeInTheDocument();
    expect(screen.getByText(/1 problem listed at the top has no field of its own/)).toBeInTheDocument();
    expect(button("Start")).toBeDisabled();
  });

  it("turns Start off again when a value changes after a check that passed", async () => {
    open();
    await ready();
    await fillFirstLeg();
    fireEvent.click(button("Check"));
    expect(await screen.findByText("Check passed")).toBeInTheDocument();
    expect(button("Start")).toBeEnabled();
    type("Name", "vn_other");
    expect(screen.getByText("Edited since the last check")).toBeInTheDocument();
    expect(button("Start")).toBeDisabled();
    fireEvent.click(button("Check"));
    expect(await screen.findByText("Check passed")).toBeInTheDocument();
    expect(button("Start")).toBeEnabled();
  });

  it("names a value that is not a number under its field without asking the PC", async () => {
    open();
    await ready();
    await fillFirstLeg();
    type("Initial cash", "a lot");
    fireEvent.click(button("Check"));
    expect(await screen.findByText("The check found 1 problem")).toBeInTheDocument();
    expect(screen.getAllByText("Enter the initial cash as a number, like 1000000000.").length).toBeGreaterThan(0);
    expect(bookCalls()).toHaveLength(0);
    expect(button("Start")).toBeDisabled();
  });

  it("says so under the check when the command could not run, and Start stays off", async () => {
    open({ check: () => fail("CONFIG_ERROR", "the book is not a mapping") });
    await ready();
    await fillFirstLeg();
    fireEvent.click(button("Check"));
    expect(await screen.findByText("The check found 1 problem")).toBeInTheDocument();
    expect(screen.getAllByText(/The check could not run\. the book is not a mapping/).length).toBeGreaterThan(0);
    expect(button("Start")).toBeDisabled();
  });
});

describe("Start", () => {
  it("starts one job for the checked book, even on a double press, and opens the new run", async () => {
    open();
    await ready();
    await fillFirstLeg();
    fireEvent.click(button("Check"));
    await screen.findByText("Check passed");
    const start = button("Start");
    fireEvent.click(start);
    fireEvent.click(start);
    fireEvent.click(button("Start"));
    await waitFor(() => expect(address()).toBe("/research/runs/r_book0001"));
    expect(pc.jobs).toHaveLength(1);
    const argv = pc.jobs[0] ?? [];
    expect(argv.slice(0, 2)).toEqual(["backtest", "--book-json"]);
    expect(argv).not.toContain("--validate");
    expect(JSON.parse(argv[2] ?? "{}")).toEqual(sentBook());
  });

  it("says why the book did not start, keeps the form as it was and lets Start be pressed again", async () => {
    open({ job: fail("CONFIG_ERROR", "dataset 'vn30_1d' has no bars on 2024-01-02.") });
    await ready();
    await fillFirstLeg();
    fireEvent.click(button("Check"));
    await screen.findByText("Check passed");
    fireEvent.click(button("Start"));
    expect(await screen.findByText("The book did not start")).toBeInTheDocument();
    expect(screen.getByText(/dataset 'vn30_1d' has no bars on 2024-01-02\. Nothing was started; your book is as you left it\./)).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveValue("vn_hedged");
    expect(address()).toBe("/research/runs/book");
    pc.job = ok({ run_id: "r_book0002" });
    fireEvent.click(button("Start"));
    await waitFor(() => expect(address()).toBe("/research/runs/r_book0002"));
    expect(pc.jobs).toHaveLength(2);
  });
});

describe("the second leg", () => {
  it("adds a leg, splits the weights 80 and 20 and removes it again", async () => {
    open();
    await ready();
    fireEvent.click(button("Add leg"));
    expect(screen.getByText("Leg 2")).toBeInTheDocument();
    expect(screen.getAllByLabelText("Weight").map((input) => (input as HTMLInputElement).value)).toEqual(["80", "20"]);
    expect(screen.getByText("Add up to 100 %")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add leg" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Remove leg/ }));
    expect(screen.queryByText("Leg 2")).toBeNull();
    expect(screen.getAllByLabelText("Weight").map((input) => (input as HTMLInputElement).value)).toEqual(["100"]);
  });

  it("asks a hedge leg for the leg it hedges, the ratio and one symbol, and sends no alpha", async () => {
    open();
    await ready();
    await fillFirstLeg();
    fireEvent.click(button("Add leg"));
    expect(screen.getAllByRole("combobox", { name: /^Alpha/ })).toHaveLength(2);
    fireEvent.click(screen.getByRole("radio", { name: "Hedge" }));
    // The second leg now asks for the hedge; its alpha picker is gone.
    expect(screen.getAllByRole("combobox", { name: /^Alpha/ })).toHaveLength(1);
    expect(screen.getByRole("combobox", { name: /^Hedges leg/ })).toHaveTextContent("leg_1");
    expect(screen.getByLabelText("Ratio")).toHaveValue("1");
    const symbol = screen.getByRole("combobox", { name: /^Symbol/ });
    expect(symbol).toBeDisabled();
    await pick(/^Profile/, /^vn_future/, 1);
    await pick(/^Dataset/, /^vn30f_1d/, 1);
    expect(screen.getByRole("combobox", { name: /^Symbol/ })).toBeEnabled();
    await pick(/^Symbol/, "VN30F1M");
    type("Ratio", "0.9");
    fireEvent.click(button("Check"));
    await screen.findByText("Check passed");
    const [stocks, hedge] = sentBook().legs;
    expect(stocks).toMatchObject({ id: "leg_1", alpha: "vn_momentum", hedge: null, weight: 0.8 });
    expect(hedge).toEqual({ id: "leg_2", profile: "vn_future", dataset: "vn30f_1d", alpha: null, params: {}, hedge: { leg: "leg_1", ratio: 0.9, symbol: "VN30F1M" }, weight: 0.2, risk: {} });
  });

  it("shows a hedge problem under the hedge's own field", async () => {
    open({
      check: () =>
        ok({
          ok: false,
          problems: [
            { field: "legs[1].hedge.symbol", message: "Symbol 'VN30F1M' is not in dataset 'vn30_1d'." },
            { field: "legs[1].currency", message: "Leg 'leg_2' trades in USDT; this book is in VND." },
          ],
        }),
    });
    await ready();
    await fillFirstLeg();
    fireEvent.click(button("Add leg"));
    fireEvent.click(screen.getByRole("radio", { name: "Hedge" }));
    await pick(/^Profile/, /^binance_spot/, 1);
    await pick(/^Dataset/, /^vn30_1d/, 1);
    await pick(/^Symbol/, "VN30F1M");
    fireEvent.click(button("Check"));
    expect(await screen.findByText("The check found 2 problems")).toBeInTheDocument();
    // Each message is said once, under its own field.
    expect(screen.getAllByText("Symbol 'VN30F1M' is not in dataset 'vn30_1d'.")).toHaveLength(1);
    expect(screen.getAllByText("Leg 'leg_2' trades in USDT; this book is in VND.")).toHaveLength(1);
    expect(screen.getByText(/Leg leg_2: symbol, Leg leg_2: profile/)).toBeInTheDocument();
  });

  it("tells when the weights do not add up to 100 %", async () => {
    open();
    await ready();
    fireEvent.click(button("Add leg"));
    type("Weight", "50", 0);
    expect(screen.getByText("Add up to 70 %; they must add up to 100 %")).toBeInTheDocument();
  });
});

describe("the form's state", () => {
  const book: BookConfig = {
    name: "vn_hedged",
    currency: "VND",
    initial_cash: 1000000000,
    interval: "1d",
    start: "2024-01-02",
    end: "2025-12-31",
    fill_at: "NEXT_OPEN" as const,
    legs: [
      { id: "stocks", profile: "vn_stock", dataset: "vn30_1d", alpha: "vn_momentum", params: { lookback: 20 }, hedge: null, weight: 0.8, risk: { max_gross_leverage: 1, max_asset_weight: 0.1 } },
      { id: "hedge", profile: "vn_future", dataset: "vn30f_1d", alpha: null, params: {}, hedge: { leg: "stocks", ratio: 1, symbol: "VN30F1M" }, weight: 0.2, risk: { max_portfolio_dd_pct: 0.3 } },
    ],
    risk: { max_net_exposure: 0.3, max_gross_leverage: 2, max_drawdown_pct: 0.25 },
  };

  it("round-trips a book through the form: percent and grouped cash on screen, fractions to the engine", () => {
    const form = formOf(book);
    expect(form.initialCash).toBe("1,000,000,000");
    expect(form.legs.map((leg) => leg.weight)).toEqual(["80", "20"]);
    expect(form.maxNetExposure).toBe("30");
    expect(form.legs[0]?.maxAssetWeight).toBe("10");
    expect(configOf(form)).toEqual(book);
  });

  it("sends a hedge leg with no alpha and an alpha leg with no hedge, and no asset weight on a hedge", () => {
    const [stocks, hedge] = configOf(formOf(book)).legs;
    expect(stocks?.hedge).toBeNull();
    expect(hedge?.alpha).toBeNull();
    expect(hedge?.risk).not.toHaveProperty("max_asset_weight");
  });

  it("opens a blank book with one leg that takes the whole cash and the currency of the first profile", () => {
    const form = blankForm({ profiles: [{ id: "a", kind: "stock", currency: "VND", valid: true }], datasets: [], alphas: [] });
    expect(form.legs).toHaveLength(1);
    expect(weightTotal(form)).toBe(100);
    expect(form.currency).toBe("VND");
    expect(canCheck(form)).toBe(false);
    expect(MAX_LEGS).toBe(2);
  });

  it("turns Start on only for a check that passed for exactly these values", () => {
    const start: BookModel = initialModel(formOf(book));
    const passed = bookReducer(start, { type: "checked", result: { ok: true, problems: [] }, for: serialize(start.form) });
    expect(canStart(passed)).toBe(true);
    expect(canStart(bookReducer(passed, { type: "book", patch: { name: "other" } }))).toBe(false);
    expect(canStart(bookReducer(passed, { type: "starting" }))).toBe(false);
    const failed = bookReducer(start, { type: "checked", result: { ok: false, problems: [{ field: "name", message: "x" }] }, for: serialize(start.form) });
    expect(canStart(failed)).toBe(false);
  });

  it("makes the check that could not run a problem of the field `check`", () => {
    const next = bookReducer(initialModel(formOf(book)), { type: "checkFailed", message: "The check could not run. offline", for: "x" });
    expect(next.check.result?.problems).toEqual([{ field: "check", message: "The check could not run. offline" }]);
  });

  it("follows a renamed leg in the hedge that names it", () => {
    const next = bookReducer(initialModel(formOf(book)), { type: "leg", index: 0, patch: { id: "shares" } });
    expect(next.form.legs[1]?.hedgeLeg).toBe("shares");
  });

  it("names the field of a problem in words and tells which fields have a control", () => {
    const form = formOf(book);
    expect(describeField("legs[1].hedge.symbol", form)).toBe("Leg hedge: symbol");
    expect(describeField("initial_cash", form)).toBe("Initial cash");
    expect(describeField("legs[1].weird", form)).toBe("Leg hedge: weird");
    expect(placedFields(form).has("legs[1].hedge.symbol")).toBe(true);
    expect(placedFields(form).has("legs[0].hedge.symbol")).toBe(false);
    expect(problemsByField([{ field: "a", message: "one." }, { field: "a", message: "two." }])).toEqual({ a: "one. two." });
    expect(localProblems({ ...form, initialCash: "x", legs: form.legs.slice(0, 1).map((leg) => ({ ...leg, weight: "0" })) }).map((problem) => problem.field)).toEqual(["initial_cash", "legs[0].weight"]);
  });
});

describe("what the pickers read from the commands", () => {
  it("takes a profile's kind (spot when none) and currency, and counts a profile with no currency as not valid", () => {
    expect(profileChoice(profileRow("a", "future", "VND"))).toEqual({ id: "a", kind: "future", currency: "VND", valid: true });
    expect(profileChoice({ ...profileRow("b", "spot", "USDT"), kind: undefined })).toMatchObject({ kind: "spot" });
    expect(profileChoice({ id: "c", valid: true, profile: null })).toMatchObject({ currency: "", valid: false });
    expect(profileChoice(profileRow("d", "spot", "VND", { valid: false })).valid).toBe(false);
  });

  it("takes a dataset's symbol names and the day of its first and last bar", () => {
    expect(datasetChoice(datasetRow("d", ["A", "B"]) as never)).toEqual({ id: "d", symbols: 2, interval: "1d", start: "2023-01-03", end: "2025-12-31", symbol_ids: ["A", "B"] });
  });

  it("takes an alpha's parameters with their defaults as text", () => {
    expect(alphaChoice(libraryRow("a", [{ name: "lookback", type: "int", default: 20 }, { name: "flag", type: "bool", default: false }, { name: "x", type: "weird", default: null }]) as never)).toEqual({
      name: "a",
      params: [
        { name: "lookback", type: "int", default: "20" },
        { name: "flag", type: "bool", default: "false" },
        { name: "x", type: "str", default: "" },
      ],
    });
  });

  it("keeps only ok and the problems of the answer of --validate", () => {
    expect(checkOf({ ok: true, problems: [] })).toEqual({ ok: true, problems: [] });
    expect(checkOf({ ok: true, problems: [{ field: "a", message: "m" }] }).ok).toBe(false);
    expect(checkOf({})).toEqual({ ok: false, problems: [] });
  });

  it("fills a leg's alpha parameters with the defaults and sends them as numbers", async () => {
    open();
    await ready();
    await fillFirstLeg();
    expect(screen.getByLabelText("lookback")).toHaveValue("20");
    type("lookback", "30");
    fireEvent.click(button("Check"));
    await screen.findByText("Check passed");
    expect(sentBook().legs[0].params).toEqual({ lookback: 30 });
  });
});
