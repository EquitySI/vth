import { AppState } from "react-native";
import { act, cleanup, fireEvent, screen } from "@testing-library/react-native";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { UpdatingMark } from "../../../design/primitives";
import { UPDATING_WAIT_MS } from "../../../design/primitives/updatingmark";
import { createResearchApi } from "../../../api/research";
import { setWidth } from "../../app-shell/__tests__/width";
import { NowProvider } from "../../shared/clock";
import { DatasetDetail } from "../../dataset-detail/DatasetDetail";
import { Datasets } from "../Datasets";
import { dataset, failure, fullPc, trackAppState, type Pc } from "../../runs/__tests__/pc";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

// S-12 and S-13 on the phone and the tablet (Spec 16 sections 18.12 and 18.13, Spec 30 section 6.10.7).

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

const api = () => createResearchApi(pc.transport);
const openList = (onNavigate = jest.fn(), openId: string | null = null) =>
  renderIn(
    <NowProvider now={new Date()}>
      <Datasets api={api()} onNavigate={onNavigate} open={openId} />
      <UpdatingMark />
    </NowProvider>,
  );
const openDetail = (id: string, onClose = jest.fn()) =>
  renderIn(
    <NowProvider now={new Date()}>
      <DatasetDetail api={api()} id={id} onClose={onClose} />
    </NowProvider>,
  );

describe("the datasets", () => {
  it("lists them by source with their bar size, symbols, range and size, and marks an invalid one", async () => {
    await openList();

    expect(await screen.findByRole("button", { name: /Open dataset binance_spot_1d$/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Open dataset sample_panel$/ })).toBeTruthy();
    expect(screen.getByText("Invalid")).toBeTruthy();
    expect(screen.getAllByText(/2 symbols/).length).toBeGreaterThan(0);
    expect(screen.getByText("binance")).toBeTruthy();
    expect(screen.getByText("Other")).toBeTruthy();
    expect(pc.sent()).toEqual([["data", "list"]]);
  });

  it("says download, update and delete are the PC's", async () => {
    await openList();

    expect(await screen.findByText("Open this on the PC")).toBeTruthy();
  });

  it("loads as the grouped skeleton, and says when the list did not load", async () => {
    pc.run.mockImplementationOnce(() => new Promise(() => undefined));
    await openList();
    expect(screen.getByLabelText("Loading the datasets")).toBeTruthy();
    await cleanup();

    pc = fullPc();
    pc.answers["data list"] = failure("DATA_ERROR", "The data folder is missing");
    await openList();
    expect(await screen.findByText("The datasets did not load")).toBeTruthy();
    expect(screen.getByText("The data folder is missing")).toBeTruthy();
  });

  it("says the PC has no dataset", async () => {
    pc.answers["data list"] = { items: [] };
    await openList();

    expect(await screen.findByText("No datasets on the PC")).toBeTruthy();
  });

  it("goes to a dataset's own screen on a phone, and opens it beside the list on a tablet", async () => {
    const onNavigate = jest.fn();
    await openList(onNavigate);
    await fireEvent.press(await screen.findByRole("button", { name: /Open dataset binance_spot_1d$/ }));
    expect(onNavigate).toHaveBeenCalledWith("/datasets/binance_spot_1d");
    await cleanup();

    setWidth(820);
    const again = jest.fn();
    await openList(again);
    expect(await screen.findByText("Pick a dataset")).toBeTruthy();
    await fireEvent.press(await screen.findByRole("button", { name: /Open dataset binance_spot_1d$/ }));
    expect(await screen.findByText("Facts")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Open dataset sample_panel$/ })).toBeTruthy();
    expect(again).not.toHaveBeenCalled();
  });

  it("keeps the list on a refresh and says Updating", async () => {
    jest.useFakeTimers();
    await openList();
    await act(async () => undefined);
    let finish: (data: unknown) => void = () => undefined;
    pc.run.mockImplementationOnce(() => new Promise((resolve) => (finish = (data) => resolve({ ok: true, schema: "x", data }))));
    await act(async () => app.send("background"));
    await act(async () => app.send("active"));
    await act(async () => jest.advanceTimersByTime(UPDATING_WAIT_MS + 10));

    expect(screen.getByRole("button", { name: /Open dataset binance_spot_1d$/ })).toBeTruthy();
    expect(screen.getByText("Updating")).toBeTruthy();
    await act(async () => finish({ items: [dataset("new_1d")] }));
    expect(screen.getByRole("button", { name: /Open dataset new_1d$/ })).toBeTruthy();
  });

  it("sends nothing on a timer, in front or in the background", async () => {
    jest.useFakeTimers();
    await openList();
    await act(async () => undefined);
    const calls = pc.run.mock.calls.length;

    await act(async () => app.send("background"));
    await act(async () => jest.advanceTimersByTime(10 * 60_000));

    expect(pc.run.mock.calls.length).toBe(calls);
  });
});

describe("one dataset", () => {
  it("shows its facts, the table of its first rows and the statistics of the symbol", async () => {
    await openDetail("binance_spot_1d");

    expect(await screen.findByText("Facts")).toBeTruthy();
    expect((await screen.findAllByText("Rows")).length).toBeGreaterThan(0);
    expect(await screen.findByText("Statistics")).toBeTruthy();
    expect((await screen.findAllByText("42,300")).length).toBeGreaterThan(0);
    expect(screen.getByText(/The first 3 rows of 4,000/)).toBeTruthy();
    expect(await screen.findByText("Total return")).toBeTruthy();
    expect(pc.sent()).toEqual(
      expect.arrayContaining([
        ["data", "show", "--", "binance_spot_1d"],
        ["data", "preview", "--limit", "50", "--symbol", "BTCUSDT", "--", "binance_spot_1d"],
        ["data", "stats", "--", "binance_spot_1d"],
      ]),
    );
  });

  it("draws the chart from the same preview answer, without a second read", async () => {
    await openDetail("binance_spot_1d");
    await screen.findAllByText("42,300");
    const previews = pc.count("data preview");

    await fireEvent.press(screen.getByRole("radio", { name: "Chart" }));

    expect(await screen.findByText(/The first 3 bars of 4,000/)).toBeTruthy();
    expect(pc.count("data preview")).toBe(previews);
    expect(pc.count("data bars")).toBe(0);
    expect(pc.count("data query")).toBe(0);
  });

  it("says a dataset with no candle columns has no chart", async () => {
    pc.answers["data preview"] = { columns: ["datetime", "value"], rows: [["2024-01-01T00:00:00Z", 1]], total: 1 };
    await openDetail("binance_spot_1d");
    await screen.findByText("Facts");

    await fireEvent.press(screen.getByRole("radio", { name: "Chart" }));

    expect(await screen.findByText("No candles for this dataset")).toBeTruthy();
  });

  it("reads the rows again for another symbol and keeps the facts", async () => {
    await openDetail("binance_spot_1d");
    await screen.findAllByText("42,300");

    await fireEvent.press(screen.getByLabelText(/^Symbol/));
    await fireEvent.press(await screen.findByText("ETHUSDT"));

    expect(pc.sent()).toContainEqual(["data", "preview", "--limit", "50", "--symbol", "ETHUSDT", "--", "binance_spot_1d"]);
    expect(screen.getByText("Facts")).toBeTruthy();
  });

  it("lists the problems of an invalid dataset, and says what is the PC's", async () => {
    await openDetail("broken_1m");

    expect(await screen.findByText("This dataset is invalid: 1 problem found")).toBeTruthy();
    expect(screen.getByText("gap in BTCUSDT")).toBeTruthy();
    expect(screen.getByText("Open this on the PC")).toBeTruthy();
  });

  it("draws the loading parts, and says a dataset that is gone is gone", async () => {
    pc.run.mockImplementationOnce(() => new Promise(() => undefined));
    await openDetail("binance_spot_1d");
    expect(screen.getByLabelText("Loading the dataset")).toBeTruthy();
    await cleanup();

    pc = fullPc();
    pc.answers["data show"] = failure("DATA_ERROR", "dataset gone not found");
    await openDetail("gone");
    expect(await screen.findByText("This dataset no longer exists")).toBeTruthy();
  });

  it("keeps the rows when the statistics fail", async () => {
    pc.answers["data stats"] = failure("DATA_ERROR", "stats timed out");
    await openDetail("binance_spot_1d");

    expect(await screen.findByText("The statistics did not load")).toBeTruthy();
    expect(screen.getAllByText("42,300").length).toBeGreaterThan(0);
  });
});
