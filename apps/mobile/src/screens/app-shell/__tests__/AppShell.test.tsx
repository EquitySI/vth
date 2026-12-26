import { cleanup, fireEvent, screen } from "@testing-library/react-native";
import { Text } from "react-native";
import { usePathname } from "expo-router";
import { CERTIFICATE_MESSAGE } from "../../../api/errors";
import { useConnection } from "../../../connection/provider";
import { Screen } from "../../../design/primitives";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { AppShell } from "../AppShell";
import { ConnectionBanner } from "../ConnectionNotice";
import { computerOf, workWords } from "../computers";
import { setWidth } from "./width";

// The app's own shell: the open route, the one paired computer and its link, handed to the design's shell.

const mockNavigate = jest.fn();
jest.mock("expo-router", () => ({ usePathname: jest.fn(), useRouter: () => ({ navigate: mockNavigate }) }));
jest.mock("../../../connection/provider", () => ({ useConnection: jest.fn() }));

const PAIRING = {
  scheme: "http" as const,
  host: "192.168.1.50",
  port: 8765,
  deviceId: "d_1",
  deviceName: "Phone",
  serverName: "workstation",
  serverVersion: "0.3.0",
  homeLabel: "trading",
  pairedAt: "2026-11-22T04:30:00Z",
};
const retry = jest.fn();
const connect = (connection: object) => (useConnection as jest.Mock).mockReturnValue({ state: "connected", server: null, pairing: PAIRING, error: null, retry, ...connection });

beforeEach(() => {
  jest.clearAllMocks();
  setWidth(390);
  (usePathname as jest.Mock).mockReturnValue("/agents/father");
  connect({});
});

afterEach(async () => {
  await cleanup();
});

const draw = () =>
  renderIn(
    <AppShell>
      <Screen title="Page" large host>
        <Text>Body</Text>
      </Screen>
    </AppShell>,
  );

describe("the shell of the app", () => {
  it("marks the place of the open route and names the paired computer", async () => {
    await draw();
    expect(screen.getByRole("button", { name: "Agents" })).toBeSelected();
    expect(screen.getByRole("button", { name: "workstation, Connected" })).toBeTruthy();
  });

  it("opens a place through the router", async () => {
    await draw();
    await fireEvent.press(screen.getByRole("button", { name: "Feed" }));
    expect(mockNavigate).toHaveBeenCalledWith("/");
  });

  it("says a certificate that is not the pinned one in place of an address that cannot be reached", async () => {
    connect({ state: "unreachable", error: CERTIFICATE_MESSAGE });
    await draw();
    expect(screen.getByText(CERTIFICATE_MESSAGE)).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalledTimes(1);
  });
});

describe("the banner of a page without a shell", () => {
  it.each([
    ["offline", "No network on this device"],
    ["reconnecting", "Reconnecting to workstation..."],
    ["unreachable", "Cannot reach workstation at 192.168.1.50:8765"],
  ])("%s", async (state, text) => {
    connect({ state });
    await renderIn(<ConnectionBanner />);
    expect(screen.getByText(text)).toBeTruthy();
  });

  it.each(["connected", "checking", "unpaired", "unauthorized"])("is nothing while %s", async (state) => {
    connect({ state, pairing: state === "unpaired" ? null : PAIRING });
    await renderIn(<ConnectionBanner />);
    expect(screen.toJSON()).toBeNull();
  });
});

describe("the paired computer", () => {
  it.each([
    ["192.168.1.50", "lan"],
    ["127.0.0.1", "lan"],
    ["100.101.102.103", "vpn"],
    ["8.8.8.8", "public"],
    ["workstation.local", null],
  ])("at %s is reached by %s", (host, route) => {
    expect(computerOf({ ...PAIRING, host }, "connected", null).route).toBe(route);
  });

  it("takes the name and the version it answers with", () => {
    expect(computerOf(PAIRING, "connected", { name: "office", version: "0.4.0" })).toMatchObject({ id: "d_1", name: "office", version: "0.4.0", state: "connected", address: "192.168.1.50:8765" });
  });

  it("says what waits before what works, and nothing when it is not known", () => {
    expect(workWords({ waiting: 1, working: 3 })).toBe("1 waits for you");
    expect(workWords({ waiting: 2, working: 0 })).toBe("2 wait for you");
    expect(workWords({ waiting: 0, working: 3 })).toBe("3 working");
    expect(workWords({ waiting: null, working: null })).toBeNull();
  });
});
