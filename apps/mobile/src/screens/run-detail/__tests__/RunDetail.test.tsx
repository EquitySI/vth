import { AppState } from "react-native";
import { act, cleanup, fireEvent, screen } from "@testing-library/react-native";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { UpdatingMark } from "../../../design/primitives";
import { UPDATING_WAIT_MS } from "../../../design/primitives/updatingmark";
import { createResearchApi } from "../../../api/research";
import { setWidth } from "../../app-shell/__tests__/width";
import { NowProvider } from "../../shared/clock";
import { RunDetail } from "../RunDetail";
import { RUN_REFRESH_MS } from "../runDetailModel";
import { failure, fullPc, runRow, trackAppState, type Pc } from "../../runs/__tests__/pc";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

// S-09 on the phone and the tablet (Spec 16 section 18.9, Spec 30 section 6.10.4): one run and the kinds of it.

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

const open = (id: string, onNavigate = jest.fn()) =>
  renderIn(
    <NowProvider now={new Date()}>
      <RunDetail api={createResearchApi(pc.transport)} id={id} onNavigate={onNavigate} />
      <UpdatingMark />
    </NowProvider>,
  );

describe("a finished backtest", () => {
  it("shows its facts, metrics, curves and trades, and links to its alpha", async () => {
    const onNavigate = jest.fn();
    await open("r_1", onNavigate);

    expect(await screen.findByText("Run r_1")).toBeTruthy();
    expect(screen.getByText("Metrics")).toBeTruthy();
    expect(screen.getByText("Equity and drawdown")).toBeTruthy();
    expect(screen.getByText("Trades")).toBeTruthy();
    expect(screen.getByText("ETHUSDT")).toBeTruthy();
    expect(screen.getByText("Request")).toBeTruthy();

    await fireEvent.press(screen.getByRole("button", { name: /mom_demo/ }));
    expect(onNavigate).toHaveBeenCalledWith("/alphas/mom_demo");
  });

  it("goes back to the list of runs on a phone", async () => {
    const onNavigate = jest.fn();
    await open("r_1", onNavigate);
    await screen.findByText("Run r_1");

    await fireEvent.press(screen.getByRole("button", { name: /Runs/ }));

    expect(onNavigate).toHaveBeenCalledWith("/runs");
  });

  it("loads page 2 of the trades with the next page of the CLI", async () => {
    await open("r_1");
    await screen.findByText("ETHUSDT");

    await fireEvent.press(screen.getByRole("button", { name: /Next/ }));

    expect(await screen.findByText("BTCUSDT")).toBeTruthy();
    expect(pc.sent()).toContainEqual(["runs", "series", "--what", "trades", "--page", "2", "--page-size", "50", "--", "r_1"]);
  });

  it("keeps the trades and says so when a page does not load", async () => {
    await open("r_1");
    await screen.findByText("ETHUSDT");
    pc.answers["runs series"] = failure("STORE_ERROR", "locked");

    await fireEvent.press(screen.getByRole("button", { name: /Next/ }));

    expect(await screen.findByText("That page of trades did not load")).toBeTruthy();
    expect(screen.getByText("ETHUSDT")).toBeTruthy();
  });
});

describe("the other kinds of run", () => {
  it("shows an optimization's steps and never reads a series", async () => {
    await open("o_1");

    expect(await screen.findByText("Steps")).toBeTruthy();
    expect(screen.getByText("Best step")).toBeTruthy();
    expect(pc.count("runs series")).toBe(0);
    expect(pc.count("runs steps")).toBe(1);
  });

  it("shows the progress of a run that is going and no metrics yet", async () => {
    await open("r_2");

    expect(await screen.findByText("Progress")).toBeTruthy();
    expect(screen.getByText("40 %")).toBeTruthy();
    expect(screen.queryByText("Trades")).toBeNull();
    expect(pc.count("runs series")).toBe(0);
  });

  it("shows the error of a failed run", async () => {
    await open("r_3");

    expect(await screen.findByText("The run failed")).toBeTruthy();
    expect(screen.getByText("profile binance_spot has no fee table")).toBeTruthy();
  });

  it("says a cancelled run has no metrics", async () => {
    pc.answers["runs show"] = { run: runRow("r_9", { state: "cancelled", metrics: null }) };
    await open("r_9");

    expect(await screen.findByText("This run was cancelled")).toBeTruthy();
  });

  it("says a run that no longer exists is gone", async () => {
    pc.answers["runs show"] = failure("NOT_FOUND", "run r_404 not found");
    await open("r_404");

    expect(await screen.findByText("This run no longer exists")).toBeTruthy();
  });

  it("says the run did not load for another failure, and tries again", async () => {
    pc.answers["runs show"] = failure("STORE_ERROR", "The store is locked");
    await open("r_1");
    expect(await screen.findByText("The run did not load")).toBeTruthy();

    pc.answers["runs show"] = (argv: string[]) => ({ run: runRow(argv[argv.length - 1] ?? "") });
    await fireEvent.press(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByText("Metrics")).toBeTruthy();
  });
});

describe("loading and reading again", () => {
  it("draws the loading parts of the run on the first read", async () => {
    pc.run.mockImplementation(() => new Promise(() => undefined));
    await open("r_1");

    expect(screen.getByLabelText("Loading the metrics")).toBeTruthy();
    expect(screen.getByLabelText("Loading the chart")).toBeTruthy();
    expect(screen.getByLabelText("Loading the trades")).toBeTruthy();
  });

  it("keeps the run on a refresh and says Updating", async () => {
    jest.useFakeTimers();
    await open("r_1");
    await act(async () => undefined);
    expect(screen.getByText("Metrics")).toBeTruthy();

    let finish: (data: unknown) => void = () => undefined;
    pc.run.mockImplementationOnce(() => new Promise((resolve) => (finish = (data) => resolve({ ok: true, schema: "x", data }))));
    await act(async () => app.send("background"));
    await act(async () => app.send("active"));
    await act(async () => jest.advanceTimersByTime(UPDATING_WAIT_MS + 10));

    expect(screen.getByText("Metrics")).toBeTruthy();
    expect(screen.getByText("Updating")).toBeTruthy();
    await act(async () => finish({ run: runRow("r_1") }));
    expect(screen.queryByText("Updating")).toBeNull();
  });

  it("reads a run that is going every 10 s, and stops in the background", async () => {
    jest.useFakeTimers();
    await open("r_2");
    await act(async () => undefined);
    const shows = () => pc.count("runs show");
    const first = shows();

    await act(async () => jest.advanceTimersByTime(RUN_REFRESH_MS + 50));
    expect(shows()).toBe(first + 1);

    await act(async () => app.send("background"));
    const calls = pc.run.mock.calls.length;
    await act(async () => jest.advanceTimersByTime(10 * 60_000));
    expect(pc.run.mock.calls.length).toBe(calls);
  });

  it("reads a finished run once and then no more", async () => {
    jest.useFakeTimers();
    await open("r_1");
    await act(async () => undefined);
    const calls = pc.run.mock.calls.length;

    await act(async () => jest.advanceTimersByTime(5 * 60_000));

    expect(pc.run.mock.calls.length).toBe(calls);
  });
});
