import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import type { PairCodeResult, RemoteDevice, RemoteStatus } from "../src/design/contract/devices";
import { MainLinkProvider } from "../src/design/primitives";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";
import { Devices } from "../src/pages/Devices";

// Pair a laptop on the main's Devices screen (DIST-03): an operator code from `remote pair --scope operator`, the
// address the laptop opens, the wait for it, and the laptop row once it paired. The laptop types the code on the
// server's sign-in page; the token never reaches this screen.

vi.setConfig({ testTimeout: 30_000 });

const NOW = new Date("2026-12-18T10:00:00Z");
const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });

const RUNNING: RemoteStatus = {
  running: true,
  server: { host: "100.101.102.103", port: 8765, name: "main", url: "http://100.101.102.103:8765", network: "vpn" },
  devices: { active: 1, revoked: 0 },
  pending_codes: 0,
};
const OFF: RemoteStatus = { running: false, server: null, devices: { active: 0, revoked: 0 }, pending_codes: 0 };

const PHONE: RemoteDevice = {
  id: "d_8f9a2b1c3d",
  name: "Alex's phone",
  platform: "ios",
  label: null,
  created: "2026-11-22T04:30:00Z",
  last_seen: "2026-12-18T09:58:10Z",
  last_ip: "100.101.102.104",
  revoked: false,
  revoked_at: null,
  idle_expires: "2027-03-18T09:58:10Z",
};
const LAPTOP = { ...PHONE, id: "d_1234567890", name: "Kim's laptop", platform: "laptop" } as unknown as RemoteDevice;

const code = (fp: string | null): PairCodeResult => ({
  code: "WXYZ-2345",
  link: fp ? "https://100.101.102.103:8765/" : "http://100.101.102.103:8765/",
  app_link: "vtpair://100.101.102.103:8765?name=main",
  host: "100.101.102.103",
  port: 8765,
  scheme: fp ? "https" : "http",
  fp,
  name: "main",
  network: "vpn",
  created: new Date(Date.now()).toISOString(),
  expires: new Date(Date.now() + 300_000).toISOString(),
  ttl_seconds: 300,
  label: null,
  server_running: true,
  replaced: 0,
});

interface Main {
  status: RemoteStatus;
  devices: RemoteDevice[];
  fp: string | null;
  sent: string[][];
}

function install(main: Main): void {
  const answer = (argv: string[]): Envelope => {
    const [, command] = argv;
    if (command === "status") return ok(main.status);
    if (command === "devices") return ok({ items: main.devices });
    if (command === "pair") return ok(code(main.fp));
    return ok({ revoked: [], already_revoked: [] });
  };
  const transport: Transport = {
    async run(argv) {
      main.sent.push(argv.map(String));
      return answer(argv);
    },
    stream: () => ({ cancel() {}, done: Promise.resolve(ok({})) }),
  };
  setTransport(transport);
}

async function pass(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

async function open(main: Main) {
  install(main);
  render(<Devices />);
  await pass(50);
}

const main = (partial: Partial<Main> = {}): Main => ({ status: RUNNING, devices: [PHONE], fp: null, sent: [], ...partial });
const pairs = (state: Main) => state.sent.filter((argv) => argv[1] === "pair");

/** Every text of the laptop card has a Vietnamese entry, or one that keeps it as it is (a scope); data such as the
 * address and the code aside. */
function untranslated(root: HTMLElement): string[] {
  const texts = new Set<string>();
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (/\p{L}/u.test(text) && !node.parentElement?.closest("[translate=no]") && !/^https?:\/\//.test(text)) texts.add(text);
  }
  for (const element of root.querySelectorAll<HTMLElement>("[aria-label]")) texts.add(element.getAttribute("aria-label") ?? "");
  return [...texts].filter((text) => text && !/^Expires in /.test(text) && !/^[A-Z0-9]{4}-[A-Z0-9]{4}$/.test(text) && !/^[0-9a-f]{64}$/.test(text) && !(text in CATALOG) && translate(text, "vi") === text);
}

const pairCard = () => screen.getByRole("heading", { name: "Pair a laptop" }).closest("div[data-tone]") as HTMLElement;

/** Pair a new device, the kind Laptop, then Make a code. */
async function pairLaptop() {
  fireEvent.click(screen.getByRole("button", { name: "Pair a new device" }));
  fireEvent.click(screen.getByRole("radio", { name: /^Laptop, scope/ }));
  fireEvent.click(screen.getByRole("button", { name: "Make a code" }));
  await pass(50);
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(NOW);
});
afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
});

describe("Devices in a laptop's browser", () => {
  it("says that devices are managed at the main, and asks the main nothing it refuses to a remote", async () => {
    const state = main();
    install(state);
    render(
      <MainLinkProvider why={null} remote>
        <Devices />
      </MainLinkProvider>,
    );
    await pass(50);
    expect(screen.getByText("Only at the main's own console.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pair a new device" })).toBeNull();
    expect(state.sent).toEqual([]);
    expect(untranslated(document.body)).toEqual([]);
  });
});

describe("Pair a laptop", () => {
  it("makes an operator code and shows the address and the code, never a token", async () => {
    const state = main();
    await open(state);
    await pairLaptop();
    expect(pairs(state)).toEqual([["remote", "pair", "--ttl", "300", "--scope", "operator"]]);
    const card = pairCard();
    expect(within(card).getByText("http://100.101.102.103:8765/")).toBeInTheDocument();
    expect(within(card).getByText("WXYZ-2345")).toBeInTheDocument();
    expect(within(card).getByText(/^Expires in \d/)).toBeInTheDocument();
    expect(within(card).getByRole("status", { name: "Waiting for the laptop" })).toBeInTheDocument();
    expect(within(card).queryByText(/token/i)).toBeNull();
    expect(untranslated(card)).toEqual([]);
  });

  it("on a TLS server shows the fingerprint, in groups, to compare in the laptop's browser", async () => {
    const fp = "ab".repeat(32);
    await open(main({ fp, status: { ...RUNNING, server: { ...RUNNING.server!, fp } } }));
    await pairLaptop();
    const card = pairCard();
    expect(within(card).getByText(Array(32).fill("AB").join(":"))).toBeInTheDocument();
    expect(within(card).getByText("https://100.101.102.103:8765/")).toBeInTheDocument();
    expect(untranslated(card)).toEqual([]);
  });

  it("reads the device list while the code is shown and says which laptop paired", async () => {
    const state = main();
    await open(state);
    await pairLaptop();
    state.devices = [LAPTOP, PHONE];
    await pass(2_100);
    expect(screen.getByText(/^Paired: Kim's laptop/)).toBeInTheDocument();
    expect(screen.queryByText("WXYZ-2345")).toBeNull();
    const table = screen.getByRole("table", { name: "Paired devices" });
    expect(within(table).getByText("Kim's laptop")).toBeInTheDocument();
  });

  it("an expired laptop code offers a new one", async () => {
    const state = main();
    await open(state);
    await pairLaptop();
    await pass(301_000);
    expect(screen.getByText("This code expired")).toBeInTheDocument();
    fireEvent.click(within(pairCard()).getByRole("button", { name: "Make a new code" }));
    await pass(50);
    expect(pairs(state)).toHaveLength(2);
    expect(screen.getByText("WXYZ-2345")).toBeInTheDocument();
  });

  it("is not offered while remote mode is off", async () => {
    await open(main({ status: OFF, devices: [] }));
    expect(screen.queryByRole("button", { name: "Pair a new device" })).toBeNull();
  });
});
