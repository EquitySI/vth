import { RemoteError } from "../../../api/errors";
import { requestId } from "../../../api/requestId";
import { createTap } from "../tap";

// One tap is one call: what the screens rely on, without a screen.

const gate = () => {
  let open = (): void => undefined;
  const wait = new Promise<void>((resolve) => (open = resolve));
  return { wait, open };
};

it("PHA-R1 a button that works takes no second press, and takes the next one after it", async () => {
  const tap = createTap(() => undefined);
  const { wait, open } = gate();
  const sent: string[] = [];
  const send = async (id: string) => {
    sent.push(id);
    await wait;
    return 1;
  };
  const first = tap("create", send);
  expect(await tap("create", send)).toBeNull();
  open();
  expect(await first).toEqual({ is: "done", value: 1 });
  expect(await tap("create", send)).toEqual({ is: "done", value: 1 });
  expect(sent).toHaveLength(2);
  expect(new Set(sent).size).toBe(2);
});

it("another button works meanwhile", async () => {
  const tap = createTap(() => undefined);
  const { wait, open } = gate();
  const slow = tap("a", () => wait);
  expect(await tap("b", async () => 2)).toEqual({ is: "done", value: 2 });
  open();
  await slow;
});

it.each(["NETWORK", "TIMEOUT", "ABORTED", "SERVER", "BAD_RESPONSE"] as const)("PHA-R1 %s: not confirmed, sent once, and the page is read again", async (kind) => {
  const readAgain = jest.fn();
  const send = jest.fn(async () => {
    throw new RemoteError(kind, "No answer");
  });
  const outcome = await createTap(readAgain)("create", send);
  expect(outcome).toMatchObject({ is: "open" });
  expect(send).toHaveBeenCalledTimes(1);
  expect(readAgain).toHaveBeenCalledTimes(1);
});

it("a no of the computer reads nothing again and says what it said", async () => {
  const readAgain = jest.fn();
  const outcome = await createTap(readAgain)("create", async () => {
    throw new RemoteError("FORBIDDEN_COMMAND", "raw words", 403, { reason: "agent" });
  });
  expect(outcome).toEqual({ is: "refused", code: "FORBIDDEN_AGENT", text: "Set this on the computer." });
  expect(readAgain).not.toHaveBeenCalled();
});

it("a value that starts with a hyphen was never sent, so it is refused and not left open", async () => {
  const outcome = await createTap(() => undefined)("create", async () => {
    throw new RangeError("no");
  });
  expect(outcome).toMatchObject({ is: "refused", code: "USAGE" });
});

it("an id fits what the computer takes and is never the same twice", () => {
  const ids = Array.from({ length: 500 }, requestId);
  expect(new Set(ids).size).toBe(500);
  ids.forEach((id) => expect(id).toMatch(/^[A-Za-z0-9-]{8,128}$/));
});
