import { AppState } from "react-native";
import { act, cleanup, fireEvent, screen } from "@testing-library/react-native";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { UpdatingMark } from "../../../design/primitives";
import { UPDATING_WAIT_MS } from "../../../design/primitives/updatingmark";
import { setWidth } from "../../app-shell/__tests__/width";
import { createResearchApi } from "../../../api/research";
import { NowProvider } from "../../shared/clock";
import { failure, fullPc, LIBRARY, libraryRow, trackAppState, type Pc } from "../../runs/__tests__/pc";
import { Alphas } from "../Alphas";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});
jest.mock("../../../connection/provider", () => ({ useConnection: jest.fn() }));

// S-04 and S-05 on the phone and the tablet (Spec 16 sections 18.4 and 18.5, Spec 30 section 6.10.6).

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

const open = (onNavigate = jest.fn(), openName: string | null = null) =>
  renderIn(
    <NowProvider now={new Date()}>
      <Alphas api={createResearchApi(pc.transport)} onNavigate={onNavigate} open={openName} />
      <UpdatingMark />
    </NowProvider>,
  );

describe("the library", () => {
  it("lists the alphas of the PC with their newest result, and marks the one that does not load", async () => {
    await open();

    expect(await screen.findByRole("button", { name: /Open alpha mom_demo$/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Open alpha rev_demo$/ })).toBeTruthy();
    expect(screen.getByText("No backtest")).toBeTruthy();
    expect(screen.getByText("1 alpha does not load")).toBeTruthy();
    expect(screen.getAllByText(/SyntaxError: line 3/).length).toBeGreaterThan(0);
    expect(pc.sent()[0]).toEqual(["alphas", "library"]);
  });

  it("draws the grouped skeleton while it loads", async () => {
    pc.answers["alphas library"] = () => new Promise(() => undefined);
    (pc.run as jest.Mock).mockImplementationOnce(() => new Promise(() => undefined));

    await open();

    expect(screen.getByLabelText("Loading the alphas")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Open alpha/ })).toBeNull();
  });

  it("says the alphas did not load, with the reason, and reads again on Try again", async () => {
    pc.answers["alphas library"] = failure("STORE_ERROR", "The store is locked");
    await open();

    expect(await screen.findByText("The alphas did not load")).toBeTruthy();
    expect(screen.getByText("The store is locked")).toBeTruthy();

    pc.answers["alphas library"] = LIBRARY;
    await fireEvent.press(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("button", { name: /Open alpha mom_demo$/ })).toBeTruthy();
  });

  it("says where alphas come from when the PC has none", async () => {
    pc.answers["alphas library"] = { items: [] };
    await open();

    expect(await screen.findByText("No alphas on the PC")).toBeTruthy();
  });

  it("searches by a part of the name or the description", async () => {
    pc.answers["alphas library"] = { items: [libraryRow("mom_demo"), libraryRow("carry_fx", { description: "Carry on currencies" })] };
    await open();
    await screen.findByRole("button", { name: /Open alpha mom_demo$/ });

    await fireEvent.changeText(screen.getByLabelText("Search alphas"), "currenc");

    expect(screen.queryByRole("button", { name: /Open alpha mom_demo$/ })).toBeNull();
    expect(screen.getByRole("button", { name: /Open alpha carry_fx$/ })).toBeTruthy();
  });

  it("keeps the library on a refresh and says Updating, then shows the new one", async () => {
    jest.useFakeTimers();
    await open();
    await act(async () => undefined);
    expect(screen.getByRole("button", { name: /Open alpha mom_demo$/ })).toBeTruthy();

    let finish: (value: unknown) => void = () => undefined;
    pc.answers["alphas library"] = () => new Promise((resolve) => (finish = resolve));
    // The pending answer is a promise, not data: the fake PC reads it as the answer to wait for.
    pc.run.mockImplementationOnce(() => new Promise((resolve) => (finish = (data) => resolve({ ok: true, schema: "x", data }))));
    await act(async () => app.send("background"));
    await act(async () => app.send("active"));
    await act(async () => jest.advanceTimersByTime(UPDATING_WAIT_MS + 10));

    expect(screen.getByRole("button", { name: /Open alpha mom_demo$/ })).toBeTruthy();
    expect(screen.getByText("Updating")).toBeTruthy();

    await act(async () => finish({ items: [libraryRow("new_alpha")] }));
    expect(screen.getByRole("button", { name: /Open alpha new_alpha$/ })).toBeTruthy();
    expect(screen.queryByText("Updating")).toBeNull();
  });
});

describe("opening an alpha", () => {
  it("on a phone goes to the alpha's own screen", async () => {
    const onNavigate = jest.fn();
    await open(onNavigate);

    await fireEvent.press(await screen.findByRole("button", { name: /Open alpha mom_demo$/ }));

    expect(onNavigate).toHaveBeenCalledWith("/alphas/mom_demo");
    expect(pc.count("alphas show")).toBe(0);
  });

  it("on a tablet shows the list and the alpha side by side from 700 pt", async () => {
    setWidth(800);
    const onNavigate = jest.fn();
    await open(onNavigate);
    expect(await screen.findByText("Pick an alpha")).toBeTruthy();

    await fireEvent.press(await screen.findByRole("button", { name: /Open alpha mom_demo$/ }));

    // The list is still there, and the alpha's source and parameters are beside it.
    expect(await screen.findByText("Source")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Open alpha rev_demo$/ })).toBeTruthy();
    expect(screen.getByText(/def alpha\(df\)/)).toBeTruthy();
    expect(onNavigate).not.toHaveBeenCalled();
  });

  it("on a tablet opens at once the alpha the address names", async () => {
    setWidth(800);
    await open(jest.fn(), "mom_demo");

    expect(await screen.findByText("Source")).toBeTruthy();
    expect(pc.sent().map((argv) => argv.join(" "))).toContain("alphas show -- mom_demo");
  });

  it("is under 700 pt a list with no pane", async () => {
    setWidth(699);
    await open();
    await screen.findByRole("button", { name: /Open alpha mom_demo$/ });

    expect(screen.queryByText("Pick an alpha")).toBeNull();
  });
});
