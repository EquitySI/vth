import { ApiError } from "../../design/contract/common";
import { createResearchApi, STATS_TIMEOUT_MS } from "../research";
import { fullPc, makePc, failure, runRow } from "../../screens/runs/__tests__/pc";

// The Research reads (Spec 30 sections 4.1 and 6.10): each is a call of the phone's allow-list, and each answer takes
// the shape of the design's contract.

/** The commands the phone may send to read research (Spec 30 section 4.1), by their first two words. */
const ALLOWED = new Set(["alphas library", "alphas list", "alphas show", "alphas source", "runs list", "runs show", "runs series", "runs steps", "runs compare", "data list", "data show", "data preview", "data stats"]);

const callsOf = (pc: ReturnType<typeof fullPc>) => pc.sent().map((argv) => argv.join(" "));

describe("the library and an alpha", () => {
  it("reads the library with one call and gives each alpha its lookback", async () => {
    const pc = fullPc();

    const library = await createResearchApi(pc.transport).library();

    expect(callsOf(pc)).toEqual(["alphas library"]);
    expect(library.items.map((row) => [row.name, row.lookback])).toEqual([["mom_demo", 20], ["rev_demo", 20], ["broken_alpha", 20]]);
  });

  it("reads an alpha, its source, its runs and the curve of its newest backtest", async () => {
    const pc = fullPc();

    const alpha = await createResearchApi(pc.transport).alpha("mom_demo");

    expect(callsOf(pc)).toEqual(expect.arrayContaining(["alphas show -- mom_demo", "alphas source -- mom_demo", "runs list --page-size 20 --alpha mom_demo", "runs series --what equity --max-points 300 -- r_1"]));
    expect(alpha.source.path).toBe("mom_demo.py");
    expect(alpha.latest?.run_id).toBe("r_1");
    expect(alpha.equity).toHaveLength(4);
    expect(alpha.datasets).toEqual(["sample_panel"]);
  });
});

describe("runs", () => {
  it("lists a page with the filters of the CLI and `--asc` for the oldest first", async () => {
    const pc = fullPc();
    const api = createResearchApi(pc.transport);

    await api.runs({ page: 2, page_size: 20, filters: { alpha: "mom_demo", dataset: null, profile: null, kind: "backtest", state: "succeeded", query: null }, sort: { key: "created", asc: true } });

    expect(pc.sent()[0]).toEqual(["runs", "list", "--page", "2", "--page-size", "20", "--alpha", "mom_demo", "--state", "succeeded", "--kind", "backtest", "--asc"]);
  });

  it("reads a finished backtest with its curves and its first page of trades", async () => {
    const pc = fullPc();

    const detail = await createResearchApi(pc.transport).run("r_1");

    expect(callsOf(pc)).toEqual(expect.arrayContaining(["runs show -- r_1", "runs series --what equity --max-points 400 -- r_1", "runs series --what trades --page 1 --page-size 50 -- r_1"]));
    expect(detail.equity).toHaveLength(4);
    expect(detail.drawdown?.[2]?.v).toBe(-0.0286);
    expect(detail.trades?.total).toBe(120);
    expect(detail.trades?.rows[0]?.symbol).toBe("ETHUSDT");
    expect(detail.steps).toBeNull();
  });

  it("reads an optimization's steps and never asks for a series", async () => {
    const pc = fullPc();

    const detail = await createResearchApi(pc.transport).run("o_1");

    expect(callsOf(pc).some((call) => call.startsWith("runs series"))).toBe(false);
    expect(detail.steps?.steps[0]?.rank).toBe(1);
    expect(detail.equity).toBeNull();
  });

  it("reads neither a series nor steps of a run that is running or failed", async () => {
    const pc = fullPc();
    const api = createResearchApi(pc.transport);

    await api.run("r_2");
    await api.run("r_3");

    expect(callsOf(pc).filter((call) => call.startsWith("runs series") || call.startsWith("runs steps"))).toEqual([]);
  });

  it("pages the trades with `--page` and `--page-size`", async () => {
    const pc = fullPc();

    const page = await createResearchApi(pc.transport).trades("r_1", 2);

    expect(pc.sent()[0]).toEqual(["runs", "series", "--what", "trades", "--page", "2", "--page-size", "50", "--", "r_1"]);
    expect(page.page).toBe(2);
  });

  it("offers the newest finished backtests to compare", async () => {
    const pc = fullPc();

    const candidates = await createResearchApi(pc.transport).candidates();

    expect(pc.sent()[0]).toEqual(["runs", "list", "--page-size", "50", "--state", "succeeded", "--kind", "backtest"]);
    expect(candidates[0]).toEqual(expect.objectContaining({ id: "r_1", alpha: "mom_demo" }));
  });
});

describe("Compare", () => {
  it("sends every id once, after the `--`, and rebases each curve to 1 on its first bar", async () => {
    const pc = fullPc();
    pc.answers["runs show"] = (argv: string[]) => ({ run: runRow(argv[argv.length - 1] ?? "", { alpha: argv.includes("o_9") ? "rev_demo" : "mom_demo" }) });

    const view = await createResearchApi(pc.transport).compare(["r_1", "o_9", "r_3"], 400);

    expect(pc.sent()[0]).toEqual(["runs", "compare", "--max-points", "400", "--", "r_1", "o_9", "r_3"]);
    expect(view.curves.map((curve) => [curve.id, curve.points.map((point) => point.v)])).toEqual([
      ["r_1", [1, 1.2134]],
      ["o_9", [1, 0.93]],
      ["r_3", []],
    ]);
    expect(view.runs.map((run) => run.alpha)).toEqual(["mom_demo", "rev_demo", "mom_demo"]);
    expect(view.runs[1]?.metrics.sharpe_ratio).toBeNull();
  });

  it("asks for nothing while fewer than two runs are named", async () => {
    const pc = fullPc();

    const view = await createResearchApi(pc.transport).compare(["r_1"], 400);

    expect(view.runs).toEqual([]);
    expect(pc.run).not.toHaveBeenCalled();
  });
});

describe("datasets", () => {
  it("lists them, shows one, previews it with `--symbol` and `--limit`, and reads its statistics for up to 30 s", async () => {
    const pc = fullPc();
    const api = createResearchApi(pc.transport);

    expect((await api.datasets()).map((item) => item.id)).toEqual(["binance_spot_1d", "sample_panel", "broken_1m"]);
    expect((await api.dataset("binance_spot_1d")).columns).toHaveLength(2);
    expect((await api.preview("binance_spot_1d", "BTCUSDT")).total).toBe(4000);
    await api.preview("binance_spot_1d", null);
    await api.stats("binance_spot_1d");

    expect(pc.sent()).toEqual([
      ["data", "list"],
      ["data", "show", "--", "binance_spot_1d"],
      ["data", "preview", "--limit", "50", "--symbol", "BTCUSDT", "--", "binance_spot_1d"],
      ["data", "preview", "--limit", "50", "--", "binance_spot_1d"],
      ["data", "stats", "--", "binance_spot_1d"],
    ]);
    expect(pc.run.mock.calls[4]?.[1]).toEqual({ timeoutMs: STATS_TIMEOUT_MS });
  });
});

describe("what the phone may send", () => {
  it("sends only commands of the allow-list, and never `data query`, `data bars`, `data markets` or SQL", async () => {
    const pc = fullPc();
    const api = createResearchApi(pc.transport);

    await api.library();
    await api.alpha("mom_demo");
    await api.runs({ page: 1, page_size: 20, filters: { alpha: null, dataset: null, profile: null, kind: null, state: null, query: null }, sort: { key: "created", asc: false } });
    await api.runAlphas();
    for (const id of ["r_1", "o_1", "r_2", "r_3"]) {
      await api.run(id);
    }
    await api.compare(["r_1", "o_9"], 400);
    await api.candidates();
    await api.datasets();
    await api.dataset("binance_spot_1d");
    await api.preview("binance_spot_1d", "BTCUSDT");
    await api.stats("binance_spot_1d");

    for (const argv of pc.sent()) {
      expect(ALLOWED.has(argv.slice(0, 2).join(" "))).toBe(true);
      expect(argv.join(" ")).not.toMatch(/data (query|bars|markets|sql)|--leg|--sql/);
    }
  });
});

describe("a command that fails", () => {
  it("rejects with an ApiError that carries the CLI's code and message", async () => {
    const pc = makePc({ "data show": failure("DATA_ERROR", "dataset gone not found") });

    const error = await createResearchApi(pc.transport).dataset("gone").catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).view.code).toBe("DATA_ERROR");
    expect((error as ApiError).view.message).toBe("dataset gone not found");
  });

  it("rejects when the PC cannot be reached", async () => {
    const pc = makePc();
    pc.run.mockRejectedValue(new Error("network down"));

    await expect(createResearchApi(pc.transport).library()).rejects.toBeInstanceOf(ApiError);
  });
});
