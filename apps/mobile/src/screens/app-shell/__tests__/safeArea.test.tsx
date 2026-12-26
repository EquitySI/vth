import { StyleSheet, Text, type ViewStyle } from "react-native";
import { cleanup, screen } from "@testing-library/react-native";
import { SafeAreaInsetsContext, useSafeAreaInsets } from "react-native-safe-area-context";
import RootLayout from "../../../../app/_layout";
import { pairedAs } from "../../../connection/__tests__/connected";
import { useConnection } from "../../../connection/provider";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { setWidth } from "./width";

// The root keeps every screen, the side rail, the banner and the loading shape below the status bar, in one place.

const mockInsets = { top: 47, right: 0, bottom: 34, left: 0 };

function MockScreens() {
  const insets = useSafeAreaInsets();
  return <Text>{`inside ${insets.top} ${insets.bottom}`}</Text>;
}

jest.mock("expo-router", () => {
  const Stack = Object.assign(MockScreens, { Screen: () => null });
  return { Stack, Redirect: () => null, useSegments: () => [] };
});
jest.mock("expo-status-bar", () => ({ StatusBar: () => null }));
jest.mock("../../../connection/provider", () => ({
  ConnectionProvider: ({ children }: { children: unknown }) => children,
  useConnection: jest.fn(),
}));
jest.mock("../../../features/alerts/AlertCountsProvider", () => ({ AlertCountsProvider: ({ children }: { children: unknown }) => children }));

afterEach(async () => {
  await cleanup();
});

type Node = { props: { style?: unknown }; parent: Node | null };

/** The space the views around a node leave above it. */
function above(node: Node): number {
  let sum = 0;
  for (let at: Node | null = node; at; at = at.parent) {
    const style = StyleSheet.flatten(at.props.style as ViewStyle | undefined);
    sum += Number(style?.paddingTop ?? 0);
  }
  return sum;
}

const mount = (connection: object) => {
  (useConnection as jest.Mock).mockReturnValue({ server: null, error: null, ...pairedAs(null), ...connection });
  return renderIn(
    <SafeAreaInsetsContext.Provider value={mockInsets}>
      <RootLayout />
    </SafeAreaInsetsContext.Provider>,
  );
};

describe("the status bar", () => {
  it.each([390, 1024])("has the screens below it at %i points, and they add no second space", async (width) => {
    setWidth(width);
    await mount({ state: "connected" });

    const inside = screen.getByText("inside 0 34");
    expect(above(inside as never)).toBeGreaterThanOrEqual(47);
  });

  it("has the banner of the connection below it", async () => {
    setWidth(390);
    await mount({ state: "offline" });

    expect(above(screen.getByText("No network on this device") as never)).toBeGreaterThanOrEqual(47);
  });

  it("has the loading shape below it, the side rail of a tablet too", async () => {
    setWidth(1024);
    await mount({ state: "checking" });

    expect(above(screen.getByLabelText("Main navigation") as never)).toBeGreaterThanOrEqual(47);
  });
});
