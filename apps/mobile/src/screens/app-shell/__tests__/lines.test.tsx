import { cleanup, screen } from "expo-router/testing-library";
import { networkOf as mockNetworkOf, type FakePc } from "../../../connection/__tests__/pcs";
import { ALERTS } from "../../activity/__tests__/pictures";
import { world } from "../../agents/__tests__/world";
import { ago, botInfo, schedule, session } from "../../shared/__tests__/botsPc";
import { livePc } from "../../trading-shared/__tests__/pc";
import { openApp, pairedWith, pcOf, settle } from "./wholeApp";

// A view inside a text whose lines are limited, such as a dot with its words, counts as one letter there. When its words take a
// second line, the phone cuts that letter and draws a lone "…" under the dot. So no page of the app has a view there.

const mockPcs: Record<string, FakePc> = {};
jest.mock("expo/fetch", () => ({ fetch: (url: string, init: object) => mockNetworkOf(mockPcs)(url, init) }));
jest.mock("expo-secure-store");

function computer(): FakePc {
  const made = world({
    bots: [botInfo("scout", { name: "Demo researcher" })],
    schedules: [schedule("morning", { bot_id: "scout", name: "Morning check" })],
    chats: [
      session("s_home", { title: "Home", bot_id: "scout", home: true }),
      session("s_ask", { title: "Fees", bot_id: "scout", work: { state: "waiting", activity: null, since: null, needs: { kind: "confirm", command: "data download", at: ago(5) } } }),
    ],
  });
  made.activity = [{ ...ALERTS["needs_sign_in"]!, id: "al_7", agent_id: null, session: null, read: false } as never];
  const live = livePc();
  const pc = pcOf(made, "desk");
  const { run } = pc;
  return { ...pc, run: (argv, options) => (/^(connectors|live)/.test(argv[0]!) ? live.transport.run(argv, options) : run!(argv, options)) };
}

interface Json {
  type: string;
  props: Record<string, unknown>;
  children: (Json | string)[] | null;
}
const inside = (node: Json): Json[] => (node.children ?? []).flatMap((child) => (typeof child === "string" ? [] : [child, ...inside(child)]));
const wordsOf = (node: Json): string => (node.children ?? []).map((child) => (typeof child === "string" ? child : wordsOf(child))).join("");

beforeEach(() => pairedWith(mockPcs, computer()));
afterEach(async () => {
  await cleanup();
  jest.restoreAllMocks();
});

/** Each page with a list, and a text of a row that has a dot or a badge in it. */
const PAGES: [string, string, RegExp | null][] = [
  ["the Feed", "/", /^Trading enabled$/],
  ["Activity", "/activity", /^Warning/],
  ["Schedules", "/agents/schedules", /^Next in/],
  ["a schedule and its runs", "/agents/schedules?schedule=scout%3Amorning", null],
  ["Live", "/live", /^Trading enabled$/],
  ["Agents", "/agents", null],
  ["the chats of an agent", "/agents/scout?tab=chats", /^Waits for you$/],
  ["the settings of an agent", "/agents/scout?tab=settings", null],
  ["the schedules of an agent", "/agents/scout?tab=schedules", null],
  ["the skills of an agent", "/agents/scout?tab=skills", null],
  ["Chats", "/chat", null],
  ["Computers", "/computers", null],
];

it.each(PAGES)("%s has no view inside a text with a limit of lines", async (_name, address, dotted) => {
  await openApp(address, 390);
  await settle();
  if (dotted) {
    expect(screen.getAllByText(dotted).length).toBeGreaterThan(0);
  }
  const root = { type: "", props: {}, children: [screen.toJSON()].flat() } as unknown as Json;
  const limited = inside(root).filter((node) => node.type === "Text" && node.props["numberOfLines"] !== undefined);
  expect(limited.length).toBeGreaterThan(0);
  expect(limited.filter((node) => inside(node).some((child) => child.type !== "Text")).map(wordsOf)).toEqual([]);
});
