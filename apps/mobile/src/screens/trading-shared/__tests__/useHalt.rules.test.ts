import { act, renderHook } from "@testing-library/react-native";
import { RemoteError } from "../../../api/errors";
import { useHalt, type HaltOptions } from "../useHalt";

// HALT-R3 and HALT-R1 of src/logic/logic.json over every history of a few steps: two computers that hold an account with the
// same key, and a page that is on either of them, or on none, at any moment.

type Computer = "desk" | "lab";
type Step = "ask" | "confirm" | "cancel" | "to desk" | "to lab" | "to none" | "answers" | "is lost";
const STEPS: readonly Step[] = ["ask", "confirm", "cancel", "to desk", "to lab", "to none", "answers", "is lost"];
const KEY = "fake:main";

interface Call {
  to: Computer;
  key: string;
  resolve: (answer: { updated_at: string | null }) => void;
  reject: (error: unknown) => void;
}

/** Every history of `length` steps after a first question on the desk. */
function* histories(length: number): Generator<Step[]> {
  if (length === 0) {
    yield [];
    return;
  }
  for (const rest of histories(length - 1)) {
    for (const step of STEPS) {
      yield [...rest, step];
    }
  }
}

async function run(steps: readonly Step[]) {
  const calls: Call[] = [];
  const apiOf = (to: Computer) => ({ halt: (key: string) => new Promise<never>((resolve, reject) => calls.push({ to, key, resolve: resolve as never, reject })) });
  const apis = { desk: apiOf("desk"), lab: apiOf("lab") };
  const told: string[] = [];
  let at: Computer | null = "desk";
  const props = (): { api: { halt: (key: string) => Promise<never> } | null; options: HaltOptions } => {
    const here = at;
    return { api: here && apis[here], options: { computer: here ?? undefined, onHalted: () => told.push(String(here)) } };
  };
  const { result, rerender, unmount } = await renderHook(({ api, options }: ReturnType<typeof props>) => useHalt(api, options), { initialProps: props() });

  /** What must hold, told by a model of its own: the computer the open question names, and the calls it allows. */
  let asked: Computer | null = null;
  let open = false;
  let sending = false;
  const wanted: Computer[] = [];
  const halted: Record<Computer, boolean> = { desk: false, lab: false };

  for (const step of steps) {
    if (step === "ask") {
      await act(async () => result.current.ask(KEY));
      if (!sending) {
        [asked, open] = [at, true];
      }
    } else if (step === "confirm") {
      // Two quick taps are one press.
      await act(async () => {
        result.current.confirm();
        result.current.confirm();
      });
      if (open && !sending && asked) {
        wanted.push(asked);
        sending = true;
      }
    } else if (step === "cancel") {
      await act(async () => result.current.cancel());
      open &&= sending;
    } else if (step === "answers" || step === "is lost") {
      if (sending) {
        const call = calls.at(-1)!;
        await act(async () => (step === "answers" ? call.resolve({ updated_at: null }) : call.reject(new RemoteError("NETWORK", "lost"))));
        sending = false;
        if (step === "answers") {
          open = false;
          halted[asked!] = true;
        }
      }
    } else {
      at = step === "to none" ? null : (step.slice(3) as Computer);
      await rerender(props());
    }
    const where = steps.join(", ");
    expect([where, calls.map((call) => call.to)]).toEqual([where, wanted]);
    expect(calls.every((call) => call.key === KEY)).toBe(true);
    expect([where, result.current.model.phase !== "idle"]).toEqual([where, open]);
    if (open) {
      // The question goes on naming the computer it was opened on.
      expect([where, result.current.model.computer ?? null]).toEqual([where, asked]);
    }
    if (at && result.current.last) {
      expect([where, halted[at]]).toEqual([where, true]);
    }
    if (at && !halted[at]) {
      expect([where, result.current.halted.has(KEY)]).toEqual([where, false]);
    }
  }
  await unmount();
  return calls.length;
}

it("HALT-R3 sends a halt only to the computer its question was opened on, once for each press, whatever happens between", async () => {
  const depth = Number(process.env["LOGIC_CASES"] ?? 0) > 1000 ? 4 : 3;
  let histories_ = 0;
  let sent = 0;
  for (const steps of histories(depth)) {
    sent += await run(["ask", ...steps]);
    histories_ += 1;
  }
  expect(histories_).toBe(STEPS.length ** depth);
  expect(sent).toBeGreaterThan(100);
}, 300_000);

it.each<[string, Step[], number]>([
  ["a switch while the question is open", ["ask", "to lab", "confirm", "answers"], 1],
  ["a switch while the halt is on its way", ["ask", "confirm", "to lab", "ask", "confirm", "answers", "ask", "confirm"], 2],
  ["a connection that drops, a switch and Try again", ["ask", "confirm", "is lost", "to lab", "confirm", "is lost", "to desk", "confirm"], 3],
  ["a question for the other computer while the halt is on its way, which then fails", ["ask", "confirm", "to lab", "ask", "is lost", "confirm"], 2],
  ["no computer any more while the question is open", ["ask", "to none", "confirm", "is lost", "to lab", "confirm"], 2],
])("HALT-R3 %s", async (_name, steps, sent) => {
  expect(await run(steps)).toBe(sent);
});
