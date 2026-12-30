import { act, cleanup, configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { setTransport } from "../src/api/transport";
import type { SetupAnswer } from "../src/api/alphas";
import type { PlacesWorker } from "../src/api/nodes-types";
import { address, callsOf, fail, flagsOf, ok, openPage, pc, plan, runRow, setupAnswer } from "./fixtures/alphaPage";
import { GPU, LACKS_DATASET, placeRow, placesData } from "./fixtures/workers";

// The Setup tab (`?tab=setup`) on a fake PC: what `alphas setup NAME` reads from the code, a change asked again a moment
// later (the checks and the size of the run are the engine's answer), a refused setup with Run off, the question above
// the cap, the look-ahead check that comes before a run, and the run matrix filled cell by cell from the streamed
// `alphas setup NAME --run`.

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
type Found = NonNullable<SetupAnswer["lookahead"]>;
const PASSED: Found = { status: "passed", cells_checked: 1, bars_tested: 6, seconds: 0.4, text: "Look-ahead: passed. Cells checked: 1. Bars tested: 6." };
const PEEKS: Found = {
  status: "refused",
  cells_checked: 1,
  bars_tested: 6,
  seconds: 0.4,
  text: "Look-ahead: the weight of BTCUSDT at 2024-02-18T00:00:00Z is 119 with the later bars and 48 without them. The alpha uses future data.",
};
/** The answer of `alphas setup NAME --lookahead`. */
const looked = (found: Found, answer = setupAnswer()) =>
  ok({ ...answer, lookahead: found, checks: found.status === "refused" ? [...answer.checks, { id: "lookahead:BTCUSDT|binance_spot", kind: "lookahead", severity: "refused", text: found.text }] : answer.checks });
/** Waits for the look-ahead check of a run (the stream `at`) and ends it. */
async function look(envelope = looked(PASSED), at = 0) {
  await waitFor(() => expect(pc.streamed).toHaveLength(at + 1));
  expect(pc.streamed[at]?.at(-1)).toBe("--lookahead");
  expect(pc.streamed[at]).not.toContain("--run");
  await act(async () => pc.finish?.(envelope));
}
/** The streamed runs, without the look-ahead checks. */
const started = () => pc.streamed.filter((argv) => argv.includes("--run"));
/** A setup on a dataset the form names, and what `jobs places` answers for it (`fails` holds any fixed answer). */
const placed = (...workers: PlacesWorker[]) => {
  const answer = setupAnswer();
  return { setup: () => ok({ ...answer, spec: { ...answer.spec, dataset: "sample_panel" } }), fails: { "jobs places": ok(placesData(workers)) } };
};
/** The setup passes its look-ahead check, and its run starts. */
async function passes() {
  await look();
  await waitFor(() => expect(started()).toHaveLength(1));
}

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
    expect(screen.getByText("Not available yet")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Data" })).getByText("Same bar")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Period" })).toHaveTextContent("All the data");
    expect(screen.getByRole("combobox", { name: "Bar" })).toHaveTextContent("1d");
    expect(screen.getByLabelText("Start")).toHaveValue("2024-01-01");
    expect(screen.getByLabelText("End")).toHaveValue("2024-06-30");
    expect(screen.getByRole("heading", { level: 3, name: "binance_spot" })).toBeInTheDocument();
    expect(screen.getByText("Passed")).toBeInTheDocument();
    expect(screen.getByText("Every run stores the resolved setup, the code version and the data snapshot.")).toBeInTheDocument();
    expect(screen.getAllByText("3 trials in 1 run, about 1 s").length).toBeGreaterThan(0);
  });

  it("the Data table shows the fields and the stamp of each dataset, and one that is missing opens its download", async () => {
    const answer = setupAnswer();
    const missing = { ...answer.spec.datasets[0]!, name: "acme.ticks", installed: false };
    openPage(SETUP, { setup: () => ok({ ...answer, spec: { ...answer.spec, datasets: [answer.spec.datasets[0]!, missing] } }) });
    const data = await screen.findByRole("table", { name: "Data" });
    const heads = within(data).getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(heads).toEqual(expect.arrayContaining(["Fields", "Stamped", "Read at"]));
    expect(within(data).getAllByText("open, high, low, close, volume")).toHaveLength(2);
    expect(within(data).getAllByText("bar end, UTC")).toHaveLength(2);
    // A dataset named `<owner>.<name>` comes from a community plugin.
    expect(within(data).getAllByText("Community example")).toHaveLength(1);
    fireEvent.click(within(data).getByRole("button", { name: "Install acme.ticks" }));
    await waitFor(() => expect(address()).toBe("/research/datasets/download?dataset=acme.ticks"));
  });

  it("a profile is a card with what a trade costs and when it closes", async () => {
    const answer = setupAnswer();
    const perp = { ...answer.spec.profiles[0]!, name: "binance_perp", fee_bps: -0.5, funding_bps: 1, leverage_cap: 20, perp: true, close_rule: "flat before the funding" };
    openPage(SETUP, { setup: () => ok({ ...answer, spec: { ...answer.spec, profiles: [perp] }, setup: { ...answer.setup, profiles: ["binance_perp"] } }) });
    const card = (await screen.findByRole("heading", { level: 3, name: "binance_perp" })).closest("[data-tone]") as HTMLElement;
    expect(within(card).getByText("-0.5 bps (a rebate)")).toBeInTheDocument();
    expect(within(card).getByText("1 bps per 8 h")).toBeInTheDocument();
    expect(within(card).getByText("20x")).toBeInTheDocument();
    expect(within(card).getByText("Close rule")).toBeInTheDocument();
    expect(within(card).getByText("flat before the funding")).toBeInTheDocument();
  });

  it("a target names its instrument and has Trade live off, and each card opens its place in the code", async () => {
    openPage(SETUP);
    await ready();
    const card = screen.getByRole("heading", { level: 3, name: "BTCUSDT" }).closest("[data-tone]") as HTMLElement;
    expect(within(card).getByText("Instrument")).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "Trade live BTCUSDT" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "In the code Profiles" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/setup_mom?tab=code"));
  });

  it("the params say their choices", async () => {
    openPage(SETUP);
    const params = await ready();
    expect(within(params).getByRole("columnheader", { name: "Choices" })).toBeInTheDocument();
    expect(within(params).getByText("long, short")).toBeInTheDocument();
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
    expect(screen.getByText(/Run grid is off: no parameter has Grid ticked/)).toBeInTheDocument();
    // An empty grid is asked as none, so the count is the engine's for no grid, not the code's own grid.
    await waitFor(() => expect(flagsOf(callsOf("alphas setup").at(-1), "--grid")).toEqual(["none"]));
    fireEvent.click(runOne());
    await passes();
    expect(started()[0]).toEqual(expect.arrayContaining(["--mode", "one", "--run"]));
    expect(flagsOf(started()[0], "--grid")).toEqual(["none"]);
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
    await passes();
    expect(started()[0]?.slice(-4)).toEqual(["--mode", "grid", "--run", "--confirm"]);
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
    await passes();
    await act(async () => pc.finish?.(fail("CONFIG_ERROR", "The grid is 240 trials.", { checks: [], trials: 240, needs_confirm: true })));
    const dialog = await screen.findByRole("dialog", { name: "Run 240 trials?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Run 240 trials" }));
    // the setup passed the look-ahead check a moment ago: it is not asked again
    await waitFor(() => expect(pc.streamed).toHaveLength(3));
    expect(pc.streamed[2]).toContain("--confirm");
  });
});

describe("the look-ahead check before a run (RA-10)", () => {
  const EVERY = /Every backtest checks for look-ahead before it runs\./;

  it("is asked with the values of the setup when Run grid is pressed, and a pass starts the run and says so in Checks", async () => {
    openPage(SETUP);
    await ready();
    expect(checks().getByText(EVERY)).toBeInTheDocument();
    expect(checks().queryByText(/^Look-ahead:/)).toBeNull();
    fireEvent.change(screen.getByLabelText("Start"), { target: { value: "2024-02-01" } });
    await waitFor(() => expect(flagsOf(callsOf("alphas setup").at(-1), "--from")).toEqual(["2024-02-01"]));
    press("Run grid");
    expect(await screen.findByText("Checking for look-ahead")).toBeInTheDocument();
    expect(runOne()).toBeDisabled();
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
    expect(flagsOf(pc.streamed[0], "--from")).toEqual(["2024-02-01"]);
    expect(flagsOf(pc.streamed[0], "--mode")).toEqual(["one"]);
    await passes();
    expect(started()[0]).toEqual(expect.arrayContaining(["--mode", "grid", "--run"]));
    expect(checks().getByText(PASSED.text)).toBeInTheDocument();
    expect(checks().getByText(EVERY)).toBeInTheDocument();
    expect(screen.queryByText("Checking for look-ahead")).toBeNull();
  });

  it("is asked without --on: it runs on the main, also when the run goes to a worker", async () => {
    openPage(SETUP, placed(placeRow(GPU)));
    await ready();
    await screen.findByText("Auto: only ready worker, gpu-box.");
    press("Run grid");
    await passes();
    expect(pc.streamed[0]).not.toContain("--on");
    expect(flagsOf(started()[0], "--on")).toEqual(["auto"]);
  });

  it("a refused one starts no job: the row stands in Checks and Run is off until the setup changes", async () => {
    openPage(SETUP);
    await ready();
    press("Run grid");
    await look(looked(PEEKS));
    expect(await checks().findByText(PEEKS.text)).toBeInTheDocument();
    expect(checks().getAllByText(PEEKS.text)).toHaveLength(1);
    expect(checks().getByText("Refused")).toBeInTheDocument();
    expect(checks().queryByText("Passed")).toBeNull();
    expect(screen.getByText("Run is off: 1 check is refused above.")).toBeInTheDocument();
    expect(runOne()).toBeDisabled();
    expect(screen.getByRole("button", { name: "Run grid" })).toBeDisabled();
    expect(started()).toEqual([]);
    fireEvent.change(screen.getByLabelText("Start"), { target: { value: "2024-02-01" } });
    await waitFor(() => expect(runOne()).toBeEnabled());
    expect(checks().queryByText(PEEKS.text)).toBeNull();
    // back to the setup that was refused: it still is
    fireEvent.change(screen.getByLabelText("Start"), { target: { value: "2024-01-01" } });
    await waitFor(() => expect(runOne()).toBeDisabled());
    expect(started()).toEqual([]);
  });

  it("a refusal goes when the code changes, and the new code is asked again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      openPage(SETUP);
      await ready();
      press("Run grid");
      await look(looked(PEEKS));
      await waitFor(() => expect(runOne()).toBeDisabled());
      await act(async () => vi.advanceTimersByTimeAsync(5100));
      expect(runOne()).toBeDisabled(); // the same code
      const base = setupAnswer();
      pc.setup = () => ok({ ...base, spec: { ...base.spec, source_hash: "aaaabbbbccccdddd" } });
      await act(async () => vi.advanceTimersByTimeAsync(5100));
      await waitFor(() => expect(runOne()).toBeEnabled());
      press("Run grid");
      await look(looked(PASSED, { ...base, spec: { ...base.spec, source_hash: "aaaabbbbccccdddd" } }), 1);
      await waitFor(() => expect(started()).toHaveLength(1));
    } finally {
      vi.useRealTimers();
    }
  });

  it("a setup that passed is not asked twice, by Run or Run grid; another setup is", async () => {
    openPage(SETUP);
    await ready();
    press("Run grid");
    await passes();
    await act(async () => pc.finish?.(ok({ run: { runs: [] } })));
    await waitFor(() => expect(runOne()).toBeEnabled());
    fireEvent.click(runOne());
    await waitFor(() => expect(started()).toHaveLength(2));
    expect(pc.streamed).toHaveLength(3);
    await act(async () => pc.finish?.(ok({ run: { runs: [] } })));
    fireEvent.change(screen.getByLabelText("Start"), { target: { value: "2024-02-01" } });
    await waitFor(() => expect(checks().queryByText(PASSED.text)).toBeNull());
    fireEvent.click(runOne());
    await look(looked(PASSED), 3);
    await waitFor(() => expect(started()).toHaveLength(3));
  });

  it("a skipped one starts the run and says why it was not tested", async () => {
    const skipped: Found = { status: "skipped", cells_checked: 1, bars_tested: 0, seconds: 0.1, text: "Look-ahead: not tested, because the data has fewer than two bars." };
    openPage(SETUP);
    await ready();
    fireEvent.click(runOne());
    await look(looked(skipped));
    await waitFor(() => expect(started()).toHaveLength(1));
    expect(checks().getByText(skipped.text)).toBeInTheDocument();
    expect(checks().getByText("Not tested")).toBeInTheDocument();
  });

  it("Stop cancels it, and nothing starts, not even when the answer comes after", async () => {
    openPage(SETUP);
    await ready();
    press("Run grid");
    await screen.findByText("Checking for look-ahead");
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    press("Stop");
    await waitFor(() => expect(pc.cancelled).toBe(1));
    await act(async () => pc.finish?.(looked(PASSED)));
    expect(await screen.findByText("The run did not start. The look-ahead check was stopped.")).toBeInTheDocument();
    expect(started()).toEqual([]);
    expect(runOne()).toBeEnabled();
  });

  it.each([
    ["an alpha that raises", fail("ALPHA_ERROR", "alpha 'setup_mom' raised ValueError: no such column"), "The run did not start. alpha 'setup_mom' raised ValueError: no such column"],
    ["an evaluation past the limit", fail("ALPHA_ERROR", "one evaluation of the alpha took more than 600 s in the look-ahead check."), "The run did not start. one evaluation of the alpha took more than 600 s in the look-ahead check."],
    ["an answer without the check", ok(setupAnswer()), "The run did not start. The look-ahead check gave no answer."],
  ])("%s is said in the run bar and nothing starts", async (_what, envelope, text) => {
    openPage(SETUP);
    await ready();
    press("Run grid");
    await look(envelope);
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(started()).toEqual([]);
    expect(runOne()).toBeEnabled();
  });

  /** Ends the streamed command without an answer: the connection is lost, or the request was given up. */
  const lose = (why: Error) => act(async () => pc.finish?.(Promise.reject(why) as never));

  it("a connection lost during the check is said in the run bar, and Run works again", async () => {
    openPage(SETUP);
    await ready();
    press("Run grid");
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    await lose(new TypeError("network error"));
    expect(await screen.findByText("The run did not start. network error")).toBeInTheDocument();
    expect(started()).toEqual([]);
    expect(runOne()).toBeEnabled();
  });

  it("Stop before the first line of the check gives the request up, and Run works again", async () => {
    openPage(SETUP);
    await ready();
    press("Run grid");
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    press("Stop");
    await lose(new DOMException("signal is aborted without reason", "AbortError"));
    expect(await screen.findByText("The run did not start. The look-ahead check was stopped.")).toBeInTheDocument();
    expect(started()).toEqual([]);
    expect(runOne()).toBeEnabled();
  });

  it("a refusal of a setup that was changed meanwhile is said in the run bar", async () => {
    openPage(SETUP);
    await ready();
    press("Run grid");
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    fireEvent.change(screen.getByLabelText("Start"), { target: { value: "2024-02-01" } });
    await look(looked(PEEKS));
    expect(await screen.findByText(`The run did not start. ${PEEKS.text}`)).toBeInTheDocument();
    expect(started()).toEqual([]);
    expect(runOne()).toBeEnabled();
  });

  it("leaving the tab while it runs cancels it and starts nothing", async () => {
    openPage(SETUP);
    await ready();
    press("Run grid");
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    fireEvent.click(screen.getByRole("tab", { name: "Results" }));
    await waitFor(() => expect(pc.cancelled).toBe(1));
    await act(async () => pc.finish?.(looked(PASSED)));
    expect(started()).toEqual([]);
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
    await passes();
    expect(flagsOf(started()[0], "--profile")).toEqual(["binance_spot", "bybit_spot"]);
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

  it("is drawn only for more than one cell: one symbol under one profile says how it went in the run bar", async () => {
    openPage(SETUP);
    await ready();
    expect(screen.queryByRole("table", { name: "Run matrix" })).toBeNull();
    press("Run grid");
    await passes();
    await act(async () => pc.emit?.({ event: "cell", key: "BTCUSDT|binance_spot", cell: { status: "running", done: 1, total: 3 } }));
    expect(await screen.findByRole("progressbar", { name: "Trials done" })).toBeInTheDocument();
    await act(async () => pc.emit?.({ event: "cell", key: "BTCUSDT|binance_spot", cell: { status: "done", sharpe: 1.2, trials: 3, best: "window=15", best_params: { window: 15 }, run_id: "r_cell0001" } }));
    expect(await screen.findByText("Best of 3 trials: Sharpe ratio 1.20 at window=15")).toBeInTheDocument();
    press("Open run r_cell0001");
    await waitFor(() => expect(address()).toBe("/research/runs/r_cell0001"));
  });

  it("the runs a finished run stored are marked New on Results", async () => {
    openPage(SETUP);
    await ready();
    press("Run grid");
    await passes();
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
    await passes();
    press("Stop");
    expect(pc.cancelled).toBe(1);
  });

  it("a run that fails says why", async () => {
    openPage(SETUP);
    await ready();
    press("Run grid");
    await passes();
    await act(async () => pc.finish?.(fail("DATA_ERROR", "The panel has no close.", { checks: [], trials: null, needs_confirm: false })));
    // No cell had begun: the run did not start.
    expect(await screen.findByText("The run did not start. The panel has no close.")).toBeInTheDocument();
    cleanup();
    openPage(SETUP);
    await ready();
    press("Run grid");
    await passes();
    await act(async () => pc.emit?.({ event: "cell", key: "BTCUSDT|binance_spot", cell: { status: "running", done: 1, total: 3 } }));
    await act(async () => pc.finish?.(fail("DATA_ERROR", "The panel has no close.", { checks: [], trials: null, needs_confirm: false })));
    expect(await screen.findByText("The run did not finish. The panel has no close.")).toBeInTheDocument();
  });

  it("the last profile can be removed: the engine refuses no profile and Run is off; another one is added", async () => {
    const noProfile = setupAnswer({ checks: [{ id: "profile", kind: "profile", severity: "refused", text: "No profile: a run needs at least one." }] });
    openPage(SETUP, { setup: (argv) => ok(flagsOf(argv, "--profile").includes("none") ? noProfile : setupAnswer()) });
    await ready();
    press("Remove binance_spot");
    expect(await screen.findByText(/No profile is chosen/)).toBeInTheDocument();
    await waitFor(() => expect(flagsOf(callsOf("alphas setup").at(-1), "--profile")).toEqual(["none"]));
    expect(await checks().findByText("No profile: a run needs at least one.")).toBeInTheDocument();
    expect(runOne()).toBeDisabled();
    expect(screen.getByRole("button", { name: "Run grid" })).toBeDisabled();
    fireEvent.click(screen.getByRole("combobox", { name: "Add a profile" }));
    fireEvent.click(await screen.findByRole("option", { name: "bybit_spot" }));
    await waitFor(() => expect(flagsOf(callsOf("alphas setup").at(-1), "--profile")).toEqual(["bybit_spot"]));
    await waitFor(() => expect(runOne()).toBeEnabled());
  });
});

/** The answer for a two-leg book: a spot leg and a perpetual leg, each with its profile. */
function legged(over: Partial<SetupAnswer> = {}): SetupAnswer {
  const base = setupAnswer();
  const leg = { id: "leg1", target: "binance:spot:BTCUSDT", side: "long", profile: "binance_spot", weight: 0.5, leverage: 1, funding: null, dataset: null, bar: "1d" };
  return {
    ...base,
    spec: { ...base.spec, legs: [leg, { ...leg, id: "leg2", side: "short", profile: "bybit_spot" }] },
    setup: { ...base.setup, profiles: ["binance_spot", "bybit_spot"], legs: [{ id: "leg1", profile: "binance_spot", leverage: 1 }, { id: "leg2", profile: "bybit_spot", leverage: 1 }] },
    ...over,
  };
}

describe("time, bar, alignment and legs", () => {
  it("a Period sets the dates and a Bar is asked with --bar", async () => {
    const answer = setupAnswer();
    const bars = { ...answer, spec: { ...answer.spec, time: { ...answer.spec.time, bars: ["1d", "4h"] } } };
    openPage(SETUP, { setup: () => ok(bars) });
    await ready();
    fireEvent.click(screen.getByRole("combobox", { name: "Period" }));
    fireEvent.click(await screen.findByRole("option", { name: "Last 30 days" }));
    expect(screen.getByLabelText("Start")).toHaveValue("2024-05-31");
    fireEvent.click(screen.getByRole("combobox", { name: "Bar" }));
    fireEvent.click(await screen.findByRole("option", { name: "4h" }));
    await waitFor(() => expect(flagsOf(callsOf("alphas setup").at(-1), "--bar")).toEqual(["4h"]));
    const asked = callsOf("alphas setup").at(-1);
    expect([flagsOf(asked, "--from"), flagsOf(asked, "--to")]).toEqual([["2024-05-31"], ["2024-06-30"]]);
    fireEvent.change(screen.getByLabelText("Start"), { target: { value: "2024-03-03" } });
    expect(screen.getByRole("combobox", { name: "Period" })).toHaveTextContent("Custom");
  });

  it("a coarser dataset with no alignment rule shows None declared and the bars it drops", async () => {
    const answer = setupAnswer();
    const dataset = { ...answer.spec.datasets[0]!, name: "SLOW", bar: "1d", alignment: null, dropped_bars: 69 };
    const unaligned = setupAnswer({
      spec: { ...answer.spec, datasets: [answer.spec.datasets[0]!, dataset] },
      checks: [{ id: "alignment:SLOW", kind: "alignment", severity: "refused", text: "SLOW has no alignment rule for the 60m bars: 69 bars would be dropped, never filled forward." }],
    });
    openPage(SETUP, { setup: () => ok(unaligned) });
    const data = await screen.findByRole("table", { name: "Data" });
    expect(within(data).getByText("None declared")).toBeInTheDocument();
    expect(within(data).getByText("69 bars dropped")).toBeInTheDocument();
    expect(runOne()).toBeDisabled();
  });

  it("a leg's profile and leverage are edited, with the cap as a hint and the engine's refusal above it", async () => {
    const above = legged({ checks: [{ id: "leverage:leg1", kind: "leverage", severity: "refused", text: "Leverage 3x on long BTCUSDT is above the 1x cap of profile binance_spot.", reason: "above_cap" }] });
    openPage(SETUP, { setup: (argv) => ok(flagsOf(argv, "--leg-leverage").length > 0 ? above : legged()) });
    await ready();
    expect(screen.getByText("Legs open and close together")).toBeInTheDocument();
    expect(screen.getAllByText("A spot leg pays no funding.")).toHaveLength(2);
    expect(screen.getAllByText("The profile caps it at 1x")).toHaveLength(2);
    fireEvent.change(screen.getByLabelText("Leverage of the long leg"), { target: { value: "3" } });
    await waitFor(() => expect(flagsOf(callsOf("alphas setup").at(-1), "--leg-leverage")).toEqual(["leg1=3"]));
    expect(await screen.findByText("Above the profile's cap")).toBeInTheDocument();
    expect(runOne()).toBeDisabled();
    fireEvent.click(screen.getByRole("combobox", { name: "Profile of the short leg" }));
    fireEvent.click(await screen.findByRole("option", { name: "binance_spot" }));
    await waitFor(() => expect(flagsOf(callsOf("alphas setup").at(-1), "--leg-profile")).toEqual(["leg2=binance_spot"]));
  });
});

describe("Run on", () => {

  it("with no worker it runs here and sends no --on", async () => {
    openPage(SETUP, placed());
    await ready();
    expect(await screen.findByText("No workers: this runs on the main.")).toBeInTheDocument();
    press("Run grid");
    await passes();
    expect(started()[0]).not.toContain("--on");
  });

  it("with one ready worker the run goes there with --on auto, and Open job opens the job the main placed", async () => {
    openPage(SETUP, placed(placeRow(GPU)));
    await ready();
    expect(await screen.findByText("Auto: only ready worker, gpu-box.")).toBeInTheDocument();
    press("Run grid");
    await passes();
    expect(flagsOf(started()[0], "--on")).toEqual(["auto"]);
    await act(async () => pc.emit?.({ event: "notice", message: "placement: only ready worker: gpu-box (job j_setup0001)" }));
    expect(await screen.findByText("Running on gpu-box.")).toBeInTheDocument();
    press("Open job j_setup0001");
    await waitFor(() => expect(address()).toBe("/jobs/j_setup0001"));
  });

  it("a worker named by the person is sent by its id", async () => {
    openPage(SETUP, placed(placeRow(GPU)));
    await ready();
    await screen.findByText("Auto: only ready worker, gpu-box.");
    fireEvent.click(screen.getByRole("combobox", { name: /Run on/ }));
    fireEvent.click(await screen.findByRole("option", { name: /gpu-box/ }));
    expect(await screen.findByText("Named by you: gpu-box.")).toBeInTheDocument();
    fireEvent.click(runOne());
    await passes();
    expect(flagsOf(started()[0], "--on")).toEqual([GPU.id]);
  });

  it("asks where this setup may run on the dataset its start sends, and says which one the main sends first", async () => {
    openPage(SETUP, placed(placeRow(GPU, LACKS_DATASET)));
    await ready();
    expect(await screen.findByText("gpu-box has no dataset vnx-1d: the main sends it when the job starts.")).toBeInTheDocument();
    expect(callsOf("jobs places")).toEqual([["jobs", "places", "setup", "--alpha", "setup_mom", "--dataset", "sample_panel"]]);
    press("Run grid");
    await passes();
    expect(flagsOf(started()[0], "--dataset")).toEqual(["sample_panel"]);
    expect(flagsOf(started()[0], "--on")).toEqual(["auto"]);
  });

  it("the alpha's own data names no dataset: the main says why it cannot travel, and the run stays here", async () => {
    openPage(SETUP, { fails: { "jobs places": fail("CONFIG_ERROR", "name a dataset with --dataset to run on a worker") } });
    await ready();
    expect(await screen.findByText("The workers could not be read: name a dataset with --dataset to run on a worker. It runs on this main.")).toBeInTheDocument();
    expect(callsOf("jobs places")).toEqual([["jobs", "places", "setup", "--alpha", "setup_mom"]]);
    press("Run grid");
    await passes();
    expect(started()[0]).not.toContain("--on");
  });
});
