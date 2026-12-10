import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react-native";
import { useRouter } from "expo-router";
import { useConnection } from "../../../connection/provider";
import LiveRoute from "../../../../app/(tabs)/live";
import MenuRoute from "../../../../app/(tabs)/menu";
import ResearchRoute from "../../../../app/(tabs)/research";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { useOpenAddress, useShell } from "../AppShell";
import { setWidth } from "./width";

// Research, Live and Bots open lists of the screens of today until their own views are ported; Menu opens the sheet.

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useRouter: jest.fn(), useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]) };
});
jest.mock("../../../connection/provider", () => ({ useConnection: jest.fn() }));
jest.mock("../AppShell", () => ({ useShell: jest.fn(), useOpenAddress: jest.fn() }));

const open = jest.fn();
const openMenu = jest.fn();
const replace = jest.fn();

beforeEach(() => {
  jest.clearAllMocks();
  setWidth(390);
  (useOpenAddress as jest.Mock).mockReturnValue(open);
  (useShell as jest.Mock).mockReturnValue({ openMenu, hasAccount: true });
  (useRouter as jest.Mock).mockReturnValue({ replace });
});

afterEach(async () => {
  await cleanup();
});

describe("the Research tab", () => {
  it("opens on the library of alphas, the first of its views", async () => {
    (useConnection as jest.Mock).mockReturnValue({ state: "unpaired", transport: null });
    await renderIn(<ResearchRoute />);

    expect(screen.getByText("Alphas")).toBeTruthy();
    expect(await screen.findByText("The alphas did not load")).toBeTruthy();
  });
});

describe("the Live tab", () => {
  it("lists Paper and, when the PC holds an account, Accounts", async () => {
    await renderIn(<LiveRoute />);

    await fireEvent.press(screen.getByRole("button", { name: /Open Paper$/ }));
    await fireEvent.press(screen.getByRole("button", { name: /Open Accounts$/ }));
    expect(open.mock.calls.map(([address]) => address)).toEqual(["/paper", "/connectors"]);
  });

  it("lists only Paper while the PC holds no account", async () => {
    (useShell as jest.Mock).mockReturnValue({ openMenu, hasAccount: false });
    await renderIn(<LiveRoute />);

    expect(screen.getByRole("button", { name: /Open Paper$/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Open Accounts$/ })).toBeNull();
  });
});

describe("the Menu route", () => {
  it("opens the system menu over Home", async () => {
    await renderIn(<MenuRoute />);

    await waitFor(() => expect(openMenu).toHaveBeenCalledTimes(1));
    expect(replace).toHaveBeenCalledWith("/");
  });
});
