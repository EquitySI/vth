import { AppState } from "react-native";
import { act, cleanup, fireEvent, screen } from "@testing-library/react-native";
import HomeRoute from "../../../../app/(tabs)/index";
import { useConnection } from "../../../connection/provider";
import { useAlertCounts } from "../../../features/alerts/AlertCountsProvider";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { setWidth } from "../../app-shell/__tests__/width";
import { useOpenAddress } from "../../app-shell/AppShell";
import { livePc, wordsOf } from "../../trading-shared/__tests__/pc";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});
jest.mock("../../../connection/provider", () => ({ useConnection: jest.fn() }));
jest.mock("../../../features/alerts/AlertCountsProvider", () => ({ useAlertCounts: jest.fn() }));
jest.mock("../../app-shell/AppShell", () => ({ useOpenAddress: jest.fn(), useShell: jest.fn() }));

// Home's live accounts get Halt back (NEXT-52): the route of Home gives them the sheet that Live and the account open too.

const open = jest.fn();

beforeEach(() => {
  jest.clearAllMocks();
  setWidth(390);
  jest.spyOn(AppState, "addEventListener").mockImplementation((() => ({ remove: () => undefined })) as never);
  (useOpenAddress as jest.Mock).mockReturnValue(open);
  (useAlertCounts as jest.Mock).mockReturnValue({ counts: { unread: 0, worst: null, newest: null }, state: "ready", refresh: jest.fn() });
});

afterEach(async () => {
  jest.restoreAllMocks();
  await cleanup();
});

const pcOf = () => {
  const pc = livePc({ "runs list": { total: 0, page: 1, page_size: 5, items: [] } });
  (useConnection as jest.Mock).mockReturnValue({ state: "connected", transport: pc.transport, pairing: { deviceName: "Pixel 8" } });
  return pc;
};
const halts = (pc: ReturnType<typeof livePc>) => pc.sent().filter((argv) => wordsOf(argv) === "connectors halt");

describe("Halt on Home's live accounts", () => {
  it("opens the sheet from a row, sends one halt with the device's name on one confirmation, and shows the account halted", async () => {
    const pc = pcOf();
    await renderIn(<HomeRoute />);
    await act(async () => undefined);
    expect(screen.queryByRole("button", { name: /^Halt binance-sandbox:main$/ })).toBeNull();

    await fireEvent.press(screen.getByRole("button", { name: /^Halt binance:main$/ }));
    expect(halts(pc)).toHaveLength(0);
    expect(screen.getByText("Halt binance:main?")).toBeTruthy();
    await act(async () => {
      await fireEvent.press(screen.getAllByRole("button", { name: /^Halt binance:main$/ }).at(-1)!);
    });
    expect(halts(pc)).toEqual([["connectors", "halt", "--reason", "halted from Pixel 8", "--", "binance:main"]]);
    expect(screen.queryByRole("button", { name: /^Halt binance:main$/ })).toBeNull();
    // Home's own three reads, and the one halt: nothing else.
    for (const argv of pc.sent()) {
      expect(["connectors accounts", "paper status", "runs list", "connectors halt"]).toContain(wordsOf(argv));
    }
  });

  it("sends nothing without a confirmation", async () => {
    const pc = pcOf();
    await renderIn(<HomeRoute />);
    await act(async () => undefined);
    await fireEvent.press(screen.getByRole("button", { name: /^Halt fake:main$/ }));
    await fireEvent.press(screen.getByRole("button", { name: /^Cancel$/ }));
    expect(halts(pc)).toHaveLength(0);
  });
});
