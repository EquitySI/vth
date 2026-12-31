import { AccessibilityInfo } from "react-native";
import { act, cleanup, fireEvent, screen, within } from "expo-router/testing-library";
import { networkOf as mockNetworkOf, type FakePc } from "../../../connection/__tests__/pcs";
import { ALERTS } from "../../activity/__tests__/pictures";
import { CHIEF, world } from "../../agents/__tests__/world";
import { botInfo, schedule, session } from "../../shared/__tests__/botsPc";
import { account, livePc, snapshot } from "../../trading-shared/__tests__/pc";
import { openApp, pairedWith, pcOf, settle, windowsOpen } from "./wholeApp";

// SWITCH-R3 of src/logic/logic.json over the real router, shell, connection and calls: while the app turns to a computer that
// answers late, or not at all, no place shows anything of the one before under the new name. All that a computer sends here
// carries its mark, and so does nothing that this device knows by itself.

const mockPcs: Record<string, FakePc> = {};
jest.mock("expo/fetch", () => ({ fetch: (url: string, init: object) => mockNetworkOf(mockPcs)(url, init) }));
jest.mock("expo-secure-store");
const mockApp: { open?: (id: string) => Promise<void> } = {};
jest.mock("../../../connection/provider", () => {
  const real = jest.requireActual("../../../connection/provider");
  return {
    ...real,
    useConnection: () => {
      const connection = real.useConnection();
      mockApp.open = connection.open;
      return connection;
    },
  };
});

const OLD = "kestrel";
const NEW = "osprey";
let lab: FakePc;

/** A computer whose every text and number for the screen says whose it is. */
function marked(name: string, mark: string): FakePc {
  const made = world({
    bots: [{ ...CHIEF, name: `Chief ${mark}` }, botInfo("scout", { name: `Scout ${mark}`, description: `Finds ideas ${mark}.` })],
    schedules: [schedule("morning", { bot_id: "scout", name: `Morning note ${mark}`, prompt: `Look at the market ${mark}.` })],
    chats: [session("s_home", { title: `Home ${mark}`, bot_id: "scout", home: true }), session("s_idea", { title: `Ideas ${mark}`, bot_id: "scout" })],
  });
  made.activity = [{ ...ALERTS["needs_sign_in"]!, id: "al_7", title: `A sign-in ${mark}`, message: `Sign in again ${mark}.`, agent_id: null, session: null, read: false } as never];
  made.answers.set("chat sessions show", ({ argv }) => ({
    session: made.chats.find((entry) => argv.includes(entry.id)),
    messages: [{ id: "m_1", session_id: "s_idea", role: "assistant", content: `Momentum ${mark}.`, created_at: "2026-12-26T08:00:00Z", usage: null }],
    items: [],
  }));
  made.answers.set("alerts list", () => ({ unread: 1, worst: "warning", newest: "al_7", total: 1, next: null, items: [{ ...ALERTS["needs_sign_in"]!, id: "al_7", title: `A sign-in ${mark}`, message: `Sign in again ${mark}.`, read: false }] }));
  made.answers.set("version", () => ({ version: `0.3.0-${mark}`, engine: `0.3.0-${mark}`, python: "3.12.3" }));
  made.answers.set("usage summary", () => ({ by: "harness", since: null, until: null, unknown_turns: 0, rows: [{ key: mark, turns: 1, input_tokens: 1, output_tokens: 1, cache_tokens: null, cost_usd: 1, cost_known: true }] }));
  const live = livePc({
    "connectors accounts": { accounts: [account("fake", "main", "SANDBOX", { strategy: { active: `${mark}@2`, pending: null } })] },
    "connectors account": (argv: string[]) => snapshot(argv.at(-1)!, { account_id: `acct-${mark}` }),
  });
  const pc = pcOf(made, name);
  const { run } = pc;
  return { ...pc, run: (argv, options) => (/^(connectors|live)/.test(argv[0]!) ? live.transport.run(argv, options) : run!(argv, options)) };
}

/** Everything a person can see or hear, on the page and on what is mounted under it. */
function said(): string {
  const words: string[] = [];
  const walk = (node: unknown): void => {
    if (typeof node === "string") {
      words.push(node);
    } else if (Array.isArray(node)) {
      node.forEach(walk);
    } else if (node && typeof node === "object") {
      const { props, children } = node as { props: Record<string, unknown>; children: unknown };
      words.push(...["accessibilityLabel", "accessibilityHint", "value", "placeholder"].map((name) => props[name]).filter((text): text is string => typeof text === "string"));
      walk(children);
    }
  };
  walk(screen.toJSON());
  return words.join("\n");
}

/** Every place, and what is open in it; `mine` where it shows something of the computer at all. */
const PLACES: [string, string, boolean][] = [
  ["the Feed", "/", true],
  ["Agents", "/agents", true],
  ["the chats of an agent", "/agents/scout?tab=chats", true],
  ["the settings of an agent", "/agents/scout?tab=settings", true],
  ["the schedules of an agent", "/agents/scout?tab=schedules", true],
  ["Schedules", "/agents/schedules", true],
  ["a schedule", "/agents/schedules?schedule=scout%3Amorning", true],
  ["New schedule", "/agents/schedules?add=1&agent=scout", true],
  ["Chats", "/chat", true],
  ["a chat", "/chat?session=s_idea", true],
  ["a new chat", "/chat?new=1", true],
  ["Live", "/live", true],
  // Both computers have an account with this key: the address keeps it, and all the page says of it is of one of them.
  ["an account", "/live?account=fake%3Amain", true],
  ["Activity", "/activity", true],
  ["an alert", "/activity?alert=al_7", true],
  ["Usage", "/usage", true],
  ["Settings", "/settings", false],
  ["New chats of Settings", "/settings/new-chat", true],
  ["Troubleshooting", "/settings/troubleshooting", false],
  ["About", "/settings/about", true],
];

beforeEach(() => {
  jest.spyOn(AccessibilityInfo, "isReduceMotionEnabled").mockResolvedValue(true);
  lab = marked("lab", NEW);
  pairedWith(mockPcs, marked("desk", OLD), lab);
});
afterEach(async () => {
  await cleanup();
  jest.restoreAllMocks();
});

const host = (name: string) => screen.queryAllByRole("button", { name: new RegExp(`^${name}, `), includeHiddenElements: true });
/** Chooses the lab in the sheet under the title. A page over its list has no such line, and a sheet lies over it: there the
 * app turns by itself, as it does after a pairing. */
async function chooseLab() {
  const line = host("desk").at(-1);
  if (line && windowsOpen().length === 0) {
    await fireEvent.press(line);
    await fireEvent.press(within(screen.getByTestId("bottom-sheet")).getByRole("button", { name: /lab/ }));
  } else {
    await act(async () => void mockApp.open!("d_lab"));
  }
}

function nothingOfDesk() {
  expect(said()).not.toContain(OLD);
  expect(host("desk")).toEqual([]);
  expect(windowsOpen().filter((window) => window === "dialog")).toEqual([]);
}

describe.each([["a phone", 390], ["a tablet in landscape", 1180]] as const)("on %s", (_size, width) => {
  it.each(PLACES)("SWITCH-R3 a computer that answers late: %s shows nothing of the one before under its name", async (_name, address, mine) => {
    await openApp(address, width);
    await settle();
    expect(said().includes(OLD)).toBe(mine);

    let answer = (): void => undefined;
    lab.hold = new Promise((resolve) => (answer = resolve));
    await chooseLab();
    for (let turn = 0; turn < 3; turn += 1) {
      nothingOfDesk();
      await settle();
    }
    lab.hold = null;
    await act(async () => answer());
    await settle();
    nothingOfDesk();
    expect(said().includes(NEW)).toBe(mine);
  });

  it.each(PLACES)("SWITCH-R3 a computer that does not answer: %s says so under its name", async (_name, address) => {
    await openApp(address, width);
    await settle();
    lab.down = true;
    await chooseLab();
    nothingOfDesk();
    await settle();
    nothingOfDesk();
    expect(said()).toMatch(/(Reconnecting to|Cannot reach) lab/);
  });
});
