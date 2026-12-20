import { act, cleanup, configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { setTransport } from "../src/api/transport";
import { address, callsOf, fail, flagsOf, ok, openPage, pc, plan, runRow, setupAnswer } from "./fixtures/alphaPage";

// The Setup tab (`?tab=setup`) on a fake PC: what `alphas setup NAME` reads from the code, a change asked again a moment
// later (the checks and the size of the run are the engine's answer), a refused setup with Run off, the question above
// the cap, and the run matrix filled cell by cell from the streamed `alphas setup NAME --run`.

vi.mock("@monaco-editor/react", () => ({ default: () => <div data-testid="editor" /> }));
vi.mock("../src/editor/monaco", () => ({ monaco: { KeyMod: { CtrlCmd: 1 }, KeyCode: { KeyS: 2, Enter: 3 } } }));
vi.mock("../src/editor/providers", () => ({ registerProviders: vi.fn(), setMarkers: vi.fn() }));
vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

vi.setConfig({ testTimeout: 30_000 });
// The machine the tests share is slow at times: a find waits longer than the default second.
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

afterEach(() => {
  cleanup();
  setTransport(null);
});

const SETUP = "/research/alphas/setup_mom?tab=setup";
const ready = () => screen.findByRole("table", { name: "Params" });
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
/** The Run of the tab's bar (the page's header has a Run of its own). */
const runOne = () => within(screen.getByRole("group", { name: "Run" })).getByRole("button", { name: "Run" });
const checks = () => within(screen.getByRole("heading", { name: "Checks" }).closest("section") ?? document.body);

describe("what the code declares", () => {
  it("reads `alphas setup NAME --mode grid` and shows the params with their bounds, the data, the target, the time and the profiles", async () => {
    openPage(SETUP);
    const params = await ready();
    expect(callsOf("alphas setup")[0]).toEqual(["alphas", "setup", "setup_mom", "--mode", "grid"]);
    expect(within(params).getAllByRole("row").slice(1).map((row) => within(row).getAllByRole("rowheader")[0]?.textContent)).toEqual(["window", "scale", "side"]);
    expect(screen.getByRole("checkbox", { name: "Grid of window" })).toBeChecked();
    expect(screen.getByLabelText("Grid of window, from")).toHaveValue("10");
    expect(screen.getByLabelText("Grid of window, to")).toHaveValue("20");
    expect(screen.getByText("3 combinations")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Data" })).getByText("Installed")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "BTCUSDT" })).toBeInTheDocument();
    expect(screen.getByLabelText("Start")).toHaveValue("2024-01-01");
    expect(screen.getByLabelText("End")).toHaveValue("2024-06-30");
    expect(within(screen.getByRole("table", { name: "Profiles" })).getByText("binance_spot")).toBeInTheDocument();
    expect(screen.getByText("Passed")).toBeInTheDocument();
    expect(screen.getAllByText("3 trials in 1 run, about 1 s").length).toBeGreaterThan(0);
  });

  it("an alpha that declares nothing says what a declaration is, and still shows its params", async () => {
    openPage(SETUP, { setup: () => ok(setupAnswer({ declared: false })) });
    expect(await screen.findByText("This alpha declares no setup")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Params" })).toBeInTheDocument();
    press("Open the code");
    await waitFor(() => expect(address()).toBe("/research/alphas/setup_mom?tab=code"));
  });

  it("says the setup did not load, with the engine's message", async () => {
    openPage(SETUP, { fails: { "alphas setup": fail("CONFIG_ERROR", "ranges of window: min is above max") } });
    expect(await screen.findByText("The setup did not load")).toBeInTheDocument();
    expect(screen.getByText(/min is above max/)).toBeInTheDocument();
  });
});

describe("a change is checked by the engine", () => {
  it("asks `alphas setup` again a moment after a change, with only what changed", async () => {
    openPage(SETUP);
    await ready();
    fireEvent.change(screen.getByLabelText("Grid of window, to"), { target: { value: "30" } });
    fireEvent.change(screen.getByLabelText("Start"), { target: { value: "2024-02-01" } });
    await waitFor(() => expect(callsOf("alphas setup")).toHaveLength(2));
    const asked = callsOf("alphas setup")[1];
    expect(flagsOf(asked, "--grid")).toEqual(["window=10..30"]);
    expect(flagsOf(asked, "--from")).toEqual(["2024-02-01"]);
    expect(flagsOf(asked, "--param")).toEqual([]);
    expect(flagsOf(asked, "--mode")).toEqual(["grid"]);
  });

  it("a refused setup shows the check and keeps Run off", async () => {
    const refused = setupAnswer({ checks: [{ id: "dates", kind: "dates", severity: "refused", text: "The end is before the start." }] });
    openPage(SETUP);
    await ready();
    pc.setup = () => ok(refused);
    fireEvent.change(screen.getByLabelText("End"), { target: { value: "2023-01-01" } });
    expect(await screen.findByText("The end is before the start.")).toBeInTheDocument();
    expect(checks().getByText("Refused")).toBeInTheDocument();
    expect(runOne()).toBeDisabled();
    expect(screen.getByRole("button", { name: "Run grid" })).toBeDisabled();
    expect(screen.getByText("Run is off: 1 check is refused above.")).toBeInTheDocument();
    expect(screen.getAllByText("Check the dates").length).toBeGreaterThan(0);
  });

  it("a flagged setup still runs", async () => {
    openPage(SETUP, { setup: () => ok(setupAnswer({ checks: [{ id: "funding:bybit_perp", kind: "funding", severity: "flagged", text: "Profile bybit_perp trades perpetuals: funding not modelled." }] })) });
    await ready();
    expect(checks().getByText("Flagged")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run grid" })).toBeEnabled();
  });

  it("with no grid ticked, Run grid is off and Run asks one trial", async () => {
    openPage(SETUP);
    await ready();
    fireEvent.click(screen.getByRole("checkbox", { name: "Grid of window" }));
    expect(screen.getByRole("button", { name: "Run grid" })).toBeDisabled();
    expect(screen.getByText("Tick Grid on a parameter to search a range of values.")).toBeInTheDocument();
    fireEvent.click(runOne());
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    expect(pc.streamed[0]).toEqual(expect.arrayContaining(["--mode", "one", "--run"]));
    expect(flagsOf(pc.streamed[0], "--grid")).toEqual([]);
  });
});

describe("the cap", () => {
  it("asks first above the cap, then runs with --confirm", async () => {
    const big = setupAnswer({ plan: plan("grid", 320), plans: { one: plan("one", 1), grid: plan("grid", 320) } });
    openPage(SETUP, { setup: () => ok(big) });
    await ready();
    press("Run grid");
    const dialog = await screen.findByRole("dialog", { name: "Run 320 trials?" });
    expect(within(dialog).getByText("This grid is 320 trials, above the cap of 200 that runs without asking.")).toBeInTheDocument();
    expect(pc.streamed).toEqual([]);
    fireEvent.click(within(dialog).getByRole("button", { name: "Run 320 trials" }));
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    expect(pc.streamed[0]?.slice(-4)).toEqual(["--mode", "grid", "--run", "--confirm"]);
  });

  it("Cancel closes the question and runs nothing", async () => {
    const big = setupAnswer({ plans: { one: plan("one", 1), grid: plan("grid", 320) } });
    openPage(SETUP, { setup: () => ok(big) });
    await ready();
    press("Run grid");
    const dialog = await screen.findByRole("dialog", { name: "Run 320 trials?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(pc.streamed).toEqual([]);
  });

  it("asks when the engine refuses the run for its size, and sends --confirm on yes", async () => {
    openPage(SETUP);
    await ready();
    press("Run grid");
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    await act(async () => pc.finish?.(fail("CONFIG_ERROR", "The grid is 240 trials.", { checks: [], trials: 240, needs_confirm: true })));
    const dialog = await screen.findByRole("dialog", { name: "Run 240 trials?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Run 240 trials" }));
    await waitFor(() => expect(pc.streamed).toHaveLength(2));
    expect(pc.streamed[1]).toContain("--confirm");
  });
});

describe("the run matrix", () => {
  it("draws a cell for each symbol and profile, and fills them as the run goes", async () => {
    const two = setupAnswer({
      setup: { ...setupAnswer().setup, profiles: ["binance_spot", "bybit_spot"] },
      plans: { one: plan("one", 2, 2), grid: plan("grid", 6, 2) },
    });
    openPage(SETUP, { setup: () => ok(two) });
    const matrix = await screen.findByRole("table", { name: "Run matrix" });
    expect(within(matrix).getByRole("columnheader", { name: "bybit_spot" })).toBeInTheDocument();
    expect(screen.getAllByText("2 runs x 3 trials = 6 trials, about 1 s").length).toBeGreaterThan(0);
    press("Run grid");
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    expect(flagsOf(pc.streamed[0], "--profile")).toEqual(["binance_spot", "bybit_spot"]);
    expect(await within(matrix).findAllByText("Queued")).toHaveLength(2);
    await act(async () => pc.emit?.({ event: "cell", key: "BTCUSDT|binance_spot", cell: { status: "running", done: 1, total: 3 } }));
    expect(await within(matrix).findByText("1 of 3 trials")).toBeInTheDocument();
    await act(async () => pc.emit?.({ event: "cell", key: "BTCUSDT|binance_spot", cell: { status: "done", sharpe: 1.2, trials: 3, best: "window=15", best_params: { window: 15 }, run_id: "r_cell0001" } }));
    await act(async () => pc.emit?.({ event: "cell", key: "BTCUSDT|bybit_spot", cell: { status: "refused", reason: "bybit has no BTCUSDT data" } }));
    expect(await within(matrix).findByText("Sharpe ratio 1.20")).toBeInTheDocument();
    expect(within(matrix).getByText("Best of 3 trials")).toBeInTheDocument();
    expect(within(matrix).getByText("Refused")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
    await act(async () => pc.finish?.(ok({ run: { runs: ["r_cell0001"] } })));
    expect(await screen.findByText("The run is done: 1 backtest stored.")).toBeInTheDocument();
    fireEvent.click(within(matrix).getByRole("button", { name: "Open run r_cell0001" }));
    await waitFor(() => expect(address()).toBe("/research/runs/r_cell0001"));
  });

  it("the runs a finished run stored are marked New on Results", async () => {
    openPage(SETUP);
    await ready();
    press("Run grid");
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    pc.runs = [runRow("r_cell0001", { created: new Date().toISOString() }), runRow("r_latest00")];
    await act(async () => pc.finish?.(ok({ run: { runs: ["r_cell0001"] } })));
    await screen.findByText("The run is done: 1 backtest stored.");
    fireEvent.click(screen.getByRole("tab", { name: "Results" }));
    const table = await screen.findByRole("table", { name: "Runs of setup_mom" });
    await waitFor(() => expect(within(table).getByRole("button", { name: "Open run r_cell0001" })).toBeInTheDocument());
    expect(within(table).getAllByText("New")).toHaveLength(1);
  });

  it("Stop cancels the run", async () => {
    openPage(SETUP);
    await ready();
    press("Run grid");
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    press("Stop");
    expect(pc.cancelled).toBe(1);
  });

  it("a run that fails says why", async () => {
    openPage(SETUP);
    await ready();
    press("Run grid");
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    await act(async () => pc.finish?.(fail("DATA_ERROR", "The panel has no close.", { checks: [], trials: null, needs_confirm: false })));
    expect(await screen.findByText("The run did not finish. The panel has no close.")).toBeInTheDocument();
  });

  it("the last profile cannot be removed, and another one is added", async () => {
    openPage(SETUP);
    await ready();
    expect(screen.getByRole("button", { name: "Remove binance_spot" })).toBeDisabled();
    fireEvent.click(screen.getByRole("combobox", { name: "Add a profile" }));
    fireEvent.click(await screen.findByRole("option", { name: "bybit_spot" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Remove binance_spot" })).toBeEnabled());
    await waitFor(() => expect(callsOf("alphas setup").length).toBeGreaterThan(1));
    expect(flagsOf(callsOf("alphas setup").at(-1), "--profile")).toEqual(["binance_spot", "bybit_spot"]);
  });
});
