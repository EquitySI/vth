import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { I18nProvider } from "../src/lib/i18n";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";
import { Devices } from "../src/pages/Devices";
import { systemRoutes } from "../src/routes/system";
import { codeOf, devicesUi, initialUi, newDeviceIds, polled, withCode, withRevoked } from "../src/screens/devices/devices";
import type { PairCodeResult, RemoteDevice, RemoteStatus } from "../src/design/contract/devices";

// The Devices screen (S-29, Spec 30 section 12.7) on a fake transport and a fake clock: each state of the table of 12.7,
// the code with its countdown and its poll of the device list, Copy link, Revoke and the loading parts.

const NOW = new Date("2026-12-06T10:00:00Z");
const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (message: string, code = "STORE_ERROR"): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const RUNNING: RemoteStatus = {
  running: true,
  server: { host: "100.101.102.103", port: 8765, name: "workstation", url: "http://100.101.102.103:8765", network: "vpn" },
  devices: { active: 1, revoked: 1 },
  pending_codes: 0,
};
const OFF: RemoteStatus = { running: false, server: null, devices: { active: 0, revoked: 0 }, pending_codes: 0 };
const withNetwork = (network: "lan" | "public" | "any"): RemoteStatus => ({
  ...RUNNING,
  server: { ...RUNNING.server!, network, host: network === "lan" ? "192.168.1.20" : "203.0.113.7", url: `http://203.0.113.7:8765` },
});

const ALEX: RemoteDevice = {
  id: "d_8f9a2b1c3d",
  name: "Alex's phone",
  platform: "ios",
  label: null,
  created: "2026-11-22T04:30:00Z",
  last_seen: "2026-12-06T09:58:10Z",
  last_ip: "100.101.102.104",
  revoked: false,
  revoked_at: null,
  idle_expires: "2027-03-06T09:58:10Z",
};
const PIXEL: RemoteDevice = { ...ALEX, id: "d_11aa22bb33", name: "Sam's Pixel", platform: "android", last_ip: "100.101.102.105" };
const OLD: RemoteDevice = {
  ...ALEX,
  id: "d_00ff00ff00",
  name: "Old tablet",
  platform: "android",
  last_seen: "2026-09-01T00:00:00Z",
  revoked: true,
  revoked_at: "2026-12-01T00:00:00Z",
  idle_expires: null,
};

const LINK = "http://100.101.102.103:8765/pair";
const CODE = "ABCD-EFGH";
const pairAnswer = (ttl = 300): PairCodeResult => ({
  code: CODE,
  link: LINK,
  app_link: "vtpair://100.101.102.103:8765?name=workstation",
  host: "100.101.102.103",
  port: 8765,
  scheme: "http",
  fp: null,
  name: "workstation",
  network: "vpn",
  created: new Date(Date.now()).toISOString(),
  expires: new Date(Date.now() + ttl * 1000).toISOString(),
  ttl_seconds: ttl,
  label: null,
  server_running: true,
  replaced: 0,
});

/** The PC as the screen sees it: the commands it was sent, and what `remote devices` lists now. */
interface Pc {
  status: RemoteStatus;
  devices: RemoteDevice[];
  sent: string[][];
  /** Milliseconds each answer takes. */
  delay: number;
  failing: string | null;
  /** Called on every `remote devices`: a phone can pair while the code is shown. */
  onDevices?: (count: number) => void;
  reads: number;
  ttl: number;
  /** Seconds `remote pair` refuses for: too many codes were made. */
  limited?: number;
}

function pc(partial: Partial<Pc> = {}): Pc {
  return { status: RUNNING, devices: [ALEX, OLD], sent: [], delay: 0, failing: null, reads: 0, ttl: 300, ...partial };
}

function install(state: Pc): void {
  const answer = (argv: string[]): Envelope => {
    if (state.failing) return fail(state.failing);
    const [group, command, id] = argv;
    if (group !== "remote") return fail(`unexpected ${argv.join(" ")}`);
    if (command === "status") return ok(state.status);
    if (command === "devices") {
      state.reads += 1;
      state.onDevices?.(state.reads);
      return ok({ items: state.devices });
    }
    if (command === "pair" && state.limited) return fail(`too many pairing codes were made in the last 60 s; try again in ${state.limited} s`, "PAIR_RATE_LIMITED");
    if (command === "pair") return ok(pairAnswer(state.ttl));
    if (command === "rename") {
      state.devices = state.devices.map((device) => (device.id === id ? { ...device, name: argv[4] ?? device.name } : device));
      return ok(state.devices.find((device) => device.id === id));
    }
    if (command === "revoke") return ok({ revoked: [id], already_revoked: [] });
    return fail(`unexpected ${argv.join(" ")}`);
  };
  const transport: Transport = {
    async run(argv) {
      state.sent.push(argv);
      const envelope = answer(argv);
      if (state.delay > 0) await new Promise((done) => setTimeout(done, state.delay));
      return envelope;
    },
    stream: () => ({ cancel() {}, done: Promise.resolve(ok({})) }),
  };
  setTransport(transport);
}

const sentOf = (state: Pc, command: string) => state.sent.filter((argv) => argv[1] === command);

async function pass(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

async function open(state: Pc) {
  install(state);
  render(
    <I18nProvider>
      <I18nBridge>
        <Devices />
      </I18nBridge>
    </I18nProvider>,
  );
  await pass(50);
}

// Every text of the screen has a Vietnamese entry unless it is a quant, trading or platform term (src/i18n/terms.ts) or
// data: read from the page in English, each text looked up in the catalog as the Vietnamese page would look it up.
const NAMED = ["aria-label", "title", "placeholder", "alt", "data-label"];
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  const walker = document.createTreeWalker(root as Node, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (text !== "" && !node.parentElement?.closest("[translate=no], script, style")) found.add(text);
  }
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no]")) continue;
    for (const name of NAMED) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}

function missing(texts: readonly string[]): string[] {
  const exempt = (text: string) => {
    const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
    // A text the catalog keeps as it is (a name in both languages) has an entry.
    return !/\p{L}/u.test(rest) || text === "Tiếng Việt" || text in CATALOG || /^https?:\/\//.test(text);
  };
  return texts.filter((text) => !exempt(text) && translate(text, "vi") === text).sort();
}

const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const copied = vi.fn<(text: string) => Promise<void>>();

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(NOW);
  copied.mockReset();
  copied.mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", { value: { writeText: copied }, configurable: true });
});
afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
});

describe("the address", () => {
  it("serves /devices and sends /pair to /devices", () => {
    const paths = systemRoutes.map((route) => route.path);
    expect(paths).toContain("/devices");
    expect(paths).toContain("/pair");
    const pair = systemRoutes.find((route) => route.path === "/pair");
    expect(pair?.element).toMatchObject({ props: { to: "/devices", replace: true } });
  });
});

describe("loading", () => {
  it("draws the server as a detail and the devices as a table, with their names, then the data", async () => {
    const state = pc({ delay: 500 });
    install(state);
    render(<Devices />);
    expect(screen.getByRole("status", { name: "Loading the server" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the devices" })).toBeInTheDocument();
    await pass(600);
    expect(screen.queryByRole("status", { name: "Loading the devices" })).toBeNull();
    expect(screen.getByRole("table", { name: "Paired devices" })).toBeInTheDocument();
  });

  it("says Still working after 10 s", async () => {
    await open(pc({ delay: 12_000 }));
    await pass(10_100);
    expect(screen.getByText("Still working...")).toBeInTheDocument();
    await pass(2_000);
    expect(screen.getByRole("table", { name: "Paired devices" })).toBeInTheDocument();
  });
});

/** Pair a new device, choose the kind, make the code. */
async function pairA(kind: "Laptop" | "Phone" | "Desktop app") {
  press("Pair a new device");
  fireEvent.click(screen.getByRole("radio", { name: new RegExp(`^${kind}, scope`) }));
  press("Make a code");
  await pass(50);
}

/** A row's menu, then one of its items. */
const pick = (id: string, item: string) => {
  fireEvent.click(screen.getByRole("button", { name: `Actions of ${id}` }));
  fireEvent.click(screen.getByRole("menuitem", { name: item }));
};

describe("the states of Spec 30 section 12.7", () => {
  it("remote mode off: says how to start it and offers no pairing", async () => {
    const state = pc({ status: OFF, devices: [] });
    await open(state);
    expect(screen.getByText("Remote mode is off")).toBeInTheDocument();
    expect(screen.getByText("vth serve --remote --host auto")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pair a new device" })).toBeNull();
    expect(sentOf(state, "pair")).toHaveLength(0);
  });

  it("no device: the server card, No devices paired and Pair a new device", async () => {
    await open(pc({ devices: [] }));
    expect(screen.getByText("Remote server")).toBeInTheDocument();
    expect(screen.getByText("No devices paired")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pair a new device" })).toBeInTheDocument();
  });

  it("full: the server card, the paired devices and the revoked ones apart", async () => {
    await open(pc({ devices: [ALEX, PIXEL, OLD] }));
    expect(screen.getByText("workstation")).toBeInTheDocument();
    expect(screen.getByText("http://100.101.102.103:8765")).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "Paired devices" });
    expect(within(table).getByText("Alex's phone")).toBeInTheDocument();
    expect(within(table).getByText("Sam's Pixel")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Revoked devices" })).getByText("Old tablet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pair a new device" })).toBeInTheDocument();
  });

  it("a failed read shows the CLI's message", async () => {
    await open(pc({ failing: "database is locked" }));
    expect(screen.getByRole("alert")).toHaveTextContent("database is locked");
  });

  it("code shown: the link, the code in large type, the countdown, Copy link and New code", async () => {
    await open(pc());
    await pairA("Phone");
    expect(screen.getByText(LINK)).toBeInTheDocument();
    expect(screen.getByText(CODE)).toBeInTheDocument();
    expect(screen.getByText(/Expires in (4:5\d|5:0[01])/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy link" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New code" })).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Time left for this code" })).toBeInTheDocument();
  });

  it("code expired: says so, keeps the link and offers a new code", async () => {
    await open(pc({ ttl: 5 }));
    await pairA("Phone");
    expect(screen.getByText(CODE)).toBeInTheDocument();
    await pass(6_000);
    expect(screen.getByText("This code expired")).toBeInTheDocument();
    expect(screen.queryByText(CODE)).toBeNull();
    expect(screen.getByText(LINK)).toBeInTheDocument();
    press("Make a new code");
    await pass(50);
    expect(screen.getByText(CODE)).toBeInTheDocument();
  });

  it("just paired: names the phone and its address, and the code is gone", async () => {
    const state = pc();
    state.onDevices = (count) => {
      if (count >= 3) state.devices = [PIXEL, ALEX, OLD];
    };
    await open(state);
    await pairA("Phone");
    expect(screen.getByText(CODE)).toBeInTheDocument();
    await pass(4_100);
    expect(screen.getByText("Paired: Sam's Pixel from 100.101.102.105")).toBeInTheDocument();
    expect(screen.queryByText(CODE)).toBeNull();
    expect(within(screen.getByRole("table", { name: "Paired devices" })).getByText("Just paired")).toBeInTheDocument();
  });

  it.each(["public", "any"] as const)("a %s address shows the red not-encrypted line", async (network) => {
    await open(pc({ status: withNetwork(network) }));
    await pairA("Phone");
    expect(screen.getAllByText("This address is not encrypted").length).toBeGreaterThan(0);
  });

  it("a VPN address shows no such line", async () => {
    await open(pc());
    await pairA("Phone");
    expect(screen.queryByText("This address is not encrypted")).toBeNull();
  });
});

describe("Pair a new device", () => {
  it("a phone: sends remote pair --ttl 300 and polls remote devices every 2 s while the code is shown", async () => {
    const state = pc();
    await open(state);
    await pairA("Phone");
    expect(sentOf(state, "pair")).toEqual([["remote", "pair", "--ttl", "300"]]);
    const before = sentOf(state, "devices").length;
    await pass(4_100);
    expect(sentOf(state, "devices").length - before).toBe(2);
  });

  it.each(["Laptop", "Desktop app"] as const)("a %s: sends remote pair --scope operator", async (kind) => {
    const state = pc();
    await open(state);
    await pairA(kind);
    expect(sentOf(state, "pair")).toEqual([["remote", "pair", "--ttl", "300", "--scope", "operator"]]);
    expect(screen.getByText(CODE)).toBeInTheDocument();
    expect(screen.getAllByText("operator").length).toBeGreaterThan(0);
  });

  it("New code sends another remote pair", async () => {
    const state = pc();
    await open(state);
    await pairA("Phone");
    press("New code");
    await pass(50);
    expect(sentOf(state, "pair")).toHaveLength(2);
  });

  it("a failed remote pair says what happened and leaves the list", async () => {
    const state = pc();
    await open(state);
    state.failing = "no remote server is running";
    await pairA("Phone");
    expect(screen.getByText("That did not work")).toBeInTheDocument();
    expect(screen.getByText("no remote server is running")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Paired devices" })).toBeInTheDocument();
  });

  it("Copy link writes the link and never the code", async () => {
    await open(pc());
    await pairA("Phone");
    press("Copy link");
    await pass(10);
    expect(copied).toHaveBeenCalledExactlyOnceWith(LINK);
    expect(screen.getByRole("button", { name: "Link copied" })).toBeInTheDocument();
  });
});

describe("Revoke", () => {
  it("asks first, sends one remote revoke and marks the row", async () => {
    const state = pc({ devices: [ALEX, PIXEL, OLD] });
    await open(state);
    pick(PIXEL.id, "Revoke");
    const dialog = screen.getByRole("dialog", { name: "Revoke Sam's Pixel?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Revoke device" }));
    await pass(50);
    expect(sentOf(state, "revoke")).toEqual([["remote", "revoke", PIXEL.id]]);
    expect(within(screen.getByRole("table", { name: "Revoked devices" })).getByText("Sam's Pixel")).toBeInTheDocument();
  });

  it("renames a device with remote rename and lists it under its new name", async () => {
    const state = pc({ devices: [ALEX, OLD] });
    await open(state);
    pick(ALEX.id, "Rename");
    fireEvent.change(screen.getByLabelText("Device name", { exact: false }), { target: { value: "Alex work phone" } });
    press("Save name");
    await pass(50);
    expect(sentOf(state, "rename")).toEqual([["remote", "rename", ALEX.id, "--name", "Alex work phone"]]);
    expect(screen.getAllByText("Alex work phone").length).toBeGreaterThan(0);
    expect(screen.queryByText(ALEX.name)).toBeNull();
  });

  it("a revoked device that dialed in again says when it was refused and what it was told", async () => {
    const refused: RemoteDevice = { ...OLD, refused_at: "2026-12-06T09:55:00Z" };
    await open(pc({ devices: [ALEX, refused] }));
    expect(screen.getByText("Refused 5 min ago")).toBeInTheDocument();
    fireEvent.doubleClick(screen.getByRole("row", { name: new RegExp(refused.name) }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText("Old tablet dialed in 5 min ago and was refused")).toBeInTheDocument();
    expect(within(dialog).getByText(/This device was revoked on .+\. Pair it again with a new code\. Nothing it sends is taken\./)).toBeInTheDocument();
  });

  it("too many codes made: the main's wait is shown and counts down", async () => {
    await open(pc({ limited: 42 }));
    press("Pair a new device");
    fireEvent.click(screen.getByRole("radio", { name: /^Phone, scope/ }));
    press("Make a code");
    await pass(50);
    expect(screen.getByText(/^Too many tries: wait 4[23] s$/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Make a code" })).toBeDisabled();
    await pass(2_000);
    expect(screen.getByText(/^Too many tries: wait 4[01] s$/)).toBeInTheDocument();
  });
});

describe("what the reducers do", () => {
  const data = { server: { running: true, name: "w", url: "http://x:1", network: "vpn" as const, fp: null }, code: null, devices: [ALEX], just_paired: null };

  it("a new phone while a code is shown ends the code", () => {
    const withCodeShown = withCode(data, codeOf(pairAnswer(), NOW));
    const next = polled(withCodeShown, [PIXEL, ALEX]);
    expect(next.code).toBeNull();
    expect(next.just_paired).toEqual({ id: PIXEL.id, name: PIXEL.name, last_ip: PIXEL.last_ip });
    expect(newDeviceIds([ALEX], [PIXEL, ALEX])).toEqual([PIXEL.id]);
  });

  it("a poll that finds nothing new changes only the list", () => {
    const shown = withCode(data, codeOf(pairAnswer(), NOW));
    expect(polled(shown, [ALEX]).code).not.toBeNull();
  });

  it("a revoke marks the row and forgets who just paired", () => {
    const next = withRevoked({ ...data, just_paired: { id: ALEX.id, name: ALEX.name, last_ip: ALEX.last_ip } }, ALEX.id, "2026-12-06T10:00:00Z");
    expect(next.devices[0]).toMatchObject({ revoked: true, idle_expires: null });
    expect(next.just_paired).toBeNull();
  });

  it("the question and the busy mark are one at a time", () => {
    let ui = devicesUi(initialUi(), { type: "ask-revoke", id: ALEX.id });
    expect(ui.dialog).toEqual({ kind: "revoke", id: ALEX.id });
    ui = devicesUi(ui, { type: "busy", what: "revoke" });
    ui = devicesUi(ui, { type: "failed", message: "no" });
    expect(ui).toMatchObject({ dialog: null, busy: null, problem: "no" });
  });
});

describe("no event is sent but the four commands", () => {
  it("reads status and devices, and nothing else, until a button is pressed", async () => {
    const state = pc();
    await open(state);
    const commands = state.sent.map((argv: string[]) => argv.join(" ")).sort();
    expect(commands).toEqual(["remote devices", "remote status"]);
  });
});

describe("Vietnamese", () => {
  it("has an entry for every text of every state", async () => {
    const found = new Set<string>();
    const note = () => textsOf(document.body).forEach((text) => found.add(text));
    // Off, empty and loading.
    install(pc({ status: OFF, devices: [], delay: 200 }));
    render(<Devices />);
    note();
    await pass(300);
    note();
    cleanup();
    await open(pc({ devices: [] }));
    note();
    cleanup();
    // Full with a public address, a code, a revoke question, an expired code and a failure.
    const state = pc({ status: withNetwork("public"), devices: [ALEX, { ...PIXEL, last_seen: "2026-09-10T00:00:00Z", idle_expires: "2026-12-09T00:00:00Z" }, OLD], ttl: 5 });
    await open(state);
    note();
    pick(ALEX.id, "Revoke");
    note();
    press("Keep it");
    press("Pair a new device");
    note();
    fireEvent.click(screen.getByRole("radio", { name: /^Phone, scope/ }));
    press("Make a code");
    await pass(50);
    press("Copy link");
    await pass(10);
    note();
    await pass(6_000);
    note();
    state.failing = "no remote server is running";
    press("Make a new code");
    await pass(50);
    note();
    cleanup();
    const refused: RemoteDevice = { ...OLD, refused_at: "2026-12-06T09:55:00Z" };
    await open(pc({ devices: [ALEX, refused], limited: 42 }));
    note();
    pick(ALEX.id, "Rename");
    note();
    press("Cancel");
    fireEvent.doubleClick(screen.getByRole("row", { name: new RegExp(refused.name) }));
    note();
    cleanup();
    await open(pc({ limited: 42 }));
    press("Pair a new device");
    fireEvent.click(screen.getByRole("radio", { name: /^Phone, scope/ }));
    press("Make a code");
    await pass(50);
    note();
    cleanup();
    install(pc({ failing: "database is locked" }));
    render(<Devices />);
    await pass(50);
    note();
    expect(missing([...found].filter((text) => !/^(Alex's phone|Sam's Pixel|Old tablet|workstation|database is locked|no remote server is running)/.test(text)))).toEqual([]);
  });
});
