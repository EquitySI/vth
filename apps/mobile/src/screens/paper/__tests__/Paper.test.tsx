import { AppState } from "react-native";
import { act, cleanup, fireEvent, screen } from "@testing-library/react-native";
import { createLiveApi } from "../../../api/live";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { failure, type Pc } from "../../runs/__tests__/pc";
import { PAPER_STATUS, SENT_WORDS, livePc, wordsOf } from "../../trading-shared/__tests__/pc";
import { Paper, PAPER_POLL_MS } from "../Paper";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

// Paper (S-17): the session, its equity and positions and fills, and the four controls, each behind a confirmation.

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

const open = async (pc: Pc = livePc()) => {
  await renderIn(<Paper api={createLiveApi(pc.transport, "Pixel 8")} />);
  await act(async () => undefined);
  return pc;
};
const button = (name: RegExp) => screen.getByRole("button", { name });
const controls = (pc: Pc) => pc.sent().filter((argv) => argv[0] === "paper" && ["pause", "resume", "stop"].includes(argv[1] ?? ""));
const PAUSED = { ...PAPER_STATUS, control_state: "paused" };

describe("the session", () => {
  it("shows the equity, the positions and the fills of the session, and no drift report", async () => {
    await open();
    expect(screen.getByText("Paper")).toBeTruthy();
    expect(screen.getByText("Running")).toBeTruthy();
    expect(screen.getByText("Positions")).toBeTruthy();
    expect(screen.getAllByText("Fills").length).toBeGreaterThan(0);
    expect(screen.queryByText(/drift/i)).toBeNull();
  });

  it("draws loading parts, then the session", async () => {
    let answer: () => void = () => undefined;
    const pc = livePc();
    const run = pc.run.getMockImplementation()!;
    pc.run.mockImplementation(async (argv: string[]) => {
      if (wordsOf(argv) === "paper status") {
        await new Promise<void>((resolve) => {
          answer = resolve;
        });
      }
      return run(argv);
    });
    await renderIn(<Paper api={createLiveApi(pc.transport, "Pixel 8")} />);
    expect(screen.getByLabelText("Loading the paper session")).toBeTruthy();
    expect(screen.getByLabelText("Loading the equity chart")).toBeTruthy();
    await act(async () => answer());
    expect(screen.queryByLabelText("Loading the paper session")).toBeNull();
  });

  it("says there is no session on the PC, and reads no table", async () => {
    const pc = await open(livePc({ "paper status": { ...PAPER_STATUS, session: null, control_state: "stopped" } }));
    expect(screen.getByText("No paper session on the PC")).toBeTruthy();
    expect(pc.sent().map(wordsOf)).toEqual(["paper status"]);
  });

  it("says the status did not load, with the CLI's message", async () => {
    await open(livePc({ "paper status": failure("INTERNAL", "The paper store is locked.") }));
    expect(screen.getByText("The paper status did not load")).toBeTruthy();
    expect(screen.getByText(/The paper store is locked\./)).toBeTruthy();
  });
});

describe("the controls", () => {
  it.each([
    ["Pause", /^Pause$/, /^Pause paper session/, /^Pause$/, ["paper", "pause"]],
    ["Stop", /^Stop$/, /^Stop paper session/, /^Stop session$/, ["paper", "stop"]],
    ["Stop and flatten", /^Stop and flatten$/, /^Stop and flatten paper session/, /^Stop and flatten$/, ["paper", "stop", "--flatten"]],
  ])("%s asks first, sends nothing on Cancel, and sends one command on confirm", async (_name, opener, title, confirmName, argv) => {
    const pc = await open();
    await fireEvent.press(button(opener));
    expect(screen.getByText(title)).toBeTruthy();
    expect(controls(pc)).toHaveLength(0);
    await fireEvent.press(button(/^Cancel$/));
    expect(controls(pc)).toHaveLength(0);
    expect(screen.queryByText(title)).toBeNull();

    await fireEvent.press(button(opener));
    await act(async () => {
      await fireEvent.press(screen.getAllByRole("button", { name: confirmName }).at(-1)!);
    });
    expect(controls(pc)).toEqual([argv]);
  });

  it("resumes a paused session behind a confirmation", async () => {
    const pc = await open(livePc({ "paper status": PAUSED }));
    expect(screen.getByText("Paused: no orders are placed")).toBeTruthy();
    await fireEvent.press(button(/^Resume$/));
    expect(controls(pc)).toHaveLength(0);
    await act(async () => {
      await fireEvent.press(screen.getAllByRole("button", { name: /^Resume$/ }).at(-1)!);
    });
    expect(controls(pc)).toEqual([["paper", "resume"]]);
  });

  it("sends one command for a double press", async () => {
    const pc = await open();
    await fireEvent.press(button(/^Pause$/));
    const confirm = screen.getAllByRole("button", { name: /^Pause$/ }).at(-1)!;
    await act(async () => {
      await fireEvent.press(confirm);
      await fireEvent.press(confirm);
    });
    expect(controls(pc)).toHaveLength(1);
  });

  it("shows Pausing until the status says paused, then Paused", async () => {
    // The PC takes the control, but the loop applies it on its next bar: the answer still says running.
    const pc = await open(livePc({ "paper pause": PAPER_STATUS }));
    await fireEvent.press(button(/^Pause$/));
    await act(async () => {
      await fireEvent.press(screen.getAllByRole("button", { name: /^Pause$/ }).at(-1)!);
    });
    expect(screen.getByText("Pausing")).toBeTruthy();
    expect(screen.queryByText("Paused: no orders are placed")).toBeNull();

    // The next bar: the status reads paused, and the person coming back to the app reads it.
    pc.answers["paper status"] = PAUSED;
    await act(async () => {
      handlers.forEach((handler) => handler("background"));
    });
    await act(async () => {
      handlers.forEach((handler) => handler("active"));
    });
    expect(screen.getByText("Paused: no orders are placed")).toBeTruthy();
    expect(screen.queryByText("Pausing")).toBeNull();
  });

  it("keeps the session as it was and shows the CLI's message when a control fails", async () => {
    await open(livePc({ "paper pause": failure("CONTROL_FAILED", "The session is locked by another process.") }));
    await fireEvent.press(button(/^Pause$/));
    await act(async () => {
      await fireEvent.press(screen.getAllByRole("button", { name: /^Pause$/ }).at(-1)!);
    });
    expect(screen.getByText("Pause did not go through")).toBeTruthy();
    expect(screen.getByText(/The session is locked by another process\./)).toBeTruthy();
    expect(screen.getByText("Running")).toBeTruthy();
  });

  it("sends only reads and the four paper controls", async () => {
    const pc = await open();
    await fireEvent.press(button(/^Stop$/));
    await act(async () => {
      await fireEvent.press(screen.getAllByRole("button", { name: /^Stop$/ }).at(-1)!);
    });
    for (const argv of pc.sent()) {
      expect(SENT_WORDS).toContain(wordsOf(argv));
    }
  });
});

describe("no request in the background (Spec 30 section 6.8)", () => {
  it("reads the status every 3 s while in front and nothing in the background", async () => {
    jest.useFakeTimers();
    const pc = await open();
    const reads = () => pc.sent().filter((argv) => wordsOf(argv) === "paper status").length;
    expect(reads()).toBe(1);
    await act(async () => {
      jest.advanceTimersByTime(PAPER_POLL_MS + 100);
    });
    expect(reads()).toBe(2);

    await act(async () => {
      handlers.forEach((handler) => handler("background"));
    });
    const sent = pc.sent().length;
    await act(async () => {
      jest.advanceTimersByTime(10 * 60_000);
    });
    expect(pc.sent().length).toBe(sent);
  });
});
