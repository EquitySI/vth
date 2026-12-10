import { AppState } from "react-native";
import { act, cleanup, fireEvent, screen, within } from "@testing-library/react-native";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { UpdatingMark } from "../../../design/primitives";
import { UPDATING_WAIT_MS } from "../../../design/primitives/updatingmark";
import { createResearchApi } from "../../../api/research";
import { setWidth } from "../../app-shell/__tests__/width";
import { NowProvider } from "../../shared/clock";
import { Runs } from "../Runs";
import { RUNNING_REFRESH_MS } from "../runsModel";
import { RUN_REFRESH_MS } from "../../run-detail/runDetailModel";
import { fullPc, makePc, option, runRow, runsPage, trackAppState, type Pc } from "./pc";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

// S-08 on the phone and the tablet (Spec 16 section 18.8, Spec 30 section 6.10.3): a page of runs with the metrics line,
// filters, Compare, and a run that opens beside the list from 700 pt.

let pc: Pc;
let app: ReturnType<typeof trackAppState>;

beforeEach(() => {
  pc = fullPc();
  app = trackAppState(AppState, jest.spyOn);
  setWidth(390);
});

afterEach(async () => {
  jest.restoreAllMocks();
  jest.useRealTimers();
  await cleanup();
});

const open = (onNavigate = jest.fn(), props: { filters?: { alpha: string }; open?: string } = {}) =>
  renderIn(
    <NowProvider now={new Date()}>
      <Runs api={createResearchApi(pc.transport)} onNavigate={onNavigate} {...props} />
      <UpdatingMark />
    </NowProvider>,
  );

const texts = (name: string) => within(screen.getByLabelText(name)).getAllByText(/./).map((node) => String(node.props.children).replace(/\u00a0/g, " ").replace(/\u2212/g, "-"));

describe("the list of runs", () => {
  it("lists each run with its state, its alpha and its dataset", async () => {
    await open();

    expect(await screen.findByRole("button", { name: /Open run r_1$/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Open run r_2$/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Open run o_1$/ })).toBeTruthy();
    expect(screen.getByText("Failed")).toBeTruthy();
    expect(screen.getByText("profile binance_spot has no fee table")).toBeTruthy();
    expect(pc.sent()[0]).toEqual(["runs", "list", "--page", "1", "--page-size", "20"]);
  });

  it("writes the metrics line in its order, and a dash for what is null", async () => {
    pc.answers["runs list"] = runsPage([runRow("r_1"), runRow("r_5", { metrics: { total_return: -0.05, sharpe_ratio: null, max_drawdown: null } })]);
    await open();
    await screen.findByRole("button", { name: /Open run r_1$/ });

    const full = texts("Result of r_1");
    const sparse = texts("Result of r_5");
    expect(full).toEqual(["Return", "+21.3 %", "Sharpe", "1.42", "MDD", "-9.1 %", "Fee rate / Turnover", "- / -", "Win rate", "-"]);
    expect(sparse).toEqual(["Return", "-5.0 %", "Sharpe", "-", "MDD", "-", "Fee rate / Turnover", "- / -", "Win rate", "-"]);
  });

  it("shows the progress of a run that is going", async () => {
    await open();
    await screen.findByRole("button", { name: /Open run r_2$/ });

    expect(screen.getByText("40 %")).toBeTruthy();
  });

  it("opens a run on a phone at its own address, and the runs of an alpha ask for that alpha", async () => {
    const onNavigate = jest.fn();
    await open(onNavigate, { filters: { alpha: "mom_demo" } });

    await fireEvent.press(await screen.findByRole("button", { name: /Open run r_1$/ }));

    expect(onNavigate).toHaveBeenCalledWith("/runs/r_1");
    expect(option(pc.sent()[0] ?? [], "--alpha")).toBe("mom_demo");
  });

  it("on a tablet shows the list and the run side by side from 700 pt", async () => {
    setWidth(820);
    const onNavigate = jest.fn();
    await open(onNavigate);
    await fireEvent.press(await screen.findByRole("button", { name: /Open run r_1$/ }));

    expect(await screen.findByText("Run r_1")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Open run r_2$/ })).toBeTruthy();
    expect(onNavigate).not.toHaveBeenCalled();
    expect(pc.sent().map((argv) => argv.join(" "))).toContain("runs show -- r_1");
  });

  it("opens at once the run the address names on a tablet", async () => {
    setWidth(820);
    await open(jest.fn(), { open: "r_1" });

    expect(await screen.findByText("Run r_1")).toBeTruthy();
  });

  it("says the PC has no runs yet", async () => {
    pc.answers["runs list"] = runsPage([]);
    await open();

    expect(await screen.findByText(/No runs/)).toBeTruthy();
  });

  it("says the runs did not load and tries again", async () => {
    const failing = makePc({ "runs list": () => ({ ok: false, schema: "x", error: { code: "STORE_ERROR", message: "The store is locked" } }), "alphas list": { items: [] } });
    pc = failing;
    await open();

    expect(await screen.findByText("The runs did not load")).toBeTruthy();
    expect(screen.getByText("The store is locked")).toBeTruthy();
  });

  it("filters by the state, asking the PC for it", async () => {
    await open();
    await screen.findByRole("button", { name: /Open run r_1$/ });
    pc.answers["runs list"] = runsPage([runRow("r_3", { state: "failed", error: "x", metrics: null })]);

    await fireEvent.press(screen.getByRole("button", { name: "Filters and sort" }));
    await fireEvent.press(await screen.findByText("All statuses"));
    await fireEvent.press((await screen.findAllByText("Failed")).at(-1)!);

    expect(await screen.findByRole("button", { name: /Open run r_3$/ })).toBeTruthy();
    expect(pc.sent().some((argv) => option(argv, "--state") === "failed")).toBe(true);
  });
});

describe("Compare from the list", () => {
  it("picks two runs and goes to Compare with their ids", async () => {
    pc.answers["runs list"] = runsPage([runRow("r_1"), runRow("r_4", { alpha: "rev_demo" })]);
    const onNavigate = jest.fn();
    await open(onNavigate);
    await screen.findByRole("button", { name: /Open run r_1$/ });

    await fireEvent.press(screen.getByRole("button", { name: "Select runs to compare" }));
    await fireEvent.press(screen.getByRole("checkbox", { name: /Select run r_1 for Compare/ }));
    await fireEvent.press(screen.getByRole("checkbox", { name: /Select run r_4 for Compare/ }));
    await fireEvent.press(screen.getByRole("button", { name: "Compare 2 runs" }));

    expect(onNavigate).toHaveBeenCalledWith("/runs/compare?ids=r_1,r_4");
  });
});

describe("no request in the background (Spec 30 section 6.8)", () => {
  const listCalls = () => pc.count("runs list");

  it("reads page 1 every 10 s while a run is going and the screen is in front, and stops in the background", async () => {
    jest.useFakeTimers();
    await open();
    await act(async () => undefined);
    expect(listCalls()).toBeGreaterThanOrEqual(1);
    const first = listCalls();

    await act(async () => jest.advanceTimersByTime(RUNNING_REFRESH_MS + 50));
    expect(listCalls()).toBe(first + 1);

    await act(async () => app.send("background"));
    const calls = pc.run.mock.calls.length;
    await act(async () => jest.advanceTimersByTime(10 * 60_000));
    expect(pc.run.mock.calls.length).toBe(calls);
  });

  it("reads nothing on a timer while no run is going", async () => {
    jest.useFakeTimers();
    pc.answers["runs list"] = runsPage([runRow("r_1")]);
    await open();
    await act(async () => undefined);
    const calls = pc.run.mock.calls.length;

    await act(async () => jest.advanceTimersByTime(5 * 60_000));

    expect(pc.run.mock.calls.length).toBe(calls);
  });

  it("reads again at once when the app comes back, keeps the rows and says Updating", async () => {
    jest.useFakeTimers();
    pc.answers["runs list"] = runsPage([runRow("r_1")]);
    await open();
    await act(async () => undefined);
    let finish: (data: unknown) => void = () => undefined;
    pc.run.mockImplementationOnce(() => new Promise((resolve) => (finish = (data) => resolve({ ok: true, schema: "x", data }))));
    await act(async () => app.send("background"));
    await act(async () => app.send("active"));
    await act(async () => jest.advanceTimersByTime(UPDATING_WAIT_MS + 10));

    expect(screen.getByRole("button", { name: /Open run r_1$/ })).toBeTruthy();
    expect(screen.getByText("Updating")).toBeTruthy();
    await act(async () => finish(runsPage([runRow("r_7")])));
    expect(screen.getByRole("button", { name: /Open run r_7$/ })).toBeTruthy();
  });

  it("keeps the two refresh intervals at 10 s", () => {
    expect(RUNNING_REFRESH_MS).toBe(10_000);
    expect(RUN_REFRESH_MS).toBe(10_000);
  });
});

describe("loading", () => {
  it("draws the grouped skeleton on the first read", async () => {
    pc.run.mockImplementation(() => new Promise(() => undefined));
    await open();

    expect(screen.getByLabelText("Loading the runs")).toBeTruthy();
  });
});
