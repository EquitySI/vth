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

const transport: Transport = {
  async run(argv) {
    const [a, b] = argv;
    if (a === "alphas" && b === "list") return ok({ items: [ALPHA] });
    if (a === "data" && b === "list") return ok({ items: [DATASET] });
    if (a === "profiles" && b === "list") return ok({ items: [PROFILE] });
    if (a === "optimize") {
      previews.push(argv);
      return ok({ alpha: "ema_cross", combinations: 2, problem: null, sample: [] });
    }
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream(argv) {
    started.push(argv);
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
});
