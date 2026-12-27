import type { ComponentType, ReactNode } from "react";
import { act, cleanup, fireEvent, renderRouter, screen } from "expo-router/testing-library";
import * as Linking from "expo-linking";
import RootLayout from "../../../../app/_layout";
import TabsLayout from "../../../../app/(tabs)/_layout";
import ActivityRoute from "../../../../app/(tabs)/activity";
import AgentRoute from "../../../../app/(tabs)/agents/[id]";
import AgentsRoute from "../../../../app/(tabs)/agents/index";
import SchedulesRoute from "../../../../app/(tabs)/agents/schedules";
import LiveRoute from "../../../../app/(tabs)/live";
import PairRoute from "../../../../app/pair";
import { onlyReads } from "../../../api/reads";
import type { Envelope } from "../../../api/transport";
import { useConnection, type ConnectionContextValue } from "../../../connection/provider";
import { pairingWith, secureItems } from "../../../connection/__tests__/pcs";
import { LIST_KEY, entryKey } from "../../../connection/store";
import { CHIEF, template, world, type World } from "../../agents/__tests__/world";
import { ALERTS } from "../../activity/__tests__/pictures";
import { livePc } from "../../trading-shared/__tests__/pc";
import { setWidth } from "../../app-shell/__tests__/width";
import { botInfo } from "./botsPc";

// Two paired computers over the real router, shell, connection, store and HTTP calls, each with an agent, a schedule, an alert
// and an account of the same key. Every request of these pages that changes something goes to the computer the page was
// opened on, also when the person turns to the other one meanwhile; and what the first one answers late is not drawn.

interface Computer {
  world: World;
  /** Its accounts. */
  live: ReturnType<typeof livePc>;
  /** Every command that reached it. */
  sent: string[][];
  /** What it holds back until a test lets it go: its greeting, its reads or its changes. */
  holds: (kind: "me" | "read" | "change") => boolean;
  letGo: () => void;
  /** It says no to every change. */
  refuses: boolean;
}

function computer(world: World): Computer {
  const waiting: (() => void)[] = [];
  const pc: Computer & { waiting: typeof waiting } = {
    world,
    live: livePc(),
    sent: [],
    holds: () => false,
    letGo: () => {
      pc.holds = () => false;
      waiting.splice(0).forEach((go) => go());
    },
    refuses: false,
    waiting,
  };
  return pc;
}

const mockComputers: Record<string, Computer> = {};
const NO: Envelope = { ok: false, schema: "vt.error.v1", error: { code: "BOT_INVALID", message: "The first computer said no." } };

async function mockAnswer(url: string, init: { body?: string; signal?: AbortSignal }) {
  const [, address = "", path = ""] = /^https?:\/\/([^/]+)(.*)$/.exec(url) ?? [];
  const pc = mockComputers[address]!;
  const body = JSON.parse(init.body ?? "{}") as { argv?: string[]; stdin?: string; request_id?: string };
  const { argv } = body;
  const kind = argv === undefined ? "me" : onlyReads(argv) ? "read" : "change";
  if (argv) {
    pc.sent.push(argv);
  }
  if (pc.holds(kind)) {
    const { waiting } = pc as unknown as { waiting: (() => void)[] };
    await new Promise<void>((resolve, reject) => {
      waiting.push(resolve);
      init.signal?.addEventListener("abort", () => reject(new Error("Aborted")));
    });
  }
  const json = (data: unknown) => ({ ok: true, status: 200, headers: { get: () => null }, json: async () => data });
  if (argv === undefined) {
    return json({ device_id: "d", name: "Phone", platform: "ios", scope: "mobile", created: "", last_seen: "", server: { name: address === DESK ? "desk" : "lab", version: "0.3.0", home_label: "trading" } });
  }
  const own = /^(connectors|live)/.test(argv[0]!) ? pc.live.transport : pc.world.transport;
  const envelope = kind === "change" && pc.refuses ? NO : path.endsWith("/stream") ? { ok: true, schema: "", data: {} } : await own.run(argv, { requestId: body.request_id, stdin: body.stdin });
  if (!path.endsWith("/stream")) {
    return json(envelope);
  }
  const lines = [{ event: "start", call_id: "c_1" }, { event: "end", ...envelope }].map((line) => new TextEncoder().encode(`${JSON.stringify(line)}\n`));
  return { ...json({}), body: { getReader: () => ({ read: async () => ({ done: lines.length === 0, value: lines.shift() }), releaseLock: () => undefined, cancel: async () => undefined }) } };
}
jest.mock("expo/fetch", () => ({ fetch: (url: string, init: object) => mockAnswer(url, init) }));
jest.mock("expo-secure-store");

const DESK = "10.0.0.1:8765";
const LAB = "10.0.0.2:8765";
let desk: Computer;
let lab: Computer;

const connection: { now: ConnectionContextValue | null } = { now: null };
const seen = (Route: ComponentType) =>
  function Page(): ReactNode {
    connection.now = useConnection();
    return <Route />;
  };
const PAGES: Record<string, ComponentType> = {
  "(tabs)/index": () => null,
  "(tabs)/agents/index": AgentsRoute,
  "(tabs)/agents/[id]": AgentRoute,
  "(tabs)/agents/schedules": SchedulesRoute,
  "(tabs)/activity": ActivityRoute,
  "(tabs)/live": LiveRoute,
};

const wait = (ms = 50) => act(async () => jest.advanceTimersByTimeAsync(ms));
/** What a page asks for one after the other has come. */
async function settled() {
  for (let turn = 0; turn < 4; turn += 1) {
    await wait(500);
  }
}
const button = (name: string | RegExp) => screen.getAllByRole("button", { name }).at(-1)!;
/** A press does not wait for what it started: the answer may be held back. */
async function press(name: string | RegExp) {
  const { onClick } = button(name).props;
  await act(async () => void onClick());
  await wait();
}
const type = async (label: string, words: string) => fireEvent.changeText(screen.getByLabelText(label), words);
async function flip(name: string) {
  await fireEvent.press(screen.getByRole("switch", { name }));
  await wait();
}
const changes = (pc: Computer) => pc.sent.filter((argv) => !onlyReads(argv)).map((argv) => argv.join(" "));
/** Every text on the screen. */
const drawn = () => screen.getAllByText(/./).map((node) => [node.props.children].flat(9).filter((part) => typeof part === "string" || typeof part === "number").join(""));

async function start(address: string) {
  const pages = Object.fromEntries(Object.entries(PAGES).map(([file, Route]) => [file, seen(Route)]));
  const view = await renderRouter({ _layout: RootLayout, pair: PairRoute, "(tabs)/_layout": TabsLayout, ...pages } as never, { initialUrl: address });
  await wait(200);
  return view;
}
const turnToLab = () => act(async () => void connection.now!.open("d_lab"));

beforeEach(() => {
  jest.useFakeTimers();
  setWidth(390);
  const make = (name: string) => {
    const made = world({ bots: [{ ...CHIEF, name: `Chief of the ${name}` }, botInfo("scout", { name: "Scout", description: `The agent of the ${name}.` })] });
    made.activity = [{ ...ALERTS["needs_sign_in"]!, id: `al_${name === "desk" ? 7 : 8}`, title: `A sign-in on the ${name}`, agent_id: null, session: null, read: false } as never];
    return made;
  };
  desk = computer(make("desk"));
  lab = computer(make("lab"));
  Object.assign(mockComputers, { [DESK]: desk, [LAB]: lab });
  jest.spyOn(Linking, "getInitialURL").mockResolvedValue(null);
  const pairings = [pairingWith("desk", "10.0.0.1", "desk-token"), pairingWith("lab", "10.0.0.2", "lab-token")];
  const computers = pairings.map((one, slot) => ({
    id: one.deviceId, slot, device: one.deviceId, scheme: one.scheme, host: one.host, port: one.port, fp: null,
    serverName: one.serverName, serverVersion: one.serverVersion, name: null, pairedAt: one.pairedAt, revokedAt: null,
  }));
  secureItems({
    [LIST_KEY]: JSON.stringify({ v: 1, computers, current: "d_desk", adding: [], dropping: [] }),
    ...Object.fromEntries(pairings.map((one, slot) => [entryKey(slot), JSON.stringify(one)])),
  });
});
afterEach(async () => {
  await cleanup();
  jest.useRealTimers();
  jest.restoreAllMocks();
});

interface Change {
  address: string;
  /** What is different on both computers. */
  given?: (world: World) => void;
  /** From the open page to the press that sends it. */
  ask: () => Promise<void>;
  sends: string;
}

const KEY = "fake:main";
const SETTINGS = "/agents/scout?tab=settings";
const CHANGES: Record<string, Change> = {
  "New agent": {
    address: "/agents?new=1",
    ask: async () => {
      await press(/^Blank agent/);
      await type("Name", "Macro reader");
      await press("Create");
    },
    sends: "bots create --name Macro reader",
  },
  "Build your team": {
    address: "/agents",
    given: (pc) => {
      pc.bots = [CHIEF];
      pc.templates = [template("quant-researcher"), template("backtester")];
    },
    ask: async () => {
      await press("Hire the whole team");
      await press("Hire 2 agents");
    },
    sends: "bots create --template quant-researcher",
  },
  Active: { address: SETTINGS, ask: () => flip("Active"), sends: "bots disable -- scout" },
  "Edit agent": {
    address: SETTINGS,
    ask: async () => {
      await press("Edit agent");
      await type("Name", "Scout two");
      await press("Save");
    },
    sends: "bots edit --name Scout two -- scout",
  },
  Model: {
    address: SETTINGS,
    ask: async () => {
      await press(/^Model/);
      await press(/^Opus/);
    },
    sends: "bots edit --harness claude --model opus --clear-reasoning -- scout",
  },
  Delete: {
    address: SETTINGS,
    ask: async () => {
      await press(/^Delete/);
      await press("Delete");
    },
    sends: "bots delete -- scout",
  },
  "a skill": { address: "/agents/scout?tab=skills", ask: () => flip("platform-help"), sends: "bots skills disable -- scout platform-help" },
  Soul: {
    address: "/agents/scout?tab=soul",
    ask: async () => {
      await type("Who it is and how it speaks", "Short words.");
      await press("Save");
    },
    sends: "bots soul set --if-match",
  },
  "Renew Home": {
    address: "/agents/scout?tab=chats",
    ask: async () => {
      await press("Agent actions");
      await fireEvent.press(screen.getByRole("menuitem", { name: /^Renew Home/ }));
      await press("Renew Home");
    },
    sends: "chat sessions renew --bot scout --if-home s_home",
  },
  "Run now of an agent": { address: "/agents/scout?tab=schedules", ask: () => press(/^Run now/), sends: "bots schedules run --ndjson -- scout weekly" },
  "New schedule": {
    address: "/agents/schedules?add=1&agent=scout",
    ask: async () => {
      await type("Name", "Market look");
      await type("Task", "Look at the market.");
      await fireEvent.press(screen.getByRole("radio", { name: "Every" }));
      await type("Every", "5");
      await wait(500);
      await press("Create");
      await press("Add it");
    },
    sends: "bots schedules add --name Market look --every 5m -- scout -",
  },
  "the switch of a schedule": { address: "/agents/schedules", ask: () => flip("Morning note is on"), sends: "bots schedules pause -- scout morning" },
  "Resume all": {
    address: "/agents/schedules",
    given: (pc) => {
      pc.scheduler = { enabled: false, running: true };
    },
    ask: async () => {
      await press("Resume all");
      await press("Resume all");
    },
    sends: "bots schedules resume --all",
  },
  "Run now of a schedule": {
    address: "/agents/schedules?schedule=scout%3Amorning",
    ask: async () => {
      await press(/^Run now/);
      await press("Run");
    },
    sends: "bots schedules run --ndjson -- scout morning",
  },
  "Mark all read": { address: "/activity", ask: () => press("Mark all read"), sends: "activity read --through --" },
  "an item that opens": { address: "/activity", ask: () => press(/^Unread A sign-in/), sends: "activity read -- al_" },
  "Halt in the list": {
    address: "/live",
    ask: async () => {
      await press(`Halt ${KEY}`);
      await press(`Halt ${KEY}`);
    },
    sends: "connectors halt",
  },
  "Halt of an account": {
    address: `/live?account=${encodeURIComponent(KEY)}`,
    ask: async () => {
      await press(`Halt account ${KEY}`);
      await press(`Halt ${KEY}`);
    },
    sends: "connectors halt",
  },
};

describe.each(Object.entries(CHANGES))("%s", (_name, { address, given, ask, sends }) => {
  beforeEach(() => {
    given?.(desk.world);
    given?.(lab.world);
  });

  it.each([
    ["answers late", false],
    ["says no late", true],
  ])("PHA-R5 asked while the app turns to another computer: it goes to the first one, which %s, and nothing of that is drawn", async (_how, refuses) => {
    const view = await start(address);
    lab.holds = (kind) => kind === "me";
    await turnToLab();
    desk.holds = (kind) => kind === "change";
    desk.refuses = refuses;
    await ask();
    expect(connection.now!.pairing?.serverName).toBe("desk");
    expect(changes(desk)).toEqual([expect.stringContaining(sends)]);

    lab.letGo();
    await settled();
    expect(connection.now!.pairing?.serverName).toBe("lab");
    const [page, path] = [drawn(), view.getPathname()];
    desk.letGo();
    await wait(1_000);
    if (refuses && sends === "connectors halt") {
      // HALT-R4: the one thing that is said of it, and it stays until the person has read it.
      expect(screen.getByText(`${KEY} on desk was not halted`)).toBeTruthy();
      await press("Dismiss");
    }
    expect(drawn()).toEqual(page);
    expect(view.getPathname()).toBe(path);
    expect(changes(desk)).toHaveLength(1);
    expect(changes(lab)).toEqual([]);
  });

  it("PHA-R5 asked after the switch: it goes to the other one alone", async () => {
    await start(address);
    await turnToLab();
    await wait(500);
    await ask();
    expect(changes(lab)[0]).toContain(sends);
    expect(changes(desk)).toEqual([]);
  });
});

it.each([
  ["/agents", "Chief of the desk"],
  ["/agents/scout?tab=settings", "The agent of the desk."],
  ["/activity", "A sign-in on the desk"],
])("PHA-R5 %s: what the first computer answers to a read after the switch is not drawn", async (address, words) => {
  desk.holds = (kind) => kind === "read";
  await start(address);
  await turnToLab();
  await wait(500);
  const page = drawn();
  expect(page.join("\n")).toContain(words.replace("desk", "lab"));
  desk.letGo();
  await wait(1_000);
  expect(drawn()).toEqual(page);
  expect(screen.queryByText(words, { includeHiddenElements: true })).toBeNull();
});
