import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setTransport, type Transport } from "../src/api/transport";
import { WALK_DEFAULT, walkBody, walkOf, walkProblem } from "../src/components/WalkForward";
import { I18nProvider, LOCALE_KEY } from "../src/lib/i18n";
import { RunDetail } from "../src/pages/RunDetail";

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const charts: unknown[] = [];
vi.mock("../src/components/Chart", () => ({
  Chart: (props: unknown) => {
    charts.push(props);
    return null;
  },
}));

const ok = (data: unknown) => ({ ok: true, schema: "vt.ok.v1", data });

const FOLDS = [
  {
    fold: 1, train_start: "2024-01-01T00:00:00Z", train_end: "2024-01-10T00:00:00Z",
    test_start: "2024-01-12T00:00:00Z", test_end: "2024-01-20T00:00:00Z",
    params: { fast: 5 }, train: 1.25, test: -0.5, error: null,
  },
  {
    fold: 2, train_start: "2024-01-09T00:00:00Z", train_end: "2024-01-18T00:00:00Z",
    test_start: "2024-01-21T00:00:00Z", test_end: "2024-01-29T00:00:00Z",
    params: null, train: null, test: null, error: null,
  },
];
const WALK = {
  mode: "rolling", window_bars: 80, step_bars: 50, embargo_bars: 5, folds: FOLDS,
  stability_score: 0.5, rank_stability: 0.25, oos_total_return: 0.1, oos_max_drawdown: -0.2,
  positive_test_folds: 0,
};
const RUN = {
  id: "o_12345678", kind: "optimization", alpha: "ema_cross", dataset: "btc_1d", profile: "binance_spot",
  state: "succeeded", created: "2024-02-01T00:00:00Z", duration_ms: 10, error: null,
  request: { alpha: "ema_cross" }, metrics: { objective: "sharpe_ratio", walk_forward: WALK },
  diagnostics: {}, events: [],
};

const transport: Transport = {
  async run(argv) {
    const [a, b] = argv;
    if (a === "runs" && b === "show") return ok({ run: RUN });
    if (a === "runs" && b === "series" && argv.includes("equity")) {
      return ok({ datetime: ["2024-01-12T00:00:00Z", "2024-01-29T00:00:00Z"], equity: [10000, 11000], drawdown: [0, 0], gross_exposure: [1, 1] });
    }
    if (a === "runs" && b === "series") return ok({ total: 0, page: 1, page_size: 25, columns: [], rows: [] });
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream() {
    return { cancel() {}, done: new Promise(() => {}) };
  },
};

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem(LOCALE_KEY, "en");
  charts.length = 0;
  setTransport(transport);
});

afterEach(() => {
  setTransport(null);
});

describe("walk-forward form", () => {
  it("sends nothing for a single split and the four options for walk-forward", () => {
    expect(walkBody(WALK_DEFAULT)).toBeUndefined();
    expect(walkBody({ ...WALK_DEFAULT, enabled: true, mode: "expanding" })).toEqual({
      mode: "expanding", window_bars: 500, step_bars: 100, embargo_bars: 0,
    });
  });

  it("names the field the server would refuse", () => {
    expect(walkProblem(WALK_DEFAULT)).toBeNull();
    const on = { ...WALK_DEFAULT, enabled: true };
    expect(walkProblem(on)).toBeNull();
    expect(walkProblem({ ...on, window_bars: 9 })).toBe("window_bars");
    expect(walkProblem({ ...on, step_bars: 2.5 })).toBe("step_bars");
    expect(walkProblem({ ...on, embargo_bars: -1 })).toBe("embargo_bars");
  });

  it("reads the walk-forward summary only when it has folds", () => {
    expect(walkOf({ objective: "sharpe_ratio" })).toBeNull();
    expect(walkOf(null)).toBeNull();
    expect(walkOf({ walk_forward: WALK })?.folds).toHaveLength(2);
  });
});

describe("run detail of a walk-forward optimization", () => {
  it("shows the folds, the stability and the stitched out-of-sample curve", async () => {
    render(
      <I18nProvider>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <MemoryRouter initialEntries={["/runs/o_12345678"]}>
            <Routes><Route path="/runs/:id" element={<RunDetail />} /></Routes>
          </MemoryRouter>
        </QueryClientProvider>
      </I18nProvider>,
    );
    const panel = await screen.findByTestId("walk-forward");
    expect(within(panel).getByText(/rolling/)).toBeInTheDocument();
    const rows = within(panel).getAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(within(rows[1]!).getByText("fast=5")).toBeInTheDocument();
    expect(within(rows[1]!).getByText("-0.500")).toHaveClass("text-bad");
    expect(within(rows[2]!).getByText("No eligible step")).toBeInTheDocument();
    expect(within(panel).getByText("50%")).toBeInTheDocument();
    expect(within(panel).getByText("0/2")).toBeInTheDocument();
    expect(screen.getByText("Out-of-sample equity (stitched folds)")).toBeInTheDocument();
    const foldChart = charts.find((c) => (c as { height: number }).height === 200) as { lines: { values: unknown[] }[] };
    expect(foldChart.lines.map((l) => l.values)).toEqual([[1.25, null], [-0.5, null]]);
  });
});
