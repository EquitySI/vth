// Live and its Halt, on the fake sandbox account only.
import { createLiveApi } from "../src/api/live";
import { check, expectRefused, milestone, type Phone, type TwoComputers } from "./client";

// The Live tab (Spec 30 section 6.10, Spec 16 section 18.40) and the live halt (Spec 30 section 13.2), both through the
// app's own `src/api/live.ts`: the reads of one account, then the halt of the fake account. The phone still cannot
// resume, enable, disable, submit or cancel.
export async function liveSteps({ transport, deviceName }: Phone, haltKey: string): Promise<void> {
  const live = createLiveApi(transport, deviceName);
  const heads = await live.accounts();
  const before = heads.find((account) => account.key === haltKey);
  check(before !== undefined, `connectors accounts does not list ${haltKey}`);
  check(before.halted === false, `${haltKey} is halted before the phone halts it`);

  // `connectors account KEY` and `connectors orders KEY` are the two reads of one Live card; the scope must allow both.
  const figures = await live.figures(before);
  check(figures.currency !== null, `${haltKey} has no currency in its snapshot`);
  check(figures.equity !== null, `${haltKey} has no equity in its snapshot`);
  check(figures.open_orders !== null && figures.positions !== null, `${haltKey} has no orders or positions`);
  milestone("live", {
    accounts: heads.length,
    key: haltKey,
    currency: figures.currency,
    open_orders: figures.open_orders,
    positions: figures.positions,
  });

  const answer = await live.halt(haltKey);
  check(answer.key === haltKey, "the halt answered another account");
  milestone("halt", { key: answer.key, halted: true });

  const after = (await live.accounts()).find((account) => account.key === haltKey);
  check(after?.halted === true, `connectors accounts does not show ${haltKey} halted`);

  const refused: string[] = [];
  for (const name of ["resume", "enable", "disable", "submit", "cancel"]) {
    const error = await expectRefused(transport, ["connectors", name, "--", haltKey]);
    check(error.kind === "FORBIDDEN_COMMAND", `connectors ${name} returned another error`);
    check(error.status === 403, `connectors ${name} returned another status`);
    check(error.details.command === `connectors ${name}`, `connectors ${name} was not named`);
    refused.push(error.details.command);
  }
  milestone("halt_refused", { commands: refused });
}

const haltedOn = async ({ computers }: TwoComputers, id: string, haltKey: string): Promise<boolean | undefined> => {
  const link = computers.linkOf(id);
  check(link !== null, "a computer has no pairing");
  return (await createLiveApi(link.transport, "").accounts()).find((account) => account.key === haltKey)?.halted;
};

// Two computers hold an account with the same key. The question was opened on the first one and the app is on the second
// one by the time of the press: the halt reaches the first one alone.
export async function haltOfTwoSteps(phone: Phone, two: TwoComputers, haltKey: string): Promise<void> {
  const { computers, first, second } = two;
  const opened = computers.linkOf(first)?.transport;
  check(opened !== undefined, "the first computer has no pairing");
  await computers.open(second);
  check(computers.snapshot().current === second, "the app did not turn to the second computer");
  await liveSteps({ ...phone, transport: opened }, haltKey);
  check((await haltedOn(two, first, haltKey)) === true, `${haltKey} of the first computer is not halted`);
  check((await haltedOn(two, second, haltKey)) === false, `the halt of the first computer reached ${haltKey} of the second one`);
  milestone("halt_of_two", { key: haltKey, first: true, second: false });
}
