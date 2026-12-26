import { act, cleanup, fireEvent, screen } from "@testing-library/react-native";
import { useMemo } from "react";
import { createHttpTransport } from "../../../api/http";
import { createLiveApi } from "../../../api/live";
import type { LiveAccount } from "../../../design/contract/overview";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { failure, makePc, type Pc } from "../../runs/__tests__/pc";
import { haltChange, livePc, SENT_WORDS, wordsOf } from "./pc";
import { HomeAccounts } from "../HomeAccounts";
import { HaltProvider, useHalt } from "../useHalt";
import { fullState } from "../../shared/state";

// Halt on Home (Spec 16 section 18.3): beside every live account that is not halted; one confirmation sends one
// `connectors halt` that names this device; a failure keeps the account's status and says what the CLI said.

const ACCOUNTS: LiveAccount[] = [
  { key: "binance:main", environment: "LIVE", status: "live" },
  { key: "okx-sandbox:test", environment: "SANDBOX", status: "needs_auth" },
  { key: "binance-sandbox:main", environment: "SANDBOX", status: "halted" },
];

function Home({ pc, onOpen = jest.fn() }: { pc: Pick<Pc, "transport">; onOpen?: (address: string) => void }) {
  const api = useMemo(() => createLiveApi(pc.transport, "Kim's phone"), [pc]);
  const halt = useHalt(api);
  return (
    <HaltProvider value={halt}>
      <HomeAccounts state={fullState(ACCOUNTS, new Date().toISOString())} onRetry={jest.fn()} onOpen={onOpen} />
    </HaltProvider>
  );
}

const halts = (pc: Pc) => pc.sent().filter((argv) => wordsOf(argv) === "connectors halt");

afterEach(async () => {
  await cleanup();
  jest.useRealTimers();
});

describe("Halt on Home", () => {
  it("offers Halt on every account that is not halted, and only there", async () => {
    await renderIn(<Home pc={livePc()} />);
    expect(screen.getByRole("button", { name: /^Halt binance:main$/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /^Halt okx-sandbox:test$/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Halt binance-sandbox:main$/ })).toBeNull();
  });

  it("asks first: pressing Halt sends nothing, Cancel closes the sheet", async () => {
    const pc = livePc();
    await renderIn(<Home pc={pc} />);
    await fireEvent.press(screen.getByRole("button", { name: /^Halt binance:main$/ }));
    expect(screen.getByText("Halt binance:main?")).toBeTruthy();
    expect(halts(pc)).toHaveLength(0);
    await fireEvent.press(screen.getByText("Cancel"));
    expect(screen.queryByText("Halt binance:main?")).toBeNull();
    expect(halts(pc)).toHaveLength(0);
  });

  it("sends one halt that names the device, then shows the account halted", async () => {
    const pc = livePc();
    await renderIn(<Home pc={pc} />);
    await fireEvent.press(screen.getByRole("button", { name: /^Halt binance:main$/ }));
    await act(async () => {
      await fireEvent.press(screen.getAllByRole("button", { name: /^Halt binance:main$/ }).at(-1)!);
    });
    expect(halts(pc)).toEqual([["connectors", "halt", "--reason", "halted from Kim's phone", "--", "binance:main"]]);
    expect(screen.queryByText("Halt binance:main?")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Halt binance:main$/ })).toBeNull();
    expect(screen.getByText("2 accounts halted")).toBeTruthy();
  });

  it("sends one halt for a double press", async () => {
    let answer: () => void = () => undefined;
    const pc = livePc();
    pc.run.mockImplementation(async (argv: string[]) => {
      if (wordsOf(argv) === "connectors halt") {
        await new Promise<void>((resolve) => {
          answer = () => resolve();
        });
        return { ok: true, schema: "vt.connectors.change.v1", data: haltChange("binance:main") };
      }
      return { ok: false, schema: "vt.error.v1", error: { code: "NOT_FOUND", message: "no" } };
    });
    await renderIn(<Home pc={pc} />);
    await fireEvent.press(screen.getByRole("button", { name: /^Halt binance:main$/ }));
    const confirm = screen.getAllByRole("button", { name: /^Halt binance:main$/ }).at(-1)!;
    await act(async () => {
      await fireEvent.press(confirm);
      await fireEvent.press(confirm);
    });
    expect(halts(pc)).toHaveLength(1);
    expect(screen.getByText("Halting...")).toBeTruthy();
    await act(async () => answer());
    expect(halts(pc)).toHaveLength(1);
  });

  it("keeps the account's status and shows the CLI's message when the halt fails", async () => {
    const pc = livePc({ "connectors halt": failure("CONNECTOR_UNREACHABLE", "The connector service did not answer.") });
    await renderIn(<Home pc={pc} />);
    await fireEvent.press(screen.getByRole("button", { name: /^Halt binance:main$/ }));
    await act(async () => {
      await fireEvent.press(screen.getAllByRole("button", { name: /^Halt binance:main$/ }).at(-1)!);
    });
    expect(screen.getByText("binance:main was not halted")).toBeTruthy();
    expect(screen.getByText(/The connector service did not answer\./)).toBeTruthy();
    expect(screen.queryByText("2 accounts halted")).toBeNull();
    // The failed halt did not mark the account: it still offers Halt.
    expect(screen.getAllByRole("button", { name: /^Halt binance:main$/ }).length).toBeGreaterThan(0);
  });

  it.each([
    ["the connection drops", () => Promise.reject(new Error("fetch failed: The network connection was lost."))],
    ["the PC does not answer in time", (signal: AbortSignal) => new Promise((_resolve, reject) => signal.addEventListener("abort", () => reject(new Error("Aborted"))))],
    ["the answer breaks off", () => Promise.resolve({ ok: true, status: 200, headers: { get: () => null }, json: () => new Promise(() => undefined) })],
  ])("HALT-R1 sends one halt for each press when %s, and none by itself", async (_name, answer) => {
    jest.useFakeTimers();
    const sent: string[] = [];
    const fetchFn = ((_url: string, init: { body: string; signal: AbortSignal }) => {
      sent.push(init.body);
      return answer(init.signal);
    }) as unknown as typeof fetch;
    await renderIn(<Home pc={{ transport: createHttpTransport({ baseUrl: "http://pc:8765", fetchFn }) }} />);
    await fireEvent.press(screen.getByRole("button", { name: /^Halt binance:main$/ }));
    await fireEvent.press(screen.getAllByRole("button", { name: /^Halt binance:main$/ }).at(-1)!);
    await act(async () => jest.advanceTimersByTimeAsync(600_000));

    expect(screen.getByText("The halt of binance:main is not confirmed")).toBeTruthy();
    expect(sent).toHaveLength(1);

    await fireEvent.press(screen.getByRole("button", { name: "Try again" }));
    await act(async () => jest.advanceTimersByTimeAsync(600_000));
    expect(sent).toHaveLength(2);
  });

  it("sends nothing but a halt: every argv is a read or `connectors halt`", async () => {
    const pc = livePc();
    await renderIn(<Home pc={pc} />);
    await fireEvent.press(screen.getByRole("button", { name: /^Halt okx-sandbox:test$/ }));
    await act(async () => {
      await fireEvent.press(screen.getAllByRole("button", { name: /^Halt okx-sandbox:test$/ }).at(-1)!);
    });
    for (const argv of pc.sent()) {
      expect(SENT_WORDS).toContain(wordsOf(argv));
    }
  });

  it("opens an account's detail from its row", async () => {
    const onOpen = jest.fn();
    await renderIn(<Home pc={makePc()} onOpen={onOpen} />);
    await fireEvent.press(screen.getByRole("button", { name: /Open account binance:main$/ }));
    expect(onOpen).toHaveBeenCalledWith("/connectors?account=binance:main");
  });
});
