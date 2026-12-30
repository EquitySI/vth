import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { accountDetailApi } from "../src/api/connectors";
import { type CliEvent, type Envelope, type Transport, setTransport } from "../src/api/transport";
import { UpdatingMark } from "../src/design/primitives";
import { translate } from "../src/i18n/translate";
import { AccountDetail } from "../src/screens/account-detail/AccountDetail";
import { NowProvider } from "../src/screens/shared/clock";
import { createSwitchClient } from "../src/screens/switch-version/client";

// The account page follows the account (Spec 16 section 18.19): a round of quiet reads every 60 seconds, the parts that
// `connectors watch` names at once, one round at a time, and nothing while the page is hidden or the account needs a
// sign-in. A fake PC answers the commands on a test clock; every figure is made up and nothing reaches a venue.

const KEY = "fake:main";
const ROUND = 60_000;
const GAP = 2_000;

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string, details: Record<string, unknown> = {}): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message, details } });

interface Watch {
  emit: (event: CliEvent) => void;
  /** The command ends with this document. */
  end: (envelope: Envelope) => void;
  /** The connection to the server breaks. */
  lose: () => void;
  cancels: number;
}

interface Pc {
  calls: { at: number; words: string }[];
  account: Record<string, unknown>;
  equity: string;
  orders: unknown[];
  fills: ReturnType<typeof fill>[];
  /** What `live drift` answers, when it is not the usual report. */
  drift?: Envelope | undefined;
  /** Commands that fail, by their first two words. */
  broken: Set<string>;
  /** Held before the answer of a command, by its first two words. */
  hold: Record<string, () => Promise<void>>;
  watches: Watch[];
  /** What each `connectors watch` does as it starts. */
  onWatch: (watch: Watch) => void;
}

const fill = (n: number, over: Record<string, unknown> = {}) => ({
  fill_id: `f_${n}`, client_order_id: `c-${n}`, symbol: "BTCUSDT", side: "BUY", qty: "0.001", price: `${97_000 + n}.00`, fee: "0.01", fee_currency: "USDT",
  at: new Date(Date.UTC(2026, 11, 30, 8, 0, 0) + n * 1000).toISOString(), ...over,
});
const order = (id: string) => ({ client_order_id: id, venue_order_id: null, symbol: "ETHUSDT", side: "BUY", type: "LIMIT", qty: "0.05", filled_qty: "0", limit_price: "3100.00", status: "NEW", updated_at: "2026-12-30T09:00:00Z" });

let pc: Pc;
const words = (argv: string[]) => argv.slice(0, 2).join(" ");
const count = (command: string, since = 0) => pc.calls.slice(since).filter((call) => call.words === command).length;

const transport: Transport = {
  async run(argv) {
    const name = words(argv);
    pc.calls.push({ at: Date.now(), words: name });
    // What the PC holds when it is asked: an answer that comes late is an old one.
    const answer = answerOf(argv);
    await pc.hold[name]?.();
    return pc.broken.has(name) ? fail("NETWORK", `${name} did not answer`) : answer;
  },
  stream(argv, onEvent) {
    pc.calls.push({ at: Date.now(), words: words(argv) });
    let settle: (envelope: Envelope) => void = () => undefined;
    let reject: (error: Error) => void = () => undefined;
    const done = new Promise<Envelope>((resolve, refuse) => {
      settle = resolve;
      reject = refuse;
    });
    const watch: Watch = { emit: onEvent, end: settle, lose: () => reject(new Error("the command ended without a result")), cancels: 0 };
    pc.watches.push(watch);
    pc.onWatch(watch);
    return { done, cancel: () => void (watch.cancels += 1) };
  },
};

function answerOf(argv: string[]): Envelope {
  switch (words(argv)) {
    case "connectors list":
      return ok({ connectors: [{ id: "fake", name: "Fake venue", version: "1", description: "", fields: [], auth_steps: [], capabilities: { environments: ["SANDBOX"], order_types: ["MARKET", "LIMIT"] } }], venues: [] });
    case "connectors accounts":
      return ok({ accounts: [pc.account] });
    case "connectors account":
      return ok({ key: KEY, currency: "USDT", cash: "100.00", equity: pc.equity, buying_power: "100.00", at: "2026-12-30T10:00:00Z", positions: [] });
    case "connectors orders":
      return ok({ open_orders: pc.orders });
    case "connectors fills":
      return ok({ fills: pc.fills });
    case "connectors doctor":
      return ok({ checks: [{ name: "auth", ok: true, detail: "session valid", fix: "" }] });
    case "connectors halt":
      pc.account = { ...pc.account, halted: true };
      return ok({ action: "halt", key: KEY, account: pc.account });
    case "live drift":
      return pc.drift ?? ok({ audit_found: true, alert: { state: "ok" }, summary: { orders: 4, sent: 4, arrival_slippage_bps: { weighted_bps: 3.2 } }, fills: { fill_rate: 1 } });
    case "strategies history":
    case "strategies list":
      return ok({ items: [] });
    default:
      return fail("UNEXPECTED", argv.join(" "));
  }
}

const SIGNED_IN = { present: true, expires_at: null };
const SIGNED_OUT = { present: false, expires_at: null };
const accountOf = (over: Record<string, unknown> = {}) => ({
  key: KEY, connector: "fake", account: "main", environment: "SANDBOX", version: 1, fields: [], session: SIGNED_IN, pending: null, authenticated_at: "2026-12-30T08:00:00Z",
  live_enabled: false, max_order_value: "50", max_orders_per_day: 20, max_notional_per_day: "500", caps_currency: "USDT", created_at: "2026-12-30T08:00:00Z",
  updated_at: "2026-12-30T08:00:00Z", halted: false, strategy: null, ...over,
});

/** Lets the clock run, and React with it. */
const run = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

function show(visibility: "visible" | "hidden") {
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visibility });
  act(() => void document.dispatchEvent(new Event("visibilitychange")));
}

async function open(partial: Partial<Pc> = {}) {
  pc = { calls: [], account: accountOf(), equity: "1000.00", orders: [order("o-1")], fills: [fill(1)], broken: new Set(), hold: {}, watches: [], onWatch: () => undefined, ...partial };
  const strategies = createSwitchClient();
  const page = render(
    <NowProvider now={new Date()}>
      <UpdatingMark />
      <AccountDetail api={accountDetailApi} accountKey={KEY} now={() => new Date().toISOString()} strategies={strategies} onAssign={() => undefined} />
    </NowProvider>,
  );
  await run(10);
  return page;
}

/** The parts read since `since`, the venue's and the PC's, each once. */
const READS = ["connectors accounts", "connectors account", "connectors orders", "connectors fills", "live drift"];
const readsSince = (since: number) => READS.map((command) => count(command, since));
const changed = (...parts: string[]) => act(() => pc.watches.at(-1)?.emit({ event: "changed", parts }));
const gate = () => {
  let release: () => void = () => undefined;
  const held = new Promise<void>((resolve) => (release = resolve));
  return { hold: () => held, release };
};
const timeLine = () => screen.getByText(/^(Updated \d|Could not update\.)/);

beforeEach(() => {
  vi.useFakeTimers({ now: new Date("2026-12-30T10:00:05.000Z") });
  setTransport(transport);
  show("visible");
});
afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
  Reflect.deleteProperty(document, "visibilityState");
});

describe("the timed reads", () => {
  it("reads the account, its money, orders, fills and drift again after 60 seconds, and shows what changed", async () => {
    await open();
    expect(screen.getByText("1,000.00 USDT")).toBeInTheDocument();
    expect(screen.getByText("Updated 10:00:05 UTC")).toBeInTheDocument();
    const before = pc.calls.length;
    pc.equity = "1200.00";
    pc.orders = [];
    pc.fills = [fill(2, { symbol: "ETHUSDT", side: "SELL" }), fill(1)];
    pc.account = accountOf({ max_order_value: "75" });
    await run(ROUND - 100);
    expect(count("connectors account", before)).toBe(0);
    await run(200);
    expect(count("connectors account", before)).toBe(1);
    expect(count("connectors orders", before)).toBe(1);
    expect(count("connectors fills", before)).toBe(1);
    expect(count("live drift", before)).toBe(1);
    // The health check is not part of a round: it asks the venue more than a read does.
    expect(count("connectors doctor", before)).toBe(0);
    expect(screen.getByText("1,200.00 USDT")).toBeInTheDocument();
    expect(screen.getByText(/75 USDT/)).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Open orders" })).not.toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Fills" })).getByText("ETHUSDT")).toBeInTheDocument();
    expect(screen.getByText("Updated 10:01:05 UTC")).toBeInTheDocument();
    await run(ROUND);
    expect(count("connectors account", before)).toBe(2);
  });

  it("keeps the old values until the new ones are in, and says nothing about it", async () => {
    await open();
    const held = gate();
    pc.hold = { "connectors account": held.hold };
    pc.equity = "1200.00";
    await run(ROUND + 1_000);
    expect(screen.getByText("1,000.00 USDT")).toBeInTheDocument();
    expect(screen.queryByText(/^Updating/)).not.toBeInTheDocument();
    expect(screen.queryByRole("status", { name: /^Loading/ })).not.toBeInTheDocument();
    pc.hold = {};
    await act(async () => held.release());
    expect(screen.getByText("1,200.00 USDT")).toBeInTheDocument();
  });

  it("does not read a round out: the time is no live region", async () => {
    await open();
    expect(timeLine().closest("[role=status], [role=alert], [aria-live]")).toBeNull();
    const spoken = screen.getAllByRole("status").map((region) => region.textContent);
    await run(2 * ROUND);
    expect(screen.getAllByRole("status").map((region) => region.textContent)).toEqual(spoken);
  });
});

describe("the stream", () => {
  it("runs one `connectors watch` for the account on the page, and reads at once the parts an event names", async () => {
    await open();
    expect(pc.watches).toHaveLength(1);
    await run(5_000);
    let before = pc.calls.length;
    changed("orders");
    await run(10);
    expect(readsSince(before)).toEqual([0, 0, 1, 1, 1]);
    await run(GAP);
    before = pc.calls.length;
    changed("account");
    await run(10);
    expect(readsSince(before)).toEqual([1, 1, 0, 0, 0]);
    expect(pc.watches).toHaveLength(1);
  });

  it("takes no value from an event, and reads nothing for a state or a part it does not know", async () => {
    await open();
    await run(5_000);
    const before = pc.calls.length;
    act(() => pc.watches[0]?.emit({ event: "state", state: "live" }));
    act(() => pc.watches[0]?.emit({ event: "state", state: "waiting", retry_in: 4 }));
    act(() => pc.watches[0]?.emit({ event: "changed", parts: ["quotes"] }));
    act(() => pc.watches[0]?.emit({ event: "changed" }));
    await run(10);
    expect(readsSince(before)).toEqual([0, 0, 0, 0, 0]);
    act(() => pc.watches[0]?.emit({ event: "changed", parts: ["account"], equity: "7777.00" }));
    await run(10);
    expect(screen.queryByText(/7,777/)).not.toBeInTheDocument();
    expect(screen.getByText("1,000.00 USDT")).toBeInTheDocument();
  });

  it("makes at most two rounds of ten events in a second, two seconds apart or more", async () => {
    await open();
    await run(5_000);
    const before = pc.calls.length;
    for (let n = 0; n < 10; n += 1) {
      changed(n % 2 === 0 ? "orders" : "account");
      await run(100);
    }
    await run(10_000);
    const starts = pc.calls.slice(before).filter((call) => call.words === "connectors orders").map((call) => call.at);
    expect(starts).toHaveLength(2);
    expect((starts[1] as number) - (starts[0] as number)).toBeGreaterThanOrEqual(GAP);
    expect(count("connectors account", before)).toBe(1);
  });

  it("makes one more round, after it, of the events that come during a round", async () => {
    await open();
    await run(5_000);
    const held = gate();
    pc.hold = { "connectors fills": held.hold };
    const before = pc.calls.length;
    changed("orders");
    await run(3_000);
    changed("orders");
    changed("orders");
    await run(3_000);
    expect(count("connectors orders", before)).toBe(1);
    pc.hold = {};
    await act(async () => held.release());
    await run(10);
    expect(count("connectors orders", before)).toBe(2);
    await run(10_000);
    expect(count("connectors orders", before)).toBe(2);
  });
});

describe("without a stream", () => {
  const noStream = fail("CONNECTOR_CONFIG", "connector 'fake' has no event stream.", { field: "supports_stream" });
  const REASONS: [string, (watch: Watch) => void, boolean][] = [
    ["the connector has none", (watch) => watch.end(noStream), false],
    ["a second page follows the same account", (watch) => watch.end(fail("CONNECTOR_CONFIG", "account 'fake:main' is already watched by this process.", { field: "account" })), true],
    ["the connection to the server is lost", (watch) => watch.lose(), true],
    ["an older vth has no such command", (watch) => watch.end(fail("USAGE", "No such command 'watch'.")), true],
    ["the watch was stopped elsewhere", (watch) => watch.end(fail("CANCELLED", "the watch was stopped.")), true],
  ];

  it.each(REASONS)("%s: the timed reads go on, no error shows, and the command is tried again only when it can help", async (_reason, onWatch, again) => {
    await open({ onWatch });
    const before = pc.calls.length;
    pc.equity = "1200.00";
    await run(ROUND - 100);
    expect(pc.watches).toHaveLength(1);
    await run(200);
    expect(readsSince(before).slice(1)).toEqual([1, 1, 1, 1]);
    expect(screen.getByText("1,200.00 USDT")).toBeInTheDocument();
    expect(screen.getByText("Updated 10:01:05 UTC")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/stream|watch|No such command|could not/i);
    expect(pc.watches).toHaveLength(again ? 2 : 1);
    await run(ROUND);
    expect(pc.watches).toHaveLength(again ? 3 : 1);
    // Coming back to the page does not ask a connector that has no stream again either.
    show("hidden");
    show("visible");
    await run(GAP);
    expect(pc.watches).toHaveLength(again ? 4 : 1);
  });

  it("the next watch works: its events are read as before", async () => {
    await open({ onWatch: (watch) => pc.watches.length === 1 && watch.lose() });
    await run(ROUND + 5_000);
    expect(pc.watches).toHaveLength(2);
    const before = pc.calls.length;
    changed("orders");
    await run(10);
    expect(count("connectors orders", before)).toBe(1);
  });
});

describe("a page nobody sees", () => {
  it("hidden, it stops the timer and ends the command; visible again, it reads everything at once", async () => {
    await open();
    await run(5_000);
    show("hidden");
    expect(pc.watches[0]?.cancels).toBe(1);
    const before = pc.calls.length;
    pc.watches[0]?.emit({ event: "changed", parts: ["orders", "account"] });
    await run(10 * ROUND);
    expect(readsSince(before).slice(1)).toEqual([0, 0, 0, 0]);
    expect(pc.watches).toHaveLength(1);
    pc.equity = "1300.00";
    show("visible");
    await run(10);
    expect(readsSince(before).slice(1)).toEqual([1, 1, 1, 1]);
    expect(pc.watches).toHaveLength(2);
    expect(screen.getByText("1,300.00 USDT")).toBeInTheDocument();
    await run(ROUND);
    expect(count("connectors account", before)).toBe(2);
  });

  it("hidden and visible again at once still leaves two seconds between two rounds", async () => {
    await open();
    await run(5_000);
    const before = pc.calls.length;
    for (let n = 0; n < 5; n += 1) {
      show("hidden");
      show("visible");
      await run(100);
    }
    await run(10_000);
    const starts = pc.calls.slice(before).filter((call) => call.words === "connectors account").map((call) => call.at);
    expect(starts).toHaveLength(2);
    expect((starts[1] as number) - (starts[0] as number)).toBeGreaterThanOrEqual(GAP);
  });

  it("closed, it ends the command and reads no more", async () => {
    const page = await open();
    page.unmount();
    expect(pc.watches[0]?.cancels).toBe(1);
    const before = pc.calls.length;
    await run(3 * ROUND);
    expect(pc.calls.length).toBe(before);
  });

  it("closed before the command said its id, it ends the command as soon as it does", async () => {
    // The desktop app can cancel a command only by the id of its `start` event.
    const page = await open();
    page.unmount();
    pc.watches[0]?.emit({ event: "start", call_id: "call-1" });
    expect(pc.watches[0]?.cancels).toBe(2);
  });
});

describe("a quiet read that fails", () => {
  it("keeps the values and their time, and says so with a mark, not with colour alone", async () => {
    await open();
    pc.broken = new Set(["connectors accounts", "connectors account", "connectors orders", "connectors fills", "live drift"]);
    pc.equity = "1200.00";
    await run(ROUND + 100);
    const line = screen.getByText("Could not update. Showing 10:00:05 UTC");
    expect(screen.queryByText(/^Updated /)).not.toBeInTheDocument();
    // Different from the time line of every day: the warning tone, an icon beside the words, and read out once.
    expect(line).toHaveAttribute("data-tone", "warning");
    expect(line.parentElement?.querySelector("svg")).not.toBeNull();
    expect(line.closest("[role=status]")).not.toBeNull();
    expect(screen.getByText("1,000.00 USDT")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Open orders" })).getByText("o-1")).toBeInTheDocument();
    // No notice pushes the page down, and no block loses its rows.
    expect(screen.queryByText(/could not be refreshed|did not load/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Try again/ })).not.toBeInTheDocument();
    // It stays the same element while it goes on failing: a screen reader does not say it again each minute.
    await run(ROUND);
    expect(screen.getByText("Could not update. Showing 10:00:05 UTC")).toBe(line);
    pc.broken = new Set();
    await run(ROUND);
    expect(screen.getByText("Updated 10:03:05 UTC")).toBeInTheDocument();
    expect(timeLine()).not.toHaveAttribute("data-tone", "warning");
    expect(screen.getByText("1,200.00 USDT")).toBeInTheDocument();
  });

  it("shows the time of the oldest values when only one part fails, also after a round that did not ask for it", async () => {
    await open();
    pc.broken = new Set(["connectors account"]);
    await run(ROUND + 5_000);
    expect(screen.getByText("Could not update. Showing 10:00:05 UTC")).toBeInTheDocument();
    changed("orders");
    await run(10);
    expect(screen.getByText("Could not update. Showing 10:00:05 UTC")).toBeInTheDocument();
    pc.broken = new Set();
    await run(GAP);
    changed("account");
    await run(10);
    expect(screen.getByText(/^Updated 10:01:1\d UTC$/)).toBeInTheDocument();
  });

  it("leaves a block that never loaded with its own error, and fills it when a round succeeds", async () => {
    await open({ broken: new Set(["connectors fills"]) });
    expect(screen.getByText("The fills did not load")).toBeInTheDocument();
    await run(ROUND + 100);
    expect(screen.getByText("The fills did not load")).toBeInTheDocument();
    expect(screen.getByText("Updated 10:01:05 UTC")).toBeInTheDocument();
    pc.broken = new Set();
    await run(ROUND);
    expect(screen.getByRole("table", { name: "Fills" })).toBeInTheDocument();
    expect(screen.queryByText("New")).not.toBeInTheDocument();
  });

  it("a read that a person asked for still says its failure on its block", async () => {
    await open({ fills: Array.from({ length: 150 }, (_, n) => fill(150 - n)) });
    pc.broken = new Set(["connectors fills"]);
    fireEvent.click(screen.getByRole("button", { name: "Show 100 more" }));
    await run(10);
    expect(screen.getByText("The fills could not be refreshed")).toBeInTheDocument();
  });

  it("has its words in Vietnamese", () => {
    expect(translate("Could not update. Showing 10:00:05 UTC", "vi")).toBe("Chưa cập nhật được. Đang hiện dữ liệu lúc 10:00:05 UTC");
    expect(translate("Updated 10:00:05 UTC", "vi")).toBe("Cập nhật lúc 10:00:05 UTC");
  });
});

describe("an account that needs a sign-in", () => {
  it("shows the sign-in and is not read, and is followed again once somebody signed in", async () => {
    await open({ account: accountOf({ session: SIGNED_OUT }) });
    expect(screen.getByText("Connect to read this account")).toBeInTheDocument();
    const before = pc.calls.length;
    await run(5 * ROUND);
    expect(readsSince(before).slice(1)).toEqual([0, 0, 0, 0]);
    expect(count("connectors auth", before)).toBe(0);
    expect(pc.watches).toHaveLength(0);
    // Signed in from a terminal: the account's status, read on this PC every 15 seconds, says so.
    pc.account = accountOf();
    pc.equity = "1400.00";
    await run(16_000);
    expect(screen.getByText("1,400.00 USDT")).toBeInTheDocument();
    expect(pc.watches).toHaveLength(1);
  });

  it("stops the reads and the command when the session ends while the page is open", async () => {
    await open();
    pc.account = accountOf({ session: SIGNED_OUT });
    await run(ROUND + 100);
    expect(screen.getByText("Connect to read this account")).toBeInTheDocument();
    expect(pc.watches[0]?.cancels).toBe(1);
    const before = pc.calls.length;
    await run(3 * ROUND);
    expect(readsSince(before).slice(1)).toEqual([0, 0, 0, 0]);
  });

  it("does not read an account whose connector was removed", async () => {
    await open({ account: accountOf({ unavailable: { reason: "not_installed", plugin: null, install: null } }) });
    const before = pc.calls.length;
    await run(3 * ROUND);
    expect(readsSince(before).slice(1)).toEqual([0, 0, 0, 0]);
    expect(pc.watches).toHaveLength(0);
  });
});

describe("what a person is doing", () => {
  it("an open dialog stays open with the focus where it was", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: `Halt account ${KEY}` }));
    await run(10);
    const dialog = screen.getByRole("dialog");
    const focused = document.activeElement;
    expect(dialog.contains(focused)).toBe(true);
    await run(2 * ROUND);
    expect(screen.getByRole("dialog")).toBe(dialog);
    expect(document.activeElement).toBe(focused);
    expect(count("connectors halt")).toBe(0);
  });

  it("the older fills that were asked for stay, and no row or block is drawn again from nothing", async () => {
    await open({ fills: Array.from({ length: 150 }, (_, n) => fill(150 - n)) });
    const rows = () => within(screen.getByRole("table", { name: "Fills" })).getAllByRole("row").length - 1;
    expect(rows()).toBe(100);
    fireEvent.click(screen.getByRole("button", { name: "Show 100 more" }));
    await run(10);
    expect(rows()).toBe(150);
    const table = screen.getByRole("table", { name: "Fills" });
    await run(ROUND);
    expect(rows()).toBe(150);
    expect(screen.getByRole("table", { name: "Fills" })).toBe(table);
  });

  it("an answer from before a halt does not undo what the halt showed", async () => {
    await open();
    const held = gate();
    pc.hold = { "connectors accounts": held.hold };
    await run(ROUND + 100);
    pc.hold = {};
    fireEvent.click(screen.getByRole("button", { name: `Halt account ${KEY}` }));
    await run(10);
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: `Halt ${KEY}` }));
    await run(10);
    expect(screen.getByRole("button", { name: `Resume ${KEY}` })).toBeInTheDocument();
    await act(async () => held.release());
    await run(10);
    expect(screen.getByRole("button", { name: `Resume ${KEY}` })).toBeInTheDocument();
  });

  it("draws the notices of the newest three fills, and marks every new fill New", async () => {
    await open();
    for (let n = 2; n <= 6; n += 1) {
      pc.fills = [fill(n), ...pc.fills];
      await run(ROUND);
    }
    const notices = screen.getAllByText(/^Buy order on BTCUSDT filled at /).map((notice) => notice.textContent);
    expect(notices).toEqual(["Buy order on BTCUSDT filled at 97,006.00", "Buy order on BTCUSDT filled at 97,005.00", "Buy order on BTCUSDT filled at 97,004.00"]);
    expect(within(screen.getByRole("table", { name: "Fills" })).getAllByText("New")).toHaveLength(5);
  });
});

describe("what a new fill says of its order (FINAL-7303)", () => {
  const LEFT = "0.001 BTCUSDT filled. The order left the open orders, and the balances and the drift were updated.";
  const book = (filled: string) => ({ ...order("c-2"), symbol: "BTCUSDT", qty: "0.05", filled_qty: filled, status: filled === "0" ? "NEW" : "PARTIALLY_FILLED" });

  it("a part: how much is filled, and not that the order left", async () => {
    await open({ orders: [book("0")] });
    pc.orders = [book("0.001")];
    pc.fills = [fill(2), ...pc.fills];
    await run(ROUND);
    expect(screen.getByText("Buy order on BTCUSDT partly filled at 97,002.00")).toBeInTheDocument();
    expect(screen.getByText("0.001 BTCUSDT filled. The order is still open: 0.001 of 0.05 filled.")).toBeInTheDocument();
    expect(screen.queryByText(LEFT)).toBeNull();
    pc.orders = [];
    await run(ROUND);
    expect(screen.getByText("Buy order on BTCUSDT filled at 97,002.00")).toBeInTheDocument();
    expect(screen.getByText(LEFT)).toBeInTheDocument();
  });

  it("an order that was never among the open orders did not leave them", async () => {
    await open();
    pc.fills = [fill(2), ...pc.fills];
    await run(ROUND);
    expect(screen.getByText("0.001 BTCUSDT filled. The balances and the drift were updated.")).toBeInTheDocument();
    expect(screen.queryByText(LEFT)).toBeNull();
  });

  it("open orders that could not be read again say nothing of the order", async () => {
    await open({ orders: [book("0")] });
    pc.broken = new Set(["connectors orders"]);
    pc.fills = [fill(2), ...pc.fills];
    await run(ROUND);
    expect(screen.getByText("0.001 BTCUSDT filled. The balances and the drift were updated.")).toBeInTheDocument();
    expect(screen.queryByText(LEFT)).toBeNull();
  });

  it.each(["0.001 BTCUSDT filled. The order is still open: 0.001 of 0.05 filled.", "0.001 BTCUSDT filled. The balances and the drift were updated.", "Buy order on BTCUSDT partly filled at 97,002.00"])("has a Vietnamese entry for %s", (text) => {
    expect(translate(text, "vi")).not.toBe(text);
  });

  it("an account without a drift report says so and does not load for ever", async () => {
    await open({ drift: ok({ audit_found: false }) });
    expect(screen.getByText("No drift report yet for this account. It appears once the account has sent orders.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Loading the drift")).toBeNull();
    expect(screen.queryByText("Loading the drift")).toBeNull();
  });
});
