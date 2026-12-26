import { cleanup, fireEvent, screen } from "@testing-library/react-native";
import { button, noButton, open, press, pressTwice, settle, switchTo, toggle, type, wait } from "../../agents/__tests__/app";
import { world, type World } from "../../agents/__tests__/world";
import { runInfo, schedule } from "../../shared/__tests__/botsPc";

// Schedules as a person uses it, over a computer in memory: the switch of a row, Resume all, New schedule and Run now.
// Each test reads what went out to the computer and what is there after it.

let pc: World;
const LIST = "/agents/schedules";
const MORNING = `${LIST}?schedule=scout%3Amorning`;

beforeEach(() => {
  jest.useFakeTimers();
  pc = world();
});
afterEach(async () => {
  await cleanup();
  jest.useRealTimers();
});

const isOn = (name: string): boolean => toggle(`${name} is on`).props.accessibilityState.checked;
async function flip(name: string) {
  await pressTwice(toggle(`${name} is on`));
}

describe("the switch of a row", () => {
  it("PHA-R1 turns the schedule off with one call, also when it is pressed twice", async () => {
    await open(pc, LIST);
    expect(isOn("Morning note")).toBe(true);
    await flip("Morning note");
    expect(pc.commands()).toEqual(["bots schedules pause -- scout morning"]);
    expect(isOn("Morning note")).toBe(false);
  });

  it("stands at its new side at once and goes back when the computer refuses", async () => {
    pc.breaks = () => "refused";
    pc.held.match = (argv) => argv[2] === "pause";
    await open(pc, LIST);
    await flip("Morning note");
    expect(isOn("Morning note")).toBe(false);
    pc.held.release();
    await settle();
    expect(isOn("Morning note")).toBe(true);
    expect(screen.getByText("Morning note was not changed")).toBeTruthy();
    expect(screen.getByText("The computer said no.")).toBeTruthy();
    expect(pc.changes()).toHaveLength(1);
  });

  it("PHA-R1 after a lost answer it is not sent again: the list is read and shows what is there", async () => {
    pc.breaks = () => "lost-after";
    await open(pc, LIST);
    await flip("Morning note");
    await wait(60_000);
    expect(pc.changes()).toHaveLength(1);
    expect(screen.getByText("Not confirmed")).toBeTruthy();
    expect(isOn("Morning note")).toBe(false);
  });

  it("is read again by the page of the schedule that is open beside the list", async () => {
    await open(pc, MORNING, { width: 1180 });
    await pressTwice(screen.getAllByRole("switch", { name: "Morning note is on" })[0]!);
    expect(screen.getAllByRole("switch", { name: "Morning note is on" }).map((one) => one.props.accessibilityState.checked)).toEqual([false, false]);
  });
});

describe("Resume all", () => {
  beforeEach(() => {
    pc.scheduler = { enabled: false, running: true };
  });

  it("asks first, and Cancel sends nothing", async () => {
    await open(pc, LIST);
    await press("Resume all");
    expect(screen.getByText("Resume all schedules?")).toBeTruthy();
    await press("Cancel");
    expect(pc.changes()).toEqual([]);
    expect(screen.getByText("All schedules are paused.")).toBeTruthy();
  });

  it("PHA-R1 resumes them with one call", async () => {
    await open(pc, LIST);
    await press("Resume all");
    await pressTwice(screen.getAllByRole("button", { name: "Resume all" }).at(-1)!);
    expect(pc.commands()).toEqual(["bots schedules resume --all"]);
    expect(screen.queryByText("All schedules are paused.")).toBeNull();
  });
});

describe("New schedule", () => {
  async function fill(every: string | null) {
    const opened = await open(pc, `${LIST}?add=1&agent=scout`);
    await type("Name", "Market look");
    await type("Task", "Look at the market.");
    if (every !== null) {
      await fireEvent.press(screen.getByRole("radio", { name: "Every" }));
      await type("Every", every);
    }
    await wait(500);
    return opened;
  }

  it("shows the next five runs in the zone of the computer, and adds it once", async () => {
    const { gone } = await fill(null);
    expect(screen.getByLabelText("Time zone").props.value).toBe("Asia/Ho_Chi_Minh");
    expect(screen.getAllByText(/ UTC$/).length).toBeGreaterThanOrEqual(5);
    await pressTwice(button("Create"));
    expect(pc.commands()).toEqual(["bots schedules add --name Market look --repeat weekdays --time 08:00 --tz Asia/Ho_Chi_Minh -- scout -"]);
    expect(pc.changes()[0]?.stdin).toBe("Look at the market.");
    expect(gone.at(-1)).toBe(`${LIST}?schedule=scout%3Amarket-look`);
  });

  it("PHA-R3 every hour is added without a question", async () => {
    await fill("60");
    await press("Create");
    expect(pc.changes()).toHaveLength(1);
  });

  it("PHA-R3 every 5 minutes asks, and No sends nothing", async () => {
    await fill("5");
    await press("Create");
    expect(screen.getByText("This runs 288 times a day. Add it?")).toBeTruthy();
    expect(pc.changes()).toEqual([]);
    await press("No");
    await wait(5_000);
    expect(pc.changes()).toEqual([]);
    // What was typed is still there.
    expect(screen.getByLabelText("Name").props.value).toBe("Market look");
  });

  it("PHA-R3 every 5 minutes is added once after the Yes", async () => {
    await fill("5");
    await press("Create");
    await pressTwice(button("Add it"));
    expect(pc.changes()).toHaveLength(1);
    expect(pc.commands()[0]).toContain("--every 5m");
  });

  it("PHA-R1 a lost answer: it is not sent again, and the next try finds what is there", async () => {
    await fill(null);
    pc.breaks = () => "lost-before";
    await press("Create");
    await wait(60_000);
    expect(pc.changes()).toHaveLength(1);
    expect(screen.getByText("Not confirmed")).toBeTruthy();
    // It came through late.
    pc.breaks = () => null;
    pc.schedules = [...pc.schedules, schedule("late", { bot_id: "scout", name: "Market look", prompt: "Look at the market.", trigger_text: "Every weekday at 08:00" })];
    await press("Try again");
    expect(pc.changes()).toHaveLength(1);
  });

  it("asks for the next runs again when Create is pressed after they did not come", async () => {
    pc.answers.set("bots schedules preview", () => ({ ok: false, schema: "vt.error.v1", error: { code: "INTERNAL", message: "It did not work.", details: {} } }));
    await fill(null);
    expect(screen.getByText("It did not work.")).toBeTruthy();
    pc.answers.delete("bots schedules preview");
    await press("Create");
    await wait(500);
    expect(pc.changes()).toEqual([]);
    expect(screen.queryByText("It did not work.")).toBeNull();
    await press("Create");
    expect(pc.changes()).toHaveLength(1);
  });

  it("does not offer the chief of staff or a department head", async () => {
    await open(pc, `${LIST}?add=1`);
    await fireEvent.press(screen.getByLabelText("Agent"));
    await settle();
    expect(screen.getAllByText("Scout").length).toBeGreaterThan(0);
    expect(screen.queryByText("Research lead")).toBeNull();
    expect(screen.queryByText("Chief of staff")).toBeNull();
  });

  it("says that an older computer has to be updated", async () => {
    await fill(null);
    pc.answers.set("bots schedules add", () => ({ ok: false, schema: "vt.error.v1", error: { code: "FORBIDDEN_COMMAND", message: "not allowed", details: {} } }));
    await press("Create");
    expect(screen.getByText("Update vth on the computer to do this from here.")).toBeTruthy();
  });

  it("PHA-R5 goes to the computer whose page was open", async () => {
    const other = world();
    await fill(null);
    pc.held.match = (argv) => argv[2] === "add";
    await press("Create");
    await switchTo(other, "laptop");
    pc.held.release();
    await settle();
    expect(pc.changes()).toHaveLength(1);
    expect(other.changes()).toEqual([]);
  });
});

describe("one schedule", () => {
  it("runs it once after the question, and Stop ends the run without an error", async () => {
    await open(pc, MORNING);
    await press(/^Run now/);
    expect(pc.streams).toHaveLength(0);
    await pressTwice(button("Run"));
    expect(pc.commands()).toEqual(["bots schedules run --ndjson -- scout morning"]);
    expect(screen.getByText("Running now")).toBeTruthy();
    await press("Stop");
    expect(pc.streams[0]?.cancelled).toBe(true);
    expect(screen.queryByText("Running now")).toBeNull();
    expect(screen.queryByText("Run now was refused")).toBeNull();
  });

  it("reads the runs again when the run has ended", async () => {
    await open(pc, MORNING);
    expect(screen.getByText("It has not run yet.")).toBeTruthy();
    await press(/^Run now/);
    await press("Run");
    pc.runs = [runInfo("r1", { bot_id: "scout", schedule_id: "morning", trigger: "manual", session_id: "s_idea" })];
    pc.streams[0]?.end();
    await settle();
    expect(screen.queryByText("It has not run yet.")).toBeNull();
    expect(button(/By hand/)).toBeTruthy();
  });

  it("shows more runs by twenty", async () => {
    pc.runs = Array.from({ length: 45 }, (_, at) => runInfo(`r${at}`, { bot_id: "scout", schedule_id: "morning" }));
    await open(pc, MORNING);
    expect(screen.getByText("Showing 20 of 45 runs")).toBeTruthy();
    await press("Show 20 more");
    await press("Show 5 more");
    expect(noButton(/^Show \d+ more/)).toBeNull();
  });

  it("has a way back on a phone and none beside the list", async () => {
    await open(pc, MORNING);
    expect(button("Schedules")).toBeTruthy();
    await cleanup();
    await open(pc, MORNING, { width: 1180 });
    expect(noButton("Schedules")).toBeNull();
  });

  it("goes back to the list as it was left", async () => {
    const { gone } = await open(pc, LIST);
    await type("Search schedules", "weekly");
    await press(/^Weekly summary/);
    expect(gone.at(-1)).toBe(`${LIST}?schedule=scout%3Aweekly`);
    await press("Schedules");
    expect(screen.queryByText("Morning note")).toBeNull();
    expect(screen.getByText("Weekly summary")).toBeTruthy();
  });
});
