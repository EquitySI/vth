import type { CompareCandidate, CompareRun } from "../../../design/contract/compare";
import {
  LIMIT_PHONE,
  LIMIT_WIDE,
  compareAddressOf,
  compareReducer,
  drawn,
  hiddenCount,
  idsToLoad,
  initialLocal,
  isFull,
  leader,
  limitFor,
  needsLoad,
  offered,
  periodOf,
  select,
  type CompareContent,
  type Line,
} from "../model";

const run = (id: string, metrics: Record<string, number | null> = {}): CompareRun => ({ id, alpha: `alpha_${id}`, metrics, dataset: "sample_panel", profile: "binance_spot" });
const candidate = (id: string, alpha = "mom_demo"): CompareCandidate => ({ id, alpha, created: "2026-12-06T09:00:00Z", dataset: "sample_panel", profile: "binance_spot", metrics: null });
const line = (id: string, metrics: Record<string, number | null>, slot = 0): Line => ({ run: run(id, metrics), curve: null, slot });

describe("the address", () => {
  it("names the runs, in order", () => {
    expect(compareAddressOf(["r_1", "r_2"])).toBe("/runs/compare?ids=r_1,r_2");
    expect(compareAddressOf([])).toBe("/runs/compare?ids=");
  });

  it("draws the runs of a changed address, keeps the line of a run that stays and offers one that left", () => {
    const before = compareReducer(initialLocal(["a", "b", "c"], LIMIT_WIDE), { type: "remove", id: "a", limit: LIMIT_WIDE });
    const after = compareReducer(before, { type: "address", ids: ["a", "c"], limit: LIMIT_WIDE });
    expect(after.runs).toEqual([
      { id: "a", slot: 0 },
      { id: "c", slot: 2 },
    ]);
    expect(after.removed).toEqual(["b"]);
  });
});

describe("limits", () => {
  it("holds six lines on the PC and the tablet and three on the phone", () => {
    expect(limitFor({ platform: "pc", widthClass: "tabletWide" })).toBe(LIMIT_WIDE);
    expect(limitFor({ platform: "app", widthClass: "tablet" })).toBe(LIMIT_WIDE);
    expect(limitFor({ platform: "app", widthClass: "phone" })).toBe(LIMIT_PHONE);
  });
});

describe("initialLocal", () => {
  it("keeps the order of the address, drops repeats and blanks, and gives each run its own line", () => {
    const local = initialLocal(["a", "b", "a", " ", "c"], 6);
    expect(local.runs).toEqual([
      { id: "a", slot: 0 },
      { id: "b", slot: 1 },
      { id: "c", slot: 2 },
    ]);
  });

  it("draws the first three on a phone and counts the rest as not drawn", () => {
    const local = initialLocal(["a", "b", "c", "d", "e"], LIMIT_PHONE);
    expect(drawn(local, LIMIT_PHONE).map((r) => r.id)).toEqual(["a", "b", "c"]);
    expect(hiddenCount(local, LIMIT_PHONE)).toBe(2);
    expect(idsToLoad(local, LIMIT_PHONE)).toEqual(["a", "b", "c"]);
    expect(local.runs[3]?.slot).toBe(-1);
  });
});

describe("remove and add back", () => {
  it("removes a run, keeps the other lines as they were and remembers the run newest first", () => {
    const start = initialLocal(["a", "b", "c"], 6);
    const one = compareReducer(start, { type: "remove", id: "b", limit: 6 });
    expect(one.runs).toEqual([
      { id: "a", slot: 0 },
      { id: "c", slot: 2 },
    ]);
    const two = compareReducer(one, { type: "remove", id: "a", limit: 6 });
    expect(two.removed).toEqual(["a", "b"]);
  });

  it("ignores a run that is not in the chart", () => {
    const start = initialLocal(["a", "b"], 6);
    expect(compareReducer(start, { type: "remove", id: "zzz", limit: 6 })).toBe(start);
  });

  it("adds a removed run back on the first free line, and refuses it when the chart is full", () => {
    const start = initialLocal(["a", "b", "c"], 6);
    const removed = compareReducer(start, { type: "remove", id: "a", limit: 6 });
    const back = compareReducer(removed, { type: "addBack", id: "a", limit: 6 });
    expect(back.runs.map((r) => r.id)).toEqual(["b", "c", "a"]);
    expect(back.runs.find((r) => r.id === "a")?.slot).toBe(0);
    expect(back.removed).toEqual([]);

    const full = initialLocal(["a", "b", "c"], 3);
    const gone = { ...full, removed: ["x"] };
    expect(compareReducer(gone, { type: "addBack", id: "x", limit: 3 })).toBe(gone);
  });

  it("brings a hidden run into the chart when a drawn one is removed", () => {
    const start = initialLocal(["a", "b", "c", "d"], 3);
    const next = compareReducer(start, { type: "remove", id: "b", limit: 3 });
    expect(drawn(next, 3).map((r) => [r.id, r.slot])).toEqual([["a", 0], ["c", 2], ["d", 1]]);
  });
});

describe("the Add run dialog", () => {
  const open = (ids: string[], limit = 6) => compareReducer(initialLocal(ids, limit), { type: "openPicker" });

  it("picks runs up to the room that is left and no further", () => {
    let local = open(["a", "b", "c", "d"]);
    local = compareReducer(local, { type: "pick", id: "e", limit: 6 });
    local = compareReducer(local, { type: "pick", id: "f", limit: 6 });
    local = compareReducer(local, { type: "pick", id: "g", limit: 6 });
    expect(local.picking?.picked).toEqual(["e", "f"]);
    local = compareReducer(local, { type: "pick", id: "e", limit: 6 });
    expect(local.picking?.picked).toEqual(["f"]);
  });

  it("adds the picked runs on confirm, in the order picked, and closes", () => {
    let local = open(["a", "b"]);
    local = compareReducer(local, { type: "pick", id: "x", limit: 6 });
    local = compareReducer(local, { type: "pick", id: "y", limit: 6 });
    local = compareReducer(local, { type: "confirmPick", limit: 6 });
    expect(local.picking).toBeNull();
    expect(local.runs.map((r) => [r.id, r.slot])).toEqual([["a", 0], ["b", 1], ["x", 2], ["y", 3]]);
  });

  it("closing or confirming nothing adds nothing", () => {
    const start = open(["a", "b"]);
    expect(compareReducer(start, { type: "confirmPick", limit: 6 }).runs).toEqual(start.runs);
    expect(compareReducer(start, { type: "closePicker" }).picking).toBeNull();
  });

  it("lists the finished runs that are not in the chart and match the search", () => {
    const local = initialLocal(["a"], 6);
    const all = [candidate("a"), candidate("b", "rev_demo"), candidate("c", "mom_demo")];
    expect(offered(all, local, "").map((c) => c.id)).toEqual(["b", "c"]);
    expect(offered(all, local, " REV ").map((c) => c.id)).toEqual(["b"]);
    expect(offered(all, local, "c").map((c) => c.id)).toEqual(["c"]);
  });
});

describe("select and needsLoad", () => {
  const content: CompareContent = {
    view: { runs: [run("a"), run("b")], curves: [{ id: "a", points: [] }], missing: ["gone"] },
    candidates: [],
  };

  it("sorts the drawn runs into found, gone and not loaded yet", () => {
    const local = initialLocal(["a", "gone", "b", "new"], 6);
    const picked = select(content, local, 6);
    expect(picked.lines.map((l) => [l.run.id, l.slot, l.curve?.id ?? null])).toEqual([["a", 0, "a"], ["b", 2, null]]);
    expect(picked.missing).toEqual(["gone"]);
    expect(picked.pending).toEqual(["new"]);
  });

  it("asks the server again only when a drawn run is neither loaded nor gone", () => {
    expect(needsLoad(content, initialLocal(["a", "b"], 6), 6)).toBe(false);
    expect(needsLoad(content, initialLocal(["a", "gone"], 6), 6)).toBe(false);
    expect(needsLoad(content, initialLocal(["a", "new"], 6), 6)).toBe(true);
    expect(needsLoad(null, initialLocal(["a", "b"], 6), 6)).toBe(true);
  });

  it("does not ask for a hidden run", () => {
    expect(needsLoad(content, initialLocal(["a", "b", "c", "d"], 3), 3)).toBe(true);
    expect(needsLoad(content, initialLocal(["a", "b", "c", "d"], 2), 2)).toBe(false);
  });
});

describe("leader and period", () => {
  it("names the run with the highest value, skipping runs that have none", () => {
    const lines = [line("a", { sharpe_ratio: null, max_drawdown: -0.3 }), line("b", { sharpe_ratio: 0.9, max_drawdown: -0.12 }), line("c", { sharpe_ratio: 1.4, max_drawdown: -0.2 })];
    expect(leader(lines, "sharpe_ratio")?.id).toBe("c");
    expect(leader(lines, "max_drawdown")?.id).toBe("b");
    expect(leader([line("a", { sharpe_ratio: null })], "sharpe_ratio")).toBeNull();
  });

  it("says whether the runs cover one period", () => {
    const withCurve = (id: string, from: string, to: string): Line => ({ run: run(id), curve: { id, points: [{ t: from, v: 1 }, { t: to, v: 1.1 }] }, slot: 0 });
    const same = periodOf([withCurve("a", "2024-01-01T00:00:00Z", "2024-03-03T00:00:00Z"), withCurve("b", "2024-01-01T01:00:00Z", "2024-03-03T12:00:00Z")]);
    expect(same?.differs).toBe(false);
    const other = periodOf([withCurve("a", "2024-01-01T00:00:00Z", "2024-03-03T00:00:00Z"), withCurve("b", "2024-01-25T00:00:00Z", "2024-02-26T00:00:00Z")]);
    expect(other?.differs).toBe(true);
    expect(other?.from).toBe("2024-01-01T00:00:00.000Z");
    expect(periodOf([])).toBeNull();
  });

  it("knows when the chart is full", () => {
    expect(isFull(initialLocal(["a", "b", "c"], 3), 3)).toBe(true);
    expect(isFull(initialLocal(["a", "b"], 3), 3)).toBe(false);
  });
});
