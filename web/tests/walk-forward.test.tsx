import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { runsRoutes } from "../src/routes/runs";
import { walkOf } from "../src/screens/run-detail/walkForward";

// An optimization that was started with `--walk-forward` from the terminal keeps its folds in its metrics: the run detail
// of S-09 shows them with the in-sample and the out-of-sample figure of each fold, never the training figure alone.
// (The form of S-11 does not start one; WalkForward.tsx and Heatmap.tsx were deleted with the old pages: no file imports them.)

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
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
  state: "succeeded", created: "2024-02-01T00:00:00Z", duration_ms: 10, error: null, source_hash: null, dataset_fingerprint: null,
  request: { alpha: "ema_cross" }, metrics: { objective: "sharpe_ratio", combinations: 2, in_sample_only: false, walk_forward: WALK },
  diagnostics: null, events: null, book: null,
};

const transport: Transport = {
  async run(argv) {
    const key = argv.slice(0, 2).join(" ");
    if (key === "runs show") return ok({ run: RUN, book: null });
    if (key === "runs steps") return ok({ total: 0, page: 1, page_size: 25, objective: "sharpe_ratio", steps: [] });
    return { ok: false, schema: "vt.error.v1", error: { code: "offline", message: "offline" } };
  },
  stream() {
    return { cancel() {}, done: new Promise(() => {}) };
  },
};

beforeEach(() => {
  localStorage.clear();
  setTransport(transport);
});

afterEach(() => {
  cleanup();
  setTransport(null);
});

describe("the walk-forward summary of a run", () => {
  it("is read only when it has folds", () => {
    expect(walkOf({ objective: "sharpe_ratio" })).toBeNull();
    expect(walkOf(null)).toBeNull();
    expect(walkOf({ walk_forward: WALK })?.folds).toHaveLength(2);
  });
});

describe("run detail of a walk-forward optimization", () => {
  it("shows the folds with both figures, the stability and the positive folds", async () => {
    const router = createMemoryRouter(runsRoutes, { initialEntries: ["/research/runs/o_12345678"] });
    render(
      <I18nProvider>
        <I18nBridge>
          <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
            <RouterProvider router={router} />
          </QueryClientProvider>
        </I18nBridge>
      </I18nProvider>,
    );
    const table = await screen.findByRole("region", { name: "Walk-forward folds" });
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(within(rows[1] as HTMLElement).getByText(/fast.5/)).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByText("-0.50")).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByText("1.25")).toBeInTheDocument();
    expect(within(rows[2] as HTMLElement).getByText("No eligible step")).toBeInTheDocument();
    const columns = within(table).getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(columns).toEqual(expect.arrayContaining(["In-sample", "Out-of-sample"]));
    expect(screen.getByText("0/2")).toBeInTheDocument();
    expect(screen.getByText("50 %")).toBeInTheDocument();
  });
});
