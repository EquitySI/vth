import { act, cleanup, fireEvent, screen, within } from "@testing-library/react-native";
import { createLiveApi } from "../../../api/live";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { failure, type Pc } from "../../runs/__tests__/pc";
import { livePc, wordsOf } from "../../trading-shared/__tests__/pc";
import { Connectors } from "../Connectors";
import { buildAccountCenter, placedUnder } from "../center";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

// Accounts (S-18): the venue cards in two groups, built from `connectors list` and `connectors accounts` only.

afterEach(cleanup);

const open = (pc: Pc, onOpenAccount = jest.fn()) => renderIn(<Connectors api={createLiveApi(pc.transport, "Pixel 8")} onOpenAccount={onOpenAccount} />);
const ready = async (pc: Pc = livePc(), onOpenAccount = jest.fn()) => {
  await open(pc, onOpenAccount);
  await act(async () => undefined);
  return pc;
};
const press = (name: RegExp) => fireEvent.press(screen.getByRole("button", { name }));

describe("the account center", () => {
  it("lists the venues in two groups with how many are connected", async () => {
    await ready();
    expect(screen.getByText("Stock brokers")).toBeTruthy();
    expect(screen.getByText("Crypto exchanges")).toBeTruthy();
    // Binance, Bybit (an account that is ready) and OKX (needs sign-in): two of six exchanges are connected.
    expect(screen.getByText("2 of 6 connected")).toBeTruthy();
    expect(screen.getByText("0 of 4 connected")).toBeTruthy();
    expect(screen.getByText("Binance")).toBeTruthy();
    expect(screen.getByText("DNSE")).toBeTruthy();
  });

  it("puts the bundled test connector under its own group", async () => {
    await ready();
    expect(screen.getByText("Test connectors")).toBeTruthy();
  });

  it("reads only the connectors and the accounts", async () => {
    const pc = await ready();
    expect(pc.sent().map(wordsOf).sort()).toEqual(["connectors accounts", "connectors list"]);
  });

  it("lists the account made before the split under the sandbox connector, in the Sandbox group, and none under the live row", async () => {
    await ready();
    await press(/^Show 1 account Bybit$/);
    expect(screen.getByText("Sandbox (test money)")).toBeTruthy();
    expect(screen.queryByText("Live (real money)")).toBeNull();
    expect(screen.getByText("bybit:main")).toBeTruthy();
    expect(screen.getByText("Connector bybit-sandbox")).toBeTruthy();
    expect(screen.queryByText("Connector bybit")).toBeNull();
    expect(screen.getAllByText("Sandbox").length).toBeGreaterThan(0);
    // The live connector is not installed: it says so and lists no account.
    expect(screen.getByText(/Live connector bybit: Not installed\. Install the connector package at the PC's terminal\./)).toBeTruthy();
  });

  it("splits an open card's accounts into Sandbox and Live, each under its connector", async () => {
    await ready();
    await press(/^Show 2 accounts Binance$/);
    expect(screen.getByText("Live (real money)")).toBeTruthy();
    expect(screen.getByText("Sandbox (test money)")).toBeTruthy();
    expect(screen.getByText("Connector binance")).toBeTruthy();
    expect(screen.getByText("Connector binance-sandbox")).toBeTruthy();
    // The version line of the live one.
    expect(screen.getByText(/crypto_core@2/)).toBeTruthy();
  });

  it("opens an account from its details", async () => {
    const onOpenAccount = jest.fn();
    await ready(livePc(), onOpenAccount);
    await press(/^Show 2 accounts Binance$/);
    await fireEvent.press(screen.getAllByRole("button", { name: /^Details binance:main$/ })[0]!);
    expect(onOpenAccount).toHaveBeenCalledWith("binance:main");
  });

  it("only looks: no Add account, no sign-in button, and says where it is done", async () => {
    await ready();
    expect(screen.queryByRole("button", { name: /Add account/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Sign in again/ })).toBeNull();
    expect(screen.getByText("Sign in again at the PC.")).toBeTruthy();
    expect(screen.getByText("Add it on the PC")).toBeTruthy();
  });

  it("says Planned for a venue that is not built", async () => {
    await ready();
    expect(screen.getAllByText("Planned").length).toBeGreaterThan(0);
  });
});

describe("the account center's states", () => {
  it("draws loading parts while the connectors load", async () => {
    let answer: () => void = () => undefined;
    const pc = livePc();
    const run = pc.run.getMockImplementation()!;
    pc.run.mockImplementation(async (argv: string[]) => {
      if (wordsOf(argv) === "connectors list") {
        await new Promise<void>((resolve) => {
          answer = resolve;
        });
      }
      return run(argv);
    });
    await open(pc);
    expect(screen.getByLabelText("Loading stock brokers")).toBeTruthy();
    expect(screen.getByLabelText("Loading crypto exchanges")).toBeTruthy();
    await act(async () => answer());
    expect(screen.queryByLabelText("Loading stock brokers")).toBeNull();
  });

  it("says the connectors did not load, with the CLI's message and Try again", async () => {
    const pc = livePc({ "connectors list": failure("INTERNAL", "The connector registry is unreadable.") });
    await ready(pc);
    expect(screen.getByText("The accounts did not load")).toBeTruthy();
    expect(screen.getByText(/The connector registry is unreadable\./)).toBeTruthy();
    expect(screen.getByRole("button", { name: /Try again/ })).toBeTruthy();
  });

  it("shows the venues without their state when the accounts did not load", async () => {
    const pc = livePc({ "connectors accounts": failure("INTERNAL", "The accounts file is unreadable.") });
    await ready(pc);
    expect(screen.getByText(/The venues are shown without their state\./)).toBeTruthy();
    expect(screen.getAllByText("Its state is not known until the accounts load.").length).toBeGreaterThan(0);
  });

  it("says where to add the first account when there is none", async () => {
    await ready(livePc({ "connectors accounts": { accounts: [] } }));
    expect(screen.getByText("No accounts yet")).toBeTruthy();
    expect(within(screen.getByText("No accounts yet").parent!.parent!).getByText(/Add one on the PC/)).toBeTruthy();
  });
});

describe("where an account is listed", () => {
  const row = { connector: "bybit", environment: "SANDBOX" as const };
  const venue = { live: "bybit", sandbox: "bybit-sandbox" };

  it("moves a sandbox account of the live connector under the venue's sandbox connector", () => {
    expect(placedUnder(row, venue)).toBe("bybit-sandbox");
  });

  it("leaves a live account and an account of the sandbox connector where they are", () => {
    expect(placedUnder({ connector: "bybit", environment: "LIVE" }, venue)).toBe("bybit");
    expect(placedUnder({ connector: "bybit-sandbox", environment: "SANDBOX" }, venue)).toBe("bybit-sandbox");
  });

  it("builds the two groups in the order stock brokers, crypto exchanges", () => {
    const center = buildAccountCenter({ connectors: [], venues: [], accounts: [] });
    expect(center.groups.map((group) => group.label)).toEqual(["Stock brokers", "Crypto exchanges"]);
  });
});
