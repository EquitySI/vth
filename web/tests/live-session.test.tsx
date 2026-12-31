import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { accountDetailApi } from "../src/api/connectors";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { DeviceProvider, type Device } from "../src/design/primitives";
import type { Alert } from "../src/design/contract/alerts";
import { translate } from "../src/i18n/translate";
import { Alerts } from "../src/pages/Alerts";
import { Chat } from "../src/pages/Chat";
import { AccountDetail } from "../src/screens/account-detail/AccountDetail";
import { detailLines, localTime } from "../src/screens/alerts/format";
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
  /** What `live status` answers for an account. */
  status: (key: string) => Envelope | Promise<Envelope>;
  /** The accounts of the PC; left out, the one of the page. */
  accounts?: string[] | undefined;
  /** The agent of the open chat. */
  bot?: string | null | undefined;
  alerts?: Alert[] | undefined;
}

let pc: Pc;

const accountOf = (key: string) => ({
  key, connector: key.split(":")[0], account: key.split(":")[1], environment: "SANDBOX", version: 1, fields: [], session: { present: true, expires_at: null }, pending: null,
  authenticated_at: "2026-12-30T08:00:00Z", live_enabled: false, max_order_value: "50", max_orders_per_day: 20, max_notional_per_day: "500", caps_currency: "USDT",
  created_at: "2026-12-30T08:00:00Z", updated_at: "2026-12-30T08:00:00Z", halted: false, strategy: null,
});

const CHAT = () => ({
  id: "s_1", harness: "claude", model: "", reasoning: null, conversation_id: null, title: "Trading talk", created_at: "2026-12-30T09:00:00Z", updated_at: "2026-12-30T09:00:00Z",
  message_count: 0, bot_id: pc.bot === undefined ? "analyst" : pc.bot, schedule_id: null, home: false,
});

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv.join(" "));
    switch (argv.slice(0, 2).join(" ")) {
      case "live status":
        return pc.status(argv[2] ?? "");
      case "connectors list":
        return ok({ connectors: [], venues: [] });
      case "connectors accounts":
        return ok({ accounts: (pc.accounts ?? [pc.key]).map(accountOf) });
      case "connectors account":
        return ok({ key: pc.key, currency: "USDT", cash: "100.00", equity: "100.00", buying_power: "100.00", at: "2026-12-30T10:00:00Z", positions: [] });
      case "connectors orders":
        return ok({ open_orders: [] });
      case "connectors fills":
        return ok({ fills: [] });
      case "connectors doctor":
        return ok({ checks: [] });
      case "connectors halt":
        return ok({ action: "halt", key: pc.key, account: { ...accountOf(pc.key), halted: true } });
      case "strategies history":
      case "strategies list":
      case "chat harnesses":
      case "bots schedules":
        return ok({ items: [] });
      case "bots list":
        return ok({ items: [{ id: "analyst", name: "Analyst", enabled: true, harness: "claude" }] });
      case "chat sessions":
        return argv[2] === "show" ? ok({ session: CHAT(), messages: [] }) : ok({ items: [CHAT()] });
      case "alerts list":
        return ok({ unread: 0, worst: null, newest: null, next: null, total: pc.alerts?.length ?? 0, items: pc.alerts ?? [] });
      case "remote status":
        return ok({ running: false, server: { name: "workstation" }, devices: { active: 0 }, pending_codes: 0 });
      default:
        return fail("UNEXPECTED", argv.join(" "));
    }
  },
  stream: () => ({ cancel: () => undefined, done: new Promise<Envelope>(() => undefined) }),
};

/** Lets the clock run, and React with it. */
const run = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

const asked = (command = "live status") => pc.calls.filter((call) => call.startsWith(command)).length;

function show(visibility: "visible" | "hidden") {
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visibility });
  act(() => void document.dispatchEvent(new Event("visibilitychange")));
}

const onSignIn = vi.fn();

async function openAccount(status: Record<string, unknown>, over: Partial<Pc> = {}) {
  pc = { calls: [], key: KEY, status: () => ok(status), ...over };
  const page = render(
    <NowProvider now={new Date()}>
      <AccountDetail api={accountDetailApi} accountKey={pc.key} now={() => new Date().toISOString()} strategies={createSwitchClient()} onSignIn={onSignIn} onAssign={() => undefined} />
    </NowProvider>,
  );
  await run(10);
  return page;
}

const noCard = () => expect(screen.queryByRole("heading", { name: "Live session" })).not.toBeInTheDocument();
/** The card is the box around its heading. */
const card = () => within(screen.getByRole("heading", { name: "Live session" }).closest("[data-tone]") as HTMLElement);
const tone = (label: string) => card().getByText(label).closest("[data-tone]")?.getAttribute("data-tone");
/** The value beside a label of the card. */
const fact = (label: string) => card().getByText(label).nextElementSibling?.textContent;

beforeEach(() => {
  vi.useFakeTimers({ now: new Date("2026-12-30T10:04:05.000Z") });
  setTransport(transport);
});
afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
  onSignIn.mockClear();
  localStorage.clear();
  Reflect.deleteProperty(document, "visibilityState");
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

describe("the state of a session", () => {
  it("no session: says how one is started, and has no button that starts it", async () => {
    await openAccount(session({ state: "none", session: null, started_at: null, started_by: null, bar: null, counts: null, max_order_value: null, max_orders_per_bar: null }));
    expect(tone("None")).toBe("muted");
    expect(card().getByText("No session. Ask an agent to start one, or run vth live start.")).toBeInTheDocument();
    expect(card().queryByRole("button")).not.toBeInTheDocument();
  });

  it.each([["starting", "Starting"], ["stopping", "Stopping"]])("%s", async (state, label) => {
    await openAccount(session({ state, bar: null }));
    expect(tone(label)).toBe("info");
  });

  it("running: since when, the last bar, who started it, the counts and the limits", async () => {
    await openAccount(session({ back: { count: 2, last_at: "2026-12-30T09:40:00Z" }, counts: { decided: 9, skipped: 1, failed: 3, orders: 4, errors: 3 } }));
    expect(tone("Running")).toBe("success");
    expect(card().getByText("Running since 09:00.")).toBeInTheDocument();
    expect(card().getByText("Last bar 10:00, done.")).toBeInTheDocument();
    expect(card().getByText("Came back 2 times, last 09:40")).toBeInTheDocument();
    expect(["Started by", "Orders sent", "Skipped bars", "Failed bars", "Largest order", "Most orders of a bar"].map(fact)).toEqual(["You", "4", "1", "3", "1,000", "50"]);
    // It only shows: nothing on the card starts, stops, sends or cancels.
    expect(card().queryByRole("button")).not.toBeInTheDocument();
  });

  it("a time of another day has its day, and an agent that started it is named", async () => {
    await openAccount(session({ started_at: "2026-12-28T09:00:00Z", started_by: "bot:analyst" }));
    expect(card().getByText("Running since 2026-12-28 09:00.")).toBeInTheDocument();
    expect(fact("Started by")).toBe("analyst");
  });

  it("values that are missing leave their line out or show a dash", async () => {
    await openAccount(session({ bar: null, counts: null, back: null, started_at: null, started_by: null, max_order_value: null, max_orders_per_bar: null }));
    expect(card().getByText("No bar yet.")).toBeInTheDocument();
    expect(card().queryByText(/Running since|Came back|Started by/)).not.toBeInTheDocument();
    expect(["Orders sent", "Skipped bars", "Failed bars", "Largest order", "Most orders of a bar"].map(fact)).toEqual(["-", "-", "-", "-", "-"]);
  });

  it("an unknown state shows its own word, muted", async () => {
    await openAccount(session({ state: "resting" }));
    expect(tone("resting")).toBe("muted");
  });

  it("a stop that somebody asked for is muted", async () => {
    await openAccount(session({ state: "stopped", stop: { code: "LIVE_SESSION_STOPPED", message: "The session was asked to stop.", cause: null } }));
    expect(tone("Stopped")).toBe("muted");
    expect(card().getByText("The session was asked to stop.")).toBeInTheDocument();
    expect(card().getByText("LIVE_SESSION_STOPPED")).toBeInTheDocument();
    expect(card().queryByText(/Nothing starts it again/)).not.toBeInTheDocument();
  });

  it("another stop is critical, with the code, the code behind it and what to do", async () => {
    await openAccount(session({ state: "stopped", needs_restart: true, stop: { code: "LIVE_SESSION_FAILING", message: "Three bars in a row failed.", cause: "CONNECTOR_TIMEOUT" } }));
    expect(tone("Stopped")).toBe("danger");
    expect(card().getByText("Three bars in a row failed.")).toBeInTheDocument();
    expect(card().getByText("LIVE_SESSION_FAILING, CONNECTOR_TIMEOUT")).toBeInTheDocument();
    expect(card().getByText("Nothing starts it again: start it when the reason is gone.")).toBeInTheDocument();
  });

  it("without `wait` or `stop` the badge stands alone", async () => {
    await openAccount(session({ state: "waiting", wait: null }));
    expect(tone("Waiting")).toBe("warning");
    cleanup();
    await openAccount(session({ state: "stopped", stop: null }));
    expect(tone("Stopped")).toBe("danger");
    expect(card().queryByText(/LIVE_SESSION/)).not.toBeInTheDocument();
  });
});

describe("the reason of a wait", () => {
  it.each([
    ["VENUE", "The venue does not answer"],
    ["SIGN_IN", "The venue needs a sign-in"],
    ["SETTLING", "An order is not settled yet"],
    ["FEED", "The price stream is not there"],
    ["RESTART", "The session starts again"],
  ])("%s has its words, and only a sign-in has a button", async (reason, words) => {
    await openAccount(waiting({ reason, message: "What the PC says." }));
    expect(card().getByText(words)).toBeInTheDocument();
    expect(card().getByText("What the PC says.")).toBeInTheDocument();
    if (reason === "SIGN_IN") {
      fireEvent.click(card().getByRole("button", { name: `Sign in ${KEY}` }));
      expect(onSignIn).toHaveBeenCalledTimes(1);
    } else {
      expect(card().queryByRole("button")).not.toBeInTheDocument();
    }
  });

  it("an unknown one shows the message alone", async () => {
    await openAccount(waiting({ reason: "MOON", message: "It waits for the moon." }));
    expect(card().getByText("It waits for the moon.")).toBeInTheDocument();
    expect(card().queryByText(/MOON|venue|stream/)).not.toBeInTheDocument();
  });
});

describe("the last bar", () => {
  const AT = "2026-12-30T10:00:00Z";
  it.each([
    ["deciding", null],
    ["done", "bad price: 1 of 3 symbols has no good price"],
    ["skipped", "it closed without a sign-in"],
    ["skipped", "no symbol has a good price at it: BTCUSDT"],
    ["unsettled", "something this version never heard of"],
  ])("%s shows its reason as sent (%s)", async (state, reason) => {
    await openAccount(session({ bar: { at: AT, state, reason } }));
    expect(card().getByText(`Last bar 10:00, ${state}${reason ? ":" : "."}`)).toBeInTheDocument();
    if (reason) {
      expect(card().getByText(reason)).toBeInTheDocument();
    }
    expect(card().queryByText("Look at the open orders below.")).not.toBeInTheDocument();
  });

  it("an order that is still open points at the open orders", async () => {
    await openAccount(session({ bar: { at: AT, state: "skipped", reason: "an earlier order is still open" } }));
    expect(card().getByText("an earlier order is still open")).toBeInTheDocument();
    expect(card().getByText("Look at the open orders below.")).toBeInTheDocument();
  });

  it("a failed one shows its message with the CONNECTOR_ code behind it, and the code alone without a message", async () => {
    await openAccount(session({ bar: { at: AT, state: "failed", reason: "CONNECTOR_REJECTED", message: "The venue refused the order." } }));
    expect(card().getByText("Last bar 10:00, failed:")).toBeInTheDocument();
    expect(card().getByText("The venue refused the order.")).toBeInTheDocument();
    expect(card().getByText("CONNECTOR_REJECTED")).toBeInTheDocument();
    cleanup();
    await openAccount(session({ bar: { at: AT, state: "failed", reason: "CONNECTOR_REJECTED" } }));
    expect(card().getByText("CONNECTOR_REJECTED")).toBeInTheDocument();
  });
});

describe("the reads", () => {
  const TURN = 15_000;

  it("asks `live status` once as the card opens, then every 15 seconds", async () => {
    await openAccount(session());
    expect(pc.calls.filter((call) => call.startsWith("live s"))).toEqual([`live status ${KEY}`]);
    await run(TURN - 100);
    expect(asked()).toBe(1);
    pc.status = () => ok(waiting({ message: "Now it waits." }));
    await run(200);
    expect(asked()).toBe(2);
    expect(card().getByText("Now it waits.")).toBeInTheDocument();
    await run(TURN);
    expect(asked()).toBe(3);
  });

  it("sends nothing while the page is hidden, and asks at once when it is visible again", async () => {
    await openAccount(session());
    show("hidden");
    await run(10 * TURN);
    expect(asked()).toBe(1);
    show("visible");
    await run(10);
    expect(asked()).toBe(2);
    await run(TURN);
    expect(asked()).toBe(3);
  });

  it("a page that opens hidden asks for nothing until it is visible", async () => {
    show("hidden");
    await openAccount(session());
    await run(3 * TURN);
    expect(asked()).toBe(0);
    show("visible");
    await run(10);
    expect(asked()).toBe(1);
    expect(tone("Running")).toBe("success");
  });

  it("asks again at once after a change of the account", async () => {
    await openAccount(session());
    fireEvent.click(screen.getByRole("button", { name: `Halt account ${KEY}` }));
    await run(10);
    expect(asked()).toBe(1);
    fireEvent.click(within(screen.getByRole("dialog")).getAllByRole("button", { name: /^Halt/ }).at(-1) as HTMLElement);
    await run(10);
    expect(asked("connectors halt")).toBe(1);
    expect(asked()).toBe(2);
  });

  it("a failed first read shows the error, and Try again reads it", async () => {
    await openAccount(session(), { status: () => fail("LIVE_SESSION_STATE", "The file of the session cannot be read.") });
    expect(card().getByRole("alert")).toHaveTextContent("The live session did not load");
    expect(card().getByText("The file of the session cannot be read.")).toBeInTheDocument();
    pc.status = () => ok(session());
    fireEvent.click(card().getByRole("button", { name: "Try again" }));
    await run(10);
    expect(tone("Running")).toBe("success");
  });

  it("a failed later read keeps the last answer with its time and Try again, and goes on asking", async () => {
    await openAccount(session());
    pc.status = () => fail("NETWORK", "no answer");
    await run(TURN);
    expect(tone("Running")).toBe("success");
    expect(card().getByText("The live session could not be read again")).toBeInTheDocument();
    expect(card().getByText("Showing 10:04:05 UTC")).toBeInTheDocument();
    pc.status = () => ok(session({ state: "stopping" }));
    fireEvent.click(card().getByRole("button", { name: "Try again" }));
    await run(10);
    expect(tone("Stopping")).toBe("info");
    expect(card().queryByText(/could not be read again/)).not.toBeInTheDocument();
    const before = asked();
    pc.status = () => fail("NETWORK", "no answer");
    await run(2 * TURN + 100);
    expect(asked() - before).toBe(2);
  });

  it.each([
    ["the envelope's code", () => fail("FORBIDDEN_COMMAND", "this device may not run it")],
    ["the gateway's 403", () => Promise.reject(new Error("the gateway failed (403)"))],
  ])("a seat that may not ask (%s) has no card and no error, and asks no more", async (_name, status) => {
    await openAccount(session(), { status });
    noCard();
    expect(screen.queryByText(/session did not load/)).not.toBeInTheDocument();
    await run(10 * TURN);
    expect(asked()).toBe(1);
  });

  it.each(["fake:main", "binance:main", "dnse:main"])("an account that is no demo account (%s) has no card and is not asked", async (key) => {
    await openAccount(session(), { key });
    expect(screen.getByRole("heading", { name: "Account" })).toBeInTheDocument();
    noCard();
    await run(2 * TURN);
    expect(asked()).toBe(0);
  });

  it.each(["binance-demo:a", "binance-sandbox:a", "dnse-sandbox:a", "dnse-lightspeed-api-v2-sandbox:a"])("%s is a demo account", async (key) => {
    await openAccount(session({ account: key }), { key });
    expect(pc.calls).toContain(`live status ${key}`);
    expect(tone("Running")).toBe("success");
  });
});

// -- the chat ---------------------------------------------------------------------------------------------------------

function Where() {
  const location = useLocation();
  return <output data-testid="where">{`${location.pathname}${location.search}`}</output>;
}

const PHONE: Device = { platform: "app", widthClass: "phone" };

async function openChat(status: Record<string, unknown>, over: Partial<Pc> = {}, device?: Device) {
  pc = { calls: [], key: KEY, status: () => ok(status), ...over };
  const page = (
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={["/chat?session=s_1"]}>
        <Chat />
        <Where />
      </MemoryRouter>
    </QueryClientProvider>
  );
  const view = render(device ? <DeviceProvider value={device}>{page}</DeviceProvider> : page);
  await run(100);
  expect(screen.getByRole("textbox", { name: "Message" })).toBeInTheDocument();
  return view;
}

const BY_AGENT = { started_by: "bot:analyst" };
const heads = () => screen.queryAllByText(/^\S+ (waits|stopped):$/).map((head) => `${head.textContent} ${head.nextElementSibling?.textContent}`);

describe("the line in the chat of an agent", () => {
  it("a session it started that waits: one line above the message box, which opens the account", async () => {
    await openChat(waiting({ reason: "VENUE" }, BY_AGENT), { accounts: [KEY, "fake:main", "binance:main"] });
    expect(heads()).toEqual([`${KEY} waits: the venue does not answer.`]);
    // Only demo accounts are asked.
    expect(pc.calls.filter((call) => call.startsWith("live"))).toEqual([`live status ${KEY}`]);
    const line = screen.getByText(`${KEY} waits:`);
    expect(line.compareDocumentPosition(screen.getByRole("textbox", { name: "Message" })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(line.closest("[role=log]")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: `Open the account ${KEY}` }));
    expect(screen.getByTestId("where")).toHaveTextContent(`/live/accounts?account=${encodeURIComponent(KEY)}`);
  });

  it("one that ended without being asked says why; an asked stop, a running one and an unknown reason", async () => {
    await openChat(session({ ...BY_AGENT, state: "stopped", stop: { code: "LIVE_SESSION_HALTED", message: "The account is halted.", cause: null } }));
    expect(heads()).toEqual([`${KEY} stopped: The account is halted.`]);
    pc.status = () => ok(session({ ...BY_AGENT, state: "stopped", stop: { code: "LIVE_SESSION_STOPPED", message: "Asked.", cause: null } }));
    await run(15_100);
    expect(heads()).toEqual([]);
    pc.status = () => ok(session(BY_AGENT));
    await run(15_100);
    expect(heads()).toEqual([]);
    pc.status = () => ok(waiting({ reason: "MOON", message: "It waits for the moon." }, BY_AGENT));
    await run(15_100);
    expect(heads()).toEqual([`${KEY} waits: It waits for the moon.`]);
  });

  it.each([["user"], ["bot:another"], [null]])("says nothing of a session started by %s", async (started_by) => {
    await openChat(waiting({}, { started_by }));
    expect(asked()).toBe(1);
    expect(heads()).toEqual([]);
  });

  it("a plain chat with no agent asks for nothing", async () => {
    await openChat(waiting({}, BY_AGENT), { bot: null });
    await run(30_000);
    expect(asked()).toBe(0);
  });

  it("closed, it stays closed over reads and a reload, and comes back at the next change", async () => {
    await openChat(waiting({ reason: "VENUE" }, BY_AGENT));
    fireEvent.click(screen.getByRole("button", { name: `Close ${KEY}` }));
    expect(heads()).toEqual([]);
    pc.status = () => ok(waiting({ reason: "VENUE", next_try: "2026-12-30T10:06:00Z" }, BY_AGENT));
    await run(15_100);
    expect(heads()).toEqual([]);
    cleanup();
    await openChat(waiting({ reason: "VENUE" }, BY_AGENT));
    expect(heads()).toEqual([]);
    pc.status = () => ok(waiting({ reason: "SIGN_IN", since: "2026-12-30T10:05:00Z" }, BY_AGENT));
    await run(15_100);
    expect(heads()).toEqual([`${KEY} waits: the venue needs a sign-in.`]);
    // The first reason again, in a later wait: the state changed in between.
    fireEvent.click(screen.getByRole("button", { name: `Close ${KEY}` }));
    pc.status = () => ok(waiting({ reason: "VENUE", since: "2026-12-30T11:00:00Z" }, BY_AGENT));
    await run(15_100);
    expect(heads()).toEqual([`${KEY} waits: the venue does not answer.`]);
  });

  it("an account that does not answer keeps its line, and hides none of another", async () => {
    const other = "binance-sandbox:two";
    const both = (key: string) => ok(waiting({ reason: "FEED" }, { ...BY_AGENT, account: key }));
    await openChat({}, { accounts: [KEY, other], status: both });
    expect(heads()).toHaveLength(2);
    pc.status = (key) => (key === KEY ? fail("LIVE_SESSION_STATE", "unreadable") : both(key));
    await run(15_100);
    expect(heads()).toHaveLength(2);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("a seat that may not ask has no line and no error, and asks no more; a hidden page sends nothing", async () => {
    await openChat({}, { status: () => fail("FORBIDDEN_COMMAND", "no") });
    expect(heads()).toEqual([]);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await run(60_000);
    expect(asked()).toBe(1);
    cleanup();
    await openChat(waiting({}, BY_AGENT));
    show("hidden");
    await run(60_000);
    expect(asked()).toBe(1);
  });

  it("below 1024 px, where there is no account page, the line has no button that opens one", async () => {
    await openChat(waiting({}, BY_AGENT), {}, PHONE);
    expect(heads()).toEqual([`${KEY} waits: the venue does not answer.`]);
    expect(screen.queryByRole("button", { name: /^Open the account/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: `Close ${KEY}` })).toBeInTheDocument();
  });
});

describe("the alerts of a live session", () => {
  const BAR = "2026-12-30T10:00:00Z";
  const alertOf = (id: string, kind: string, details: Alert["details"], over: Partial<Alert> = {}): Alert => ({
    id, kind: kind as Alert["kind"], severity: "warning", subject: `${KEY} ${id}`, message: `What ${id} says.`, time: BAR, read: true, read_at: BAR, count: 1, ref: KEY, link: `/connectors?account=${KEY}`, details, ...over,
  });
  const lines = (kind: string, details: Alert["details"]) => Object.fromEntries(detailLines(alertOf("al_1", kind, details)).map((line) => [line.label, line.value]));

  it.each([
    ["live_session_waiting", "VENUE", "The venue did not answer"],
    ["live_session_waiting", "FEED", "No new bar came"],
    ["live_session_back", "RESTART", "The process of the session was gone"],
    ["live_session_back", "MOON", "MOON"],
  ])("%s says the reason %s in words, and the bar", (kind, reason, words) => {
    expect(lines(kind, { account: KEY, session: "l_1", reason, bar: BAR })).toEqual({ Account: KEY, Session: "l_1", Reason: words, "Last bar": localTime(BAR) });
  });

  it("live_session_stopped says its code in words with the code behind them; an unknown code and no bar", () => {
    expect(lines("live_session_stopped", { code: "LIVE_SESSION_HALTED", bar: null })).toEqual({ Code: "The account is halted (LIVE_SESSION_HALTED)", "Last bar": "-" });
    expect(lines("live_session_stopped", { code: "LIVE_SESSION_NEW" })).toEqual({ Code: "LIVE_SESSION_NEW" });
  });

  it("the page lists the three kinds, and one it does not know, by subject and message", async () => {
    const alerts = ["live_session_waiting", "live_session_back", "live_session_stopped", "live_session_moon"].map((kind, at) => alertOf(`al_${9 - at}`, kind, {}));
    pc = { calls: [], key: KEY, status: () => ok(session()), alerts };
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={["/alerts"]}>
          <Alerts />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await run(100);
    for (const alert of alerts) {
      expect(screen.getByText(alert.subject)).toBeInTheDocument();
      expect(screen.getByText(alert.message)).toBeInTheDocument();
    }
  });
});

describe("in Vietnamese", () => {
  it.each([
    "Live session", "No session. Ask an agent to start one, or run vth live start.", "Running since 09:00.", "No bar yet.", "Last bar 10:00, done.", "Last bar 2026-12-28 09:00, skipped:",
    "Next try 10:05", "The venue needs a sign-in", "Nothing starts it again: start it when the reason is gone.", "Came back 2 times, last 10:05", "Came back 1 time, last 10:05",
    "Largest order", "The live session could not be read again", "Showing 10:04:05 UTC", "Look at the open orders below.", "binance-demo:main waits:", "the venue does not answer.", "Open the account",
    "The venue did not answer", "The account is halted (LIVE_SESSION_HALTED)", "The result of an order is not known (LIVE_SESSION_UNSETTLED)",
  ])("%s", (text) => {
    expect(translate(text, "vi")).not.toBe(text);
  });

  // What `vector_trading/services/live_feed.py` says while a session waits for its feed.
  const quiet = "No bar of 'btc_1m' came for 3 intervals:";
  const still = "'btc_1m' không có bar mới trong 3 chu kỳ:";
  it.each([
    [
      "nothing follows it. Run 'vth data follow btc_1m' and keep vth serve running.",
      "chưa ai theo dõi dataset này. Chạy 'vth data follow btc_1m' và giữ vth serve luôn chạy.",
    ],
    [
      "no vth serve runs, so its feed does not either. Start vth serve; the feed then goes on by itself.",
      "vth serve không chạy nên luồng dữ liệu cũng dừng. Hãy chạy vth serve; luồng sẽ tự chạy tiếp.",
    ],
    [
      "its feed gets no data now and tries again by itself. Check the network of this PC; 'vth data follow --list' shows the last error.",
      "luồng dữ liệu chưa nhận được gì và đang tự thử lại. Hãy kiểm tra mạng của PC này; 'vth data follow --list' cho biết lỗi gần nhất.",
    ],
    [
      "the follow list cannot be read. See 'vth data follow --list'.",
      "không đọc được danh sách theo dõi. Xem 'vth data follow --list'.",
    ],
  ])("a session without bars says why: %s", (english, vietnamese) => {
    expect(translate(`${quiet} ${english}`, "vi")).toBe(`${still} ${vietnamese}`);
  });
});
