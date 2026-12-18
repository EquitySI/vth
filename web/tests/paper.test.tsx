import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../src/api/cli";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { Paper } from "../src/pages/Paper";
import { createPaperApi } from "../src/screens/paper/client";

// Paper (S-17, Spec 16 section 18.17) on a fake PC that answers `paper status`, `paper table` and the four controls with
// recorded shapes (Spec 30 section 6.10.8) on synthetic data. The screen sends the reads and the controls the person asked
// for and nothing else: a test fails on any other argv.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

// -- what the PC answers ---------------------------------------------------------------------------------------------

const LINE = { total_return: 0.1834, sharpe_ratio: 1.42, max_drawdown: -0.0912, fee_rate: 0.0042, turnover: 12.3, win_rate: 0.54, round_trips: 132 };

const SESSION = {
  id: "p_406287ca", started_at: "2026-11-22T04:59:37Z", alpha: "mom_demo", params: "{}", profile: "binance_spot", feed: "dataset:sample_panel",
  interval: "60m", config: "{}", risk: "{}", max_order_value: 2000, max_orders_per_bar: 50, strategy: null as null | { name: string; version: number },
};

/** `paper status` as the PC answers it: the events newest first, as its query orders them. */
const status = (over: Record<string, unknown> = {}) => ({
  session: SESSION, control_state: "running", flatten_on_stop: false, stop_file: false, last_bar: "2024-03-03T12:00:00Z",
  equity: 8578.57, cash: 16.96, drawdown: -0.1709, metrics: LINE, members: [], residual: null,
  positions: [{ symbol: "ETHUSDT", qty: 19.75983, avg_price: 213.21, market_value: 4294.62 }],
  counts: { bars: 7500, fills: 3, decisions: 2 },
  events: [
    { at: "2026-11-22T05:00:15Z", code: "CONTROL_PAUSED", details: { flatten: false, by: "cli" } },
    { at: "2026-11-22T04:59:40Z", code: "ORDER_REDUCED", details: { symbol: "XRPUSDT", limit: 2000, type: "ORDER_REDUCED" } },
  ],
  ...over,
});

const VERSION_SESSION = { ...SESSION, alpha: "crypto_core@3", strategy: { name: "crypto_core", version: 3 } };
const MEMBERS = [
  { alpha: "mom_demo", weight: 0.6, contribution: 0.152 },
  { alpha: "rev_demo", weight: 0.4, contribution: 0.061 },
];

const FILLS = {
  name: "fills",
  columns: {
    fill_id: ["F000001", "F000002", "F000003"],
    client_id: ["O1", "O2", "O3"],
    datetime: ["2024-03-03T10:00:00Z", "2024-03-03T11:00:00Z", "2024-03-03T11:00:00Z"],
    symbol: ["ETHUSDT", "XRPUSDT", "ETHUSDT"],
    side: ["BUY", "SELL", "BUY"],
    qty: [2, 0.55344, 1.04288],
    price: [200.5, 403.53, 213.74],
    fee: [0.4, 0.22, 0.22],
    pnl: [null, 0.27, null],
    reason: ["REBALANCE", "REBALANCE", "REBALANCE"],
  },
};
const DECISIONS = {
  name: "decisions",
  columns: { datetime: ["2024-03-03T12:00:00Z", "2024-03-03T12:00:00Z"], symbol: ["SOLUSDT", "XRPUSDT"], raw_weight: [0, 1], target_weight: [0, 0.5], rule: ["NONE", "GROSS_SCALE"] },
};
const EQUITY = {
  name: "equity",
  columns: {
    datetime: ["2024-03-03T10:00:00Z", "2024-03-03T11:00:00Z", "2024-03-03T12:00:00Z"], cash: [16.9, 16.9, 16.96], positions_value: [8500, 8555, 8561],
    equity: [8516.9, 8571.9, 8578.57], drawdown: [-0.18, -0.171, -0.1709], decided: [1, 1, 1],
  },
};

interface Pc {
  calls: string[][];
  /** The status the next read answers; a control changes it as the PC does. */
  status: () => Record<string, unknown>;
  /** `paper status` fails: no session has run. */
  noSession: boolean;
  controlState: "running" | "paused" | "stopped";
  /** A control the loop does not act on yet: the status keeps the old state for this many reads. */
  lag: number;
  hold: Record<string, () => Promise<void>>;
}

let pc: Pc;
const words = (argv: string[]) => argv.slice(0, 2).join(" ");
const callsOf = (command: string) => pc.calls.filter((argv) => words(argv) === command);

const freshPc = (over: Partial<Pc> = {}): Pc => ({ calls: [], status: () => status(), noSession: false, controlState: "running", lag: 0, hold: {}, ...over });

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    await pc.hold[words(argv)]?.();
    switch (words(argv)) {
      case "paper status": {
        if (pc.noSession) return fail("PAPER_ERROR", "there is no paper state at /home/vth/paper.sqlite3. Start a session first.");
        const shown = pc.lag > 0 ? "running" : pc.controlState;
        if (pc.lag > 0) pc.lag -= 1;
        return ok({ ...pc.status(), control_state: shown });
      }
      case "paper pause":
        pc.controlState = "paused";
        return ok(withoutFigures(pc.status(), "paused"));
      case "paper resume":
        pc.controlState = "running";
        return ok(withoutFigures(pc.status(), "running"));
      case "paper stop":
        pc.controlState = "stopped";
        return ok(withoutFigures(pc.status(), "stopped", argv.includes("--flatten")));
      case "paper table": {
        const name = argv[argv.length - 1];
        return ok(name === "equity" ? EQUITY : name === "decisions" ? DECISIONS : FILLS);
      }
      case "connectors accounts":
        return ok({ accounts: [] });
      default:
        return fail("UNEXPECTED", argv.join(" "));
    }
  },
  stream() {
    return { cancel() {}, done: Promise.resolve(ok({})) };
  },
};

/** What a control answers: the status without the figures only `paper status` gives (Spec 30 section 6.10.8). */
function withoutFigures(over: Record<string, unknown>, state: string, flatten = false) {
  const { metrics: _metrics, members: _members, residual: _residual, ...rest } = over;
  return { ...rest, control_state: state, flatten_on_stop: flatten, stop_file: state === "stopped" };
}

// -- the page ----------------------------------------------------------------------------------------------------------

function Probe() {
  const here = useLocation();
  return <output data-testid="address">{here.pathname + here.search}</output>;
}

function open(address = "/paper", partial: Partial<Pc> = {}) {
  pc = freshPc(partial);
  setTransport(transport);
  const router = createMemoryRouter(
    // The page has no route of the app since /paper redirects (UX-08c); it is mounted at its old address here.
    [{ path: "/paper", element: <><Probe /><Paper /></> }, { path: "*", element: <Probe /> }],
    { initialEntries: [address] },
  );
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

beforeEach(() => {
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  setTransport(null);
});

const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const loaded = () => screen.findByRole("heading", { level: 1, name: "Paper" });
const address = () => screen.getByTestId("address").textContent;
/** The metrics line: the label of each figure, and the figure. */
const line = () => {
  const labels = [...document.querySelectorAll("dt")].map((cell) => cell.textContent ?? "");
  const values = [...document.querySelectorAll("dt")].map((cell) => (cell.nextElementSibling?.textContent ?? "").replace(/\s+/g, " ").trim());
  return { labels, values };
};

// -- the adapter --------------------------------------------------------------------------------------------------------

describe("the reads and the controls", () => {
  beforeEach(() => {
    pc = freshPc();
    setTransport(transport);
  });

  it("reads the status, the open table and the equity chart with the argv of Spec 16 section 18.17", async () => {
    const view = await createPaperApi().view({ table: "fills", limit: 50 });
    expect(pc.calls).toContainEqual(["paper", "status"]);
    expect(pc.calls).toContainEqual(["paper", "table", "--limit", "50", "--", "fills"]);
    expect(pc.calls).toContainEqual(["paper", "table", "--limit", "300", "--", "equity"]);
    expect(pc.calls).toHaveLength(3);
    expect(view.table?.name).toBe("fills");
    expect(view.equity?.name).toBe("equity");
    expect(view.status.metrics).toEqual(LINE);
    expect(view.pending_control).toBeNull();
  });

  it("gives the events oldest first, as the screen reads them, though the PC sends the newest first", async () => {
    const view = await createPaperApi().view({ table: "decisions", limit: 20 });
    expect(view.status.events.map((event) => event.code)).toEqual(["ORDER_REDUCED", "CONTROL_PAUSED"]);
    expect(pc.calls).toContainEqual(["paper", "table", "--limit", "20", "--", "decisions"]);
  });

  it("turns the PAPER_ERROR of a PC with no session into a view with none, and reads no table", async () => {
    pc.noSession = true;
    const view = await createPaperApi().view({ table: "fills", limit: 50 });
    expect(view.status.session).toBeNull();
    expect(view.table).toBeNull();
    expect(view.equity).toBeNull();
    expect(pc.calls).toEqual([["paper", "status"]]);
  });

  it("lets any other error through, as the screen's error", async () => {
    pc.hold["paper status"] = async () => {
      throw new ApiError("NETWORK_ERROR", "cannot reach the PC");
    };
    await expect(createPaperApi().view({ table: "fills", limit: 50 })).rejects.toMatchObject({ view: { code: "NETWORK_ERROR" } });
  });

  it("keeps the version and its members, and an old PC's status with no figures reads as none", async () => {
    pc.status = () => status({ session: VERSION_SESSION, members: MEMBERS, residual: 0.0094 });
    const version = await createPaperApi().view({ table: "fills", limit: 50 });
    expect(version.status.session?.strategy).toEqual({ name: "crypto_core", version: 3 });
    expect(version.status.members).toEqual(MEMBERS);
    expect(version.status.residual).toBe(0.0094);
    pc.status = () => {
      const { metrics: _metrics, members: _members, residual: _residual, ...old } = status();
      return { ...old, session: { ...SESSION, strategy: undefined } };
    };
    const old = await createPaperApi().view({ table: "fills", limit: 50 });
    expect(old.status.metrics).toBeNull();
    expect(old.status.members).toEqual([]);
    expect(old.status.residual).toBeNull();
    expect(old.status.session?.strategy).toBeNull();
  });

  it.each([
    ["pause", ["paper", "pause"]],
    ["resume", ["paper", "resume"]],
    ["stop", ["paper", "stop"]],
    ["stop_flatten", ["paper", "stop", "--flatten"]],
  ] as const)("sends %s as its own argv and answers with the status read after it, figures and all", async (control, argv) => {
    const view = await createPaperApi().control(control, { table: "fills", limit: 50 });
    expect(pc.calls[0]).toEqual([...argv]);
    expect(callsOf("paper status")).toHaveLength(1);
    expect(view.status.metrics).toEqual(LINE);
  });

  it("keeps a control pending while the status does not show it, and clears it once it does", async () => {
    const api = createPaperApi();
    pc.lag = 2;
    const sent = await api.control("stop_flatten", { table: "fills", limit: 50 });
    expect(sent.pending_control).toBe("stop_flatten");
    expect((await api.view({ table: "fills", limit: 50 })).pending_control).toBe("stop_flatten");
    const settled = await api.view({ table: "fills", limit: 50 });
    expect(settled.status.control_state).toBe("stopped");
    expect(settled.pending_control).toBeNull();
    expect((await api.view({ table: "fills", limit: 50 })).pending_control).toBeNull();
  });
});

// -- the screen ---------------------------------------------------------------------------------------------------------

describe("Paper", () => {
  it("shows the session: its state, its account, the metrics line in its order, the positions, the fills and the events", async () => {
    open();
    await loaded();
    expect(await screen.findByText("Running")).toBeInTheDocument();
    expect(screen.getByText("mom_demo on binance_spot, 60m bars")).toBeInTheDocument();
    expect(screen.getByText("8,578.57")).toBeInTheDocument();
    const shown = line();
    expect(shown.labels.slice(0, 5)).toEqual(["Return", "Sharpe", "MDD", "Fee rate / Turnover", "Win rate"]);
    expect(shown.values.slice(0, 5)).toEqual(["+18.3 %", "1.42", "-9.1 %", "0.42 %/ 12.3x", "54 % of 132"]);
    const positions = within(screen.getByRole("table", { name: "Positions" }));
    expect(positions.getByText("ETHUSDT")).toBeInTheDocument();
    const fills = screen.getByRole("table", { name: "Fills, newest first" });
    const rows = within(fills).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(rows[0]?.textContent).toContain("ETHUSDT");
    expect(rows[0]?.textContent).toContain("1.04288");
    expect(screen.getByText("Showing 3 of 3 fills, newest first.")).toBeInTheDocument();
    // the newest event first
    const newest = screen.getByText("CONTROL_PAUSED");
    const older = screen.getByText("ORDER_REDUCED");
    expect(newest.compareDocumentPosition(older) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(callsOf("paper status")).toHaveLength(1);
  });

  it("shows a figure too short to compute as a dash with its reason", async () => {
    open("/paper", { status: () => status({ metrics: { ...LINE, sharpe_ratio: null, win_rate: null, round_trips: 0 } }) });
    await loaded();
    expect(await screen.findByText("Running")).toBeInTheDocument();
    expect(line().values.slice(0, 5)).toEqual(["+18.3 %", "-", "-9.1 %", "0.42 %/ 12.3x", "-"]);
  });

  it("shows a version's session with its version line, its members and Netting, costs and limits", async () => {
    open("/paper", { status: () => status({ session: VERSION_SESSION, members: MEMBERS, residual: -0.0296 }) });
    await loaded();
    expect(await screen.findByText("Strategy crypto_core@3 on binance_spot, 60m bars")).toBeInTheDocument();
    const members = within(screen.getByRole("table", { name: "Members of crypto_core@3 in this session" }));
    expect(members.getByText("mom_demo")).toBeInTheDocument();
    expect(members.getByText(/^60\s?%$/)).toBeInTheDocument();
    expect(members.getByText("+15.20 %")).toBeInTheDocument();
    expect(members.getByText("rev_demo")).toBeInTheDocument();
    expect(members.getByText("Netting, costs and limits")).toBeInTheDocument();
    expect(members.getByText("-2.96 %")).toBeInTheDocument();
    expect(members.getByText("Total return")).toBeInTheDocument();
    expect(members.getByText("+18.34 %")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open crypto_core@3" })).toBeInTheDocument();
  });

  it("shows an alpha's session with no version line and no members", async () => {
    open();
    await loaded();
    expect(await screen.findByText("mom_demo on binance_spot, 60m bars")).toBeInTheDocument();
    expect(screen.queryByText(/^Strategy /)).toBeNull();
    expect(screen.queryByText("Members")).toBeNull();
    expect(screen.queryByText("Netting, costs and limits")).toBeNull();
  });

  it("says there is no session, and starts nothing", async () => {
    open("/paper", { noSession: true });
    expect(await screen.findByText("No paper session")).toBeInTheDocument();
    expect(screen.getByText(/Start one from Alpha Studio or with vth paper start/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pause" })).toBeNull();
    expect(pc.calls.filter((argv) => argv[1] === "start")).toEqual([]);
  });

  it("keeps the drift card under the design's view", async () => {
    open();
    await loaded();
    expect(await screen.findByRole("region", { name: "Drift & slippage" })).toBeInTheDocument();
  });

  it("keeps the session and the open table in the address", async () => {
    open("/paper");
    await loaded();
    await waitFor(() => expect(address()).toBe("/paper?session=p_406287ca"));
    fireEvent.click(screen.getByRole("radio", { name: "Decisions" }));
    await waitFor(() => expect(address()).toBe("/paper?session=p_406287ca&table=decisions"));
    expect(await screen.findByRole("table", { name: "Decisions, newest first" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "Fills" }));
    await waitFor(() => expect(address()).toBe("/paper?session=p_406287ca"));
  });

  it("opens the table the address names and replaces a session that is not the one shown", async () => {
    open("/paper?session=stale&table=decisions");
    expect(await screen.findByRole("table", { name: "Decisions, newest first" })).toBeInTheDocument();
    expect(callsOf("paper table").some((argv) => argv[argv.length - 1] === "decisions")).toBe(true);
    await waitFor(() => expect(address()).toBe("/paper?session=p_406287ca&table=decisions"));
  });

  it("goes to the version in the address of the app", async () => {
    open("/paper", { status: () => status({ session: VERSION_SESSION, members: MEMBERS, residual: 0 }) });
    await loaded();
    press("Open crypto_core@3");
    await waitFor(() => expect(address()).toBe("/research/strategies/crypto_core?version=3"));
  });
});

describe("the controls", () => {
  it("asks before Stop, sends nothing on Cancel, and one `paper stop` on confirm", async () => {
    open();
    await loaded();
    press("Stop");
    const box = await screen.findByRole("dialog");
    expect(within(box).getByText("Stop paper session p_406287ca (mom_demo)?")).toBeInTheDocument();
    expect(callsOf("paper stop")).toHaveLength(0);
    fireEvent.click(within(box).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(callsOf("paper stop")).toHaveLength(0);
    press("Stop");
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Stop session" }));
    await waitFor(() => expect(callsOf("paper stop")).toHaveLength(1));
    expect(callsOf("paper stop")[0]).toEqual(["paper", "stop"]);
    expect(await screen.findByText("This session has stopped")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  });

  it("sends Stop and flatten with --flatten after its own confirmation", async () => {
    open();
    await loaded();
    press("Stop and flatten");
    const box = await screen.findByRole("dialog");
    expect(within(box).getByText(/It sells all 1 open position at market on its next bar, then stops/)).toBeInTheDocument();
    fireEvent.click(within(box).getByRole("button", { name: "Stop and flatten" }));
    await waitFor(() => expect(callsOf("paper stop")).toHaveLength(1));
    expect(callsOf("paper stop")[0]).toEqual(["paper", "stop", "--flatten"]);
  });

  it("pauses after a confirmation, and a double press sends one `paper pause`", async () => {
    open();
    await loaded();
    const pause = await screen.findByRole("button", { name: "Pause" });
    fireEvent.click(pause);
    fireEvent.click(pause);
    const box = await screen.findByRole("dialog");
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    const confirm = within(box).getByRole("button", { name: "Pause" });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    await waitFor(() => expect(callsOf("paper pause")).toHaveLength(1));
    expect(await screen.findByText("Paused: no orders are placed")).toBeInTheDocument();
    expect(callsOf("paper pause")).toHaveLength(1);
    // Resume takes its place and sends `paper resume`
    press("Resume");
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(callsOf("paper resume")).toHaveLength(1));
    expect(await screen.findByRole("button", { name: "Pause" })).toBeInTheDocument();
  });

  it("keeps the width of a button that is working, shows Stopping... and takes no second press", async () => {
    let release = (): void => undefined;
    open();
    await loaded();
    pc.hold["paper stop"] = () => new Promise<void>((resolve) => (release = resolve));
    press("Stop");
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Stop session" }));
    const working = await screen.findByRole("button", { name: "Stopping..." });
    expect(working).toBeDisabled();
    fireEvent.click(working);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Pause" })).toBeDisabled();
    release();
    await waitFor(() => expect(callsOf("paper stop")).toHaveLength(1));
  });

  it("shows Stopping... while the PC has not shown the stop, and Stopped once control_state changes", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"], shouldAdvanceTime: true });
    open();
    await loaded();
    expect(await screen.findByText("Running")).toBeInTheDocument();
    // the PC shows the stop one read late
    pc.lag = 1;
    press("Stop and flatten");
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Stop and flatten" }));
    expect(await screen.findByText("Stop sent. Waiting for the session to stop")).toBeInTheDocument();
    expect(screen.getByText("Stopping")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stopping..." })).toBeDisabled();
    expect(screen.getAllByRole("button", { name: /Stopping\.\.\.|Pause/ }).every((button) => (button as HTMLButtonElement).disabled)).toBe(true);
    await act(async () => void (await vi.advanceTimersByTimeAsync(5_500)));
    await waitFor(() => expect(screen.queryByText("Stop sent. Waiting for the session to stop")).toBeNull());
    expect(await screen.findByText("This session has stopped")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Stopping..." })).toBeNull();
  });

  it("says the control did not go through, and that the session is unchanged", async () => {
    open();
    await loaded();
    pc.hold["paper pause"] = async () => {
      throw new ApiError("PAPER_ERROR", "the state file is locked");
    };
    press("Pause");
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Pause" }));
    expect(await screen.findByText("Pause did not go through")).toBeInTheDocument();
    expect(screen.getByText(/the state file is locked/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pause" })).toBeEnabled();
  });
});

describe("loading, updating and the refresh", () => {
  it("reads the status again every 5 s while the screen is open, keeps the data and shows no mark", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"], shouldAdvanceTime: true });
    open();
    await loaded();
    await screen.findByText("Running");
    expect(callsOf("paper status")).toHaveLength(1);
    pc.status = () => status({ equity: 9001.5, counts: { bars: 7501, fills: 3, decisions: 2 } });
    await act(async () => void (await vi.advanceTimersByTimeAsync(4_000)));
    expect(callsOf("paper status")).toHaveLength(1);
    await act(async () => void (await vi.advanceTimersByTimeAsync(1_500)));
    await waitFor(() => expect(callsOf("paper status")).toHaveLength(2));
    expect(await screen.findByText("9,001.50")).toBeInTheDocument();
    expect(screen.queryByText("Updating")).toBeNull();
    await act(async () => void (await vi.advanceTimersByTimeAsync(5_500)));
    await waitFor(() => expect(callsOf("paper status")).toHaveLength(3));
  });

  it("draws the session's figures and chart, and its positions and fills, as loading parts with their names on the first read", async () => {
    let release = (): void => undefined;
    open("/paper", { hold: { "paper status": () => new Promise<void>((resolve) => (release = resolve)) } });
    expect(await screen.findByRole("status", { name: "Loading the paper session" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the equity chart" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the positions" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the fills" })).toBeInTheDocument();
    release();
    await screen.findByText("Running");
    expect(screen.queryByRole("status", { name: "Loading the paper session" })).toBeNull();
  });

  it("keeps the data on a second read and says Updating until it answers", async () => {
    open();
    await loaded();
    await screen.findByText("Running");
    let release = (): void => undefined;
    pc.hold["paper status"] = () => new Promise<void>((resolve) => (release = resolve));
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    fireEvent.click(screen.getByRole("radio", { name: "Decisions" }));
    act(() => void vi.advanceTimersByTime(400));
    expect(screen.getByText("Updating")).toBeInTheDocument();
    expect(screen.getByText("8,578.57")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading the paper session" })).toBeNull();
    vi.useRealTimers();
    pc.hold = {};
    await act(async () => release());
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
  });

  it("says the first read failed when the PC does not answer", async () => {
    open("/paper", { hold: { "paper status": async () => { throw new ApiError("NETWORK_ERROR", "cannot reach the PC"); } } });
    expect(await screen.findByText("The paper status did not load")).toBeInTheDocument();
  });
});
