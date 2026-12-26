import { AppState } from "react-native";
import { act, cleanup, fireEvent, screen, within } from "@testing-library/react-native";
import { createLiveApi } from "../../../api/live";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { UpdatingMark } from "../../../design/primitives";
import { UPDATING_WAIT_MS } from "../../../design/primitives/updatingmark";
import { failure, type Pc } from "../../shared/__tests__/pc";
import { ACCOUNTS_MS } from "../../trading-shared/useBook";
import { livePc, orders, SENT_WORDS, wordsOf } from "../../trading-shared/__tests__/pc";
import { TradingLive } from "../TradingLive";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

// Live (S-43): one card for each account from the PC's own reads, read only but for Halt.

let handlers: ((state: string) => void)[] = [];

beforeEach(() => {
  handlers = [];
  jest.spyOn(AppState, "addEventListener").mockImplementation(((_type: string, handler: (state: string) => void) => {
    handlers.push(handler);
    return { remove: () => (handlers = handlers.filter((h) => h !== handler)) };
  }) as never);
});

afterEach(async () => {
  jest.restoreAllMocks();
  jest.useRealTimers();
  await cleanup();
});

const open = (pc: Pc, navigate = jest.fn()) =>
  renderIn(
    <>
      <TradingLive api={createLiveApi(pc.transport, "Pixel 8")} navigate={navigate} />
      <UpdatingMark />
    </>,
  );

const card = (key: string) => screen.getByText(key);
const count = (pc: Pc, key: string) => pc.sent().filter((argv) => wordsOf(argv) === key).length;
const halts = (pc: Pc) => pc.sent().filter((argv) => wordsOf(argv) === "connectors halt");
const button = (name: RegExp) => screen.getByRole("button", { name });

describe("Live's cards", () => {
  it("draws one card for each account, in words, with no figure of today", async () => {
    const pc = livePc();
    await open(pc);
    await act(async () => undefined);
    for (const key of ["binance:main", "okx-sandbox:test", "bybit:main", "binance-sandbox:main", "fake:main"]) {
      expect(card(key)).toBeTruthy();
    }
    expect(screen.getAllByText("Live").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Sandbox").length).toBeGreaterThan(0);
    expect(screen.queryByText(/today/i)).toBeNull();
    expect(screen.queryByText(/profit/i)).toBeNull();
  });

  it("shows the equity with its currency, the orders, the positions and the last order", async () => {
    await open(livePc());
    await act(async () => undefined);
    expect(screen.getAllByText("529.32 USDT").length).toBeGreaterThan(0);
    expect(screen.getAllByText("100,000.00 USD").length).toBeGreaterThan(0);
    // Newest sent order of the audit: the sell of ETHUSDT (the dry run and the refused one are not orders).
    expect(screen.getAllByText(/Sell ETHUSDT/).length).toBeGreaterThan(0);
  });

  it("states the version line of each account", async () => {
    await open(livePc());
    await act(async () => undefined);
    expect(screen.getByText(/crypto_core@2/)).toBeTruthy();
  });

  it("totals the real money for each currency and adds nothing across currencies", async () => {
    await open(livePc());
    await act(async () => undefined);
    // Only the LIVE account counts as real money; the fake's USD is sandbox money.
    const totals = screen.getByLabelText("Totals of all accounts");
    expect(within(totals).getByText("529.32 USDT")).toBeTruthy();
    expect(within(totals).queryByText(/USD$/)).toBeNull();
  });

  it("says Sign in on the PC for an account in needs_auth, and reads nothing for it", async () => {
    const pc = livePc();
    await open(pc);
    await act(async () => undefined);
    expect(screen.getByText("Sign in on the PC")).toBeTruthy();
    const keys = pc.sent().filter((argv) => wordsOf(argv) === "connectors account" || wordsOf(argv) === "connectors orders").map((argv) => argv.at(-1));
    expect(keys).not.toContain("okx-sandbox:test");
    expect(keys).toContain("binance:main");
  });

  it("shows a dash for a figure the PC could not give", async () => {
    const pc = livePc({ "connectors account": (argv: string[]) => ({ key: argv.at(-1), account_id: "a", environment: "LIVE", currency: "USDT", cash: null, equity: null, buying_power: null, positions: [], at: null }) });
    await open(pc);
    await act(async () => undefined);
    expect(screen.getAllByText("-").length).toBeGreaterThan(0);
  });

  it("names Orders, Positions and Logs as the PC's", async () => {
    await open(livePc());
    await act(async () => undefined);
    expect(screen.getByText("Open this on the PC")).toBeTruthy();
  });

  it("opens an account from its card", async () => {
    const navigate = jest.fn();
    await open(livePc(), navigate);
    await act(async () => undefined);
    await fireEvent.press(button(/Open binance:main$/));
    expect(navigate).toHaveBeenCalledWith("/connectors?account=binance:main");
  });
});

describe("a card that failed", () => {
  it("shows its own error and Retry beside a good card, and Retry reads that account only", async () => {
    let fail = true;
    const pc = livePc({
      "connectors account": (argv: string[]) => {
        if (argv.at(-1) === "binance:main" && fail) {
          return { ok: false, schema: "vt.error.v1", error: { code: "CONNECTOR_UNREACHABLE", message: "The venue did not answer." } };
        }
        return { key: argv.at(-1), account_id: "a", environment: "SANDBOX", currency: "USD", cash: "1", equity: "100000.00", buying_power: "1", positions: [], at: null };
      },
    });
    await open(pc);
    await act(async () => undefined);
    expect(screen.getByText("binance:main did not load")).toBeTruthy();
    expect(screen.getByText(/The venue did not answer\./)).toBeTruthy();
    // The good account beside it still shows its figures.
    expect(screen.getAllByText("100,000.00 USD").length).toBeGreaterThan(0);
    expect(screen.getAllByRole("button", { name: /^Retry$/ })).toHaveLength(1);

    fail = false;
    const before = count(pc, "connectors account");
    await fireEvent.press(button(/^Retry$/));
    await act(async () => undefined);
    expect(count(pc, "connectors account") - before).toBe(1);
    expect(screen.queryByText("binance:main did not load")).toBeNull();
  });
});

describe("states of the first read", () => {
  it("draws loading parts, then the cards", async () => {
    let answer: (value: unknown) => void = () => undefined;
    const pc = livePc();
    const run = pc.run.getMockImplementation()!;
    pc.run.mockImplementation(async (argv: string[]) => {
      if (wordsOf(argv) === "connectors accounts") {
        await new Promise<void>((resolve) => {
          answer = () => resolve();
        });
      }
      return run(argv);
    });
    await open(pc);
    expect(screen.getByLabelText("Loading live")).toBeTruthy();
    await act(async () => answer(undefined));
    expect(screen.queryByLabelText("Loading live")).toBeNull();
    expect(screen.getByText("binance:main")).toBeTruthy();
  });

  it("says the read failed, with Try again", async () => {
    const pc = livePc({ "connectors accounts": failure("INTERNAL", "The connector store is unreadable.") });
    await open(pc);
    await act(async () => undefined);
    expect(screen.getByText("Live did not load")).toBeTruthy();
    expect(screen.getByText(/The connector store is unreadable\./)).toBeTruthy();
  });

  it("says there is no account yet and where to look", async () => {
    const navigate = jest.fn();
    await open(livePc({ "connectors accounts": { accounts: [] } }), navigate);
    await act(async () => undefined);
    expect(screen.getByText("No account yet")).toBeTruthy();
    await fireEvent.press(button(/Open Accounts/));
    expect(navigate).toHaveBeenCalledWith("/connectors");
  });
});

describe("Halt on Live", () => {
  it("is on every account that is not halted, and absent on the halted one", async () => {
    await open(livePc());
    await act(async () => undefined);
    expect(button(/^Halt binance:main$/)).toBeTruthy();
    expect(button(/^Halt okx-sandbox:test$/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Halt binance-sandbox:main$/ })).toBeNull();
    expect(screen.getByText("Resume in the account, on the PC")).toBeTruthy();
  });

  it("asks once, sends one halt naming the device, and says the account is halted", async () => {
    const pc = livePc();
    await open(pc);
    await act(async () => undefined);
    await fireEvent.press(button(/^Halt binance:main$/));
    expect(halts(pc)).toHaveLength(0);
    expect(screen.getByText("Halt binance:main?")).toBeTruthy();
    await act(async () => {
      await fireEvent.press(screen.getAllByRole("button", { name: /^Halt binance:main$/ }).at(-1)!);
    });
    expect(halts(pc)).toEqual([["connectors", "halt", "--reason", "halted from Pixel 8", "--", "binance:main"]]);
    expect(screen.getByText("binance:main is halted")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Halt binance:main$/ })).toBeNull();
    // The halt changes the card without reading the accounts again.
    expect(count(pc, "connectors accounts")).toBe(1);
    await fireEvent.press(button(/^Dismiss$/));
    expect(screen.queryByText("binance:main is halted")).toBeNull();
  });

  it("keeps the account as it was and shows the CLI's message when the halt fails", async () => {
    const pc = livePc({ "connectors halt": failure("CONNECTOR_UNREACHABLE", "The connector service did not answer.") });
    await open(pc);
    await act(async () => undefined);
    await fireEvent.press(button(/^Halt binance:main$/));
    await act(async () => {
      await fireEvent.press(screen.getAllByRole("button", { name: /^Halt binance:main$/ }).at(-1)!);
    });
    expect(screen.getByText("binance:main was not halted")).toBeTruthy();
    expect(screen.getByText(/The connector service did not answer\./)).toBeTruthy();
    expect(screen.queryByText("binance:main is halted")).toBeNull();
    expect(screen.getAllByText("Trading").length).toBeGreaterThan(0);
  });

  it("sends only reads and the halt", async () => {
    const pc = livePc();
    await open(pc);
    await act(async () => undefined);
    await fireEvent.press(button(/^Halt fake:main$/));
    await act(async () => {
      await fireEvent.press(screen.getAllByRole("button", { name: /^Halt fake:main$/ }).at(-1)!);
    });
    for (const argv of pc.sent()) {
      expect(SENT_WORDS).toContain(wordsOf(argv));
    }
  });
});

describe("no request in the background (Spec 30 section 6.8)", () => {
  it("reads the accounts every 30 s while in front, then each account again", async () => {
    jest.useFakeTimers();
    const pc = livePc();
    await open(pc);
    await act(async () => undefined);
    expect(count(pc, "connectors accounts")).toBe(1);
    const reads = count(pc, "connectors account");
    await act(async () => {
      jest.advanceTimersByTime(ACCOUNTS_MS + 100);
    });
    await act(async () => undefined);
    expect(count(pc, "connectors accounts")).toBe(2);
    // The same four accounts that can be read (all but the one in needs_auth), again.
    expect(count(pc, "connectors account")).toBe(reads * 2);
    // A poll shows no mark.
    expect(screen.queryByText("Updating")).toBeNull();
  });

  it("sends nothing in the background and reads again, with Updating, on return", async () => {
    jest.useFakeTimers();
    const pc = livePc();
    await open(pc);
    await act(async () => undefined);
    await act(async () => {
      handlers.forEach((handler) => handler("background"));
    });
    const sent = pc.sent().length;
    await act(async () => {
      jest.advanceTimersByTime(10 * 60_000);
    });
    expect(pc.sent().length).toBe(sent);

    let finish: () => void = () => undefined;
    const run = pc.run.getMockImplementation()!;
    pc.run.mockImplementation(async (argv: string[]) => {
      if (wordsOf(argv) === "connectors accounts") {
        await new Promise<void>((resolve) => {
          finish = resolve;
        });
      }
      return run(argv);
    });
    await act(async () => {
      handlers.forEach((handler) => handler("active"));
    });
    await act(async () => {
      jest.advanceTimersByTime(UPDATING_WAIT_MS + 10);
    });
    // The cards stay, and the screen says Updating.
    expect(screen.getByText("binance:main")).toBeTruthy();
    expect(screen.getByText("Updating")).toBeTruthy();
    await act(async () => finish());
    await act(async () => undefined);
    expect(screen.queryByText("Updating")).toBeNull();
  });
});

describe("what is read", () => {
  it("uses the open orders of `connectors orders` for the count", async () => {
    await open(livePc({ "connectors orders": (argv: string[]) => orders(argv.at(-1) ?? "", { open_orders: [] }) }));
    await act(async () => undefined);
    expect(screen.getAllByText("0").length).toBeGreaterThan(0);
  });
});
