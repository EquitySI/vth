import { act, cleanup, configure, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { SetupAnswer } from "../src/api/alphas";
import { setTransport } from "../src/api/transport";
import { TERMS } from "../src/i18n/terms";
import { traceTranslations, translate } from "../src/i18n/translate";
import { fail, ok, openPage, optimizationRow, pc, plan, runRow, setupAnswer } from "./fixtures/alphaPage";

// The alpha page (`/research/alphas/:name`) and its Results, Setup and Optimize tabs: every text of each state has a
// Vietnamese entry unless it is a quant, trading or platform term or data. The texts are read from the page in English
// and looked up as the Vietnamese page would look them up.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));
beforeEach(() => localStorage.clear());
afterEach(() => {
  cleanup();
  setTransport(null);
});

const NAMED = ["aria-label", "title", "placeholder", "alt", "data-label"];
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no], script, style, [data-testid=address]")) continue;
    const own = [...element.childNodes].filter((node) => node.nodeType === Node.TEXT_NODE).map((node) => node.textContent ?? "").join("").replace(/\s+/g, " ").trim();
    if (own !== "") found.add(own);
  }
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no]")) continue;
    for (const name of NAMED) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}

function exempt(text: string): boolean {
  const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text.replace(/\d[\d.,]*x\b/g, " "));
  if (!/\p{L}/u.test(rest)) return true;
  return /^(Ctrl|Cmd|Alt|Shift|Esc|Enter|Tab|[A-Z])( [A-Z0-9]+)*$/.test(text) || /^\d+[md]$/.test(text);
}

/** Ids, names, values and messages of the fake PC are data. */
const DATA = [
  "r_", "o_", "setup_mom", "sample_panel", "binance_spot", "bybit_spot", "binance", "USDT", "BTCUSDT", "96786eea6d99ed9c", "register_alpha", "alphas/",
  ".py", "momentum", "A momentum alpha", "Buys when the close", "window", "scale", "side", "long", "short", "YYYY-MM-DD", "the store is locked",
  "The end is before the start.", "funding not modelled", "next_open", "bar end, UTC", "checked before every backtest", "UTC", "not modelled", "2026-12-06T",
  "0a1b2c3d4e5f6a7b", "setup_mom_copy", "df.open", "def setup_mom", "open, high, low, close, volume", "banned",
];
/** A name of the fake PC that is all of a text. */
const NAMES = new Set(["other", "gone", "v1", "v2"]);
/** The kinds of a parameter are names in the code. */
const KINDS = new Set(["int", "float", "str", "bool", "choice"]);

/** The look-ahead check that comes before a run of the Setup tab passes, and the run is the next streamed command. */
async function passLookahead(answer: SetupAnswer) {
  await waitFor(() => expect(pc.streamed).toHaveLength(1));
  expect(pc.streamed[0]).toContain("--lookahead");
  await screen.findByText("Checking for look-ahead");
  expect(missing()).toBe("");
  const lookahead = { status: "passed", cells_checked: 1, bars_tested: 6, seconds: 0.4, text: "Look-ahead: passed. Cells checked: 1. Bars tested: 6." };
  await act(async () => pc.finish?.(ok({ ...answer, lookahead })));
  await waitFor(() => expect(pc.streamed).toHaveLength(2));
}

function inCatalog(text: string): boolean {
  const seen = new Set<string>();
  traceTranslations(seen);
  try {
    translate(text, "vi");
  } finally {
    traceTranslations(null);
  }
  return seen.size > 0;
}

function missing(): string {
  const texts = textsOf(document.body).map((text) => text.replace(/\u200b/g, ""));
  return [...new Set(texts.filter((text) => !exempt(text) && !KINDS.has(text) && !NAMES.has(text) && !DATA.some((item) => text.includes(item)) && !inCatalog(text)))].sort().join(" | ");
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 50));

describe("every text of the alpha page has a Vietnamese entry", () => {
  it("Results with the latest backtest and its runs", async () => {
    openPage("/research/alphas/setup_mom", { runs: [runRow("r_latest00"), runRow("o_opt00000", { kind: "optimization" })] });
    await screen.findByRole("img", { name: /Cumulative return/ });
    await settle();
    expect(missing()).toBe("");
  });

  it("the header's Version menu, its More menu, Duplicate, Archive, an older version, and a period with no run", async () => {
    const versions = [
      { source_hash: "96786eea6d99ed9c", first_saved: "2026-12-10T08:00:00Z", origin: "file" },
      { source_hash: "0a1b2c3d4e5f6a7b", first_saved: "2026-12-01T08:00:00Z", origin: "editor" },
    ];
    openPage("/research/alphas/setup_mom", { versions, runs: [runRow("r_latest00", { created: "2026-01-02T00:00:00Z" })] });
    await screen.findByText("No runs in the last 7 days");
    fireEvent.click(screen.getByRole("button", { name: /Version$/ }));
    await screen.findAllByRole("menuitemcheckbox");
    expect(missing()).toBe("");
    fireEvent.click(screen.getAllByRole("menuitemcheckbox")[1] as HTMLElement);
    await screen.findByRole("dialog", { name: "setup_mom v1" });
    await settle();
    expect(missing()).toBe("");
    fireEvent.click(screen.getAllByRole("button", { name: "Close" }).at(-1) as HTMLElement);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    for (const item of ["Duplicate", "Archive"]) {
      fireEvent.click(screen.getByRole("button", { name: "More about this alpha" }));
      await screen.findAllByRole("menuitem");
      expect(missing()).toBe("");
      fireEvent.click(screen.getByRole("menuitem", { name: item }));
      await screen.findByRole("dialog");
      expect(missing()).toBe("");
      fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    }
  });

  it("Results while loading, never run, failed and refused, and an alpha that is not there", async () => {
    let release = (): void => undefined;
    openPage("/research/alphas/setup_mom", { gates: { "alphas show": () => new Promise<void>((resolve) => (release = resolve)) } });
    await screen.findByLabelText("Loading the chart");
    expect(missing()).toBe("");
    await act(async () => release());
    cleanup();
    openPage("/research/alphas/setup_mom", { runs: [] });
    await screen.findByText("This alpha has not run yet");
    expect(missing()).toBe("");
    cleanup();
    openPage("/research/alphas/setup_mom", { runs: [runRow("r_failed00", { state: "failed", error: "the store is locked", metrics: null }), runRow("r_latest00")] });
    await screen.findByText(/The backtest failed/);
    fireEvent.click(screen.getAllByRole("button", { name: "Run" })[0] as HTMLElement);
    await waitFor(() => expect(pc.emit).not.toBeNull());
    await act(async () => pc.emit?.({ event: "progress", percent: 30, label: "bars" }));
    await screen.findByRole("progressbar", { name: /Progress of the backtest/ });
    expect(missing()).toBe("");
    await act(async () => pc.finish?.(fail("CONFIG_ERROR", "the store is locked", { checks: [{ id: "dates", kind: "dates", text: "The end is before the start." }] })));
    await screen.findByText("The backtest did not start");
    expect(missing()).toBe("");
    cleanup();
    openPage("/research/alphas/gone", { fails: { "alphas show": fail("ALPHA_NOT_FOUND", "the store is locked") } });
    await screen.findByText("There is no alpha named gone");
    cleanup();
    openPage("/research/alphas/setup_mom", { fails: { "alphas show": fail("STORE_ERROR", "the store is locked") } });
    await screen.findByText("setup_mom did not load");
    expect(missing()).toBe("");
  });

  it("Setup with checks, the cap question and a matrix that runs", async () => {
    const answer = setupAnswer({
      setup: { ...setupAnswer().setup, profiles: ["binance_spot", "bybit_spot"] },
      plans: { one: plan("one", 2, 2), grid: plan("grid", 400, 2) },
      checks: [
        { id: "dates", kind: "dates", severity: "refused", text: "The end is before the start." },
        { id: "funding:bybit_spot", kind: "funding", severity: "flagged", text: "Profile bybit_spot trades perpetuals: funding not modelled." },
      ],
    });
    openPage("/research/alphas/setup_mom?tab=setup", { setup: () => ok(answer) });
    await screen.findByRole("table", { name: "Run matrix" });
    await settle();
    expect(missing()).toBe("");
    cleanup();
    openPage("/research/alphas/setup_mom?tab=setup", { setup: () => ok({ ...answer, checks: [] }) });
    await screen.findByRole("table", { name: "Run matrix" });
    fireEvent.click(screen.getByRole("button", { name: "Run grid" }));
    await screen.findByRole("dialog");
    expect(missing()).toBe("");
    fireEvent.click(screen.getByRole("button", { name: /^Run 400 trials$/ }));
    await passLookahead({ ...answer, checks: [] });
    await act(async () => pc.emit?.({ event: "cell", key: "BTCUSDT|binance_spot", cell: { status: "running", done: 1, total: 200 } }));
    await act(async () => pc.emit?.({ event: "cell", key: "BTCUSDT|bybit_spot", cell: { status: "refused", reason: "the store is locked" } }));
    await screen.findByText("1 of 200 trials");
    expect(missing()).toBe("");
    await act(async () => pc.finish?.(ok({ run: { runs: ["r_cell0001"] } })));
    await screen.findByText(/The run is done/);
    expect(missing()).toBe("");
  });

  it("Setup of one cell: how its run went, and a run that did not start", async () => {
    openPage("/research/alphas/setup_mom?tab=setup");
    await screen.findByRole("table", { name: "Params" });
    fireEvent.click(screen.getByRole("button", { name: "Run grid" }));
    await passLookahead(setupAnswer());
    await act(async () => pc.emit?.({ event: "cell", key: "BTCUSDT|binance_spot", cell: { status: "done", sharpe: 1.2, trials: 3, best: "window=15", best_params: { window: 15 }, run_id: "r_cell0001" } }));
    await screen.findByText(/^Best of 3 trials: /);
    await settle();
    expect(missing()).toBe("");
    // The texts that hold a value of the fake PC are looked up by themselves.
    const weight = "Look-ahead: the weight of BTCUSDT at 2024-02-18T00:00:00Z is 119 with the later bars and 48 without them. The alpha uses future data.";
    const lookahead = [
      weight,
      `The run did not start. ${weight}`,
      "The run did not start. The look-ahead check was stopped.",
      "The run did not start. The look-ahead check gave no answer.",
      "Look-ahead: passed. Cells checked: 2. Bars tested: 6. Cells with fewer than two bars, not tested: 1.",
      "Look-ahead: not tested, because the setup is refused.",
      "Look-ahead: not tested, because the data has fewer than two bars.",
      "Not tested",
    ];
    for (const english of ["Best of 3 trials: Sharpe ratio 1.20 at fast", "The run did not start. Try later", "The run was refused: Try later", ...lookahead]) {
      expect(inCatalog(english), english).toBe(true);
    }
  });

  it("Code with a problem, its Validate and its Output", async () => {
    openPage("/research/alphas/setup_mom?tab=code", { lint: [{ line: 2, column: 1, severity: "error", code: "banned", message: "the store is locked" }] });
    await screen.findByRole("table", { name: "Problems" });
    await settle();
    expect(missing()).toBe("");
    for (const check of ["Validate", "Output"]) {
      fireEvent.click(screen.getByRole("radio", { name: check }));
      expect(missing()).toBe("");
    }
  });

  it("Setup of an alpha that declares nothing, and a setup that did not load", async () => {
    openPage("/research/alphas/setup_mom?tab=setup", { setup: () => ok(setupAnswer({ declared: false })) });
    await screen.findByText("This alpha declares no setup");
    expect(missing()).toBe("");
    cleanup();
    openPage("/research/alphas/setup_mom?tab=setup", { fails: { "alphas setup": fail("CONFIG_ERROR", "the store is locked") } });
    await screen.findByText("The setup did not load");
    expect(missing()).toBe("");
  });

  it("Optimize with its runs, the form and the cap question", async () => {
    openPage("/research/alphas/setup_mom?tab=optimize", { runs: [optimizationRow("o_newest00")], combinations: 320 });
    await screen.findByRole("table", { name: "Optimize runs of setup_mom" });
    fireEvent.click(screen.getByRole("button", { name: "Run optimize" }));
    await screen.findByRole("table", { name: "Parameters to search" });
    await waitFor(() => expect(screen.getByRole("button", { name: "Start" })).toBeEnabled());
    expect(missing()).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    await screen.findByRole("dialog");
    expect(missing()).toBe("");
    cleanup();
    openPage("/research/alphas/other?tab=optimize");
    await screen.findByText("This alpha cannot be optimized");
    expect(missing()).toBe("");
  });
});
