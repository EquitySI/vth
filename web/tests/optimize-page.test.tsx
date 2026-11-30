import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setTransport, type Transport } from "../src/api/transport";
import { I18nProvider, LOCALE_KEY } from "../src/lib/i18n";
import { Optimize } from "../src/pages/Optimize";

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

// The metric keys of Spec 10 section 5, in the order of its table.
const SPEC_10_METRICS = [
  "total_return", "cagr", "annual_volatility", "sharpe_ratio", "sortino_ratio", "max_drawdown",
  "max_drawdown_days", "calmar_ratio", "var_95", "trades", "round_trips", "win_rate",
  "profit_factor", "avg_win_loss_ratio", "turnover", "avg_gross_exposure", "avg_net_exposure",
  "fees_paid", "fee_rate",
];

const ok = (data: unknown) => ({ ok: true, schema: "vt.ok.v1", data });
const ALPHA = { name: "ema_cross", error: null, params: [{ name: "fast", type: "int", default: 8, choices: null }] };
const DATASET = { id: "btc_1d" };
const PROFILE = { id: "binance_spot", valid: true };

let previews: string[][] = [];
let started: string[][] = [];
let previewStdin: (string | undefined)[] = [];
let startedStdin: (string | undefined)[] = [];

const transport: Transport = {
  async run(argv, stdin) {
    const [a, b] = argv;
    if (a === "alphas" && b === "list") return ok({ items: [ALPHA] });
    if (a === "data" && b === "list") return ok({ items: [DATASET] });
    if (a === "profiles" && b === "list") return ok({ items: [PROFILE] });
    if (a === "optimize") {
      previews.push(argv);
      previewStdin.push(stdin);
      return ok({ alpha: "ema_cross", combinations: 2, problem: null, sample: [] });
    }
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream(argv, _onEvent, stdin) {
    started.push(argv);
    startedStdin.push(stdin);
    return { cancel() {}, done: new Promise(() => {}) };
  },
};

const BASE = [
  "optimize", "--alpha", "ema_cross", "--dataset", "btc_1d", "--profile", "binance_spot",
  "--grid", "fast=[8,10]", "--objective", "sharpe_ratio",
];
const SPLIT = ["--test-frac", "0.3"];

function renderPage() {
  localStorage.setItem(LOCALE_KEY, "en");
  return render(
    <I18nProvider>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter><Optimize /></MemoryRouter>
      </QueryClientProvider>
    </I18nProvider>,
  );
}

// The control after a field's label text (Field wraps both in one label element).
const control = (label: string) => screen.getByText(label, { selector: "span" }).nextElementSibling;
const field = (label: string) => control(label) as HTMLInputElement;
const lastPreview = () => previews[previews.length - 1];
const loadFile = (file: File) => fireEvent.change(field("Experiment file"), { target: { files: [file] } });

async function fillGrid() {
  const grid = await screen.findByPlaceholderText(/8\.\.16:2/);
  fireEvent.change(grid, { target: { value: "[8,10]" } });
  await screen.findByText("2 combinations");
}

async function run() {
  await fillGrid();
  fireEvent.click(screen.getByRole("button", { name: /Run optimization/ }));
  await waitFor(() => expect(started).toHaveLength(1));
  return started[0];
}

beforeEach(() => {
  localStorage.clear();
  previews = [];
  started = [];
  previewStdin = [];
  startedStdin = [];
  setTransport(transport);
});

afterEach(() => {
  setTransport(null);
});

describe("Optimize page", () => {
  it("shows and sends a minimum of 10 trades and no top-k flag by default", async () => {
    renderPage();
    expect(field("Min trades").value).toBe("10");
    expect(field("Top-k artifacts").value).toBe("");
    const argv = await run();
    const expected = [...BASE, "--min-trades", "10", ...SPLIT];
    expect(lastPreview()).toEqual([...expected, "--preview"]);
    expect(argv).toEqual(expected);
  });

  it("offers every Spec 10 section 5 metric as objective and sends the one picked", async () => {
    renderPage();
    const select = control("Objective") as HTMLSelectElement;
    const options = within(select).getAllByRole("option").map((o) => (o as HTMLOptionElement).value);
    expect(options).toEqual(SPEC_10_METRICS);
    expect(select.value).toBe("sharpe_ratio");
    fireEvent.change(select, { target: { value: "max_drawdown" } });
    const argv = await run();
    expect(argv).toEqual([
      ...BASE.slice(0, -1), "max_drawdown", "--min-trades", "10", ...SPLIT,
    ]);
  });

  it("sends the top-k artifacts count when filled", async () => {
    renderPage();
    fireEvent.change(field("Top-k artifacts"), { target: { value: "3" } });
    const argv = await run();
    const expected = [...BASE, "--min-trades", "10", ...SPLIT, "--top-k-artifacts", "3"];
    expect(lastPreview()).toEqual([...expected, "--preview"]);
    expect(argv).toEqual(expected);
  });

  it("sends a top-k artifacts count of 0, which stores none", async () => {
    renderPage();
    fireEvent.change(field("Top-k artifacts"), { target: { value: "0" } });
    const argv = await run();
    expect(argv).toEqual([...BASE, "--min-trades", "10", ...SPLIT, "--top-k-artifacts", "0"]);
  });

  it("sends the walk-forward options instead of the test fraction", async () => {
    renderPage();
    expect(screen.queryByText("Window bars")).toBeNull();
    fireEvent.change(control("Validation") as HTMLSelectElement, { target: { value: "walk" } });
    expect(screen.queryByText("Test fraction")).toBeNull();
    fireEvent.change(control("Walk-forward window") as HTMLSelectElement, { target: { value: "expanding" } });
    fireEvent.change(field("Window bars"), { target: { value: "300" } });
    fireEvent.change(field("Embargo bars"), { target: { value: "5" } });
    const argv = await run();
    const expected = [
      ...BASE, "--min-trades", "10",
      "--walk-forward", "expanding", "--window-bars", "300", "--step-bars", "100", "--embargo-bars", "5",
    ];
    expect(lastPreview()).toEqual([...expected, "--preview"]);
    expect(argv).toEqual(expected);
  });

  it("refuses to run a walk-forward window under 10 bars", async () => {
    renderPage();
    fireEvent.change(control("Validation") as HTMLSelectElement, { target: { value: "walk" } });
    fireEvent.change(field("Step bars"), { target: { value: "5" } });
    await fillGrid();
    expect(screen.getByText(/step_bars/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Run optimization/ })).toBeDisabled();
  });

  it("drops the top-k flag again when the field is cleared", async () => {
    renderPage();
    fireEvent.change(field("Top-k artifacts"), { target: { value: "3" } });
    fireEvent.change(field("Top-k artifacts"), { target: { value: "" } });
    const argv = await run();
    expect(argv).toEqual([...BASE, "--min-trades", "10", ...SPLIT]);
  });

  it("sends the test start date instead of the fraction", async () => {
    renderPage();
    fireEvent.change(control("Split") as HTMLSelectElement, { target: { value: "date" } });
    expect(screen.queryByText("Test fraction")).toBeNull();
    fireEvent.change(field("Test start (UTC)"), { target: { value: "2024-03-01" } });
    const argv = await run();
    const expected = [...BASE, "--min-trades", "10", "--test-start", "2024-03-01"];
    expect(lastPreview()).toEqual([...expected, "--preview"]);
    expect(argv).toEqual(expected);
  });

  it("disables Run while the split date is empty", async () => {
    renderPage();
    fireEvent.change(control("Split") as HTMLSelectElement, { target: { value: "date" } });
    await fillGrid();
    expect(screen.getByText("Pick the date the test period starts.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Run optimization/ })).toBeDisabled();
  });

  it("sends --no-split and shows the in-sample only label when the split is off", async () => {
    renderPage();
    fireEvent.change(control("Split") as HTMLSelectElement, { target: { value: "off" } });
    expect(screen.getByText("in-sample only", { selector: "span" })).toBeInTheDocument();
    const argv = await run();
    expect(argv).toEqual([...BASE, "--min-trades", "10", "--no-split"]);
  });

  it("sends the jobs count when filled and nothing when empty", async () => {
    renderPage();
    expect(field("Jobs").value).toBe("");
    fireEvent.change(field("Jobs"), { target: { value: "4" } });
    const argv = await run();
    const expected = [...BASE, "--min-trades", "10", ...SPLIT, "--jobs", "4"];
    expect(lastPreview()).toEqual([...expected, "--preview"]);
    expect(argv).toEqual(expected);
  });

  it("sends no jobs flag when the field is empty", async () => {
    renderPage();
    fireEvent.change(field("Jobs"), { target: { value: "4" } });
    fireEvent.change(field("Jobs"), { target: { value: "" } });
    const argv = await run();
    expect(argv).toEqual([...BASE, "--min-trades", "10", ...SPLIT]);
  });

  it.each(["0", "1.5"])("disables Run for %s jobs", async (value) => {
    renderPage();
    fireEvent.change(field("Jobs"), { target: { value } });
    await fillGrid();
    expect(screen.getByRole("button", { name: /Run optimization/ })).toBeDisabled();
  });

  it("sends a loaded experiment file as text on standard input", async () => {
    renderPage();
    await fillGrid();
    const text = "alpha: ema_cross\ngrid:\n  fast: [8, 10]\n";
    loadFile(new File([text], "sweep.yaml"));
    await waitFor(() => expect(lastPreview()).toEqual(["optimize", "--experiment", "-", "--preview"]));
    expect(previewStdin[previewStdin.length - 1]).toBe(text);
    expect(screen.getByText("sweep.yaml", { selector: "span" })).toBeInTheDocument();
    expect(screen.getByText(/used as written/)).toBeInTheDocument();
    expect(control("Objective")).toBeDisabled();
    expect(field("Jobs")).toBeDisabled();
    expect(control("Split")).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: /Run optimization/ }));
    await waitFor(() => expect(started).toHaveLength(1));
    expect(started[0]).toEqual(["optimize", "--experiment", "-"]);
    expect(startedStdin[0]).toBe(text);
  });

  it("returns to the form flags with no stdin when the file is cleared", async () => {
    renderPage();
    await fillGrid();
    loadFile(new File(["alpha: ema_cross\n"], "sweep.yaml"));
    await waitFor(() => expect(lastPreview()).toEqual(["optimize", "--experiment", "-", "--preview"]));
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(control("Objective")).not.toBeDisabled();
    await waitFor(() => expect(lastPreview()).toEqual([...BASE, "--min-trades", "10", ...SPLIT, "--preview"]));
    expect(previewStdin[previewStdin.length - 1]).toBeUndefined();
    fireEvent.click(screen.getByRole("button", { name: /Run optimization/ }));
    await waitFor(() => expect(started).toHaveLength(1));
    expect(started[0]).toEqual([...BASE, "--min-trades", "10", ...SPLIT]);
    expect(startedStdin[0]).toBeUndefined();
  });

  it("refuses an experiment file over 64 KiB without a call", async () => {
    renderPage();
    await screen.findByPlaceholderText(/8\.\.16:2/);
    loadFile(new File(["#".repeat(65_537)], "big.yaml"));
    expect(await screen.findByText(/big\.yaml is larger than 64 KiB/)).toBeInTheDocument();
    expect(previews).toEqual([]);
    expect(started).toEqual([]);
    expect(control("Objective")).not.toBeDisabled();
  });

  it("sends no test start under walk-forward", async () => {
    renderPage();
    fireEvent.change(control("Split") as HTMLSelectElement, { target: { value: "date" } });
    fireEvent.change(field("Test start (UTC)"), { target: { value: "2024-03-01" } });
    fireEvent.change(control("Validation") as HTMLSelectElement, { target: { value: "walk" } });
    expect(screen.queryByText("Split")).toBeNull();
    const argv = await run();
    expect(argv).not.toContain("--test-start");
    expect(argv).toContain("--walk-forward");
  });
});
