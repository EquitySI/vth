import { cleanup, screen, within } from "@testing-library/react-native";
import RootLayout from "../../../../app/_layout";
import { pairedAs } from "../../../connection/__tests__/connected";
import { useConnection } from "../../../connection/provider";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { LANDSCAPE, PHONE, inEveryWay } from "../../shared/__tests__/states";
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

afterEach(async () => {
  await cleanup();
  setWidth(PHONE);
});

it("the shape of the shell has the places, the Feed's title with Connecting under it, and grouped rows", async () => {
  await inEveryWay(
    <ShellShape />,
    ({ width, locale }) => {
      const nav = within(screen.getByLabelText(/^(Main navigation|Điều hướng chính)$/));
      expect(nav.getAllByRole("button")).toHaveLength(width === PHONE ? 5 : 9);
      expect(screen.getByRole("header", { name: locale === "vi" ? "Bảng tin" : "Feed" })).toBeTruthy();
      expect(screen.getByLabelText(locale === "vi" ? "Đang kết nối" : "Connecting")).toBeTruthy();
      expect(screen.getByLabelText(locale === "vi" ? "Đang tải Bảng tin" : "Loading the Feed")).toBeTruthy();
    },
    { widths: [PHONE, LANDSCAPE] },
  );
});

it("the app shows that shape and no spinner while the connection is checked", async () => {
  (useConnection as jest.Mock).mockReturnValue({ state: "checking", server: null, ...pairedAs(null) });
  await renderIn(<RootLayout />);

  expect(screen.getByLabelText("Main navigation")).toBeTruthy();
  expect(screen.getByLabelText("Loading the Feed")).toBeTruthy();
  expect(screen.queryByRole("progressbar")).toBeNull();
  expect(JSON.stringify(screen.toJSON())).not.toContain("ActivityIndicator");
});
