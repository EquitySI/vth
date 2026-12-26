import { cleanup, screen, within } from "@testing-library/react-native";
import RootLayout from "../../../../app/_layout";
import { useConnection } from "../../../connection/provider";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { ShellShape } from "../ShellShape";
import { setWidth } from "./width";

// While the connection is checked the app shows the shape of its shell, not a spinner (Spec 16 section 17.6).

jest.mock("expo-router", () => {
  const Stack = Object.assign(() => null, { Screen: () => null });
  return { Stack, Redirect: () => null, useSegments: () => [] };
});
jest.mock("react-native-safe-area-context", () => jest.requireActual("react-native-safe-area-context/jest/mock").default);
jest.mock("expo-status-bar", () => ({ StatusBar: () => null }));
jest.mock("../../../connection/provider", () => ({
  ConnectionProvider: ({ children }: { children: unknown }) => children,
  useConnection: jest.fn(),
}));
jest.mock("../../../features/alerts/AlertCountsProvider", () => ({
  AlertCountsProvider: ({ children }: { children: unknown }) => children,
}));
jest.mock("../../../connection/ConnectionBanner", () => ({ ConnectionBanner: () => null }));

afterEach(async () => {
  await cleanup();
});

describe("the shape of the shell", () => {
  it("shows the tab bar and the grouped placeholders of Home on a phone", async () => {
    setWidth(390);
    await renderIn(<ShellShape />);

    const bar = screen.getByLabelText("Main navigation");
    // Menu, Home, Research, Live and Bots, in that order; the Menu place has nothing behind it yet.
    expect(within(bar).getByText("Menu")).toBeTruthy();
    for (const name of ["Home", "Research", "Live", "Bots"]) {
      expect(within(bar).getByRole("button", { name: new RegExp(name) })).toBeTruthy();
    }
    expect(screen.getByLabelText("Loading the app")).toBeTruthy();
  });

  it("shows the side rail on a tablet", async () => {
    setWidth(768);
    await renderIn(<ShellShape />);

    const rail = screen.getByLabelText("Main navigation");
    expect(within(rail).getByText("Research")).toBeTruthy();
    expect(within(rail).getByText("Bots")).toBeTruthy();
    expect(screen.getByLabelText("Loading the app")).toBeTruthy();
  });
});

describe("the app while the connection is checked", () => {
  it("shows the shell's shape and no spinner", async () => {
    setWidth(390);
    (useConnection as jest.Mock).mockReturnValue({ state: "checking" });
    await renderIn(<RootLayout />);

    expect(screen.getByLabelText("Main navigation")).toBeTruthy();
    expect(screen.getByLabelText("Loading the app")).toBeTruthy();
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(JSON.stringify(screen.toJSON())).not.toContain("ActivityIndicator");
    expect(screen.queryByText("Connecting...")).toBeNull();
  });
});
