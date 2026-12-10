import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react-native";
import { useLocalSearchParams } from "expo-router";
import AlphasRoute from "../../../../app/alphas/index";
import AlphaDetailRoute from "../../../../app/alphas/[name]";
import DatasetsRoute from "../../../../app/datasets/index";
import DatasetDetailRoute from "../../../../app/datasets/[id]";
import ResearchRoute from "../../../../app/(tabs)/research";
import CompareRoute from "../../../../app/(tabs)/runs/compare";
import RunDetailRoute from "../../../../app/(tabs)/runs/[id]";
import RunsRoute from "../../../../app/(tabs)/runs/index";
import { useConnection } from "../../../connection/provider";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { setWidth } from "../../app-shell/__tests__/width";
import { NowProvider } from "../../shared/clock";
import { fullPc, option, type Pc } from "./pc";

const mockOpen = jest.fn();
const mockSetParams = jest.fn();
const mockRouter = { back: jest.fn(), canGoBack: jest.fn(() => true), navigate: jest.fn(), setParams: mockSetParams };

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return {
    useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]),
    useRouter: () => mockRouter,
    useLocalSearchParams: jest.fn(),
    Stack: { Screen: () => null },
  };
});
jest.mock("../../../connection/provider", () => ({ useConnection: jest.fn() }));
jest.mock("../../app-shell/AppShell", () => ({
  AppShell: ({ children }: { children: unknown }) => children,
  useOpenAddress: () => mockOpen,
}));

// The routes of the Research tab and of the screens outside the tabs: each opens its screen from the address, and the
// routes of today still resolve (Spec 30 section 14.9).

let pc: Pc;

beforeEach(() => {
  jest.clearAllMocks();
  pc = fullPc();
  (useConnection as jest.Mock).mockReturnValue({ state: "connected", transport: pc.transport });
  (useLocalSearchParams as jest.Mock).mockReturnValue({});
  setWidth(390);
});

afterEach(async () => {
  await cleanup();
});

const show = (element: React.ReactElement) => renderIn(<NowProvider now={new Date()}>{element}</NowProvider>);

describe("the Research tab", () => {
  it("opens on the library of alphas", async () => {
    await show(<ResearchRoute />);

    expect(await screen.findByRole("button", { name: /Open alpha mom_demo$/ })).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: /Open alpha mom_demo$/ }));
    expect(mockOpen).toHaveBeenCalledWith("/alphas/mom_demo");
  });

  it("reads nothing while no PC is paired and says so", async () => {
    (useConnection as jest.Mock).mockReturnValue({ state: "unpaired", transport: null });
    await show(<ResearchRoute />);

    expect(await screen.findByText("The alphas did not load")).toBeTruthy();
    expect(pc.run).not.toHaveBeenCalled();
  });
});

describe("the alphas", () => {
  it("/alphas is the library, as before", async () => {
    await show(<AlphasRoute />);

    expect(await screen.findByRole("button", { name: /Open alpha rev_demo$/ })).toBeTruthy();
  });

  it("/alphas/<name> is a screen of its own with Back on a phone", async () => {
    (useLocalSearchParams as jest.Mock).mockReturnValue({ name: "mom_demo" });
    await show(<AlphaDetailRoute />);

    expect(await screen.findByText("mom_demo.py")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Open alpha rev_demo$/ })).toBeNull();
    await fireEvent.press(screen.getByRole("button", { name: /Alphas/ }));
    expect(mockRouter.back).toHaveBeenCalled();
  });

  it("/alphas/<name> is the library with the alpha beside it on a tablet", async () => {
    setWidth(820);
    (useLocalSearchParams as jest.Mock).mockReturnValue({ name: "mom_demo" });
    await show(<AlphaDetailRoute />);

    expect(await screen.findByText("mom_demo.py")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Open alpha rev_demo$/ })).toBeTruthy();
  });
});

describe("the runs", () => {
  it("/runs lists runs, and ?alpha= asks for the runs of that alpha", async () => {
    (useLocalSearchParams as jest.Mock).mockReturnValue({ alpha: "mom_demo" });
    await show(<RunsRoute />);

    expect(await screen.findByRole("button", { name: /Open run r_1$/ })).toBeTruthy();
    expect(option(pc.sent()[0] ?? [], "--alpha")).toBe("mom_demo");
  });

  it("opening a run from the list goes to /runs/<id>, and the run links to its alpha", async () => {
    await show(<RunsRoute />);
    await fireEvent.press(await screen.findByRole("button", { name: /Open run r_1$/ }));
    expect(mockOpen).toHaveBeenCalledWith("/runs/r_1");
    await cleanup();

    (useLocalSearchParams as jest.Mock).mockReturnValue({ id: "r_1" });
    await show(<RunDetailRoute />);
    await fireEvent.press(await screen.findByRole("button", { name: /mom_demo/ }));
    expect(mockOpen).toHaveBeenCalledWith("/alphas/mom_demo");
  });

  it("/runs/<id> is the list with the run beside it on a tablet", async () => {
    setWidth(820);
    (useLocalSearchParams as jest.Mock).mockReturnValue({ id: "r_1" });
    await show(<RunDetailRoute />);

    expect(await screen.findByText("Run r_1")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Open run r_2$/ })).toBeTruthy();
  });

  it.each([
    ["?ids=", { ids: "r_1,o_9" }],
    ["?id1=&id2= of today", { id1: "r_1", id2: "o_9" }],
  ])("/runs/compare%s compares the two runs", async (_name, params) => {
    (useLocalSearchParams as jest.Mock).mockReturnValue(params);
    await show(<CompareRoute />);

    expect(await screen.findByText("More metrics")).toBeTruthy();
    expect(pc.sent().find((argv) => argv[1] === "compare")?.slice(-2)).toEqual(["r_1", "o_9"]);
  });
});

describe("the datasets", () => {
  it("/datasets is the list and /datasets/<id> the dataset", async () => {
    await show(<DatasetsRoute />);
    expect(await screen.findByRole("button", { name: /Open dataset binance_spot_1d$/ })).toBeTruthy();
    await cleanup();

    (useLocalSearchParams as jest.Mock).mockReturnValue({ id: "binance_spot_1d" });
    await show(<DatasetDetailRoute />);
    expect(await screen.findByText("Facts")).toBeTruthy();
  });

  it("/datasets/<id> is the list with the dataset beside it on a tablet", async () => {
    setWidth(820);
    (useLocalSearchParams as jest.Mock).mockReturnValue({ id: "binance_spot_1d" });
    await show(<DatasetDetailRoute />);

    expect(await screen.findByText("Facts")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Open dataset sample_panel$/ })).toBeTruthy();
  });
});

describe("what the screens send", () => {
  const ALLOWED = ["alphas library", "alphas list", "alphas show", "alphas source", "runs list", "runs show", "runs series", "runs steps", "runs compare", "data list", "data show", "data preview", "data stats"];

  it("is one of the allowed reads for every screen, and never `data query`, `data bars` or `data markets`", async () => {
    const screens: [Record<string, string>, React.ReactElement][] = [
      [{}, <ResearchRoute key="a" />],
      [{ name: "mom_demo" }, <AlphaDetailRoute key="b" />],
      [{}, <RunsRoute key="c" />],
      [{ id: "r_1" }, <RunDetailRoute key="d" />],
      [{ id: "o_1" }, <RunDetailRoute key="e" />],
      [{ ids: "r_1,o_9" }, <CompareRoute key="f" />],
      [{}, <DatasetsRoute key="g" />],
      [{ id: "binance_spot_1d" }, <DatasetDetailRoute key="h" />],
    ];
    for (const [params, element] of screens) {
      (useLocalSearchParams as jest.Mock).mockReturnValue(params);
      await show(element);
      await waitFor(() => expect(screen.queryAllByLabelText(/^Loading/)).toHaveLength(0));
      await cleanup();
    }

    expect(pc.sent().length).toBeGreaterThan(10);
    for (const argv of pc.sent()) {
      expect(ALLOWED).toContain(argv.slice(0, 2).join(" "));
      expect(argv.join(" ")).not.toMatch(/data (query|bars|markets|sql)/);
    }
  });
});
