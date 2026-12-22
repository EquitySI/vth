import { act, cleanup, configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { setTransport } from "../src/api/transport";
import { CODE_REREAD_MS } from "../src/screens/alpha-detail/useCode";
import { checkOf, codeReducer, initialCodeLocal, panelOf, runBlock, withLine } from "../src/screens/alpha-studio/studioModel";
import { address, callsOf, fail, ok, openPage, pc, runRow } from "./fixtures/alphaPage";

// The Code tab of the alpha page (`?tab=code`) on a fake PC: the file read only with the marks of Lint, its toolbar, and
// under it one switch between Problems, Validate and Output. The file is edited in the person's own editor: the page
// reads it again by itself, and an error in it turns Run off on every tab.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));
afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
});

const CODE = "/research/alphas/setup_mom?tab=code";
const BANNED = { line: 2, column: 4, severity: "error", code: "banned-import", message: "import os is banned" };
const UNUSED = { line: 3, column: 0, severity: "warning", code: "unused", message: "x is never used" };

const toolbar = async () => within(await screen.findByRole("toolbar", { name: "Code actions" }));
const check = (name: string | RegExp) => screen.getByRole("radio", { name });

describe("the file", () => {
  it("is shown read only: Save is off, the badge says Saved, and nothing writes it", async () => {
    openPage(CODE);
    const actions = await toolbar();
    expect(actions.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(actions.getByText("Saved")).toBeInTheDocument();
    expect(screen.getByText("setup_mom(df):", { exact: false })).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(callsOf("alphas save")).toEqual([]);
  });

  it("is drawn as a loading part first, and says why when it does not load", async () => {
    let release = (): void => undefined;
    openPage(CODE, { gates: { "alphas source": () => new Promise<void>((resolve) => (release = resolve)) }, fails: { "alphas source": fail("STORE_ERROR", "the file is locked") } });
    expect(await screen.findByRole("status", { name: "Loading the code" })).toBeInTheDocument();
    await act(async () => release());
    expect(await screen.findByText("The code did not load")).toBeInTheDocument();
    pc.fails = {};
    pc.gates = {};
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await toolbar();
  });

  it("is read again while the tab is open, so an edit in the person's own editor shows", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    openPage(CODE);
    await toolbar();
    pc.source = "@register_alpha()\ndef setup_mom(df):\n    return df.open_edited\n";
    pc.lint = [BANNED];
    await act(async () => vi.advanceTimersByTimeAsync(CODE_REREAD_MS + 100));
    expect(await screen.findByText(/open_edited/)).toBeInTheDocument();
    expect(await screen.findByText("import os is banned")).toBeInTheDocument();
  });
});

describe("the checks under the code", () => {
  it("are one switch between Problems, Validate and Output, and open on Output when Lint found nothing", async () => {
    openPage(CODE);
    await toolbar();
    const group = screen.getByRole("radiogroup", { name: "Checks" });
    expect(within(group).getAllByRole("radio").map((radio) => radio.getAttribute("aria-label") ?? radio.textContent ?? "")).toHaveLength(3);
    expect(check("Output")).toBeChecked();
    expect(screen.getByText("Nothing yet. The lines of a backtest appear here as it runs.")).toBeInTheDocument();
    fireEvent.click(check("Problems"));
    expect(screen.getByText(/^No problems in this version of the file\./)).toBeInTheDocument();
    fireEvent.click(check("Validate"));
    expect(screen.getByText(/Press Validate to run it on this version of the file\./)).toBeInTheDocument();
  });

  it("list the problems of Lint with their line and column, and an error turns Run off with the reason", async () => {
    openPage(CODE, { lint: [BANNED, UNUSED] });
    const table = await screen.findByRole("table", { name: "Problems" });
    expect(check("Problems 2")).toBeChecked();
    // `alphas lint` counts columns from 0, the screen from 1.
    expect(within(table).getByText("2:5")).toBeInTheDocument();
    expect(within(table).getByText("banned-import")).toBeInTheDocument();
    expect(screen.getByText("1 error and 1 warning. An error blocks Run.")).toBeInTheDocument();
    expect(screen.getByText("Run is off. Fix the error under Problems first.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run" })).toBeDisabled();
  });

  it("an error in the file turns Run off on Results too", async () => {
    openPage("/research/alphas/setup_mom", { lint: [BANNED] });
    expect(await screen.findByText("Run is off. Fix the error under Problems first.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run" })).toBeDisabled();
  });

  it("Lint asks again and opens Problems", async () => {
    openPage(CODE);
    const actions = await toolbar();
    await waitFor(() => expect(callsOf("alphas lint")).toHaveLength(1));
    pc.lint = [UNUSED];
    fireEvent.click(actions.getByRole("button", { name: "Lint" }));
    expect(await screen.findByText("x is never used")).toBeInTheDocument();
    expect(screen.getByText("No errors and 1 warning.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run" })).toBeEnabled();
  });

  it("Validate runs the causality check and shows its answer", async () => {
    openPage(CODE);
    fireEvent.click((await toolbar()).getByRole("button", { name: "Validate" }));
    await waitFor(() => expect(pc.streamed.map((argv) => argv[0])).toEqual(["check"]));
    expect(check("Validate")).toBeChecked();
    await act(async () => pc.finish?.(ok({ causal: true, message: "No look-ahead found", rows_checked: 12 })));
    expect(await screen.findByText("Validation passed")).toBeInTheDocument();
    expect(screen.getAllByText("No look-ahead found").length).toBeGreaterThan(0);
  });

  it("says why Validate did not finish", async () => {
    openPage(CODE);
    fireEvent.click((await toolbar()).getByRole("button", { name: "Validate" }));
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    await act(async () => pc.finish?.(fail("DATA_ERROR", "sample_panel is empty")));
    expect(await screen.findByText("Validate did not finish")).toBeInTheDocument();
    expect(screen.getByText("sample_panel is empty")).toBeInTheDocument();
  });

  it("Output shows the lines of the backtest Run started, and the run it stored", async () => {
    openPage(CODE);
    await toolbar();
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    await act(async () => pc.emit?.({ event: "progress", percent: 40, label: "bars 40/100" }));
    expect(await screen.findByText(/bars 40\/100/)).toBeInTheDocument();
    expect(screen.getByText(/^Running, 40\s% done\.$/)).toBeInTheDocument();
    pc.runs = [runRow("r_new00000"), runRow("r_latest00")];
    await act(async () => pc.finish?.(ok({ run: { runs: ["r_new00000"] } })));
    expect(await screen.findByText(/Saved as run r_new00000\./)).toBeInTheDocument();
    expect(address()).toBe(CODE);
  });
});

describe("the model", () => {
  it("another version of the file forgets what was said of the old one and keeps the open check", () => {
    const problem = { line: 1, column: 1, severity: "error" as const, message: "m", code: null };
    const linted = codeReducer(initialCodeLocal("validate"), { type: "linted", problems: [problem], asked: false });
    expect(checkOf(linted)).toBe("validate");
    expect(codeReducer(linted, { type: "read" })).toEqual(initialCodeLocal("validate"));
    expect(checkOf(initialCodeLocal())).toBe("output");
    expect(runBlock([problem, problem])).toBe("Fix the 2 errors under Problems first.");
    expect(runBlock([{ ...problem, severity: "warning" }])).toBeNull();
  });

  it("reads the check of an address, and adds a line of output once", () => {
    expect(panelOf(new URLSearchParams("panel=validate"))).toBe("validate");
    expect(panelOf(new URLSearchParams("panel=result"))).toBeUndefined();
    expect(withLine(["a"], "a")).toEqual(["a"]);
    expect(withLine(["a"], "")).toEqual(["a"]);
    expect(withLine(["a"], "b")).toEqual(["a", "b"]);
  });
});
