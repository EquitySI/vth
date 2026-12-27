import { Platform } from "react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { act, cleanup, fireEvent, screen, within } from "expo-router/testing-library";
import { onlyReads } from "../../../api/reads";
import { networkOf as mockNetworkOf, type FakePc } from "../../../connection/__tests__/pcs";
import { SECOND_TAP_MS } from "../../../design/primitives/moments";
import { duration } from "../../../design/tokens/tokens";
import { PREFS_STORAGE_KEY, prefsStore } from "../../../prefs/store";
import { fingerOn, onTheClock } from "../../../design/primitives/__tests__/clock";
import { CHIEF, template, world, type World } from "../../agents/__tests__/world";
import { openApp, pairedWith, pcOf, windowsOpen } from "../../app-shell/__tests__/wholeApp";
import { livePc } from "../../trading-shared/__tests__/pc";

// HALT-R5 of src/logic/logic.json for every question and every sheet of the app that changes something, over the real router,
// shell and calls and with the real moments: a tap that begins while the panel moves, on any button of it, and the second tap
// of a double tap change nothing; the tap after that changes it exactly once.

jest.unmock("../../../design/primitives/moments");
const mockPcs: Record<string, FakePc> = {};
jest.mock("expo/fetch", () => ({ fetch: (url: string, init: object) => mockNetworkOf(mockPcs)(url, init) }));
jest.mock("expo-secure-store");

let desk: World;
let pc: FakePc;

const pass = (ms = 0) => act(async () => jest.advanceTimersByTimeAsync(ms));
/** What a page asks for one after the other has come, and every window stands. */
async function settled() {
  for (let turn = 0; turn < 4; turn += 1) {
    await pass(SECOND_TAP_MS);
  }
}

type Named = string | RegExp;
type Node = Parameters<typeof fingerOn>[0];
const tap = async (node: Node) => (await fingerOn(node)).up();
/** The page under another one keeps its buttons, and so does the page under a question: the last is the one in front. */
const button = (name: Named) => screen.getAllByRole("button", { name }).at(-1)!;
/** The tap that opens the window: its clock starts here. */
async function opens(node: Node) {
  await fireEvent.press(node);
  await pass();
}
const press = async (name: Named) => {
  await opens(button(name));
  await settled();
};
const write = (label: string, words: string) => fireEvent.changeText(screen.getByLabelText(label), words);

/** How often something was changed: at the computer, in the list of the paired ones, in what the device keeps of the look. */
const atComputers = () => Object.values(mockPcs).flatMap((one) => one.sent.filter((argv) => !onlyReads(argv)));
const unpaired = () => Object.values(mockPcs).flatMap((one) => one.calls.filter((call) => call.startsWith("unpair")));
const kept = () => (AsyncStorage.setItem as jest.Mock).mock.calls.filter(([key]) => key === PREFS_STORAGE_KEY);
const changes = () => atComputers().length + unpaired().length + kept().length;

interface Change {
  from: string;
  given?: () => void;
  /** Up to the page, or the sheet, that the window opens over; it may take its time. */
  before?: () => Promise<void>;
  open: () => Promise<void>;
  /** What has to be written first. It is there from the first moment, so only the wait keeps the button from working. */
  fill?: () => Promise<void>;
  /** The button that changes something. */
  yes: Named;
  /** The command it sends; left out where it stays on the device. */
  sends?: string;
  /** Another tap on it is another change: a place goes up by one more. */
  again?: true;
}

const actions = async (name: string, item: RegExp) => {
  await press(name);
  await opens(screen.getAllByRole("menuitem", { name: item }).at(-1)!);
};
const SETTINGS = "/agents/scout?tab=settings";
const KEY = "fake:main";
const daily = async () => {
  await write("Name", "Market look");
  await write("Task", "Look at the market.");
};
const often = async () => {
  await daily();
  await fireEvent.press(screen.getByRole("radio", { name: "Every" }));
  await write("Every", "5");
  await settled();
};

const CHANGES: Record<string, Change> = {
  Halt: { from: "/live", open: () => opens(button(`Halt ${KEY}`)), yes: `Halt ${KEY}`, sends: "connectors halt" },
  "Halt of an open account": { from: `/live?account=${encodeURIComponent(KEY)}`, open: () => opens(button(`Halt account ${KEY}`)), yes: `Halt ${KEY}`, sends: "connectors halt" },
  "Delete of an agent": { from: SETTINGS, open: () => opens(button(/^Delete/)), yes: "Delete", sends: "bots delete" },
  "Delete of a chat": { from: "/chat?session=s_idea", open: () => actions("Chat actions", /^Delete chat/), yes: "Delete chat", sends: "chat sessions delete" },
  "Rename of a chat": { from: "/chat?session=s_idea", open: () => actions("Chat actions", /^Rename chat/), fill: () => write("Title", "Ideas for Monday"), yes: "Save", sends: "chat sessions rename" },
  "Renew Home on its agent": { from: "/agents/scout?tab=chats", open: () => actions("Agent actions", /^Renew Home/), yes: "Renew Home", sends: "chat sessions renew" },
  "Renew Home in its chat": { from: "/chat?session=s_home", open: () => actions("Chat actions", /^Renew Home/), yes: "Renew Home", sends: "chat sessions renew" },
  "Resume all": { from: "/agents/schedules", given: () => void (desk.scheduler = { enabled: false, running: true }), open: () => opens(button("Resume all")), yes: "Resume all", sends: "bots schedules resume" },
  "Run now": { from: "/agents/schedules?schedule=scout%3Amorning", open: () => opens(button(/^Run now/)), yes: "Run", sends: "bots schedules run" },
  Forget: { from: "/computers/d_lab", open: () => opens(button("Forget this computer")), yes: "Forget lab" },
  Reset: { from: "/settings/troubleshooting", open: () => opens(button("Reset everything")), yes: "Reset everything" },
  Install: { from: "/settings/about", before: () => press("Check for updates"), open: () => opens(button("Install 0.4.0")), yes: "Install 0.4.0", sends: "update install" },
  "New agent": { from: "/agents", before: () => press(/^New agent/), open: () => opens(button(/^Blank agent/)), fill: () => write("Name", "Macro reader"), yes: "Create", sends: "bots create" },
  "Build your team": {
    from: "/agents",
    given: () => {
      desk.bots = [CHIEF];
      desk.templates = [template("backtester")];
    },
    open: () => opens(button("Hire the whole team")),
    yes: /^Hire 1 agent/,
    sends: "bots create",
  },
  "New schedule": { from: "/agents/scout?tab=schedules", open: () => opens(button(/^New schedule/)), fill: daily, yes: "Create", sends: "bots schedules add" },
  "New schedule that runs often": { from: "/agents/schedules?add=1&agent=scout", before: often, open: () => opens(button("Create")), yes: "Add it", sends: "bots schedules add" },
  "Edit of an agent": { from: SETTINGS, open: () => opens(button("Edit agent")), fill: () => write("Name", "Scout two"), yes: "Save", sends: "bots edit" },
  "the model of an agent": { from: SETTINGS, open: () => opens(button(/^Model/)), yes: /^Opus/, sends: "bots edit" },
  "the harness of an agent": { from: SETTINGS, before: () => press(/^Model/), open: () => opens(button(/Switch harness/)), yes: /gemini/i, sends: "bots edit" },
  "the order of the places": { from: "/", open: () => opens(button(/^(More|Arrange)/)), yes: "Reset the order", again: true },
  "a place moved up": { from: "/", open: () => opens(button(/^(More|Arrange)/)), yes: "Move Live up", again: true },
};

/** Every button of the window that is open: Cancel, Close, the one that changes something, and each row. */
const all = () => within(screen.getByTestId(windowsOpen()[0]!)).getAllByRole("button");

beforeEach(async () => {
  jest.useFakeTimers();
  onTheClock();
  prefsStore.reset();
  desk = world();
  const chatOf = (argv: string[]) => desk.chats.find((entry) => argv.includes(entry.id)) ?? desk.chats[0];
  desk.answers.set("chat sessions show", ({ argv }) => ({ session: chatOf(argv), messages: [], items: [] }));
  desk.answers.set("chat sessions rename", ({ argv }) => ({ ...chatOf(argv), title: argv.at(-1) }));
  desk.answers.set("chat sessions delete", ({ argv }) => {
    desk.chats = desk.chats.filter((entry) => entry.id !== argv.at(-1));
    return { id: argv.at(-1), deleted: true };
  });
  desk.answers.set("version", () => ({ version: "0.3.0", engine: "0.3.0", python: "3.12.3" }));
  desk.answers.set("update check", () => ({ current_version: "0.3.0", latest_version: "0.4.0", update_available: true, install_mode: "pip_wheel", release_url: null, published_at: null, notes: "" }));
  const live = livePc();
  pc = pcOf(desk, "desk");
  const { run } = pc;
  pc.run = (argv, options) => (/^(connectors|live)/.test(argv[0]!) ? live.transport.run(argv, options) : run!(argv, options));
  pairedWith(mockPcs, pc, pcOf(world(), "lab"));
});
afterEach(async () => {
  await cleanup();
  Platform.OS = "ios";
  jest.useRealTimers();
  jest.restoreAllMocks();
});

describe.each([["ios", 390], ["ios", 820], ["android", 390]] as const)("on %s, %i points wide", (os, width) => {
  it.each(Object.entries(CHANGES))("HALT-R5 no tap changes anything while the window moves or in the time of a double tap, and the next one does it once: %s", async (_name, change) => {
    Platform.OS = os;
    change.given?.();
    await openApp(change.from, width);
    await settled();
    await change.before?.();
    const moves = windowsOpen().length === 0;
    await change.open();
    expect(windowsOpen()).toHaveLength(1);
    if (os === "android" && moves) {
      await fireEvent(screen.getByTestId(windowsOpen()[0]!), "show");
    }
    const [before, title] = [changes(), within(screen.getByTestId(windowsOpen()[0]!)).getAllByRole("header")[0]!.props.children];
    /** Nothing changed, and the window is the one that was opened. */
    const nothing = () => {
      expect(changes()).toBe(before);
      expect(windowsOpen()).toHaveLength(1);
      expect(within(screen.getByTestId(windowsOpen()[0]!)).getAllByRole("header")[0]!.props.children).toEqual(title);
    };
    await change.fill?.();

    // On its way: at its place there is still another button.
    const way = os === "android" ? 200 : duration.normal;
    if (moves) {
      for (const wait of [0, way - 1]) {
        await pass(wait);
        for (const node of all()) {
          await tap(node);
        }
        nothing();
      }
    }
    // The second tap of a double tap, and one that begins in its time and ends after it.
    const past = moves ? way - 1 : 0;
    for (const at of [330, SECOND_TAP_MS - 10]) {
      await pass(at - (at === 330 ? past : 330));
      await tap(button(change.yes));
      nothing();
    }
    const finger = await fingerOn(button(change.yes));
    await pass(20);
    await finger.up();
    nothing();

    // Now it counts, once; so does a double tap on it.
    for (let more = 0; more < 20 && button(change.yes).props.accessibilityState?.disabled; more += 1) {
      await pass(100);
    }
    const yes = button(change.yes);
    await tap(yes);
    await pass();
    if (!change.again && screen.queryAllByRole("button", { name: change.yes }).includes(yes)) {
      await tap(yes);
    }
    await settled();
    expect(changes() - before).toBe(1);
    if (change.sends) {
      expect(atComputers().at(-1)!.join(" ")).toContain(change.sends);
    }
  });
});
