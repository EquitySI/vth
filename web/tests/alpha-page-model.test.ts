import { describe, expect, it } from "vitest";
import { alphaSetupArgv } from "../src/api/alphas";
import type { RunRow } from "../src/api/runs-types";
import type { OptimizeOptions } from "../src/design/contract/optimize";
import { draftFromSpec, declaredText, needsCapAnswer, paramFromSpec, tabReducer } from "../src/screens/alpha-detail/optimize/optimizeModel";
import { failedOf, latestOf, pageAddress, pageRunOf, pageTabOf, pageTabs, paramChips, runsPage } from "../src/screens/alpha-detail/pageModel";
import { askOf, cellOf, cellsOf, initialModel, planText, reducer, refusedFor, runBlock } from "../src/screens/alpha-detail/setup/setupModel";
import { initialModel as initialForm } from "../src/screens/optimize/form";
import { PARAMS, optimizationRow, plan, runRow, setupAnswer } from "./fixtures/alphaPage";

// The pure parts of the alpha page: its tabs and addresses, its runs, the Setup tab's draft and what it asks
// `alphas setup`, and the Optimize form filled from the declaration.

const row = (value: Record<string, unknown>) => value as unknown as RunRow;

describe("the tabs", () => {
  it("shows Code only when it is the tab open", () => {
    expect(pageTabs("results").map((tab) => tab.id)).toEqual(["results", "setup", "optimize"]);
    expect(pageTabs("code").map((tab) => tab.id)).toEqual(["results", "setup", "optimize", "code"]);
  });

  it("reads the tab of the address; an old Studio address opens the code", () => {
    expect(pageTabOf(new URLSearchParams(""))).toBe("results");
    expect(pageTabOf(new URLSearchParams("tab=setup"))).toBe("setup");
    expect(pageTabOf(new URLSearchParams("tab=nonsense"))).toBe("results");
    expect(pageTabOf(new URLSearchParams("panel=problems"))).toBe("code");
    expect(pageTabOf(new URLSearchParams("run=r_1"))).toBe("code");
  });

  it("writes Results as the bare address", () => {
    expect(pageAddress("a b", "results")).toBe("/research/alphas/a%20b");
    expect(pageAddress("mom", "optimize")).toBe("/research/alphas/mom?tab=optimize");
  });
});

describe("the runs", () => {
  it("reads the kind, the period and the params of a row", () => {
    const run = pageRunOf(row(runRow("r_1")));
    expect(run).toMatchObject({ id: "r_1", kind: "backtest", from: "2024-01-01", to: "2024-06-30", params: { window: 20, scale: 1 } });
    const opt = pageRunOf(row(optimizationRow("o_1")));
    expect(opt.kind).toBe("optimization");
    expect(opt.metrics).toBeNull();
    expect(pageRunOf(row(runRow("r_2", { state: "weird" }))).state).toBe("failed");
  });

  it("the latest is the newest backtest that succeeded; failed is the newest that ended, when it failed", () => {
    const runs = [runRow("o_1", { kind: "optimization" }), runRow("r_f", { state: "failed" }), runRow("r_ok")].map((value) => pageRunOf(row(value)));
    expect(latestOf(runs)?.id).toBe("r_ok");
    expect(failedOf(runs)?.id).toBe("r_f");
    expect(failedOf(runs.slice(2))).toBeNull();
  });

  it("pages the runs ten at a time and keeps the page inside the pages there are", () => {
    const ids = Array.from({ length: 23 }, (_, at) => at);
    expect(runsPage(ids, 3)).toEqual({ rows: [20, 21, 22], page: 3, pages: 3 });
    expect(runsPage(ids, 9).page).toBe(3);
    expect(runsPage([], 1)).toEqual({ rows: [], page: 1, pages: 1 });
  });

  it("shows three params as chips and counts the rest", () => {
    expect(paramChips({ a: 1, b: [1, 2], c: "x", d: true })).toEqual({ shown: ["a=1", "b=1..2", "c=x"], more: 1, all: "a=1, b=1..2, c=x, d=true" });
  });
});

describe("the setup", () => {
  it("asks only what changed, and no grid in mode one", () => {
    const answer = setupAnswer();
    const model = reducer(reducer(initialModel(answer), { type: "value", name: "scale", text: "1.5" }), { type: "end", text: "2024-05-31" });
    expect(askOf(answer.spec, model.draft, "one")).toEqual({
      dataset: null,
      values: { scale: "1.5" },
      grid: null,
      start: "2024-01-01",
      end: "2024-05-31",
      profiles: ["binance_spot"],
      mode: "one",
    });
    expect(askOf(answer.spec, model.draft, "grid").grid).toEqual({ window: [10, 20] });
  });

  it("a ticked choice runs all its choices, and grid mode with nothing ticked asks one", () => {
    const answer = setupAnswer();
    const ticked = reducer(reducer(initialModel(answer), { type: "gridOn", name: "side", on: true }), { type: "gridOn", name: "window", on: false });
    expect(askOf(answer.spec, ticked.draft, "grid").grid).toEqual({ side: [0, 0] });
    const none = reducer(ticked, { type: "gridOn", name: "side", on: false });
    expect(askOf(answer.spec, none.draft, "grid")).toMatchObject({ grid: null, mode: "one" });
  });

  it("writes the argv of `alphas setup`", () => {
    expect(alphaSetupArgv("m", { dataset: "d", values: { a: "1" }, grid: { w: [5, 10] }, start: "2024-01-01", end: null, profiles: ["p", "q"], mode: "grid" }, { confirm: true })).toEqual([
      "alphas", "setup", "m", "--dataset", "d", "--param", "a=1", "--grid", "w=5..10", "--from", "2024-01-01", "--profile", "p", "--profile", "q", "--mode", "grid", "--run", "--confirm",
    ]);
  });

  it("keeps the last profile, and adds a profile once", () => {
    const model = initialModel(setupAnswer());
    expect(reducer(model, { type: "profileRemove", name: "binance_spot" }).draft.profiles).toEqual(["binance_spot"]);
    const two = reducer(reducer(model, { type: "profileAdd", name: "bybit_spot" }), { type: "profileAdd", name: "bybit_spot" });
    expect(two.draft.profiles).toEqual(["binance_spot", "bybit_spot"]);
    expect(cellsOf(setupAnswer().spec, two.draft).map((cell) => cell.key)).toEqual(["BTCUSDT|binance_spot", "BTCUSDT|bybit_spot"]);
  });

  it("a book's legs make one cell", () => {
    const answer = setupAnswer();
    const leg = { id: "l", target: "t", side: "long", profile: "binance_spot", weight: 1, leverage: 1, funding: null, dataset: null, bar: "1d" };
    const spec = { ...answer.spec, legs: [leg, { ...leg, id: "s", side: "short", profile: "bybit_perp" }] };
    expect(cellsOf(spec, initialModel(answer).draft)).toEqual([{ key: "BTCUSDT|binance_spot + bybit_perp", symbol: "BTCUSDT", profile: "binance_spot + bybit_perp" }]);
  });

  it("follows a run, cell by cell", () => {
    const answer = setupAnswer();
    const started = reducer(initialModel(answer), { type: "starting", mode: "grid", cells: cellsOf(answer.spec, initialModel(answer).draft) });
    expect(started.run.cells).toEqual({ "BTCUSDT|binance_spot": { status: "queued" } });
    const done = reducer(started, { type: "cell", key: "BTCUSDT|binance_spot", cell: cellOf({ status: "done", sharpe: 1.2, trials: 3, best: "window=15", run_id: "r_1" }) });
    expect(done.run.cells["BTCUSDT|binance_spot"]).toEqual({ status: "done", sharpe: 1.2, trials: 3, best: "window=15", run_id: "r_1" });
    expect(cellOf({ status: "refused", reason: "no data" })).toEqual({ status: "refused", reason: "no data" });
    expect(cellOf({ status: "odd" })).toEqual({ status: "queued" });
    expect(reducer(done, { type: "finished", runs: ["r_1"] }).run).toMatchObject({ phase: "done", runs: ["r_1"] });
  });

  it("says the size of a run and why it is off; the cap only stops a grid", () => {
    expect(planText(plan("one", 1))).toBe("1 trial, about 1 s");
    expect(planText(plan("grid", 6, 2))).toBe("2 runs x 3 trials = 6 trials, about 1 s");
    expect(planText({ ...plan("grid", 600, 12), seconds_estimate: 540 })).toBe("12 runs x 50 trials = 600 trials, about 9 min");
    const capped = setupAnswer({ checks: [{ id: "cap", kind: "cap", severity: "refused", text: "Above 5000." }, { id: "dates", kind: "dates", severity: "flagged", text: "x" }] });
    expect(refusedFor(capped, "one")).toEqual([]);
    expect(refusedFor(capped, "grid")).toEqual(["Above 5000."]);
    expect(runBlock([])).toBeNull();
    expect(runBlock(["a", "b"])).toBe("Run is off: 2 checks are refused above.");
  });
});

describe("the optimize form from the declaration", () => {
  const OPTIONS: OptimizeOptions = {
    alphas: [
      {
        name: "setup_mom",
        params: [
          { name: "window", type: "int", default: 10 },
          { name: "scale", type: "float", default: 1 },
          { name: "side", type: "str", default: "long" },
        ],
        data: { datasets: ["sample_panel"], symbols: 1, start: "2024-01-01", end: "2024-06-30" },
      },
    ],
    objectives: [{ key: "sharpe_ratio", description: "Sharpe" }],
    profiles: ["binance_spot", "bybit_spot"],
  } as unknown as OptimizeOptions;

  it("searches a declared grid by its step; bounds only wait at the default; no bounds stays fixed with no range", () => {
    const draft = draftFromSpec(OPTIONS, "setup_mom", PARAMS, "bybit_spot");
    expect(draft.profile).toBe("bybit_spot");
    const [window, scale, side] = draft.params;
    expect(window).toMatchObject({ mode: "range", from: "10", to: "20", step: "5" });
    expect(scale).toMatchObject({ mode: "fixed", from: "0.5", to: "2", step: "0.5" });
    expect(side).toMatchObject({ mode: "fixed", from: "", to: "", step: "" });
  });

  it("keeps the form's profile when the setup names one the form does not offer", () => {
    expect(draftFromSpec(OPTIONS, "setup_mom", PARAMS, "kraken").profile).not.toBe("kraken");
  });

  it("an int with bounds and no step searches by one", () => {
    const base = draftFromSpec(OPTIONS, "setup_mom", [], null).params[0];
    if (!base) throw new Error("no param");
    const declared = { ...PARAMS[0], name: "window", kind: "int", step: null } as (typeof PARAMS)[0];
    expect(paramFromSpec(base, declared)).toMatchObject({ mode: "range", step: "1" });
  });

  it("says the declaration of a parameter", () => {
    expect(declaredText(PARAMS[0])).toBe("int, default 10, 5 to 40 step 5");
    expect(declaredText(PARAMS[2])).toBe("choice, default long, no bounds");
    expect(declaredText(undefined)).toBe("");
  });

  it("asks first above the cap", () => {
    const model = initialForm(draftFromSpec(OPTIONS, "setup_mom", PARAMS, null));
    expect(needsCapAnswer({ ...model, preview: { kind: "ok", combinations: 201 } } as typeof model)).toBe(201);
    expect(needsCapAnswer({ ...model, preview: { kind: "ok", combinations: 200 } } as typeof model)).toBeNull();
    expect(tabReducer({ studioOpen: false, capAsk: null }, { type: "askCap", trials: 300 })).toEqual({ studioOpen: false, capAsk: 300 });
  });
});
