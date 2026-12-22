import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createMemoryRouter, RouterProvider, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";
import { I18nProvider } from "../src/lib/i18n";
import { Paper } from "../src/pages/Paper";
import { AlphaPageRoute } from "../src/screens/alpha-detail/AlphaPageRoute";

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));
vi.mock("../src/components/Chart", () => ({ Chart: () => null }));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const METRICS = { sharpe_ratio: 1.25 };
const RUN = { id: "run-new", alpha: "sample", metrics: METRICS, duration_ms: 5 };
let streamed: string[][] = [];
let runs: string[][] = [];
let paperSession = "ps-1";

const transport: Transport = {
  async run(argv) {
    runs.push(argv);
    const [a, b] = argv;
    if (a === "alphas" && b === "list") return ok({ items: [{ name: "sample", error: null, params: [], source_hash: "h" }] });
    if (a === "alphas" && b === "show") return ok({ name: "sample", description: "", file: "sample.py", source_hash: "h", data: null, lookback: 24, tags: [], params: [], universe: null });
    if (a === "alphas" && b === "source") return ok({ name: "sample", source: "# sample", path: "alphas/sample.py", etag: "e1" });
    if (a === "runs" && b === "list") return ok({ total: 0, page: 1, page_size: 1, items: [] });
    if (a === "alphas" && b === "library") return ok({ items: [] });
    if (a === "alphas" && b === "lint") return ok({ ok: true, diagnostics: [] });
    if (a === "data" && b === "list") return ok({ items: [{ id: "sample_panel" }] });
    if (a === "profiles" && b === "list") return ok({ items: [{ id: "binance_spot", valid: true, profile: { currency: "USDT" } }] });
    if (a === "runs" && b === "show") return ok({ run: { ...RUN, id: argv[2] } });
    if (a === "runs" && b === "series") return ok({ datetime: [], equity: [], drawdown: [] });
    if (a === "paper" && b === "status") {
      return ok({
        session: { id: paperSession, alpha: "sample", profile: "binance_spot", feed: "replay" },
        control_state: "running", stop_file: false, last_bar: null, equity: 10, cash: 5, drawdown: 0,
        positions: [], counts: { bars: 0, fills: 0, decisions: 0 }, events: [],
      });
    }
    if (a === "paper" && b === "table") return ok({ name: "x", columns: {} });
    return ok({ items: [] });
  },
  stream(argv) {
    streamed.push(argv);
    return { cancel() {}, done: Promise.resolve(ok({ run_id: "run-new" })) };
  },
};

function Probe() {
  const { pathname, search } = useLocation();
  return <div data-testid="address">{pathname + search}</div>;
}

function mount(path: string, initial: string) {
  const router = createMemoryRouter(
    [{ path, element: (
      <>
        {path.startsWith("/research/alphas") ? <AlphaPageRoute /> : <Paper />}
        <Probe />
      </>
    ) }],
    { initialEntries: [initial] },
  );
  return render(
    <I18nProvider>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </I18nProvider>,
  );
}

beforeEach(() => {
  streamed = [];
  runs = [];
  paperSession = "ps-1";
  setTransport(transport);
});
afterEach(() => setTransport(null));

describe("The alpha page keeps its tab in the address", () => {
  it("writes ?tab= when a tab is opened, and starts nothing", async () => {
    mount("/research/alphas/:name", "/research/alphas/sample");
    fireEvent.click(await screen.findByRole("tab", { name: "Code" }));
    await waitFor(() => expect(screen.getByTestId("address").textContent).toBe("/research/alphas/sample?tab=code"));
    expect(await screen.findByRole("toolbar", { name: "Code actions" })).toBeInTheDocument();
    expect(streamed).toHaveLength(0);
  });

  it("an address the old Studio wrote (?run=) opens Results", async () => {
    mount("/research/alphas/:name", "/research/alphas/sample?run=run-old");
    expect(await screen.findByRole("tab", { name: "Results" })).toHaveAttribute("aria-selected", "true");
    expect(streamed).toHaveLength(0);
  });
});

describe("Paper keeps the session in the address", () => {
  it("writes ?session= from paper status", async () => {
    mount("/paper", "/paper");
    await waitFor(() => expect(screen.getByTestId("address").textContent).toBe("/paper?session=ps-1"));
  });

  it("replaces a session that is not the one shown", async () => {
    mount("/paper", "/paper?session=stale");
    await waitFor(() => expect(screen.getByTestId("address").textContent).toBe("/paper?session=ps-1"));
  });
});
