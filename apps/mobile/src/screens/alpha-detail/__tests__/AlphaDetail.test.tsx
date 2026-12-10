import { cleanup, fireEvent, screen } from "@testing-library/react-native";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { createResearchApi } from "../../../api/research";
import { setWidth } from "../../app-shell/__tests__/width";
import { NowProvider } from "../../shared/clock";
import { AlphaDetail } from "../AlphaDetail";
import { failure, fullPc, type Pc } from "../../runs/__tests__/pc";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

// S-05 on the phone and the tablet (Spec 16 section 18.5, Spec 30 section 6.10.6).

let pc: Pc;

beforeEach(() => {
  pc = fullPc();
  setWidth(390);
});

afterEach(async () => {
  jest.restoreAllMocks();
  await cleanup();
});

const open = (onNavigate = jest.fn(), onClose = jest.fn()) =>
  renderIn(
    <NowProvider now={new Date()}>
      <AlphaDetail api={createResearchApi(pc.transport)} name="mom_demo" onClose={onClose} onNavigate={onNavigate} />
    </NowProvider>,
  );

describe("one alpha", () => {
  it("shows the file name only, the parameters, the source read-only and the runs", async () => {
    await open();

    expect(await screen.findByText("mom_demo.py")).toBeTruthy();
    expect(screen.queryByText(/home\/pc/)).toBeNull();
    expect(screen.getByText("Parameters")).toBeTruthy();
    expect(screen.getByText(/def alpha\(df\)/)).toBeTruthy();
    expect(screen.getByText("Latest backtest")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Open run r_1" }).length).toBeGreaterThan(0);
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("opens a run and the runs of the alpha", async () => {
    const onNavigate = jest.fn();
    await open(onNavigate);
    await screen.findByText("mom_demo.py");

    for (const button of screen.getAllByRole("button", { name: "Open run r_1" })) {
      await fireEvent.press(button);
    }

    expect(onNavigate).toHaveBeenCalledWith("/runs/r_1");
  });

  it("goes back to the library on a phone", async () => {
    const onClose = jest.fn();
    await open(jest.fn(), onClose);
    await screen.findByText("mom_demo.py");

    await fireEvent.press(screen.getByRole("button", { name: /Alphas/ }));

    expect(onClose).toHaveBeenCalled();
  });

  it("says editing, Optimize, the pool and the Studio are the PC's", async () => {
    await open();

    expect(await screen.findByText("Open this on the PC")).toBeTruthy();
  });

  it("draws the loading parts and says when the alpha did not load", async () => {
    pc.run.mockImplementation(() => new Promise(() => undefined));
    await open();
    expect(screen.getAllByLabelText(/Loading/).length).toBeGreaterThan(0);
    await cleanup();

    pc = fullPc();
    pc.answers["alphas show"] = failure("NOT_FOUND", "alpha mom_demo not found");
    await open();
    expect(await screen.findByText("alpha mom_demo not found")).toBeTruthy();
  });
});
