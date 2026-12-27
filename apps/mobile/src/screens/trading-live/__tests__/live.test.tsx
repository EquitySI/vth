import { cleanup, screen } from "@testing-library/react-native";
import { button, noButton, open, press, pressTwice, settle, switchTo, wait } from "../../agents/__tests__/app";
import { fill, livePc, wordsOf } from "../../trading-shared/__tests__/pc";
import { ACCOUNTS_MS } from "../../trading-shared/useBook";

// Live and the account that is open in it as a person uses them, over a computer in memory: where an account opens, that Halt
// asks, and what is read again after it.

type Pc = ReturnType<typeof livePc>;
const ACCOUNT = "/live?account=binance%3Amain";
const LANDSCAPE = { width: 1180 };
const count = (pc: Pc, words: string) => pc.sent().filter((argv) => wordsOf(argv) === words).length;
const halts = (pc: Pc) => pc.sent().filter((argv) => wordsOf(argv) === "connectors halt");

beforeEach(() => {
  jest.useFakeTimers();
});
afterEach(async () => {
  await cleanup();
  jest.useRealTimers();
});

it("opens an account over the list on a phone, and goes back to it", async () => {
  const { gone } = await open(livePc(), "/live");
  await press(/Open binance:main$/);
  expect(gone).toEqual([ACCOUNT]);
  expect(screen.getByText("Balances and positions")).toBeTruthy();
  expect(noButton("Halt fake:main")).toBeNull();
  await press("Live");
  expect(gone.at(-1)).toBe("/live");
  expect(button("Halt fake:main")).toBeTruthy();
});

it("opens an account beside the list on a tablet on its side", async () => {
  await open(livePc(), "/live", LANDSCAPE);
  expect(screen.getByText("No account is open")).toBeTruthy();
  await press(/Open binance:main$/);
  expect(screen.getByText("Balances and positions")).toBeTruthy();
  expect(button("Halt fake:main")).toBeTruthy();
  expect(noButton("Live")).toBeNull();
});

it("PHA-R1 halts from the account's page after the question, once, and both sides read the accounts again", async () => {
  const pc = livePc();
  await open(pc, ACCOUNT, LANDSCAPE);
  await press("Halt account binance:main");
  expect(screen.getByText("Halt binance:main?")).toBeTruthy();
  expect(halts(pc)).toEqual([]);
  const read = count(pc, "connectors accounts");
  await pressTwice(screen.getAllByRole("button", { name: "Halt binance:main" }).at(-1)!);
  expect(halts(pc)).toHaveLength(1);
  expect(count(pc, "connectors accounts") - read).toBe(2);
  expect(noButton("Halt binance:main")).toBeNull();
  expect(noButton("Halt account binance:main")).toBeNull();
});

it("shows a halt of the list on the account beside it", async () => {
  const pc = livePc();
  await open(pc, ACCOUNT, LANDSCAPE);
  await press("Halt binance:main");
  await pressTwice(screen.getAllByRole("button", { name: "Halt binance:main" }).at(-1)!);
  expect(halts(pc)).toHaveLength(1);
  expect(noButton("Halt account binance:main")).toBeNull();
});

it("sends nothing after Cancel", async () => {
  const pc = livePc();
  await open(pc, ACCOUNT);
  await press("Halt account binance:main");
  await press("Cancel");
  expect(halts(pc)).toEqual([]);
});

it("marks a fill that came while the page was open, and none that was there", async () => {
  const fills = [fill("F1", 60)];
  const pc = livePc({ "connectors fills": () => ({ key: "binance:main", fills, cursor: null }) });
  await open(pc, ACCOUNT);
  expect(screen.queryByText("New")).toBeNull();
  fills.push(fill("F2", 0));
  await wait(ACCOUNTS_MS + 100);
  expect(screen.getAllByText("New")).toHaveLength(1);
  expect(screen.getByText("Buy order on BTCUSDT filled at 97,100.00")).toBeTruthy();
});

it("PHA-R5 a halt goes to the computer whose account was open, also when the person switches meanwhile", async () => {
  const pc = livePc();
  const other = livePc();
  let answer = (): void => undefined;
  const run = pc.run.getMockImplementation()!;
  pc.run.mockImplementation(async (argv: string[]) => {
    if (wordsOf(argv) === "connectors halt") {
      await new Promise<void>((resolve) => (answer = resolve));
    }
    return run(argv);
  });
  await open(pc, ACCOUNT);
  await press("Halt account binance:main");
  await press("Halt binance:main");
  await switchTo(other, "laptop");
  answer();
  await settle();
  expect(halts(pc)).toHaveLength(1);
  expect(halts(other)).toEqual([]);
  // The answer of the first computer is not drawn on the second one's account.
  expect(button("Halt account binance:main")).toBeTruthy();
});

it("PHA-R1 gives each halt an id of its own", async () => {
  const pc = livePc();
  await open(pc, "/live");
  for (const key of ["binance:main", "fake:main"]) {
    await press(`Halt ${key}`);
    await pressTwice(screen.getAllByRole("button", { name: `Halt ${key}` }).at(-1)!);
  }
  const ids = pc.run.mock.calls.filter(([argv]) => wordsOf(argv) === "connectors halt").map(([, options]) => options?.requestId);
  expect(new Set(ids).size).toBe(2);
  expect(ids.every((id) => typeof id === "string" && /^[A-Za-z0-9-]{8,128}$/.test(id))).toBe(true);
});
