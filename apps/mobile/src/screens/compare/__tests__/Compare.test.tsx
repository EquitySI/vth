import { cleanup, fireEvent, screen } from "@testing-library/react-native";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { createResearchApi } from "../../../api/research";
import { setWidth } from "../../app-shell/__tests__/width";
import { NowProvider } from "../../shared/clock";
import { Compare } from "../Compare";
import { failure, fullPc, runRow, runsPage, type Pc } from "../../runs/__tests__/pc";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

// S-10 on the phone and the tablet (Spec 16 section 18.10, Spec 30 section 6.10.5): two or more runs on one chart.

let pc: Pc;

beforeEach(() => {
  pc = fullPc();
  pc.answers["runs show"] = (argv: string[]) => ({ run: runRow(argv[argv.length - 1] ?? "", { alpha: argv.includes("o_9") ? "rev_demo" : "mom_demo" }) });
  pc.answers["runs list"] = runsPage([runRow("r_1"), runRow("o_9", { alpha: "rev_demo" }), runRow("r_4", { alpha: "carry_fx" })]);
  setWidth(390);
});

afterEach(async () => {
  jest.restoreAllMocks();
  await cleanup();
});

const open = (ids: string[], onNavigate = jest.fn()) =>
  renderIn(
    <NowProvider now={new Date()}>
      <Compare api={createResearchApi(pc.transport)} ids={ids} onNavigate={onNavigate} />
    </NowProvider>,
  );

describe("two runs", () => {
  it("draws both on one chart and puts their metrics side by side, one column per run", async () => {
    await open(["r_1", "o_9"]);

    expect(await screen.findByText("Equity, rebased to 1.00")).toBeTruthy();
    expect(screen.getByText("More metrics")).toBeTruthy();
    expect(screen.getAllByText("r_1").length).toBeGreaterThan(0);
    expect(screen.getAllByText("o_9").length).toBeGreaterThan(0);
    expect(screen.getByText("Best Return")).toBeTruthy();
    expect(pc.sent().find((argv) => argv[1] === "compare")).toEqual(["runs", "compare", "--max-points", "400", "--", "r_1", "o_9"]);
  });

  it("draws the loading chart, the rows and the table on the first read", async () => {
    pc.run.mockImplementation(() => new Promise(() => undefined));
    await open(["r_1", "o_9"]);

    expect(screen.getByLabelText("Loading the chart")).toBeTruthy();
    expect(screen.getByLabelText("Loading the runs")).toBeTruthy();
    expect(screen.getByLabelText("Loading the metrics")).toBeTruthy();
  });

  it("goes back to the runs on a phone", async () => {
    const onNavigate = jest.fn();
    await open(["r_1", "o_9"], onNavigate);
    await screen.findByText("More metrics");

    await fireEvent.press(screen.getByRole("button", { name: /Runs/ }));

    expect(onNavigate).toHaveBeenCalledWith("/runs");
  });

  it("removes a run, writes the new address and lists the run as removed", async () => {
    jest.useFakeTimers();
    const onNavigate = jest.fn();
    await open(["r_1", "o_9", "r_4"], onNavigate);
    await screen.findByText("More metrics");

    await fireEvent.press(screen.getByRole("button", { name: /Remove.*run r_4/ }));
    await jest.advanceTimersByTimeAsync(500);

    expect(onNavigate).toHaveBeenCalledWith("/runs/compare?ids=r_1,o_9");
    expect(screen.getByText("Removed from this comparison")).toBeTruthy();
    jest.useRealTimers();
  });
});

describe("the limits and the empty states", () => {
  it("draws three lines at most on a phone and says so for the others", async () => {
    await open(["r_1", "o_9", "r_4", "r_5"]);

    expect(await screen.findByText(/1 more run in the link is not drawn/)).toBeTruthy();
    expect(pc.sent().find((argv) => argv[1] === "compare")?.slice(-3)).toEqual(["r_1", "o_9", "r_4"]);
  });

  it("draws six on a tablet", async () => {
    setWidth(820);
    await open(["r_1", "o_9", "r_4", "r_5"]);

    await screen.findByText("More metrics");
    expect(screen.queryByText(/not drawn/)).toBeNull();
  });

  it("asks for a second run when the link names one, and offers the finished backtests", async () => {
    await open(["r_1"]);

    expect(await screen.findByText("Pick two runs to compare")).toBeTruthy();
    expect(pc.count("runs compare")).toBe(0);

    await fireEvent.press(screen.getByRole("button", { name: "Add run" }));
    expect(await screen.findByText("Add runs to the comparison")).toBeTruthy();
    expect(pc.sent()).toContainEqual(["runs", "list", "--page-size", "50", "--state", "succeeded", "--kind", "backtest"]);
  });

  it("says the comparison did not load and why", async () => {
    pc.answers["runs compare"] = failure("NOT_FOUND", "run o_9 not found");
    await open(["r_1", "o_9"]);

    expect(await screen.findByText("The comparison did not load")).toBeTruthy();
    expect(screen.getByText("run o_9 not found")).toBeTruthy();
  });
});
