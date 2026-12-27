import { router } from "expo-router";
import { act, cleanup, fireEvent, screen, waitFor } from "expo-router/testing-library";
import { networkOf as mockNetworkOf, newPc, type FakePc } from "../../../connection/__tests__/pcs";
import { world, type World } from "../../agents/__tests__/world";
import { openApp, pairedWith, pcOf, settle, windowsOpen } from "./wholeApp";

// A sheet or a question that an answer or a tap leaves for another page, over the real router. The page before stays mounted
// under the new one, and a native window is over the whole app: what is left open there covers the new page for good.

const mockPcs: Record<string, FakePc> = {};
jest.mock("expo/fetch", () => ({ fetch: (url: string, init: object) => mockNetworkOf(mockPcs)(url, init) }));
jest.mock("expo-secure-store");

let desk: World;
beforeEach(() => {
  desk = world();
  const chatOf = (argv: string[]) => desk.chats.find((entry) => entry.id === argv.at(-1));
  desk.answers.set("chat sessions show", ({ argv }) => ({ session: chatOf(argv) ?? { ...desk.chats[0], id: argv.at(-1) }, messages: [], items: [] }));
  desk.answers.set("chat sessions delete", ({ argv }) => {
    desk.chats = desk.chats.filter((entry) => entry.id !== argv.at(-1));
    return { id: argv.at(-1), deleted: true };
  });
  pairedWith(mockPcs, pcOf(desk, "desk"), pcOf(world(), "lab"));
  mockPcs["10.0.0.3:8765"] = newPc("extra");
});
afterEach(async () => {
  await cleanup();
  jest.restoreAllMocks();
});

const press = async (name: string | RegExp, role: "button" | "menuitem" = "button") => {
  // The page that is under another one keeps its buttons: the last is the one in front.
  await waitFor(() => expect(screen.queryAllByRole(role, { name }).length).toBeGreaterThan(0));
  await fireEvent.press(screen.getAllByRole(role, { name }).at(-1)!);
  await settle();
};
const path = () => (screen as unknown as { getPathname: () => string }).getPathname();
const sent = (command: string) => desk.commands().filter((words) => words.startsWith(command));

/** What opens a sheet, what leaves it, and where that leads. `sends` goes out once. */
interface Way {
  from: string;
  open: () => Promise<void>;
  leave: () => Promise<void>;
  to: RegExp;
  sends?: string;
  first?: () => void;
}

const WAYS: [string, Way][] = [
  ["New agent, made", { from: "/agents", open: () => press(/^New agent/), leave: async () => { await press(/^Quant researcher/); await press("Create"); }, to: /^\/agents\/quant-researcher$/, sends: "bots create" }],
  ["Build your team, all hired", { from: "/agents", first: () => void (desk.bots = desk.bots.slice(0, 1)), open: () => press("Hire the whole team"), leave: async () => { await press(/^Hire 3 agents/); await press("Open the team"); }, to: /^\/agents$/, sends: "bots create" }],
  ["Delete of an agent", { from: "/agents/scout?tab=settings", open: () => press(/^Delete/), leave: () => press("Delete"), to: /^\/agents$/, sends: "bots delete" }],
  ["Renew Home on an agent", { from: "/agents/scout?tab=chats", open: async () => { await press("Agent actions"); await press(/^Renew Home/, "menuitem"); }, leave: () => press("Renew Home"), to: /^\/agents\/scout$/, sends: "chat sessions renew" }],
  ["New schedule, from an agent", { from: "/agents/scout?tab=schedules", open: () => press(/^New schedule/), leave: () => press("Close"), to: /^\/agents\/schedules$/ }],
  ["Delete of a chat", { from: "/chat?session=s_idea", open: async () => { await press("Chat actions"); await press(/^Delete chat/, "menuitem"); }, leave: () => press("Delete chat"), to: /^\/chat$/, sends: "chat sessions delete" }],
  ["Delete of a chat opened by a link", { from: "/chat/s_idea", open: async () => { await press("Chat actions"); await press(/^Delete chat/, "menuitem"); }, leave: () => press("Delete chat"), to: /^\/chat$/, sends: "chat sessions delete" }],
  ["Renew Home in its chat", { from: "/chat?session=s_home", open: async () => { await press("Chat actions"); await press(/^Renew Home/, "menuitem"); }, leave: () => press("Renew Home"), to: /^\/chat$/, sends: "chat sessions renew" }],
  ["another chat from the switch of chats", { from: "/chat?session=s_home", open: () => press(/^Switch chat/), leave: () => press(/^Ideas for Friday/), to: /^\/chat$/ }],
  ["New chat from the switch of chats, by a link", { from: "/chat/s_home", open: () => press(/^Switch chat/), leave: () => press(/^New chat/), to: /^\/chat$/ }],
  ["Search or start new, New agent", { from: "/", open: () => press(/^Search or start new/), leave: async () => { await press(/^New agent/); expect(windowsOpen()).toEqual(["bottom-sheet"]); await press("Close"); }, to: /^\/agents$/ }],
  ["Search or start new, a chat", { from: "/", open: () => press(/^Search or start new/), leave: () => press(/^Ideas for Friday/), to: /^\/chat$/ }],
  ["the computers, All computers", { from: "/", open: () => press(/^desk, /), leave: () => press(/^All computers|^Manage/), to: /^\/computers$/ }],
  ["Pair a computer, Use it now", { from: "/computers", open: () => press("Pair a computer"), leave: async () => {
    await fireEvent.changeText(screen.getByLabelText("Address"), "10.0.0.3:8765");
    await fireEvent.changeText(screen.getByLabelText("Code"), "ABCD-2345");
    for (const name of ["Next", "Pair", "Use it now"]) {
      await press(name);
    }
  }, to: /^\/computers\/d_extra/ }],
  ["Forget of a computer", { from: "/computers/d_lab", open: () => press("Forget this computer"), leave: () => press("Forget lab"), to: /^\/computers$/ }],
];

const SIZES = [["a phone", 390], ["a tablet", 820], ["a tablet in landscape", 1180]] as const;

describe.each(SIZES)("on %s", (_size, width) => {
  it.each(WAYS)("no window is left over the page that opens: %s", async (_name, way) => {
    way.first?.();
    await openApp(way.from, width);
    await way.open();
    expect(windowsOpen()).toHaveLength(1);
    await way.leave();
    expect(path()).toMatch(way.to);
    expect(windowsOpen()).toEqual([]);
    if (way.sends) {
      expect(sent(way.sends).length).toBeGreaterThan(0);
      expect(new Set(sent(way.sends)).size).toBe(sent(way.sends).length);
    }
  });
});

// Another page can come over one with an open sheet without a tap in it: an alert, a link, an answer of the computer.
it.each(WAYS)("a page that is no longer in front shows no window: %s", async (_name, way) => {
  way.first?.();
  await openApp(way.from, 390);
  await way.open();
  expect(windowsOpen()).toHaveLength(1);
  await act(async () => router.push("/activity"));
  await settle();
  expect(path()).toBe("/activity");
  expect(windowsOpen()).toEqual([]);
});

it("New agent starts anew after one was made", async () => {
  await openApp("/agents", 390);
  for (const step of [/^New agent/, /^Quant researcher/, "Create", "Agents", /^New agent/, /^Blank agent/]) {
    await press(step);
  }
  expect(windowsOpen()).toEqual(["bottom-sheet"]);
  expect(screen.getAllByRole("button", { name: "Create" }).at(-1)!.props.accessibilityState).toMatchObject({ busy: false });
  expect(screen.getByLabelText("Name").props.value).toBe("");
});

it("Back from the agent that was made leads to the list, without New agent over it", async () => {
  await openApp("/agents", 390);
  await press(/^New agent/);
  await press(/^Quant researcher/);
  await press("Create");
  await press("Agents");
  expect(path()).toBe("/agents");
  expect(windowsOpen()).toEqual([]);
  expect(sent("bots create")).toHaveLength(1);
});
