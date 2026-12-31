import { cleanup, fireEvent, screen } from "@testing-library/react-native";
import { RemoteError } from "../../../api/errors";
import { open, press, settle, switchTo, wait } from "../../agents/__tests__/app";
import { world, type Sent, type World } from "../../agents/__tests__/world";
import { USAGE_MS, startOf } from "../usage";
import { ANSWERS, answer, row } from "./answers";

// Usage as a person uses it, over a computer in memory: what is asked, when it is asked again, and what a refusal, a computer
// that does not answer and another computer leave on the page.

const NOW = new Date("2026-12-06T09:00:00Z");
const since = ({ argv }: Sent) => argv[argv.indexOf("--since") + 1];
const asked = (pc: World) => pc.sent.map(({ argv }) => argv).filter((argv) => argv.join(" ").startsWith("usage summary"));

/** A computer that gives each period its own answer. */
function computer(answers = ANSWERS): World {
  const pc = world();
  pc.answers.set("usage summary", (sent) => answers[(["today", "week", "month"] as const).find((period) => startOf(period, NOW) === since(sent))!]);
  return pc;
}

async function pick(period: string) {
  await fireEvent.press(screen.getByRole("radio", { name: period }));
  await settle();
}

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(NOW);
});
afterEach(async () => {
  await cleanup();
  jest.useRealTimers();
});

it("asks for the three periods by harness, and shows each when it is picked, without asking again", async () => {
  const pc = computer();
  await open(pc, "/usage");
  expect(asked(pc)).toEqual((["today", "week", "month"] as const).map((period) => ["usage", "summary", "--by", "harness", "--since", startOf(period, NOW)]));
  expect(screen.getByText("3.80 USD")).toBeTruthy();
  await pick("7 days");
  expect(screen.getByText("20.00 USD")).toBeTruthy();
  await pick("30 days");
  expect(screen.getByText("140.00 USD")).toBeTruthy();
  expect(asked(pc)).toHaveLength(3);
});

it("reads again while it is in front, with the day of that moment, and keeps the period", async () => {
  const pc = computer();
  await open(pc, "/usage");
  await pick("7 days");
  pc.answers.set("usage summary", () => answer([row("claude", 50)]));
  jest.setSystemTime(new Date(NOW.getTime() + 24 * 3_600_000));
  await wait(USAGE_MS);
  expect(asked(pc)).toHaveLength(6);
  expect(asked(pc)[3]!.at(-1)).toBe(startOf("today", new Date(NOW.getTime() + 24 * 3_600_000)));
  expect(screen.getByText("5.00 USD")).toBeTruthy();
});

it("an older vth, which refuses the command, says to update it, and shows no figure", async () => {
  const pc = computer();
  pc.answers.set("usage summary", () => {
    throw new RemoteError("FORBIDDEN_COMMAND", "this command is not in the list", 403, {});
  });
  await open(pc, "/usage");
  expect(screen.getByText("Update vth on the computer to do this from here.")).toBeTruthy();
  expect(screen.queryByText(/not in the list|USD/)).toBeNull();
});

it("a refusal has the words of the computer, and Try again reads again", async () => {
  const pc = computer();
  pc.answers.set("usage summary", () => {
    throw new RemoteError("TOO_MANY_CALLS", "Too many calls.", 429, {});
  });
  await open(pc, "/usage");
  expect(screen.getByText("Too many calls.")).toBeTruthy();
  pc.answers = computer().answers;
  await press("Try again");
  expect(screen.getByText("3.80 USD")).toBeTruthy();
});

it("a computer that does not answer says so; figures that are there stay and are called old", async () => {
  const pc = computer();
  pc.down = true;
  await open(pc, "/usage");
  expect(screen.getByText("The usage did not load")).toBeTruthy();
  pc.down = false;
  await press("Try again");
  expect(screen.getByText("3.80 USD")).toBeTruthy();
  pc.down = true;
  await wait(USAGE_MS);
  expect(screen.getByText("Could not refresh. These are old numbers.")).toBeTruthy();
  expect(screen.getByText("3.80 USD")).toBeTruthy();
});

it("a computer without a stored chat says that nothing is used yet", async () => {
  const none = answer([]);
  await open(computer({ today: none, week: none, month: none }), "/usage");
  expect(screen.getByRole("header", { name: "Nothing is used yet" })).toBeTruthy();
});

it("an answer that comes after the switch to another computer is never drawn under the new one", async () => {
  const [desk, lab] = [computer(), computer({ ...ANSWERS, today: answer([row("codex", 7)]) })];
  desk.held.match = ([word]) => word === "usage";
  await open(desk, "/usage");
  await switchTo(lab, "lab");
  expect(screen.getByText("0.70 USD")).toBeTruthy();
  desk.held.release();
  await settle();
  expect(screen.getByText("0.70 USD")).toBeTruthy();
  expect(screen.queryByText("3.80 USD")).toBeNull();
  expect(asked(desk)).toHaveLength(3);
  expect(asked(lab)).toHaveLength(3);
});

it("has nothing to press but the periods", async () => {
  await open(computer(), "/usage");
  expect(screen.queryAllByRole("button")).toEqual([]);
});
