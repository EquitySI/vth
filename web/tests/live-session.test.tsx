import { act, cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { accountDetailApi } from "../src/api/connectors";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { AccountDetail } from "../src/screens/account-detail/AccountDetail";
import { NowProvider } from "../src/screens/shared/clock";
import { createSwitchClient } from "../src/screens/switch-version/client";

// The live session of an account on its page and in the chat (Spec 16 sections 18.19 and 18.24). A fake PC answers the
// commands on a test clock; every account and figure is made up and nothing reaches a venue.

vi.setConfig({ testTimeout: 30_000 });

const KEY = "binance-demo:main";
const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

/** `vt.live.session.v1` of a session that runs. */
const session = (over: Record<string, unknown> = {}) => ({
  account: KEY,
  state: "running",
  needs_restart: false,
  session: "l_0a1b2c3d",
  started_at: "2026-12-30T09:00:00Z",
  started_by: "user",
  stopped_at: null,
  stop: null,
  alpha: "steady",
  strategy: null,
  dataset: "btc_1h",
  profile: "binance_spot",
  max_order_value: 1000,
  max_orders_per_bar: 50,
  evidence: "120 decided bars",
  bar: { at: "2026-12-30T10:00:00Z", state: "done", reason: null },
  counts: { decided: 3, skipped: 1, failed: 0, orders: 2, errors: 0 },
  checked_at: "2026-12-30T10:00:03Z",
  wait: null,
  back: { count: 0, last_at: null },
  wanted: true,
  at: "2026-12-30T10:00:05Z",
  ...over,
});
const waiting = (wait: Record<string, unknown>, over: Record<string, unknown> = {}) =>
  session({ state: "waiting", wait: { reason: "VENUE", since: "2026-12-30T10:01:00Z", next_try: null, message: "The venue did not answer.", ...wait }, ...over });

interface Pc {
  calls: string[];
  key: string;
  /** What `live status` answers. */
  status: () => Envelope | Promise<Envelope>;
}

let pc: Pc;

const accountOf = (key: string) => ({
  key, connector: key.split(":")[0], account: key.split(":")[1], environment: "SANDBOX", version: 1, fields: [], session: { present: true, expires_at: null }, pending: null,
  authenticated_at: "2026-12-30T08:00:00Z", live_enabled: false, max_order_value: "50", max_orders_per_day: 20, max_notional_per_day: "500", caps_currency: "USDT",
  created_at: "2026-12-30T08:00:00Z", updated_at: "2026-12-30T08:00:00Z", halted: false, strategy: null,
});

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv.join(" "));
    switch (argv.slice(0, 2).join(" ")) {
      case "live status":
        return pc.status();
      case "connectors list":
        return ok({ connectors: [], venues: [] });
      case "connectors accounts":
        return ok({ accounts: [accountOf(pc.key)] });
      case "connectors account":
        return ok({ key: pc.key, currency: "USDT", cash: "100.00", equity: "100.00", buying_power: "100.00", at: "2026-12-30T10:00:00Z", positions: [] });
      case "connectors orders":
        return ok({ open_orders: [] });
      case "connectors fills":
        return ok({ fills: [] });
      case "connectors doctor":
        return ok({ checks: [] });
      case "strategies history":
      case "strategies list":
        return ok({ items: [] });
      default:
        return fail("UNEXPECTED", argv.join(" "));
    }
  },
  stream: () => ({ cancel: () => undefined, done: new Promise<Envelope>(() => undefined) }),
};

/** Lets the clock run, and React with it. */
const run = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

async function openAccount(status: Record<string, unknown>, over: Partial<Pc> = {}) {
  pc = { calls: [], key: KEY, status: () => ok(status), ...over };
  const page = render(
    <NowProvider now={new Date()}>
      <AccountDetail api={accountDetailApi} accountKey={pc.key} now={() => new Date().toISOString()} strategies={createSwitchClient()} onAssign={() => undefined} />
    </NowProvider>,
  );
  await run(10);
  return page;
}

/** The card is the box around its heading. */
const card = () => within(screen.getByRole("heading", { name: "Live session" }).closest("[data-tone]") as HTMLElement);

beforeEach(() => {
  vi.useFakeTimers({ now: new Date("2026-12-30T10:04:05.000Z") });
  setTransport(transport);
});
afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
});

describe("a session that waits", () => {
  it("for the venue shows the warning badge, the message and the time of the next try", async () => {
    await openAccount(waiting({ reason: "VENUE", next_try: "2026-12-30T10:05:00Z", message: "The venue did not answer in time." }));
    expect(card().getByText("Waiting").closest("[data-tone]")).toHaveAttribute("data-tone", "warning");
    expect(card().getByText("The venue did not answer in time.")).toBeInTheDocument();
    expect(card().getByText("Next try 10:05")).toBeInTheDocument();
  });

  it("without a next try shows no time for it", async () => {
    await openAccount(waiting({ reason: "VENUE", next_try: null, message: "The venue did not answer in time." }));
    expect(card().getByText("Waiting").closest("[data-tone]")).toHaveAttribute("data-tone", "warning");
    expect(card().getByText("The venue did not answer in time.")).toBeInTheDocument();
    expect(card().queryByText(/Next try/)).not.toBeInTheDocument();
  });
});
