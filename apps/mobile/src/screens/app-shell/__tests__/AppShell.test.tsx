import { cleanup, fireEvent, screen } from "@testing-library/react-native";
import { Text } from "react-native";
import { usePathname } from "expo-router";
import { CERTIFICATE_MESSAGE } from "../../../api/errors";
import * as tls from "../../../api/tls";
import type { PairedComputer } from "../../../connection/computers";
import type { LinkView } from "../../../connection/link";
import { useConnection } from "../../../connection/provider";
import { Screen } from "../../../design/primitives";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { AppShell } from "../AppShell";
import { ConnectionBanner } from "../ConnectionNotice";
import { computerOf, toldApart, unpairedNotice, workWords } from "../computers";
import { setWidth } from "./width";

// The app's own shell: the open route, the one paired computer and its link, handed to the design's shell.

const mockNavigate = jest.fn();
jest.mock("expo-router", () => ({ usePathname: jest.fn(), useRouter: () => ({ navigate: mockNavigate }) }));
jest.mock("../../../connection/provider", () => ({ useConnection: jest.fn() }));

const LINK: LinkView = { state: "connected", error: null, me: null };
const ROW: PairedComputer = {
  id: "d_1",
  scheme: "http",
  host: "192.168.1.50",
  port: 8765,
  serverName: "workstation",
  serverVersion: "0.3.0",
  name: null,
  pairedAt: "2026-11-22T04:30:00Z",
  revokedAt: null,
  unread: false,
  pinned: false,
  link: LINK,
  seen: null,
  work: null,
};
const retry = jest.fn();
const open = jest.fn(async () => undefined);
const reload = jest.fn(async () => undefined);
const connect = (connection: object) =>
  (useConnection as jest.Mock).mockReturnValue({ state: "connected", computer: "d_1", computers: [ROW], opening: null, error: null, retry, open, reload, ...connection });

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

describe("a computer that ended the pairing while another one is there", () => {
  it("is said over its pages, with the way to pair it again", async () => {
    connect({ state: "unpaired", computers: [{ ...ROW, link: null, revokedAt: "2026-12-20T09:00:00Z" }, { ...ROW, id: "d_2", name: "laptop" }] });
    await draw();
    expect(screen.getByText("workstation does not accept this device any more")).toBeTruthy();
    expect(screen.getByRole("button", { name: "workstation, Unpaired there" })).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "Pair it again" }));
    expect(mockNavigate).toHaveBeenCalledWith("/computers?pair=1");
  });

  it("asks the secure store again, not the computer, for one whose entry could not be read", async () => {
    connect({ state: "unpaired", computers: [{ ...ROW, link: null, unread: true }, { ...ROW, id: "d_2" }] });
    await draw();
    await fireEvent.press(screen.getByRole("button", { name: "Retry" }));
    expect([reload.mock.calls.length, retry.mock.calls.length]).toEqual([1, 0]);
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

  it.each(["connected", "checking", "unpaired"])("is nothing while %s", async (state) => {
    connect({ state, ...(state === "unpaired" ? { computers: [], computer: null } : {}) });
    await renderIn(<ConnectionBanner />);
    expect(screen.toJSON()).toBeNull();
  });
});

describe("the banner of a pairing that ended, over the page Pair", () => {
  const ENDED = { ...ROW, link: null, revokedAt: "2026-12-20T09:00:00Z" };
  const LAPTOP = { ...ROW, id: "d_2", name: "laptop" };

  it("offers another computer when there is one that can be used", async () => {
    connect({ state: "unpaired", computers: [ENDED, LAPTOP] });
    await renderIn(<ConnectionBanner />);
    expect(screen.getByText("workstation does not accept this device any more")).toBeTruthy();
    expect(screen.getByText("Pair it again, or use another computer.")).toBeTruthy();
  });

  // Without one the page Pair is all there is, and it says it over its form.
  it.each([
    ["it is the only one", []],
    ["the other one ended it as well", [{ ...LAPTOP, link: null, revokedAt: "2026-12-20T09:00:00Z" }]],
  ])("is nothing when %s", async (_why, others) => {
    connect({ state: "unpaired", computers: [ENDED, ...others] });
    await renderIn(<ConnectionBanner />);
    expect(screen.toJSON()).toBeNull();
  });

  it("offers no other computer in the shell when the other one cannot be read", async () => {
    connect({ state: "unpaired", computers: [ENDED, { ...LAPTOP, link: null, unread: true }] });
    await draw();
    expect(screen.getByText("Pair it again to use it.")).toBeTruthy();
    expect(screen.queryByText(/use another computer/)).toBeNull();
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
    expect(computerOf({ ...ROW, host }).route).toBe(route);
  });

  it("takes the name and the version it answers with, else those of the last time it answered", () => {
    const seen = { at: "2026-12-20T09:00:00Z", name: "office", version: "0.4.0" };
    const me = { server: { name: "office-2", version: "0.5.0", home_label: "" } } as LinkView["me"];
    expect(computerOf({ ...ROW, seen })).toMatchObject({ id: "d_1", name: "office", version: "0.4.0", state: "connected", address: "192.168.1.50:8765", last_seen: seen.at });
    expect(computerOf({ ...ROW, seen, link: { ...LINK, me } })).toMatchObject({ name: "office-2", version: "0.5.0" });
    expect(computerOf({ ...ROW, seen, name: "My desk" }).name).toBe("My desk");
  });

  it("without a key is to be paired again, unless its entry could just not be read", () => {
    const revokedAt = "2026-12-20T09:00:00Z";
    expect(computerOf({ ...ROW, link: null, revokedAt })).toMatchObject({ state: "revoked", revoked_at: revokedAt });
    expect(computerOf({ ...ROW, link: null }).state).toBe("revoked");
    expect(computerOf({ ...ROW, link: null, unread: true }).state).toBe("unreachable");
  });

  it("is why Pair is shown only when none can be used", () => {
    const gone = { ...ROW, link: null };
    expect(unpairedNotice([])).toBeNull();
    expect(unpairedNotice([gone, { ...ROW, id: "d_2" }])).toBeNull();
    expect(unpairedNotice([{ ...gone, revokedAt: "2026-12-20T09:00:00Z" }])).toBe("This device was unpaired on the computer. Pair it again.");
    expect(unpairedNotice([gone])).toBe("The key of the pairing is not on this device any more. Pair it again.");
  });

  it("says how it is protected, and calls a certificate pinned only when this build checks it", () => {
    const pinning = jest.spyOn(tls, "isPinningAvailable").mockReturnValue(true);
    const at = (over: object) => computerOf({ ...ROW, ...over }).encryption;
    expect(at({ scheme: "https", pinned: true })).toBe("Encrypted, pinned");
    expect(at({ scheme: "https", pinned: false })).not.toMatch(/pinned/);
    expect(at({ scheme: "http", pinned: true })).not.toMatch(/pinned/);
    expect(at({ host: "100.101.102.103" })).toBe("Encrypted by your VPN");
    expect(at({ host: "8.8.8.8" })).toBe("Public address, not encrypted");
    pinning.mockReturnValue(false);
    expect(at({ scheme: "https", pinned: true })).toBe("Encrypted, not pinned");
    pinning.mockRestore();
  });

  it("has its address in its name only when another one has the same name", () => {
    const [one, two, three] = [ROW, { ...ROW, id: "d_2", host: "192.168.1.51" }, { ...ROW, id: "d_3", name: "laptop" }].map(computerOf);
    expect(toldApart([one!, two!, three!]).map((row) => row.name)).toEqual(["workstation (192.168.1.50:8765)", "workstation (192.168.1.51:8765)", "laptop"]);
    expect(toldApart([one!, three!]).map((row) => row.name)).toEqual(["workstation", "laptop"]);
  });

  it("says what waits before what works, and nothing when it is not known", () => {
    expect(workWords({ waiting: 1, working: 3 })).toBe("1 waits for you");
    expect(workWords({ waiting: 2, working: 0 })).toBe("2 wait for you");
    expect(workWords({ waiting: 0, working: 3 })).toBe("3 working");
    expect(workWords({ waiting: null, working: null })).toBeNull();
  });
});
