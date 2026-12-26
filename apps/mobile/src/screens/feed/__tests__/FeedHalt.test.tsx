import { AppState } from "react-native";
import { act, cleanup, fireEvent, screen } from "@testing-library/react-native";
import { createHttpTransport } from "../../../api/http";
import type { Transport } from "../../../api/transport";
import { pairedAs } from "../../../connection/__tests__/connected";
import { useConnection } from "../../../connection/provider";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { useAlertCounts } from "../../../features/alerts/AlertCountsProvider";
import { setWidth } from "../../app-shell/__tests__/width";
import { failure, type Pc } from "../../shared/__tests__/pc";
import { ACCOUNTS as WIRE, account, haltChange, livePc, wordsOf } from "../../trading-shared/__tests__/pc";
import { Feed } from "../Feed";
import { FEED_MS } from "../feed";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]) };
});
jest.mock("../../../connection/provider", () => ({ useConnection: jest.fn() }));
jest.mock("../../../features/alerts/AlertCountsProvider", () => ({ useAlertCounts: jest.fn() }));

// Halt on the Feed (Spec 16 section 18.3): beside every live account that is not halted, with the sheet that Live and the
// account open too; one confirmation sends one `connectors halt` that names this device; a failure keeps the account's status
// and says what the computer said.

const LISTS = { "chat sessions": { items: [] }, "bots list": { items: [] }, "alerts list": { unread: 0, worst: null, newest: null, total: 0, next: null, items: [] } };
/** Everything the Feed may send: its four reads and the one halt. */
const SENT = ["connectors accounts", "chat sessions", "bots list", "alerts list", "connectors halt"];

const draw = async (transport: Transport) => {
  (useConnection as jest.Mock).mockReturnValue({
    state: "connected",
    transport,
    server: null,
    ...pairedAs({ deviceId: "d_1", deviceName: "Pixel 8", serverName: "workstation", host: "192.168.1.20", port: 8765, pairedAt: "2026-12-01T00:00:00Z" }),
  });
  await renderIn(<Feed onOpen={jest.fn()} />);
  await act(async () => undefined);
};
const pcOf = (answers: Record<string, unknown> = {}) => livePc({ ...LISTS, ...answers });
const halts = (pc: Pc) => pc.sent().filter((argv) => wordsOf(argv) === "connectors halt");
const haltOf = (key: string) => screen.queryAllByRole("button", { name: `Halt ${key}` });
const ask = async (key: string) => fireEvent.press(haltOf(key)[0]!);
const confirm = async (key: string) => act(async () => void (await fireEvent.press(haltOf(key).at(-1)!)));

beforeEach(() => {
  setWidth(390);
  jest.spyOn(AppState, "addEventListener").mockImplementation((() => ({ remove: () => undefined })) as never);
  (useAlertCounts as jest.Mock).mockReturnValue({ counts: { unread: 0, worst: null, newest: null }, state: "ready", refresh: jest.fn() });
});

afterEach(async () => {
  jest.restoreAllMocks();
  await cleanup();
  jest.useRealTimers();
});

describe("Halt on the Feed", () => {
  it("offers Halt on every account it shows that is not halted, the ones that trade first", async () => {
    await draw(pcOf().transport);
    expect(haltOf("binance:main")).toHaveLength(1);
    expect(haltOf("fake:main")).toHaveLength(1);
    expect(haltOf("binance-sandbox:main")).toHaveLength(0);
  });

  it("asks first: pressing Halt sends nothing, and Cancel closes the sheet", async () => {
    const pc = pcOf();
    await draw(pc.transport);
    await ask("binance:main");
    expect(screen.getByText("Halt binance:main?")).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByText("Halt binance:main?")).toBeNull();
    expect(halts(pc)).toHaveLength(0);
  });

  it("sends one halt that names this device, then shows the account halted", async () => {
    const pc = pcOf();
    await draw(pc.transport);
    await ask("binance:main");
    await confirm("binance:main");
    expect(halts(pc)).toEqual([["connectors", "halt", "--reason", "halted from Pixel 8", "--", "binance:main"]]);
    expect(screen.queryByText("Halt binance:main?")).toBeNull();
    expect(screen.getByText("binance:main is halted")).toBeTruthy();
    expect(haltOf("binance:main")).toHaveLength(0);
    for (const argv of pc.sent()) {
      expect(SENT).toContain(wordsOf(argv));
    }
    await fireEvent.press(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText("binance:main is halted")).toBeNull();
  });

  it("offers Halt again once the computer says the account trades again", async () => {
    jest.useFakeTimers();
    await draw(pcOf({ "connectors accounts": { accounts: [account("binance", "main", "LIVE")] } }).transport);
    await ask("binance:main");
    await confirm("binance:main");
    expect(haltOf("binance:main")).toHaveLength(0);
    // Somebody resumed it at the computer: the next read says so.
    await act(async () => jest.advanceTimersByTimeAsync(FEED_MS + 100));
    expect(haltOf("binance:main")).toHaveLength(1);
  });

  it("sends one halt for a double press", async () => {
    let answer: () => void = () => undefined;
    const pc = pcOf();
    const real = pc.run.getMockImplementation() as (argv: string[]) => Promise<unknown>;
    pc.run.mockImplementation(async (argv: string[]) => {
      if (wordsOf(argv) !== "connectors halt") {
        return real(argv);
      }
      await new Promise<void>((resolve) => {
        answer = resolve;
      });
      return { ok: true, schema: "vt.connectors.change.v1", data: haltChange("binance:main") };
    });
    await draw(pc.transport);
    await ask("binance:main");
    const button = haltOf("binance:main").at(-1)!;
    await act(async () => {
      await fireEvent.press(button);
      await fireEvent.press(button);
    });
    expect(halts(pc)).toHaveLength(1);
    expect(screen.getByText("Halting...")).toBeTruthy();
    await act(async () => answer());
    expect(halts(pc)).toHaveLength(1);
  });

  it("keeps the account's status and shows the computer's message when the halt fails", async () => {
    await draw(pcOf({ "connectors halt": failure("CONNECTOR_UNREACHABLE", "The connector service did not answer.") }).transport);
    await ask("binance:main");
    await confirm("binance:main");
    expect(screen.getByText("binance:main was not halted")).toBeTruthy();
    expect(screen.getByText(/The connector service did not answer\./)).toBeTruthy();
    expect(screen.queryByText("binance:main is halted")).toBeNull();
    expect(haltOf("binance:main").length).toBeGreaterThan(0);
  });

  it.each([
    ["the connection drops", () => Promise.reject(new Error("fetch failed: The network connection was lost."))],
    ["the PC does not answer in time", (signal: AbortSignal) => new Promise((_resolve, reject) => signal.addEventListener("abort", () => reject(new Error("Aborted"))))],
    ["the answer breaks off", () => Promise.resolve({ ok: true, status: 200, headers: { get: () => null }, json: () => new Promise(() => undefined) })],
  ])("HALT-R1 sends one halt for each press when %s, and none by itself", async (_name, answer) => {
    jest.useFakeTimers();
    const sent: string[] = [];
    const fetchFn = ((_url: string, init: { body: string; signal: AbortSignal }) => {
      const { argv } = JSON.parse(init.body) as { argv: string[] };
      if (wordsOf(argv) === "connectors halt") {
        sent.push(init.body);
        return answer(init.signal);
      }
      const data = wordsOf(argv) === "connectors accounts" ? { accounts: WIRE } : LISTS[wordsOf(argv) as keyof typeof LISTS];
      return Promise.resolve({ ok: true, status: 200, headers: { get: () => null }, json: () => Promise.resolve({ ok: true, schema: "vt.test.v1", data }) });
    }) as unknown as typeof fetch;
    await draw(createHttpTransport({ baseUrl: "http://pc:8765", fetchFn }));
    await act(async () => jest.advanceTimersByTimeAsync(10));
    await ask("binance:main");
    await fireEvent.press(haltOf("binance:main").at(-1)!);
    await act(async () => jest.advanceTimersByTimeAsync(600_000));

    expect(screen.getByText("The halt of binance:main is not confirmed")).toBeTruthy();
    expect(sent).toHaveLength(1);

    await fireEvent.press(screen.getAllByRole("button", { name: "Try again" }).at(-1)!);
    await act(async () => jest.advanceTimersByTimeAsync(600_000));
    expect(sent).toHaveLength(2);
  });
});
