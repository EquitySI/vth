import { AppState, BackHandler, type AppStateStatus } from "react-native";
import { act, cleanup, fireEvent, screen } from "@testing-library/react-native";
import { RemoteError } from "../../../api/errors";
import type { ActivityListResult } from "../../../api/types";
import { session } from "../../shared/__tests__/botsPc";
import { button, noButton, open, press, pressTwice, settle, switchTo, wait } from "../../agents/__tests__/app";
import { world, type World } from "../../agents/__tests__/world";
import { textOf } from "../../shared/__tests__/states";
import { ACTIVITY_MS } from "../activity";
import { ALERTS, EVENTS } from "./pictures";

// Activity as a person uses it, over a computer in memory: where each thing that happened leads, what is marked as read and
// with which command, and what a refusal or a lost answer leaves on the page.

type Told = ActivityListResult["items"][number];

const toldAlert = (name: string, over: Partial<Told> = {}): Told => ({ ...ALERTS[name]!, agent_id: null, session: null, ...over }) as Told;
function toldEvent(name: string, over: Partial<Told> = {}): Told {
  const { schedule, skill, asks: _asks, agent: _agent, ...item } = EVENTS[name]!;
  return { ...item, details: { ...(schedule ? { schedule } : {}), ...(skill ? { skill: skill.name, action: skill.action } : {}) }, ...over } as Told;
}
const newestFirst = (items: Told[]) => [...items].sort((a, b) => b.at.localeCompare(a.at));

const LANDSCAPE = { width: 1180 };
const OLDER = () => {
  throw new RemoteError("FORBIDDEN_COMMAND", "this command is not in the list", 403, {});
};
const isRead = (pc: World, id: string) => pc.activity.find((item) => item.id === id)?.read;
const lists = (pc: World) => pc.sent.filter(({ argv }) => argv.join(" ").startsWith("activity list")).length;

let pc: World;

beforeEach(() => {
  jest.useFakeTimers();
  pc = world();
  pc.activity = newestFirst([...Object.keys(ALERTS).map((name) => toldAlert(name)), ...Object.keys(EVENTS).map((name) => toldEvent(name))]);
  pc.chats = [session("s_ask", { title: "Fees", bot_id: "scout", work: { state: "waiting", activity: null, since: null, needs: { kind: "confirm", command: "data download", at: "2026-12-06T08:48:00Z" } } })];
});
afterEach(async () => {
  await cleanup();
  jest.useRealTimers();
});

describe("every kind of thing that happened opens, and leads on or says where it opens", () => {
  const LEADS: Record<string, string | null> = {
    live_halted: "/live?account=binance%3Amain",
    paper_stopped: null,
    paper_paused: null,
    needs_sign_in: "/live?account=okx%3Amain",
    run_finished: null,
    run_failed: null,
    scheduled_order: "/agents/schedules?schedule=scout%3Amorning",
    scheduled_turn: "/agents/schedules?schedule=scout%3Amorning",
    scheduled_command: "/agents/schedules?schedule=scout%3Amorning",
    scheduled_run_cut: "/agents/schedules?schedule=scout%3Amorning",
    scheduled_code: "/live?account=okx%3Amain",
    live_session_waiting: "/live?account=binance-demo%3Amain",
    live_session_back: "/live?account=binance-demo%3Amain",
    live_session_stopped: "/live?account=binance-demo%3Amain",
    examples_done: null,
    confirm: "/chat?session=s_ask",
    share: "/chat?session=s_scout",
    failed: "/chat?session=s_back",
    failed_run: "/agents/schedules?schedule=scout%3Amorning",
    finished: "/chat?session=s_scout",
    finished_run: "/agents/schedules?schedule=scout%3Amorning",
  };

  it("has a line for every kind", () => {
    expect(Object.keys(LEADS).sort()).toEqual([...Object.keys(ALERTS), ...Object.keys(EVENTS)].sort());
  });

  it.each(Object.entries(LEADS))("%s", async (name, address) => {
    const item = ALERTS[name] ?? EVENTS[name]!;
    const { gone } = await open(pc, `/activity?item=${item.id}`);
    expect(screen.getAllByText(item.title).length).toBeGreaterThan(0);
    expect(screen.getByText("Details")).toBeTruthy();
    if (address === null) {
      expect(screen.getByText("Open this on the PC")).toBeTruthy();
      expect(noButton(/^(Open|Answer)/)).toBeNull();
    } else {
      await press(/^(Open the|Answer in the)/);
      expect(gone.at(-1)).toBe(address);
    }
  });
});

describe("reading", () => {
  it("a tap opens the item over the list and marks it read, once", async () => {
    const { gone } = await open(pc, "/activity");
    await press(/^Unread okx:main needs a sign-in/);
    expect(gone).toEqual(["/activity?item=al_1043"]);
    expect(pc.commands()).toEqual(["activity read -- al_1043"]);
    expect(pc.changes()[0]!.requestId).toMatch(/\S{8,}/);
    await press("Activity");
    expect(gone.at(-1)).toBe("/activity");
    expect(button(/^Read okx:main needs a sign-in/)).toBeTruthy();
    expect(pc.changes()).toHaveLength(1);
  });

  it("opens an alert from the address of the Feed and of the web", async () => {
    await open(pc, "/activity?alert=al_1046");
    expect(button("Open the account")).toBeTruthy();
    expect(isRead(pc, "al_1046")).toBe(true);
  });

  it("an item that was read already sends nothing", async () => {
    await open(pc, "/activity?item=ev_27");
    expect(pc.changes()).toEqual([]);
  });

  it("goes back to the list with the system's Back on a phone", async () => {
    type Listener = () => boolean | null | undefined;
    const listeners: Listener[] = [];
    const spy = jest.spyOn(BackHandler, "addEventListener").mockImplementation((_event, handler) => {
      listeners.push(handler as Listener);
      return { remove: () => void listeners.splice(listeners.indexOf(handler as Listener), 1) };
    });
    const { gone } = await open(pc, "/activity?filter=needs&item=al_1046");
    let taken: boolean | null | undefined;
    await act(async () => {
      taken = listeners.at(-1)?.();
    });
    expect(taken).toBe(true);
    expect(gone).toEqual(["/activity?filter=needs"]);
    expect(listeners).toHaveLength(0);
    spy.mockRestore();
  });

  it("a question stays under Needs you after it was read, until its chat has the answer", async () => {
    await open(pc, "/activity?filter=needs&item=ev_31", LANDSCAPE);
    expect(isRead(pc, "ev_31")).toBe(true);
    await wait(ACTIVITY_MS + 100);
    expect(button(/^Read Researcher needs your confirmation/)).toBeTruthy();
    await press(/^Unread binance:main halted/);
    expect(button(/^Read Researcher needs your confirmation/)).toBeTruthy();
    pc.chats = pc.chats.map((chat) => ({ ...chat, work: { ...chat.work!, state: "done", needs: null } }));
    await wait(ACTIVITY_MS + 100);
    expect(noButton(/Researcher needs your confirmation/)).toBeNull();
  });

  it("is unread again when the computer refuses, and says so", async () => {
    pc.breaks = () => "refused";
    await open(pc, "/activity?item=al_1043", LANDSCAPE);
    expect(screen.getByText("It was not marked as read")).toBeTruthy();
    expect(button(/^Unread okx:main needs a sign-in/)).toBeTruthy();
    expect(pc.changes()).toHaveLength(1);
    await press("Dismiss");
    expect(screen.queryByText("It was not marked as read")).toBeNull();
  });

  it("says on a phone too that it was not marked as read, over the open item", async () => {
    pc.breaks = () => "refused";
    await open(pc, "/activity?item=al_1043");
    expect(screen.getByText("It was not marked as read")).toBeTruthy();
    expect(button("Open the account")).toBeTruthy();
  });

  it("PHA-R1 a lost answer is not sent again: it is called not confirmed and the list is read again", async () => {
    pc.breaks = () => "lost-after";
    await open(pc, "/activity?item=al_1043", LANDSCAPE);
    expect(screen.getByText("Not confirmed")).toBeTruthy();
    expect(pc.changes()).toHaveLength(1);
    expect(lists(pc)).toBe(2);
    expect(button(/^Read okx:main needs a sign-in/)).toBeTruthy();
  });

  it("what a newer one replaced stays open, and the list is read again", async () => {
    pc.answers.set("activity read", () => ({ ok: false, schema: "vt.error.v1", error: { code: "ACTIVITY_NOT_FOUND", message: "no item al_1043", details: {} } }));
    pc.held.match = (argv) => argv[1] === "read";
    await open(pc, "/activity?item=al_1043", LANDSCAPE);
    pc.activity = pc.activity.filter((item) => item.id !== "al_1043");
    pc.held.release();
    await settle();
    expect(lists(pc)).toBe(2);
    expect(button("Open the account")).toBeTruthy();
    expect(screen.queryByText("It was not marked as read")).toBeNull();
  });

  it("says when the address asks for one that is gone, over the list", async () => {
    await open(pc, "/activity?alert=al_3");
    expect(screen.getByText("It is not in the list any more")).toBeTruthy();
    expect(button(/^Unread binance:main halted/)).toBeTruthy();
    expect(pc.changes()).toEqual([]);
  });
});

describe("Mark all read", () => {
  it("PHA-R1 stops at the newest shown of each series, and two presses send it once", async () => {
    await open(pc, "/activity");
    const later = toldAlert("live_halted", { id: "al_2000", title: "ssi:main halted", at: "2026-12-06T09:00:00Z" });
    pc.activity = [later, ...pc.activity];
    await pressTwice(button("Mark all read"));
    expect(pc.commands()).toEqual(["activity read --through -- al_1047 ev_31"]);
    expect(pc.activity.filter((item) => !item.read).map((item) => item.id)).toEqual(["al_2000"]);
    expect(button(/^Unread ssi:main halted/)).toBeTruthy();
    expect(screen.getByText("1 unread, 2 need you")).toBeTruthy();
  });

  it("says why when it is refused, and everything stays unread", async () => {
    pc.breaks = () => "refused";
    await open(pc, "/activity");
    await press("Mark all read");
    expect(screen.getByText("It was not marked as read")).toBeTruthy();
    expect(button(/^Unread binance:main halted/)).toBeTruthy();
    expect(button("Mark all read")).toBeEnabled();
  });
});

describe("the list", () => {
  it("filters in the address", async () => {
    const { gone } = await open(pc, "/activity");
    await choose("Unread");
    expect(gone).toEqual(["/activity?filter=unread"]);
    expect(noButton(/^Read /)).toBeNull();
    await choose("All");
    expect(gone.at(-1)).toBe("/activity");
  });

  it("marks New what came while it was open, and nothing else", async () => {
    await open(pc, "/activity");
    expect(screen.queryByText("New")).toBeNull();
    pc.activity = [toldEvent("failed", { id: "ev_40", title: "Risk officer failed" }), ...pc.activity];
    await wait(ACTIVITY_MS + 100);
    expect(screen.getAllByText("New")).toHaveLength(1);
    expect(button(/Risk officer failed.* New /)).toBeTruthy();
  });

  it("reads nothing while the app is in the background", async () => {
    let change: ((next: AppStateStatus) => void) | undefined;
    // The mock of the platform has no way back to itself, so the listener of the tests after this one is a plain one.
    const spy = jest.spyOn(AppState, "addEventListener").mockImplementation((_event, handler) => {
      change = handler as (next: AppStateStatus) => void;
      return { remove: () => undefined } as ReturnType<typeof AppState.addEventListener>;
    });
    await open(pc, "/activity");
    await act(async () => change?.("background"));
    const before = lists(pc);
    await wait(ACTIVITY_MS * 3);
    expect(lists(pc)).toBe(before);
    spy.mockImplementation(() => ({ remove: () => undefined }) as ReturnType<typeof AppState.addEventListener>);
  });

  it("shows the alerts of an older computer, and marks them with its own command", async () => {
    pc.answers.set("activity", OLDER);
    await open(pc, "/activity");
    expect(screen.getByText("What agents did is in their chats.")).toBeTruthy();
    expect(noButton(/Scout finished/)).toBeNull();
    await press(/^Unread okx:main needs a sign-in/);
    expect(pc.activity.find((item) => item.id === "al_1043")?.read).toBe(true);
    expect(pc.commands().filter((command) => command.startsWith("alerts read"))).toEqual(["alerts read -- al_1043"]);
    await press("Activity");
    await press("Mark all read");
    expect(pc.commands().at(-1)).toBe("alerts read --through -- al_1047");
  });
});

it("PHA-R5 Mark all read goes to the computer whose list was open, and the other one gets a page of its own", async () => {
  const other = world();
  other.activity = [toldAlert("live_halted", { title: "ssi:main halted" })];
  pc.held.match = (argv) => argv[1] === "read";
  await open(pc, "/activity");
  await press("Mark all read");
  await switchTo(other, "laptop");
  pc.held.release();
  await settle();
  expect(pc.changes()).toHaveLength(1);
  expect(other.changes()).toEqual([]);
  expect(button(/^Unread ssi:main halted/)).toBeTruthy();
  expect(noButton(/binance:main halted/)).toBeNull();
});

async function choose(name: string) {
  await fireEvent.press(screen.getByRole("radio", { name }));
  await settle();
}

describe("the agent of an event", () => {
  const listsOfAgents = () => pc.sent.filter(({ argv }) => argv.join(" ") === "bots list").length;
  const rowOf = (title: string) => textOf(button(new RegExp(`^(Read|Unread) ${title}`)));

  it("is named in its row and on its page, from one read of the agents for one read of the list", async () => {
    pc.bots = pc.bots.map((bot) => (bot.id === "scout" ? { ...bot, name: "Fee scout" } : bot));
    await open(pc, "/activity");
    expect(rowOf("Scout asks to share a skill")).toContain("Fee scout");
    expect(rowOf("binance:main halted")).not.toContain("Fee scout");
    expect(listsOfAgents()).toBe(1);
    await press(/^Unread Scout asks to share a skill/);
    expect(screen.getByText("Agent")).toBeTruthy();
    expect(screen.getAllByText("Fee scout").length).toBeGreaterThan(0);
  });

  it("is left out when the agent is gone, and nothing else is", async () => {
    await open(pc, "/activity?item=ev_29", LANDSCAPE);
    expect(rowOf("Backtester failed")).toContain("Failed");
    expect(screen.queryByText("Agent")).toBeNull();
    expect(screen.queryByText("backtester")).toBeNull();
    expect(screen.getByText("Time")).toBeTruthy();
  });

  it.each([
    ["is refused", () => ({ ok: false, schema: "vt.error.v1", error: { code: "BOT_ERROR", message: "The agents cannot be read.", details: {} } })],
    ["is not known to the computer", OLDER],
  ])("is left out when the read of the agents %s, and the list is there", async (_name, answer) => {
    pc.answers.set("bots list", answer);
    await open(pc, "/activity?item=ev_30", LANDSCAPE);
    expect(rowOf("Scout asks to share a skill")).toContain("Asks you");
    expect(screen.queryByText("Agent")).toBeNull();
    expect(screen.queryByText("Could not refresh. This is the last list.")).toBeNull();
    expect(screen.queryByText("The activity did not load")).toBeNull();
  });

  it("is not asked for when no event has one", async () => {
    pc.activity = pc.activity.filter((item) => item.type === "alert");
    await open(pc, "/activity");
    expect(listsOfAgents()).toBe(0);
  });
});
