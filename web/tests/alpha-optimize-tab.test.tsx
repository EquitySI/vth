import { act, cleanup, configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { setTransport } from "../src/api/transport";
import { address, callsOf, fail, flagsOf, ok, openPage, optimizationRow, pc, runRow, setupAnswer } from "./fixtures/alphaPage";
import { GPU, placeRow, placesData } from "./fixtures/workers";

// The Optimize tab (`?tab=optimize`) on a fake PC: the optimizations of this alpha, and Run optimize, whose form is filled
// from the alpha's declaration (`alphas setup`): the grid the code declares, by its step, and nothing invented for a
// parameter the code gives no bounds. The engine counts the trials; above the cap Start asks first.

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

const OPTIMIZE = "/research/alphas/setup_mom?tab=optimize";
/** What `jobs places` answers with one ready worker (`fails` holds any fixed answer of a command). */
const READY = ok(placesData([placeRow(GPU)]));
const form = () => screen.findByRole("table", { name: "Parameters to search" });
const previews = () => pc.calls.filter((argv) => argv[0] === "optimize" && argv.includes("--preview"));
const startButton = () => screen.getByRole("button", { name: "Start" });

describe("the form from the declaration", () => {
  it("searches the grid the code declares by its step, and keeps the rest at their defaults", async () => {
    openPage(OPTIMIZE, { runs: [runRow("r_latest00")] });
    const table = await form();
    expect(screen.getByLabelText("window from")).toHaveValue("10");
    expect(screen.getByLabelText("window to")).toHaveValue("20");
    expect(screen.getByLabelText("window step")).toHaveValue("5");
    // scale has bounds and no grid: it waits at its default; side has no bounds: it stays fixed.
    expect(screen.getByLabelText("Value of scale")).toHaveValue("1");
    expect(screen.getByLabelText("Value of side")).toHaveValue("long");
    expect(within(table).getByText("int, default 10, 5 to 40 step 5")).toBeInTheDocument();
    await waitFor(() => expect(previews().length).toBeGreaterThan(0));
    const asked = previews().at(-1);
    expect(flagsOf(asked, "--alpha")).toEqual(["setup_mom"]);
    expect(flagsOf(asked, "--grid")).toEqual(expect.arrayContaining(["window=10..20:5", "scale=1"]));
    expect(flagsOf(asked, "--profile")).toEqual(["binance_spot"]);
  });

  it("a change to the range is counted again", async () => {
    openPage(OPTIMIZE, { runs: [] });
    await form();
    await waitFor(() => expect(previews().length).toBeGreaterThan(0));
    const before = previews().length;
    fireEvent.change(screen.getByLabelText("window to"), { target: { value: "40" } });
    await waitFor(() => expect(previews().length).toBeGreaterThan(before));
    expect(flagsOf(previews().at(-1), "--grid")).toContain("window=10..40:5");
  });
});

describe("a true or false parameter", () => {
  it("is a choice of the two, not a text", async () => {
    const flag = { name: "invert", kind: "bool", default: false, choices: null, min: null, max: null, step: null, grid_from: null, grid_to: null };
    openPage(OPTIMIZE, { runs: [], row: { params: [{ name: "invert", type: "bool", default: false, choices: null }] }, setup: () => ok(setupAnswer({ spec: { ...setupAnswer().spec, params: [flag] } })) });
    await form();
    fireEvent.click(screen.getByRole("combobox", { name: "Value of invert" }));
    fireEvent.click(await screen.findByRole("option", { name: "true" }));
    await waitFor(() => expect(flagsOf(previews().at(-1), "--grid")).toContain("invert=true"));
  });
});

describe("loading", () => {
  it("draws the list and the settings as loading parts", async () => {
    openPage(OPTIMIZE, { gates: { "metrics list": () => new Promise<void>(() => undefined) } });
    expect(await screen.findByRole("status", { name: "Loading the optimizations of this alpha" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the settings" })).toBeInTheDocument();
  });
});

describe("the optimizations of the alpha", () => {
  it("shows the best Sharpe ratio of each, on the test side", async () => {
    openPage(OPTIMIZE, { runs: [optimizationRow("o_newest00")] });
    const list = await screen.findByRole("table", { name: "Optimize runs of setup_mom" });
    expect(within(list).getByRole("columnheader", { name: /^Best Sharpe ratio/ })).toBeInTheDocument();
    expect(within(list).getByText("0.70")).toBeInTheDocument();
  });

  it("lists them, newest first, with the form closed until Run optimize", async () => {
    openPage(OPTIMIZE, { runs: [optimizationRow("o_newest00"), runRow("r_latest00")] });
    const list = await screen.findByRole("table", { name: "Optimize runs of setup_mom" });
    expect(within(list).getByRole("button", { name: "o_newest00, open its trials" })).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Parameters to search" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Run optimize" }));
    expect(await form()).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^All \d+ runs$/ })).toBeNull();
  });

  it("shows the newest five, and a link to all of them in the Optimize list", async () => {
    const seven = Array.from({ length: 7 }, (_, at) => optimizationRow(`o_run0000${at}`, { created: `2026-12-0${7 - at}T00:00:00Z` }));
    openPage(OPTIMIZE, { runs: seven });
    const list = await screen.findByRole("table", { name: "Optimize runs of setup_mom" });
    expect(within(list).getAllByRole("button", { name: /, open its trials$/ })).toHaveLength(5);
    fireEvent.click(screen.getByRole("button", { name: "All 7 runs" }));
    await waitFor(() => expect(address()).toBe("/research/optimize?alpha=setup_mom&period=all"));
  });

  it("opens an optimization's trials", async () => {
    openPage(OPTIMIZE, { runs: [optimizationRow("o_newest00")] });
    fireEvent.click(await screen.findByRole("button", { name: "o_newest00, open its trials" }));
    await waitFor(() => expect(address()).toBe("/research/optimize/o_newest00"));
  });

  it("an alpha that is not in the library cannot be optimized", async () => {
    openPage("/research/alphas/other?tab=optimize");
    expect(await screen.findByText("This alpha cannot be optimized")).toBeInTheDocument();
  });
});

describe("starting", () => {
  it("starts the optimization and shows it in the tab, under the list", async () => {
    openPage(OPTIMIZE, { runs: [] });
    await form();
    await waitFor(() => expect(startButton()).toBeEnabled());
    fireEvent.click(startButton());
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    expect(pc.streamed[0]?.[0]).toBe("optimize");
    expect(pc.streamed[0]).not.toContain("--preview");
    expect(pc.streamed[0]).not.toContain("--on");
    expect(flagsOf(pc.streamed[0], "--grid")).toContain("window=10..20:5");
    pc.runs = [optimizationRow("o_started0", { state: "running", metrics: null })];
    expect(await screen.findByRole("progressbar", { name: "Trials tried" }, { timeout: 8000 })).toBeInTheDocument();
    expect(address()).toBe(OPTIMIZE);
    expect(screen.queryByRole("table", { name: "Parameters to search" })).toBeNull();
    // Its title, its settings and its charts are on its own page.
    expect(screen.queryByRole("heading", { name: "Optimization o_started0" })).toBeNull();
    expect(screen.queryByText("Settings")).toBeNull();
    // When it ends the list above says so, and Open the page leads to the rest.
    pc.runs = [optimizationRow("o_started0")];
    await act(async () => pc.finish?.({ ok: true, schema: "vt.optimize.v1", data: { run_id: "o_started0" } }));
    fireEvent.click(await screen.findByRole("button", { name: "Open the page optimization o_started0" }, { timeout: 8000 }));
    await waitFor(() => expect(address()).toBe("/research/optimize/o_started0"));
  });

  it("the list above shows the end of the run started here", async () => {
    openPage(OPTIMIZE, { runs: [] });
    await form();
    await waitFor(() => expect(startButton()).toBeEnabled());
    fireEvent.click(startButton());
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    pc.runs = [optimizationRow("o_started0", { state: "running", metrics: null })];
    const list = await screen.findByRole("table", { name: "Optimize runs of setup_mom" }, { timeout: 8000 });
    expect(await within(list).findByText("Running")).toBeInTheDocument();
    await screen.findByRole("progressbar", { name: "Trials tried" }, { timeout: 8000 });
    pc.runs = [optimizationRow("o_started0")];
    await act(async () => pc.finish?.({ ok: true, schema: "vt.optimize.v1", data: { run_id: "o_started0" } }));
    expect(await within(list).findByText("Finished")).toBeInTheDocument();
  });

  it("asks first when the grid is above the cap, and runs every trial on yes", async () => {
    openPage(OPTIMIZE, { runs: [], combinations: 320 });
    await form();
    await waitFor(() => expect(startButton()).toBeEnabled());
    fireEvent.click(startButton());
    const dialog = await screen.findByRole("dialog", { name: "This grid is above the cap" });
    expect(within(dialog).getByText(/^Run tries all 320: the engine cannot keep only the first 200\./)).toBeInTheDocument();
    expect(pc.streamed).toEqual([]);
    fireEvent.click(within(dialog).getByRole("button", { name: "Change the grid" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(pc.streamed).toEqual([]);
    fireEvent.click(startButton());
    fireEvent.click(within(await screen.findByRole("dialog", { name: "This grid is above the cap" })).getByRole("button", { name: "Run 320 trials" }));
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
  });

  it("says why it did not start, and keeps the settings", async () => {
    openPage(OPTIMIZE, { runs: [] });
    await form();
    await waitFor(() => expect(startButton()).toBeEnabled());
    fireEvent.click(startButton());
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    await act(async () => pc.finish?.({ ok: false, schema: "vt.error.v1", error: { code: "CONFIG_ERROR", message: "the alpha has no data" } }));
    expect(await screen.findByText("The optimization did not start")).toBeInTheDocument();
    expect(screen.getByLabelText("window to")).toHaveValue("20");
  });
});

describe("an earlier optimization's settings", () => {
  const earlier = () => optimizationRow("o_earlier0", { request: { ...optimizationRow("x").request, grid: { window: "15..35:5" }, objective: "total_return" }, metrics: { ...(optimizationRow("x").metrics as object), objective: "total_return" } });

  it("?from= fills the form with its settings and says so", async () => {
    openPage(`${OPTIMIZE}&from=o_earlier0`, { runs: [earlier()] });
    await form();
    expect(screen.getByText("Settings of o_earlier0")).toBeInTheDocument();
    expect(screen.getByText(/^These are the settings of that optimization\./)).toBeInTheDocument();
    expect(screen.getByLabelText("window from")).toHaveValue("15");
    expect(screen.getByLabelText("window to")).toHaveValue("35");
  });

  it("Change settings in a row's menu reads its settings into the form", async () => {
    openPage(OPTIMIZE, { runs: [earlier()] });
    await screen.findByRole("table", { name: "Optimize runs of setup_mom" });
    expect(screen.queryByRole("table", { name: "Parameters to search" })).toBeNull();
    fireEvent.click(await screen.findByRole("button", { name: "Actions of o_earlier0" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Change settings" }));
    await form();
    expect(screen.getByLabelText("window from")).toHaveValue("15");
    expect(callsOf("runs show").map((argv) => argv[2])).toContain("o_earlier0");
  });

  it("Start again in a row's menu starts it with its own settings, without the form", async () => {
    openPage(OPTIMIZE, { runs: [earlier()] });
    await screen.findByRole("table", { name: "Optimize runs of setup_mom" });
    fireEvent.click(await screen.findByRole("button", { name: "Actions of o_earlier0" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Start again" }));
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    expect(flagsOf(pc.streamed[0], "--grid")).toContain("window=15..35:5");
    expect(flagsOf(pc.streamed[0], "--objective")).toEqual(["total_return"]);
  });
});

describe("Run on", () => {
  it("asks where an optimization of this alpha on the dataset its start sends may run", async () => {
    openPage(OPTIMIZE, { runs: [], fails: { "jobs places": READY } });
    await form();
    await screen.findByText("Auto: only ready worker, gpu-box.");
    expect(callsOf("jobs places")).toEqual([["jobs", "places", "optimize", "--alpha", "setup_mom", "--dataset", "sample_panel"]]);
    await waitFor(() => expect(startButton()).toBeEnabled());
    fireEvent.click(startButton());
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    expect(flagsOf(pc.streamed[0], "--dataset")).toEqual(["sample_panel"]);
  });

  it("an alpha that names its own data has no dataset to ask with: it runs here, with the main's reason and no --on", async () => {
    const refused = fail("CONFIG_ERROR", "name a dataset with --dataset to run on a worker");
    openPage(OPTIMIZE, { runs: [], row: { data: { instruments: ["vnx-1d", "btc-1h"], start: "2024-01-01", end: "2024-06-30" } }, fails: { "jobs places": refused } });
    await form();
    expect(await screen.findByText("The workers could not be read: name a dataset with --dataset to run on a worker. It runs on this main.")).toBeInTheDocument();
    expect(callsOf("jobs places")).toEqual([["jobs", "places", "optimize", "--alpha", "setup_mom"]]);
    await waitFor(() => expect(startButton()).toBeEnabled());
    fireEvent.click(startButton());
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    expect(pc.streamed[0]).not.toContain("--on");
  });

  it("with one ready worker the optimization goes there with --on auto, and the job opens from its line", async () => {
    openPage(OPTIMIZE, { runs: [], fails: { "jobs places": READY } });
    await form();
    expect(await screen.findByText("Auto: only ready worker, gpu-box.")).toBeInTheDocument();
    await waitFor(() => expect(startButton()).toBeEnabled());
    expect(screen.getByText(/It runs on gpu-box\./)).toBeInTheDocument();
    fireEvent.click(startButton());
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    expect(flagsOf(pc.streamed[0], "--on")).toEqual(["auto"]);
    await act(async () => pc.emit?.({ event: "notice", message: "placement: only ready worker: gpu-box (job j_opt00001)" }));
    fireEvent.click(await screen.findByRole("button", { name: "Open job j_opt00001" }));
    await waitFor(() => expect(address()).toBe("/jobs/j_opt00001"));
  });
});
