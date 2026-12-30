import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { MethodCheck, ReturnsView } from "../src/api/strategies";
import { setTransport } from "../src/api/transport";
import { I18nProvider } from "../src/lib/i18n";
import {
  BLOCKED, COMBINE, COMBINED, MIXED, NOTES, PASSED, REFUSALS, RETURNS, TEMPLATE, TEMPLATES, VIEW, address, fail, ok, open, pc, press, problem, refuse, returnsCalls, type Pc,
} from "./fixtures/strategyReturns";
import { missing, textsOf } from "./i18n-words";
import { addressOf, placeOf } from "../src/screens/strategy-builder/address";
import type { CodeMethodApi, CodeTemplate } from "../src/screens/strategy-builder/codemethod/client";
import { CodeMethod } from "../src/screens/strategy-builder/codemethod/CodeMethod";
import { PROBLEM_PAGE } from "../src/screens/strategy-builder/codemethod/model";
import { useReturnsView } from "../src/screens/strategy-builder/ReturnsPanel";
import { RETURNS_LABEL } from "../src/screens/strategy-shared/words";
import { forgetBuilderDraft } from "../src/screens/strategy-builder/memory";
import { REFUSAL, RETURNS_REASONS, returnsBlocked, targetsOf } from "../src/screens/strategy-builder/returns";

// The research side of the builder on a fake PC: the Returns view (`strategies returns`) with its labels, its answer, each
// refusal reason, and its Combine and Results steps (`--method`); the Method picker (three built-ins, a plugin that cannot be chosen, code that is check only); the
// closed, read-only Advanced fold; and the code method inline in Combine: a template of `strategies method-templates`, the
// Editor, Params and Sample check tabs, whose source goes to `strategies method-check -` only and is never run.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

beforeEach(() => {
  localStorage.clear();
  forgetBuilderDraft();
});

afterEach(() => {
  cleanup();
  setTransport(null);
});

// ------------------------------------------------------------------------------------------------ the Returns view

describe("the Returns view", () => {
  it("keeps mode=returns and the target in the address, and a strategy's address has neither", () => {
    const place = placeOf(new URLSearchParams("candidates=mom_demo,rev_demo&mode=returns&target=BTCUSDT"));
    expect(place.mode).toBe("returns");
    expect(addressOf(place)).toBe("/research/strategies/new?candidates=mom_demo,rev_demo&mode=returns&target=BTCUSDT");
    expect(placeOf(new URLSearchParams("candidates=mom_demo"))).toEqual({ step: null, dataset: null, profile: null, candidates: ["mom_demo"], fit: null });
    expect(returnsBlocked([], "BTCUSDT")).toBe("Tick the alphas to compare.");
    expect(returnsBlocked(["mom_demo"], " ")).toBe("Choose the symbol they trade.");
    expect(targetsOf([{ id: "a", symbols: ["ETHUSDT", "BTCUSDT"] }, { id: "b", symbols: ["BTCUSDT"] }], "XRPUSDT")).toEqual([
      { symbol: "BTCUSDT", datasets: ["a", "b"] },
      { symbol: "ETHUSDT", datasets: ["a"] },
      { symbol: "XRPUSDT", datasets: [] },
    ]);
    expect(returnsBlocked(["mom_demo"], "BTCUSDT")).toBeNull();
  });

  it("switches What to make to a Returns view, asks for the target, and says what each product is", async () => {
    open("/research/strategies/new?candidates=mom_demo,rev_demo");
    const returns = await screen.findByRole("radio", { name: "Returns view" });
    expect(screen.getByText("Profiled and walk-forward, versioned and gated. It can run on an account.")).toBeInTheDocument();
    fireEvent.click(returns);
    expect(screen.getByText("The daily returns of alphas that trade one symbol, side by side.")).toBeInTheDocument();
    await waitFor(() => expect(address()).toContain("mode=returns"));
    expect(screen.getByRole("button", { name: "Show returns" })).toBeDisabled();
    expect(screen.getByText("Choose the symbol they trade.")).toBeInTheDocument();
    expect(screen.getByText(RETURNS_LABEL)).toBeInTheDocument();
    // The symbols the datasets of this PC hold, each with the datasets it is in.
    fireEvent.click(screen.getByRole("button", { name: /^Target symbol/ }));
    fireEvent.click(await screen.findByRole("option", { name: /^BTCUSDT.*majors_1d/ }));
    await waitFor(() => expect(address()).toContain("target=BTCUSDT"));
    expect(screen.getByRole("button", { name: "Show returns" })).toBeEnabled();
    // The other steps belong to a strategy.
    expect(screen.queryByRole("button", { name: "Check correlation" })).toBeNull();
    expect(returnsCalls()).toHaveLength(0);
  });

  it("shows the answer: research-only labels, the notes, the shared period, each candidate and the correlation", async () => {
    open(RETURNS);
    press("Show returns", await screen.findByRole("button", { name: "Show returns" }).then(() => document.body));
    const card = await screen.findByRole("table", { name: "Candidates of the Returns view" });
    expect(returnsCalls()).toEqual([["strategies", "returns", "--target", "BTCUSDT", "--candidates", "mom_demo,rev_demo"]]);
    // One sentence says what it is not, over the choices and on the answer.
    expect(screen.getAllByText(RETURNS_LABEL)).toHaveLength(2);
    for (const label of ["Research only", "Not saved", "Cannot run on an account"]) expect(screen.queryByText(label)).toBeNull();
    for (const note of NOTES) expect(screen.getByText(note)).toBeInTheDocument();
    expect(screen.getByText(/^BTCUSDT, majors_1d, .+ to .+, 812 shared days$/)).toBeInTheDocument();
    expect(within(card).getByText("r_11111111")).toBeInTheDocument();
    expect(within(card).getAllByText(/^42[.,]00\s%$/)).toHaveLength(1);
    const matrix = screen.getByRole("region", { name: "Correlation of the candidates, every shared day" });
    expect(within(matrix).getAllByText(/^0[.,]31$/)).toHaveLength(2);
    // Nothing here saves, fits or assigns.
    expect(pc.calls.filter((argv) => argv[0] === "strategies" && ["save", "fit", "assign"].includes(argv[1] ?? ""))).toHaveLength(0);
    press("Make a strategy from this");
    await waitFor(() => expect(address()).not.toContain("mode=returns"));
    expect(screen.getByRole("button", { name: "Check correlation" })).toBeEnabled();
  });

  for (const reason of RETURNS_REASONS) {
    it(`refuses for ${reason}: the reason's title, the command's words with the candidate, and what to do`, async () => {
      open(RETURNS, { returns: refuse(reason, REFUSALS[reason]) });
      press("Show returns", await screen.findByRole("button", { name: "Show returns" }).then(() => document.body));
      expect(await screen.findByText(REFUSAL[reason].title)).toBeInTheDocument();
      expect(screen.getByText("What to do:")).toBeInTheDocument();
      expect(screen.getByText(REFUSAL[reason].todo)).toBeInTheDocument();
      for (const said of REFUSALS[reason]) expect(screen.getByText(said.message)).toBeInTheDocument();
      if (REFUSALS[reason][0]?.field === "candidates[1]") expect(screen.getAllByText("rev_demo").length).toBeGreaterThan(0);
      expect(screen.getByText("Nothing was saved.")).toBeInTheDocument();
      expect(screen.queryByRole("table", { name: "Candidates of the Returns view" })).toBeNull();
    });
  }

  it("says the returns did not load when the PC does not answer, and Try again asks once more", async () => {
    open(RETURNS, { returns: fail("NETWORK", "Cannot reach the PC.") });
    press("Show returns", await screen.findByRole("button", { name: "Show returns" }).then(() => document.body));
    expect(await screen.findByText("The returns did not load")).toBeInTheDocument();
    pc.returns = ok(VIEW);
    press("Try again");
    expect(await screen.findByRole("table", { name: "Candidates of the Returns view" })).toBeInTheDocument();
    expect(returnsCalls()).toHaveLength(2);
  });
});

// ---------------------------------------------------------------------------- Combine and Results of a Returns view

const COMBINING = RETURNS.replace("step=candidates", "step=combine");
const combinations = () => returnsCalls().filter((argv) => argv.includes("--method"));
const asked = (method: string, limits: string[] = []) => ["strategies", "returns", "--target", "BTCUSDT", "--candidates", "mom_demo,rev_demo", "--method", method, ...limits];
const LIMITS = ["--cap", "0.6", "--floor", "0.01", "--max-change", "0.1"];

/** The Combine step of a Returns view of two candidates, with a cap the two can hold. */
async function openCombine(over: Partial<Pc> = {}) {
  open(COMBINING, over);
  fireEvent.change(await screen.findByRole("textbox", { name: "Cap per member" }), { target: { value: "0.6" } });
}
/** The Results step of the combination of `COMBINED`. */
async function openResults(over: Partial<Pc> = {}) {
  await openCombine(over);
  press("Combine the returns");
  await screen.findByRole("table", { name: "Figures of the combination" });
}
const step = (name: RegExp) => within(screen.getByRole("navigation", { name: "Steps of the builder" })).getByRole("button", { name });

describe("Combine of a Returns view", () => {
  it("opens Combine and Results beside a Correlation that is shown with the returns, and stays there after a reload", async () => {
    open(RETURNS);
    await screen.findByRole("button", { name: "Show returns" });
    expect(step(/^Correlation/)).toHaveAccessibleName("Correlation Shown with the returns");
    expect(step(/^Correlation/)).toBeDisabled();
    expect(step(/^Results/)).toBeEnabled();
    fireEvent.click(step(/^Combine/));
    expect(await screen.findByRole("button", { name: "Combine the returns" })).toBeInTheDocument();
    await waitFor(() => expect(address()).toContain("step=combine"));
    expect(address()).toContain("mode=returns");
    // No correlation check, no fit: a Returns view starts no job.
    expect(pc.calls.filter((argv) => argv[1] === "fit")).toEqual([]);
    cleanup();
    open(RETURNS.replace("step=candidates", "step=correlation"));
    expect(await screen.findByRole("button", { name: "Show returns" })).toBeInTheDocument();
    cleanup();
    forgetBuilderDraft();
    open(RETURNS.replace("candidates=mom_demo,rev_demo&", ""));
    await screen.findByRole("button", { name: "Show returns" });
    for (const name of [/^Combine/, /^Results/]) expect(step(name)).toBeDisabled();
  });

  it("sends the method and its limits once for a double press, says that it works, and opens Results", async () => {
    let free = () => undefined as void;
    await openCombine({ gate: new Promise<void>((resolve) => (free = resolve)) });
    press("Combine the returns");
    expect(screen.getByRole("button", { name: "Combine the returns" })).toHaveAttribute("aria-busy", "true");
    press("Combine the returns");
    expect(screen.getByLabelText("Combining the returns")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Cap per member" })).toHaveAttribute("readonly");
    await act(async () => free());
    expect(await screen.findByRole("table", { name: "Figures of the combination" })).toBeInTheDocument();
    await waitFor(() => expect(address()).toContain("step=results"));
    expect(combinations()).toEqual([asked("equal", LIMITS)]);
  });

  for (const [id, label] of [["inverse_vol", "Inverse volatility"], ["risk_parity", "Risk parity"]] as const) {
    it(`combines by ${label}`, async () => {
      await openCombine();
      fireEvent.click(screen.getByRole("combobox", { name: "Method" }));
      fireEvent.click(await screen.findByRole("option", { name: new RegExp(`^${label}`) }));
      press("Combine the returns");
      await screen.findByRole("table", { name: "Figures of the combination" });
      expect(combinations()).toEqual([asked(id, LIMITS)]);
    });
  }

  it("sends no limit for one candidate, which holds weight 1", async () => {
    open(COMBINING.replace("mom_demo,rev_demo", "mom_demo"));
    press("Combine the returns", await screen.findByRole("button", { name: "Combine the returns" }).then(() => document.body));
    await screen.findByRole("table", { name: "Figures of the combination" });
    expect(combinations()).toEqual([asked("equal").map((word) => (word === "mom_demo,rev_demo" ? "mom_demo" : word))]);
  });

  it("is off for a parameter out of its range and for a method written as code, which stays check only", async () => {
    await openCombine();
    fireEvent.change(screen.getByRole("textbox", { name: "Cap per member" }), { target: { value: "2" } });
    expect(screen.getByRole("button", { name: "Combine the returns" })).toBeDisabled();
    expect(screen.getByText("Fix the method's parameters first.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "Code" }));
    expect(screen.getByRole("button", { name: "Combine the returns" })).toBeDisabled();
    expect(screen.getByText("A method written as code is checked, never run: a Returns view cannot use it. Choose Built-in to combine.")).toBeInTheDocument();
    expect(combinations()).toEqual([]);
  });

  for (const reason of ["walk_forward", "weights"] as const) {
    it(`keeps a refusal for ${reason} in this step with its message, and the view of before stays`, async () => {
      open(RETURNS, { combined: refuse(reason, REFUSALS[reason]) });
      press("Show returns", await screen.findByRole("button", { name: "Show returns" }).then(() => document.body));
      await screen.findByRole("table", { name: "Candidates of the Returns view" });
      press("Continue to Combine");
      press("Combine the returns");
      expect(await screen.findByText(REFUSAL[reason].title)).toBeInTheDocument();
      expect(screen.getByText(REFUSAL[reason].todo)).toBeInTheDocument();
      expect(screen.getByText(REFUSALS[reason][0]?.message ?? "")).toBeInTheDocument();
      await waitFor(() => expect(address()).toContain("step=combine"));
      fireEvent.click(step(/^Results/));
      expect(screen.getByText("Combine the returns first")).toBeInTheDocument();
      fireEvent.click(step(/^Candidates/));
      expect(screen.getByRole("table", { name: "Candidates of the Returns view" })).toBeInTheDocument();
      expect(screen.queryByText(REFUSAL[reason].title)).toBeNull();
    });
  }

  it("says that the returns were not combined when the PC does not answer, and Try again asks once more", async () => {
    await openCombine({ combined: fail("NETWORK", "Cannot reach the PC.") });
    press("Combine the returns");
    expect(await screen.findByText("The returns were not combined")).toBeInTheDocument();
    pc.combined = ok(MIXED);
    press("Try again");
    expect(await screen.findByRole("table", { name: "Figures of the combination" })).toBeInTheDocument();
    expect(combinations()).toHaveLength(2);
  });
});

describe("Results of a Returns view", () => {
  const figure = (name: string) => within(screen.getByRole("table", { name: "Figures of the combination" })).getByRole("row", { name: new RegExp(`^${name}`) });
  const cells = (row: HTMLElement) => within(row).getAllByRole("cell").map((cell) => cell.textContent?.replace(/\s+/g, " "));

  it("asks for a combination first, and leads to Combine", async () => {
    open(RETURNS.replace("step=candidates", "step=results"));
    expect(await screen.findByText("Combine the returns first")).toBeInTheDocument();
    press("Go to Combine");
    expect(await screen.findByRole("button", { name: "Combine the returns" })).toBeInTheDocument();
    expect(returnsCalls()).toEqual([]);
  });

  it("shows the figures, the equity with equal weight, the drawdown, the folds with their weights and the next weights", async () => {
    await openResults();
    expect(cells(figure("Return"))).toEqual(["+8.1 %", "+12.0 %", "+6.4 %"]);
    expect(cells(figure("Sharpe"))).toEqual(["1.31", "1.62", "1.05"]);
    // A mix of returns has no fees, turnover or round trips of its own.
    for (const name of ["Win rate", "Cost drag"]) expect(cells(figure(name))).toEqual(["-", "-", "-"]);
    expect(cells(figure("Fee rate"))).toEqual(["-/ -", "-/ -", "-/ -"]);
    expect(screen.getByRole("img", { name: /^Combined equity against equal weight: Combined ends at 10,812.*; Equal weight ends at 10,644/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /^Drawdown of the combination: / })).toBeInTheDocument();
    const [first, second] = within(screen.getByRole("table", { name: "Folds of the combination" })).getAllByRole("row").slice(1);
    expect(first).toHaveTextContent("rev_demo: duplicate of mom_demo");
    expect(first).toHaveTextContent("mom_demo 100.0 %");
    expect(second).toHaveTextContent("mom_demo 47.0 %");
    expect(second).toHaveTextContent("rev_demo 53.0 %");
    expect(cells(second as HTMLElement).at(-1)).toBe("-");
    const next = screen.getByRole("table", { name: "Weights for the next days" });
    expect(within(next).getByText("44.0 %")).toBeInTheDocument();
    expect(within(next).getByText("56.0 %")).toBeInTheDocument();
    expect(screen.getByText("Net of the fees and slippage of each candidate's own backtest.")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/no costs|before fees/i);
  });

  it("writes a figure the days cannot give as a dash", async () => {
    const none = { ...COMBINED.metrics.out_of_sample, sharpe_ratio: null, annual_volatility: null };
    await openResults({ combined: ok({ ...VIEW, combined: { ...COMBINED, metrics: { out_of_sample: none, in_sample: none, equal_weight: none } } }) });
    for (const name of ["Sharpe", "Volatility a year"]) expect(cells(figure(name))).toEqual(["-", "-", "-"]);
  });

  for (const [what, change] of [
    ["the candidates", () => (fireEvent.click(step(/^Candidates/)), fireEvent.click(screen.getByRole("checkbox", { name: "Tick rev_demo" })))],
    ["the target", () => {
      fireEvent.click(step(/^Candidates/));
      fireEvent.click(screen.getByRole("button", { name: /^Target symbol/ }));
      fireEvent.click(screen.getByRole("option", { name: /^ETHUSDT/ }));
    }],
    ["the method", () => {
      fireEvent.click(step(/^Combine/));
      fireEvent.click(screen.getByRole("combobox", { name: "Method" }));
      fireEvent.click(screen.getByRole("option", { name: /^Risk parity/ }));
    }],
    ["a limit", () => (fireEvent.click(step(/^Combine/)), fireEvent.change(screen.getByRole("textbox", { name: "Cap per member" }), { target: { value: "0.7" } }))],
  ] as const) {
    it(`takes the old result away after a change of ${what}`, async () => {
      await openResults();
      change();
      expect(screen.queryByRole("table", { name: "Candidates of the Returns view" })).toBeNull();
      fireEvent.click(step(/^Results/));
      expect(screen.getByText("Combine the returns first")).toBeInTheDocument();
      expect(screen.queryByRole("table", { name: "Figures of the combination" })).toBeNull();
    });
  }

  it("is not saved: Make a strategy from this opens the Strategy side with the same candidates", async () => {
    await openResults();
    expect(screen.getByText("A Returns view is not saved and cannot run on an account. A strategy needs a profile for its fees, slippage and gates.")).toBeInTheDocument();
    for (const name of ["Save", "Save as strategy", "Look at the holdout"]) expect(screen.queryByRole("button", { name })).toBeNull();
    press("Make a strategy from this");
    await waitFor(() => expect(address()).not.toContain("mode=returns"));
    expect(address()).toContain("candidates=mom_demo,rev_demo");
    expect(screen.getByRole("radio", { name: "Strategy" })).toBeChecked();
    expect(screen.getByRole("button", { name: "Check correlation" })).toBeEnabled();
    expect(pc.calls.filter((argv) => argv[0] === "strategies" && !["returns", "list", "method-templates"].includes(argv[1] ?? ""))).toEqual([]);
  });
});

// ------------------------------------------------------------------------------------------------ the Combine step

describe("the Method picker and the Advanced fold", () => {
  const two = "/research/strategies/new?step=combine&dataset=majors_1d&profile=binance_spot&candidates=mom_demo,rev_demo";

  it("offers the three built-ins, draws Plugin off with its reason, and keeps Advanced closed", async () => {
    open(COMBINE.replace("candidates=mom_demo", "candidates=mom_demo"));
    await screen.findByRole("radio", { name: "Built-in" });
    expect(screen.getByRole("radio", { name: "Plugin" })).toBeDisabled();
    expect(screen.getByText("Plugin: Not available yet")).toBeInTheDocument();
    expect(screen.getByText("No method plugin exists: there is no discovery and no parameter schema yet.")).toBeInTheDocument();
    const fold = screen.getByRole("button", { name: /^Advanced: defaults used/ });
    expect(fold).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("252 days, rolling")).toBeNull();
    fireEvent.click(fold);
    // Read only: the defaults the fit sends, and no field to change them.
    expect(screen.getByText("252 days, rolling")).toBeInTheDocument();
    expect(screen.getByText("6 months kept out of every fold")).toBeInTheDocument();
    expect(screen.getByText("From the profile binance_spot")).toBeInTheDocument();
    expect(screen.getByText("1.0, stops off")).toBeInTheDocument();
    expect(screen.getByText("The fit uses these. The holdout is looked at on purpose, once, after the fit.")).toBeInTheDocument();
    expect(screen.getAllByText("Not editable here").length).toBeGreaterThan(0);
    expect(screen.queryByRole("textbox", { name: "Training window" })).toBeNull();
    expect(screen.queryByRole("textbox", { name: "Holdout" })).toBeNull();
    expect(screen.queryByRole("textbox", { name: "Slippage" })).toBeNull();
  });

  it("lists equal, inverse volatility and risk parity as the built-in methods", async () => {
    open(two);
    const code = await screen.findByRole("radio", { name: "Code" });
    await waitFor(() => expect(code).toBeEnabled());
    fireEvent.click(screen.getByRole("combobox", { name: "Method" }));
    const names = (await screen.findAllByRole("option")).map((option) => option.textContent ?? "");
    expect(names).toHaveLength(3);
    expect(names.join(" | ")).toMatch(/^Equal weight.* \| Inverse volatility.* \| Risk parity.*$/);
  });

  it("takes a code method as check only: the Fit of two candidates is off and the method opens in the step", async () => {
    await openCode();
    expect(screen.getAllByText("A method written as code is checked, never run: a fit cannot use it. Choose Built-in to fit.").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Fit" })).toBeDisabled();
    expect(address()).toBe(two);
    expect(screen.queryByRole("combobox", { name: "Method" })).toBeNull();
  });

  it("checks the method's parameters before anything is sent: Fit is off, with each one's range", async () => {
    open(two);
    const cap = await screen.findByRole("textbox", { name: "Cap per member" });
    await waitFor(() => expect(cap).not.toHaveAttribute("readonly"));
    fireEvent.change(cap, { target: { value: "2" } });
    expect(screen.getByText("Cap per member: at most 1.")).toBeInTheDocument();
    expect(screen.getByText("Fix the method's parameters first.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Fit" })).toBeDisabled();
    // The floor stays below the cap, as the server asks.
    fireEvent.change(cap, { target: { value: "0.05" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Floor per member" }), { target: { value: "0.05" } });
    expect(screen.getByText("Floor per member: below the cap (0.05).")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Fit" })).toBeDisabled();
    fireEvent.change(screen.getByRole("textbox", { name: "Floor per member" }), { target: { value: "0.01" } });
    expect(screen.queryByText("Fix the method's parameters first.")).toBeNull();
    expect(screen.getByRole("button", { name: "Fit" })).toBeEnabled();
  });
});

describe("the returns while they load", () => {
  it("say they are still working after 10 seconds, as every load does, and not before", () => {
    vi.useFakeTimers();
    try {
      const { result } = renderHook(() => useReturnsView(() => new Promise<ReturnsView>(() => undefined)));
      act(() => void result.current.show("btc_1d", ["mom_demo", "rev_demo"]));
      expect(result.current.state).toEqual({ status: "loading", slow: false });
      act(() => vi.advanceTimersByTime(9_999));
      expect(result.current.state).toEqual({ status: "loading", slow: false });
      act(() => vi.advanceTimersByTime(1));
      expect(result.current.state).toEqual({ status: "loading", slow: true });
    } finally {
      vi.useRealTimers();
    }
  });
});

// ------------------------------------------------------------------------------------------------ the code method

const TWO = "/research/strategies/new?step=combine&dataset=majors_1d&profile=binance_spot&candidates=mom_demo,rev_demo";

/** The Combine step of two candidates with the Code source chosen and its first template loaded. */
async function openCode(over: Partial<Pc> = {}) {
  open(TWO, over);
  const code = await screen.findByRole("radio", { name: "Code" });
  // The correlation check the step asks for is refused by the fake PC; the form is free again after it.
  await waitFor(() => expect(code).toBeEnabled());
  fireEvent.click(code);
  await screen.findByRole("textbox", { name: "Code of the method" });
}

describe("the code method in Combine", () => {
  const checks = () => pc.calls.filter((argv) => argv[0] === "strategies" && argv[1] === "method-check");

  it("says it is check only with its badges, starts from a template of `strategies method-templates`, and shows a pass with its hash", async () => {
    await openCode();
    expect(screen.getByText("Read in the server, never run")).toBeInTheDocument();
    expect(screen.getByText("Blocked: sandbox and D-124 not decided")).toBeInTheDocument();
    expect(screen.getByText(/^You can check a method here; it cannot be run, saved as a version or assigned until a capped sandbox exists/)).toBeInTheDocument();
    expect(pc.calls).toContainEqual(["strategies", "method-templates"]);
    expect(screen.getByRole("combobox", { name: "Template" })).toHaveTextContent("Equal weight with floor");
    expect(screen.getByRole("textbox", { name: "Code of the method" })).toHaveValue(TEMPLATE);
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.getByText("Not checked yet. The check reads the code; it never runs it.")).toBeInTheDocument();
    press("Check");
    expect(await screen.findByText("The check passed")).toBeInTheDocument();
    expect(screen.getByText("9f2c41aa0b7d3e55")).toBeInTheDocument();
    expect(checks()).toEqual([["strategies", "method-check", "-"]]);
    expect(pc.stdin.at(-1)).toBe(TEMPLATE);
    // Nothing else is sent for the method: no run, no fit, no save.
    expect(pc.calls.filter((argv) => argv[0] === "strategies" && !["method-check", "method-templates", "fit", "list"].includes(argv[1] ?? ""))).toEqual([]);
    expect(pc.calls.filter((argv) => argv[0] === "strategies" && argv[1] === "fit" && !argv.includes("--until"))).toEqual([]);
  });

  it("opens another template's code, and lists the imports a method may use", async () => {
    await openCode();
    fireEvent.click(screen.getByRole("combobox", { name: "Template" }));
    fireEvent.click(await screen.findByRole("option", { name: /^Blank/ }));
    expect(screen.getByRole("textbox", { name: "Code of the method" })).toHaveValue("# blank\n");
    fireEvent.click(screen.getByRole("button", { name: /^What this code may use/ }));
    for (const name of ["vector_trading", "math", "typing", "__future__"]) expect(screen.getByText(name)).toBeInTheDocument();
    expect(screen.getByText(/^Nothing else: no numpy and no pandas/)).toBeInTheDocument();
  });

  it("reads the parameters in Params, and says the Sample check is check only", async () => {
    await openCode();
    fireEvent.click(screen.getByRole("tab", { name: "Params" }));
    expect(screen.getByText("The parameters are read when the code is checked. Press Check to read them from the signature.")).toBeInTheDocument();
    press("Check");
    const params = await screen.findByRole("table", { name: "Parameters of the method" });
    expect(within(params).getByText("floor")).toBeInTheDocument();
    expect(within(params).getByText("0.02")).toBeInTheDocument();
    expect(within(params).getByRole("columnheader", { name: "Range" })).toBeInTheDocument();
    expect(within(params).getByText("Needs a new declaration")).toBeInTheDocument();
    expect(screen.getByText(/^A range cannot be declared in code today/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Sample check" }));
    expect(screen.getByText("The sample check is check only")).toBeInTheDocument();
    expect(screen.getByText(/^A code method is read, never run \(D-124\), so there are no weights on sample returns/)).toBeInTheDocument();
    expect(screen.getByText("The last check passed. Nothing was run.")).toBeInTheDocument();
  });

  it("lists the problems with their line, kind, rule, message and fix, marks a line, and says the code changed after the check", async () => {
    await openCode({ check: ok(BLOCKED) });
    press("Check");
    expect(await screen.findByText("2 errors and 1 warning. An error means the method is refused: no hash is pinned.")).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "Problems" });
    expect(within(table).getByText("get_alpha")).toBeInTheDocument();
    expect(within(table).getByText("6:1")).toBeInTheDocument();
    expect(within(table).getByText("Fix look_ahead.")).toBeInTheDocument();
    expect(within(table).getAllByText("Warning")).toHaveLength(1);
    fireEvent.click(within(table).getByRole("button", { name: /Show line 6 in the code/ }));
    expect(screen.getByText("Line 6 is marked in the code.")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Code of the method" }), { target: { value: `${TEMPLATE}\n# changed` } });
    expect(screen.getByText("The result is out of date")).toBeInTheDocument();
    press("Check again");
    await waitFor(() => expect(checks()).toHaveLength(2));
    expect(pc.stdin.at(-1)).toBe(`${TEMPLATE}\n# changed`);
  });

  it("pages many problems ten at a time", async () => {
    const many: MethodCheck = { ...BLOCKED, problems: Array.from({ length: 23 }, (_, at) => problem("banned-call", at + 1)) };
    await openCode({ check: ok(many) });
    press("Check");
    expect(await screen.findByText(`Showing ${PROBLEM_PAGE} of 23 problems`)).toBeInTheDocument();
    press("Show 10 more");
    expect(screen.getByText("Showing 20 of 23 problems")).toBeInTheDocument();
  });

  it("says the check did not finish, and Try again sends it once more", async () => {
    await openCode({ check: fail("NETWORK", "Cannot reach the PC.") });
    press("Check");
    expect(await screen.findByText("The check did not finish")).toBeInTheDocument();
    pc.check = ok(PASSED);
    press("Try again");
    expect(await screen.findByText("The check passed")).toBeInTheDocument();
  });

  it("opens the builder from the address of the earlier code method page", async () => {
    open("/research/strategies/method");
    await waitFor(() => expect(address()).toBe("/research/strategies/new"));
  });

  it("keeps Check busy while the check runs, and says it is still working after 10 seconds", async () => {
    const api: CodeMethodApi = { templates: async () => TEMPLATES as CodeTemplate[], check: () => new Promise<MethodCheck>(() => undefined) };
    render(
      <I18nProvider>
        <CodeMethod api={api} />
      </I18nProvider>,
    );
    expect(await screen.findByRole("textbox", { name: "Code of the method" })).toHaveValue(TEMPLATE);
    vi.useFakeTimers();
    try {
      fireEvent.click(screen.getByRole("button", { name: "Check" }));
      expect(screen.getByRole("button", { name: "Check" })).toHaveAttribute("aria-busy", "true");
      expect(screen.getByText("Checking the code")).toBeInTheDocument();
      act(() => vi.advanceTimersByTime(9_999));
      expect(screen.queryByText("Still working...")).toBeNull();
      act(() => vi.advanceTimersByTime(1));
      expect(screen.getByText("Still working...")).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});

// ------------------------------------------------------------------------------------------------ the words

/** Data the PC sent: names, ids, symbols, the command's own words and the problems of a check. */
const DATA = /^(- \/ [\d.]+x|mom_demo.*|rev_demo.*|r_\w+|BTCUSDT.*|majors_1d.*|binance_spot.*|alts_1d.*|\d+:\d+|banned-import|banned-call|get_alpha|look_ahead|The [\w-]+ rule at line \d+\.|Fix [\w-]+\.|named more than once: .*|the candidates share .*|floor|float, default .*|\/research\/.*|strategies fit .*|[\d.]+x|(Error|Warning) on line \d+: The [\w-]+ rule at line \d+\.\.|vector_trading|math|typing|__future__)$/;

describe("the Vietnamese words", () => {
  it("covers the Returns view, its Combine and Results, each refusal, the Advanced fold and the code method", async () => {
    const seen: string[] = [];
    open(RETURNS);
    press("Show returns", await screen.findByRole("button", { name: "Show returns" }).then(() => document.body));
    await screen.findByRole("table", { name: "Candidates of the Returns view" });
    seen.push(...textsOf(document.body));
    cleanup();
    for (const reason of RETURNS_REASONS) {
      open(RETURNS, { returns: refuse(reason, REFUSALS[reason]) });
      press("Show returns", await screen.findByRole("button", { name: "Show returns" }).then(() => document.body));
      await screen.findByText(REFUSAL[reason].title);
      seen.push(...textsOf(document.body).filter((text) => !REFUSALS[reason].some((said) => said.message === text)));
      cleanup();
    }
    await openCombine({ combined: fail("NETWORK", "Cannot reach the PC.") });
    seen.push(...textsOf(document.body));
    press("Combine the returns");
    seen.push(...textsOf(document.body));
    await screen.findByText("The returns were not combined");
    seen.push(...textsOf(document.body));
    fireEvent.click(step(/^Results/));
    seen.push(...textsOf(document.body));
    cleanup();
    await openResults();
    seen.push(...textsOf(document.body));
    cleanup();
    await openCode({ check: ok(BLOCKED) });
    seen.push(...textsOf(document.body));
    fireEvent.click(screen.getByRole("button", { name: /^What this code may use/ }));
    fireEvent.click(screen.getByRole("button", { name: /^Advanced: defaults used/ }));
    press("Check");
    await screen.findByRole("table", { name: "Problems" });
    seen.push(...textsOf(document.body));
    for (const tab of ["Params", "Sample check"]) {
      fireEvent.click(screen.getByRole("tab", { name: tab }));
      seen.push(...textsOf(document.body));
    }
    expect(missing([...new Set(seen)].filter((text) => !DATA.test(text)))).toEqual([]);
  }, 20_000);
});
