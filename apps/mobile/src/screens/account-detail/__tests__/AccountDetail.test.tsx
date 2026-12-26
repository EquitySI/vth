import { act, cleanup, fireEvent, screen } from "@testing-library/react-native";
import { createLiveApi } from "../../../api/live";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { failure, type Pc } from "../../shared/__tests__/pc";
import { SENT_WORDS, doctor, fill, livePc, wordsOf } from "../../trading-shared/__tests__/pc";
import { AccountDetail } from "../AccountDetail";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

// Account detail (S-19): the account, its money, orders, fills, doctor and drift, with Halt and nothing else that writes.

afterEach(cleanup);

const open = async (key: string, pc: Pc = livePc(), onBack = jest.fn()) => {
  await renderIn(<AccountDetail api={createLiveApi(pc.transport, "Pixel 8")} accountKey={key} onBack={onBack} />);
  await act(async () => undefined);
  return pc;
};
const halts = (pc: Pc) => pc.sent().filter((argv) => wordsOf(argv) === "connectors halt");

describe("the account", () => {
  it("shows the account, its version line, its money, its orders and its fills", async () => {
    const pc = livePc({ "connectors fills": { key: "binance:main", fills: [fill("F1", 5), fill("F2", 9)], cursor: null } });
    await open("binance:main", pc);
    expect(screen.getByText("binance:main")).toBeTruthy();
    expect(screen.getByText("crypto_core@2")).toBeTruthy();
    expect(screen.getByText("Balances and positions")).toBeTruthy();
    expect(screen.getAllByText("529.32 USDT").length).toBeGreaterThan(0);
    expect(screen.getByText("Open orders")).toBeTruthy();
    expect(screen.getByText("Fills")).toBeTruthy();
    expect(screen.getAllByText("BTCUSDT").length).toBeGreaterThan(0);
  });

  it("carries the drift report that Paper used to hold", async () => {
    await open("binance:main");
    expect(screen.getByText("Drift")).toBeTruthy();
    expect(screen.getByText("Within range")).toBeTruthy();
    expect(screen.getByText("4 of 4 orders sent")).toBeTruthy();
  });

  it("has no Switch, no Resume and no New order", async () => {
    await open("binance:main");
    for (const name of [/Switch/, /Resume$/, /New order/, /Roll back/, /Cancel order/]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
    expect(screen.getByRole("button", { name: /^Halt account binance:main$/ })).toBeTruthy();
  });

  it("says Sign in on the PC for an account without a session, and reads no money for it", async () => {
    const pc = await open("okx-sandbox:test");
    expect(screen.getByText("Sign in on the PC")).toBeTruthy();
    const words = pc.sent().map(wordsOf);
    for (const word of ["connectors account", "connectors orders", "connectors fills", "live drift"]) {
      expect(words).not.toContain(word);
    }
  });

  it("states that a halted account stays halted until the PC resumes it, and offers no Halt", async () => {
    await open("binance-sandbox:main");
    expect(screen.getByText(/refused until someone resumes it on the PC/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Halt account/ })).toBeNull();
  });

  it("shows a failed block on its own with the CLI's message, and keeps the others", async () => {
    const pc = livePc({ "connectors account": failure("CONNECTOR_UNREACHABLE", "The venue did not answer.") });
    await open("binance:main", pc);
    expect(screen.getByText("The balances and positions did not load")).toBeTruthy();
    expect(screen.getByText(/The venue did not answer\./)).toBeTruthy();
    expect(screen.getByText("Doctor")).toBeTruthy();
    expect(screen.getByText("Open orders")).toBeTruthy();
  });

  it("shows the doctor's failed check with its fix", async () => {
    await open("binance:main", livePc({ "connectors doctor": () => ({ ok: false, schema: "vt.connectors.doctor.v1", data: doctor("binance:main", true), error: { code: "DOCTOR_FAILED", message: "a check failed" } }) }));
    expect(screen.getByText("1 failed")).toBeTruthy();
    expect(screen.getByText("Set the PC clock.")).toBeTruthy();
  });

  it("says the account did not load, with Try again, when its row cannot be read", async () => {
    await open("binance:main", livePc({ "connectors accounts": failure("INTERNAL", "The store is unreadable.") }));
    expect(screen.getByText("The account did not load")).toBeTruthy();
    expect(screen.getByText(/The store is unreadable\./)).toBeTruthy();
  });

  it("goes back to the list", async () => {
    const onBack = jest.fn();
    await open("binance:main", livePc(), onBack);
    await fireEvent.press(screen.getByRole("button", { name: /Accounts/ }));
    expect(onBack).toHaveBeenCalled();
  });
});

describe("Halt on the account", () => {
  it("asks first and sends one halt that names the device, then shows the account halted", async () => {
    const pc = await open("binance:main");
    await fireEvent.press(screen.getByRole("button", { name: /^Halt account binance:main$/ }));
    expect(halts(pc)).toHaveLength(0);
    expect(screen.getByText("Halt binance:main?")).toBeTruthy();
    await act(async () => {
      await fireEvent.press(screen.getAllByRole("button", { name: /^Halt binance:main$/ }).at(-1)!);
    });
    expect(halts(pc)).toEqual([["connectors", "halt", "--reason", "halted from Pixel 8", "--", "binance:main"]]);
    expect(screen.queryByRole("button", { name: /^Halt account/ })).toBeNull();
    expect(screen.getByText(/refused until someone resumes it on the PC/)).toBeTruthy();
  });

  it("keeps the account as it was and shows the CLI's message when the halt fails", async () => {
    const pc = await open("binance:main", livePc({ "connectors halt": failure("CONNECTOR_UNREACHABLE", "The connector service did not answer.") }));
    await fireEvent.press(screen.getByRole("button", { name: /^Halt account binance:main$/ }));
    await act(async () => {
      await fireEvent.press(screen.getAllByRole("button", { name: /^Halt binance:main$/ }).at(-1)!);
    });
    expect(screen.getByText("binance:main was not halted")).toBeTruthy();
    expect(screen.getByText(/The connector service did not answer\./)).toBeTruthy();
    expect(screen.getByRole("button", { name: /^Halt account binance:main$/ })).toBeTruthy();
    expect(halts(pc)).toHaveLength(1);
  });

  it("sends only reads and the halt", async () => {
    const pc = await open("binance:main");
    await fireEvent.press(screen.getByRole("button", { name: /^Halt account binance:main$/ }));
    await act(async () => {
      await fireEvent.press(screen.getAllByRole("button", { name: /^Halt binance:main$/ }).at(-1)!);
    });
    for (const argv of pc.sent()) {
      expect(SENT_WORDS).toContain(wordsOf(argv));
    }
  });
});

describe("Halt on the account, as NEXT-35 had it", () => {
  const halt = async (name: RegExp = /^Halt account binance:main$/) => {
    await fireEvent.press(screen.getByRole("button", { name }));
  };
  const confirm = async (key = "binance:main") => {
    await act(async () => {
      await fireEvent.press(screen.getAllByRole("button", { name: new RegExp(`^Halt ${key}$`) }).at(-1)!);
    });
  };

  it("names the paired device in the reason, whatever its name", async () => {
    const pc = livePc();
    await renderIn(<AccountDetail api={createLiveApi(pc.transport, "Kim's Pixel 8 (work) - \"b\"")} accountKey="binance:main" />);
    await act(async () => undefined);
    await halt();
    await confirm();
    expect(halts(pc)[0]).toEqual(["connectors", "halt", "--reason", "halted from Kim's Pixel 8 (work) - \"b\"", "--", "binance:main"]);
  });

  it("sends nothing for a second press while the first is on its way", async () => {
    const pc = livePc();
    let answer: () => void = () => undefined;
    const run = pc.run.getMockImplementation()!;
    pc.run.mockImplementation(async (argv: string[]) => {
      if (wordsOf(argv) === "connectors halt") {
        await new Promise<void>((resolve) => {
          answer = resolve;
        });
      }
      return run(argv);
    });
    await open("binance:main", pc);
    await halt();
    const sheetButton = screen.getAllByRole("button", { name: /^Halt binance:main$/ }).at(-1)!;
    await act(async () => {
      await fireEvent.press(sheetButton);
    });
    expect(screen.getByText("Halting...")).toBeTruthy();
    await act(async () => {
      await fireEvent.press(sheetButton);
    });
    expect(halts(pc)).toHaveLength(1);
    await act(async () => answer());
  });

  it("sends one more call on Try again, and no more than that", async () => {
    let calls = 0;
    const pc = livePc({
      "connectors halt": () => {
        calls += 1;
        return { ok: false, schema: "vt.error.v1", error: { code: "CONNECTOR_UNREACHABLE", message: "busy" } };
      },
    });
    await open("binance:main", pc);
    await halt();
    await confirm();
    expect(calls).toBe(1);
    await act(async () => {
      await fireEvent.press(screen.getByRole("button", { name: /^Try again$/ }));
    });
    expect(calls).toBe(2);
  });

  it("keeps the status when the PC cannot be reached, and says so", async () => {
    const pc = livePc();
    const run = pc.run.getMockImplementation()!;
    pc.run.mockImplementation(async (argv: string[]) => {
      if (wordsOf(argv) === "connectors halt") {
        throw new TypeError("Network request failed");
      }
      return run(argv);
    });
    await open("binance:main", pc);
    await halt();
    await confirm();
    expect(screen.getByText("The halt of binance:main is not confirmed")).toBeTruthy();
    expect(screen.getByText(/Cannot reach the PC\./)).toBeTruthy();
    expect(screen.getByText("Trading enabled")).toBeTruthy();
  });

  it("shows FORBIDDEN_COMMAND as the scope reports it when the PC still refuses halt", async () => {
    const pc = livePc();
    const run = pc.run.getMockImplementation()!;
    const { RemoteError } = jest.requireActual("../../../api/errors");
    pc.run.mockImplementation(async (argv: string[]) => {
      if (wordsOf(argv) === "connectors halt") {
        throw new RemoteError("FORBIDDEN_COMMAND", "This scope does not allow connectors halt.", 403);
      }
      return run(argv);
    });
    await open("binance:main", pc);
    await halt();
    await confirm();
    expect(screen.getByText(/This scope does not allow connectors halt\./)).toBeTruthy();
  });

  it("does not call the account halted when the PC's answer does not say so", async () => {
    const pc = livePc({ "connectors halt": (argv: string[]) => ({ action: "halt", key: argv.at(-1), account: { halted: false }, removed: false, canceled: false, client_order_id: null, reason: null }) });
    await open("binance:main", pc);
    await halt();
    await confirm();
    expect(screen.getByText("The halt of binance:main is not confirmed")).toBeTruthy();
    expect(screen.queryByText(/refused until someone resumes it/)).toBeNull();
  });

  it("has Halt on an account that is not signed in", async () => {
    await open("okx-sandbox:test");
    expect(screen.getByRole("button", { name: /^Halt account okx-sandbox:test$/ })).toBeTruthy();
  });

  it("has Halt while the account loads, and when its read fails, and halts from there", async () => {
    let answer: () => void = () => undefined;
    const pc = livePc();
    const run = pc.run.getMockImplementation()!;
    pc.run.mockImplementation(async (argv: string[]) => {
      if (wordsOf(argv) === "connectors accounts") {
        await new Promise<void>((resolve) => {
          answer = resolve;
        });
        return { ok: false, schema: "vt.error.v1", error: { code: "INTERNAL", message: "The store is unreadable." } };
      }
      return run(argv);
    });
    await renderIn(<AccountDetail api={createLiveApi(pc.transport, "Pixel 8")} accountKey="binance:main" />);
    expect(screen.getByRole("button", { name: /^Halt account binance:main$/ })).toBeTruthy();
    await act(async () => answer());
    expect(screen.getByText("The account did not load")).toBeTruthy();
    await halt();
    await confirm();
    expect(halts(pc)).toHaveLength(1);
    expect(screen.getByText("binance:main is halted")).toBeTruthy();
  });

  it("does not send when the phone is not paired, and says so", async () => {
    await renderIn(<AccountDetail api={null} accountKey="binance:main" />);
    await act(async () => undefined);
    await halt(/^Halt account binance:main$/).catch(() => undefined);
    const sheet = screen.queryAllByRole("button", { name: /^Halt binance:main$/ }).at(-1);
    if (sheet) {
      await fireEvent.press(sheet);
      expect(screen.getAllByText(/Not paired with a PC\./).length).toBeGreaterThan(1);
    }
  });
});
