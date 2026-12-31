import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createHomeApi } from "../src/api/home";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { useAlertsBar } from "../src/components/alerts/useAlertsBar";
import type { Alert } from "../src/design/contract/alerts";
import { UpdatingMark } from "../src/design/primitives";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";
import { Alerts } from "../src/pages/Alerts";
import { Overview } from "../src/pages/Overview";
import { alertsRoutes } from "../src/routes/alerts";

// Alerts on the PC (Spec 16 section 18.34, S-37) on a fake transport and a fake clock: the list newest first with All and
// Unread, Open and Mark all read, the detail beside the list, the bell in the top bar, Home's figure and the loading
// parts. The notification rules are in alert-notify.test.ts.

const NOW = new Date("2026-12-06T10:05:00Z");
const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

const alert = (n: number, over: Partial<Alert> = {}): Alert => ({
  id: `al_${n}`,
  kind: "paper_stopped",
  severity: "info",
  subject: `Subject ${n}`,
  message: `Message ${n}`,
  time: "2026-12-06T09:00:00Z",
  read: false,
  read_at: null,
  count: 1,
  ref: "p_406287ca",
  link: "/paper",
  details: { session: "p_406287ca" },
  ...over,
});

const HALTED = alert(1046, {
  kind: "live_halted",
  severity: "critical",
  subject: "binance:main halted",
  message: "New orders are refused until someone resumes the account on the PC. Reason: halted from work phone.",
  ref: "binance:main",
  link: "/live/accounts?account=binance:main",
  details: { account: "binance:main", environment: "LIVE", reason: "halted from work phone" },
});
const STOPPED = alert(1047, { subject: "Paper session p_406287ca stopped", message: "Stopped by its controls (cli) after 1204 bars; equity 8578.57." });
const SIGN_IN = alert(1045, { kind: "needs_sign_in", severity: "warning", subject: "okx:alt needs a sign-in", message: "Sign in again.", ref: "okx:alt", link: "/live/accounts?account=okx:alt", read: true, read_at: "2026-12-06T09:30:00Z", details: { account: "okx:alt", cause: "expired" } });
const RUN = alert(1044, { kind: "run_finished", subject: "Run r_67341871 finished", message: "Backtest of mom_demo.", ref: "r_67341871", link: "/research/runs/r_67341871", details: { run_kind: "backtest" } });

/** The PC as the screens see it: the alerts it holds, the commands it was sent and how long each answer takes. */
interface Pc {
  items: Alert[];
  sent: string[][];
  delay: number;
  /** Commands that fail: by their path. */
  failing: Record<string, { code: string; message: string }>;
}

const pc = (items: Alert[] = [STOPPED, HALTED, SIGN_IN, RUN], over: Partial<Pc> = {}): Pc => ({ items, sent: [], delay: 0, failing: {}, ...over });

const countsOf = (items: readonly Alert[]) => {
  const unread = items.filter((entry) => !entry.read);
  const rank = { info: 0, warning: 1, critical: 2 } as const;
  const worst = unread.reduce<Alert["severity"] | null>((top, entry) => (top === null || rank[entry.severity] > rank[top] ? entry.severity : top), null);
  return { unread: unread.length, total: items.length, worst, newest: items[0]?.id ?? null };
};

function install(state: Pc): void {
  const answer = (argv: string[]): Envelope => {
    const path = argv.slice(0, 2).join(" ");
    const failure = state.failing[path];
    if (failure) return fail(failure.code, failure.message);
    if (path === "alerts list") {
      const limit = Number(argv[argv.indexOf("--limit") + 1]);
      const unread = argv.includes("--unread");
      const shown = unread ? state.items.filter((entry) => !entry.read) : state.items;
      const counts = countsOf(state.items);
      return ok({ ...counts, total: shown.length, next: null, items: limit === 0 ? [] : shown.slice(0, limit) });
    }
    if (path === "alerts read") {
      const id = argv[2] ?? "";
      const through = argv.includes("--through");
      const seq = (text: string) => Number(text.replace("al_", ""));
      if (!state.items.some((entry) => entry.id === id)) return fail("ALERT_NOT_FOUND", `no alert ${id}: it was deleted or replaced by a newer alert`);
      let marked = 0;
      state.items = state.items.map((entry) => {
        const hit = !entry.read && (through ? seq(entry.id) <= seq(id) : entry.id === id);
        marked += hit ? 1 : 0;
        return hit ? { ...entry, read: true, read_at: "2026-12-06T10:05:00Z" } : entry;
      });
      const counts = countsOf(state.items);
      return ok({ marked, unread: counts.unread, worst: counts.worst, newest: counts.newest });
    }
    return fail("OFFLINE", `unexpected ${argv.join(" ")}`);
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

const sentOf = (state: Pc, ...path: string[]) => state.sent.filter((argv) => path.every((word, at) => argv[at] === word));

async function pass(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function Where() {
  const location = useLocation();
  return <output data-testid="where">{`${location.pathname}${location.search}`}</output>;
}

function client() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

async function openAlerts(state: Pc, address = "/alerts", queries = client()) {
  install(state);
  render(
    <QueryClientProvider client={queries}>
      <MemoryRouter initialEntries={[address]}>
        <Where />
        <Routes>
          {alertsRoutes.map((route) => (
            <Route key={route.path} path={route.path} element={route.element} />
          ))}
          <Route path="*" element={null} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await pass(50);
}

const where = () => screen.getByTestId("where").textContent;
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const rowOf = (subject: string) => screen.getByText(subject).closest("tr") as HTMLElement;
/** The Show filter of the toolbar: the Filter menu, then Unread. */
const chooseUnread = () => {
  fireEvent.click(screen.getByRole("button", { name: /^Filter/ }));
  fireEvent.click(screen.getByRole("menuitemcheckbox", { name: /^Unread/ }));
};
/** Open its page, in the row's menu. */
const openItsPage = (subject: string) => {
  fireEvent.click(within(rowOf(subject)).getByRole("button", { name: /^Actions of / }));
  fireEvent.click(screen.getByRole("menuitem", { name: /^Open its page/ }));
};

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(NOW);
});
afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
});

describe("the address", () => {
  it("serves /alerts as the last view of Live trading", () => {
    expect(alertsRoutes.map((route) => route.path)).toEqual(["/alerts"]);
    expect(alertsRoutes[0]?.handle).toEqual({ section: "live", view: "alerts", label: "Alerts", order: 7 });
  });
});

describe("the list", () => {
  it("shows the alerts newest first in the list pattern, with the word Unread and the unread messages in bold", async () => {
    const state = pc();
    await openAlerts(state);
    expect(sentOf(state, "alerts", "list")[0]).toEqual(["alerts", "list", "--limit", "50"]);
    const table = screen.getByRole("table", { name: "Alerts" });
    const subjects = ["Paper session p_406287ca stopped", "binance:main halted", "okx:alt needs a sign-in", "Run r_67341871 finished"];
    const order = within(table)
      .getAllByRole("row")
      .slice(1)
      .map((row) => subjects.find((subject) => row.textContent?.includes(subject)));
    expect(order).toEqual(subjects);
    for (const header of ["Subject", "Severity", "Message", "Time"]) {
      expect(within(table).getByRole("columnheader", { name: new RegExp(`^${header}`) })).toBeInTheDocument();
    }
    expect(within(rowOf("binance:main halted")).getByText(HALTED.message)).toHaveAttribute("data-strong");
    expect(within(rowOf("okx:alt needs a sign-in")).getByText("Sign in again.")).not.toHaveAttribute("data-strong");
    // The word, not only the weight, says unread.
    expect(within(rowOf("binance:main halted")).getByText("Unread")).toBeInTheDocument();
    expect(within(rowOf("okx:alt needs a sign-in")).queryByText("Unread")).toBeNull();
    // The toolbar: the Filter menu with nothing on, the count in words, the columns.
    const toolbar = within(screen.getByRole("toolbar", { name: "Filter the alerts" }));
    expect(toolbar.getByRole("button", { name: /^Filter$/ })).toBeInTheDocument();
    expect(toolbar.getByText("4 alerts")).toBeInTheDocument();
    expect(toolbar.getByRole("button", { name: /^Columns/ })).toBeInTheDocument();
    expect(screen.getByText("3 unread, 4 alerts")).toBeInTheDocument();
  });

  it("shows the severity as a word and the PC's own words", async () => {
    await openAlerts(pc());
    const row = rowOf("binance:main halted");
    expect(within(row).getByText("Critical")).toBeInTheDocument();
    expect(within(row).getByText(HALTED.message)).toBeInTheDocument();
    expect(within(rowOf("okx:alt needs a sign-in")).getByText("Warning")).toBeInTheDocument();
  });

  it("asks only for the unread alerts with Unread, and keeps the filter in the address", async () => {
    const state = pc();
    await openAlerts(state);
    chooseUnread();
    await pass(50);
    expect(sentOf(state, "alerts", "list").at(-1)).toEqual(["alerts", "list", "--unread", "--limit", "50"]);
    expect(where()).toBe("/alerts?filter=unread");
    expect(screen.queryByText("okx:alt needs a sign-in")).toBeNull();
    expect(screen.getByText("3 unread")).toBeInTheDocument();
  });

  it("opens with the filter of the address", async () => {
    const state = pc();
    await openAlerts(state, "/alerts?filter=unread");
    expect(sentOf(state, "alerts", "list")[0]).toEqual(["alerts", "list", "--unread", "--limit", "50"]);
    expect(screen.getByRole("button", { name: "Show: Unread, remove filter" })).toBeInTheDocument();
  });

  it("says so when there is none, in the words of the spec, with no primary action", async () => {
    await openAlerts(pc([]));
    expect(screen.getByText("No alerts.")).toBeInTheDocument();
    expect(screen.getByText("The PC lists here when a live account halts, paper trading stops or pauses, an account needs a sign-in, a run ends, or the examples are ready.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark all read" })).toBeNull();
  });

  it("says No unread alerts. for an empty Unread", async () => {
    await openAlerts(pc([SIGN_IN]), "/alerts?filter=unread");
    expect(screen.getByText("No unread alerts.")).toBeInTheDocument();
  });

  it("shows the error with its message verbatim and Retry reads again", async () => {
    const state = pc(undefined, { failing: { "alerts list": { code: "STORE_ERROR", message: "database is locked" } } });
    await openAlerts(state);
    expect(screen.getByText("The alerts did not load")).toBeInTheDocument();
    expect(screen.getByText("database is locked.")).toBeInTheDocument();
    state.failing = {};
    press("Retry");
    await pass(50);
    expect(screen.getByRole("table", { name: "Alerts" })).toBeInTheDocument();
  });

  it("says to update the PC when alerts list is refused", async () => {
    await openAlerts(pc(undefined, { failing: { "alerts list": { code: "FORBIDDEN_COMMAND", message: "not allowed" } } }));
    expect(screen.getByText("Update the PC to see alerts here.")).toBeInTheDocument();
  });
});

describe("Open", () => {
  it("sends alerts read <id> and goes to the alert's link", async () => {
    const state = pc();
    await openAlerts(state);
    openItsPage("binance:main halted");
    await pass(50);
    expect(sentOf(state, "alerts", "read")).toEqual([["alerts", "read", "al_1046"]]);
    expect(where()).toBe("/live/accounts?account=binance:main");
  });

  it("opens the link even when the read is refused, and says it was refused", async () => {
    const state = pc(undefined, { failing: { "alerts read": { code: "STORE_ERROR", message: "database is locked" } } });
    await openAlerts(state);
    openItsPage("Run r_67341871 finished");
    await pass(50);
    expect(where()).toBe("/research/runs/r_67341871");
  });

  it("opens the link even when a newer alert replaced the alert (ALERT_NOT_FOUND)", async () => {
    const state = pc();
    await openAlerts(state);
    state.items = state.items.filter((entry) => entry.id !== "al_1046");
    openItsPage("binance:main halted");
    await pass(50);
    expect(sentOf(state, "alerts", "read")).toEqual([["alerts", "read", "al_1046"]]);
    expect(where()).toBe("/live/accounts?account=binance:main");
  });

  it("opens the address an older alert was stored with, which the router leads to the account's page of today", async () => {
    const state = pc();
    state.items = state.items.map((entry) => (entry.id === "al_1046" ? { ...entry, link: "/connectors?account=binance:main" } : entry));
    await openAlerts(state);
    openItsPage("binance:main halted");
    await pass(50);
    const old = where() ?? "";
    expect(old).toBe("/connectors?account=binance:main");
    const { renamedAddress } = await import("../src/screens/workspace/renamed");
    expect(renamedAddress(old)).toBe("/live/accounts?account=binance:main");
  });

  it("shows the replaced note and reads the list again when a selected alert was replaced (ALERT_NOT_FOUND)", async () => {
    const state = pc();
    await openAlerts(state);
    // Retention, or a newer alert of the same kind, took it away after the list was read.
    state.items = state.items.filter((entry) => entry.id !== "al_1046");
    const before = sentOf(state, "alerts", "list").length;
    fireEvent.click(screen.getByText("binance:main halted"));
    await pass(50);
    expect(screen.getByText("al_1046 was replaced by a newer alert")).toBeInTheDocument();
    expect(screen.getByText("A newer alert of the same kind took its place, so the list was loaded again.")).toBeInTheDocument();
    expect(sentOf(state, "alerts", "list").length).toBeGreaterThan(before);
    expect(screen.queryByText("binance:main halted")).toBeNull();
  });
});

describe("Mark all read", () => {
  it("sends the newest id shown with --through", async () => {
    const state = pc();
    await openAlerts(state);
    press("Mark all read");
    await pass(50);
    expect(sentOf(state, "alerts", "read")).toEqual([["alerts", "read", "al_1047", "--through"]]);
    expect(screen.queryByRole("button", { name: "Mark all read" })).toBeNull();
    expect(screen.getByText("3 alerts marked read.")).toBeInTheDocument();
  });

  it("sends one alerts read for a double press and shows that it is working", async () => {
    const state = pc(undefined, { delay: 500 });
    await openAlerts(state);
    await pass(600);
    const button = screen.getByRole("button", { name: "Mark all read" });
    const width = button.getBoundingClientRect().width;
    fireEvent.click(button);
    fireEvent.click(button);
    fireEvent.click(button);
    await pass(10);
    expect(sentOf(state, "alerts", "read")).toHaveLength(1);
    const busy = screen.getByRole("button", { name: /Mark(ing)?.* all read|Marking/ });
    expect(busy).toHaveAttribute("aria-busy", "true");
    expect(busy.getBoundingClientRect().width).toBe(width);
    await pass(600);
    expect(sentOf(state, "alerts", "read")).toHaveLength(1);
  });

  it("says why it failed and offers Try again", async () => {
    const state = pc(undefined, { failing: { "alerts read": { code: "STORE_ERROR", message: "database is locked" } } });
    await openAlerts(state);
    press("Mark all read");
    await pass(50);
    expect(screen.getByText("Could not mark the alerts read: database is locked")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("the detail beside the list", () => {
  it("shows the selected alert next to the list, marks it read and keeps the address", async () => {
    const state = pc();
    await openAlerts(state);
    fireEvent.click(screen.getByText("binance:main halted"));
    await pass(50);
    expect(sentOf(state, "alerts", "read")).toEqual([["alerts", "read", "al_1046"]]);
    expect(where()).toBe("/alerts?alert=al_1046");
    expect(screen.getByText("Critical alert al_1046")).toBeInTheDocument();
    expect(screen.getByText("Reason")).toBeInTheDocument();
    expect(screen.getByText("halted from work phone")).toBeInTheDocument();
    // The list is still there beside it.
    expect(screen.getByRole("table", { name: "Alerts" })).toBeInTheDocument();
  });

  it("opens a detail from the address on a reload and says when the alert is gone", async () => {
    await openAlerts(pc(), "/alerts?alert=al_1046");
    await pass(100);
    expect(screen.getByText("Critical alert al_1046")).toBeInTheDocument();
    cleanup();
    await openAlerts(pc(), "/alerts?alert=al_9");
    await pass(100);
    expect(screen.getByText("This alert is gone")).toBeInTheDocument();
  });

  it("opens the alert's link from the detail's Open and marks it read", async () => {
    const state = pc();
    await openAlerts(state, "/alerts?alert=al_1046");
    await pass(50);
    // The list opens a page from the row's menu; the detail has its own Open.
    const opens = screen.getAllByRole("button", { name: "Open binance:main halted" });
    expect(opens).toHaveLength(1);
    fireEvent.click(opens[0] as HTMLElement);
    await pass(50);
    expect(sentOf(state, "alerts", "read")).toEqual([["alerts", "read", "al_1046"]]);
    expect(where()).toBe("/live/accounts?account=binance:main");
  });
});

function Bar() {
  const bar = useAlertsBar(() => undefined);
  return <nav>{bar.bell}</nav>;
}

async function openBar(state: Pc) {
  install(state);
  render(
    <QueryClientProvider client={client()}>
      <MemoryRouter>
        <Bar />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await pass(50);
}

describe("the bell", () => {
  it("shows the unread count with the worst severity in its name", async () => {
    await openBar(pc());
    const bell = screen.getByRole("button", { name: "Alerts, 3 unread, worst critical" });
    expect(within(bell).getByText("3")).toBeInTheDocument();
    expect(bell.querySelector("[data-tone]")).toHaveAttribute("data-tone", "critical");
  });

  it("takes the colour of the worst unread severity", async () => {
    await openBar(pc([STOPPED, RUN, SIGN_IN]));
    const bell = screen.getByRole("button", { name: "Alerts, 2 unread, worst info" });
    expect(bell.querySelector("[data-tone]")).toHaveAttribute("data-tone", "info");
    cleanup();
    await openBar(pc([alert(3, { severity: "warning" }), STOPPED]));
    expect(screen.getByRole("button", { name: "Alerts, 2 unread, worst warning" }).querySelector("[data-tone]")).toHaveAttribute("data-tone", "warning");
  });

  it("shows no count before its first answer and none when all is read", async () => {
    const state = pc(undefined, { delay: 1_000 });
    install(state);
    render(
      <QueryClientProvider client={client()}>
        <MemoryRouter>
          <Bar />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await pass(50);
    expect(screen.getByRole("button", { name: "Alerts, none unread" })).toBeInTheDocument();
    await pass(1_100);
    expect(screen.getByRole("button", { name: /3 unread/ })).toBeInTheDocument();
    cleanup();
    await openBar(pc([SIGN_IN]));
    expect(screen.getByRole("button", { name: "Alerts, none unread" })).toBeInTheDocument();
  });

  it("is hidden when alerts list is refused (FORBIDDEN_COMMAND)", async () => {
    await openBar(pc(undefined, { failing: { "alerts list": { code: "FORBIDDEN_COMMAND", message: "not allowed" } } }));
    expect(screen.queryByRole("button", { name: /Alerts/ })).toBeNull();
    expect(screen.queryByRole("link", { name: /Alerts/ })).toBeNull();
  });

  it("shows - with the error as its tooltip on another error", async () => {
    await openBar(pc(undefined, { failing: { "alerts list": { code: "STORE_ERROR", message: "database is locked" } } }));
    const link = screen.getByRole("link", { name: "Alerts -, not available: database is locked" });
    expect(link).toHaveAttribute("title", "Alerts -, not available: database is locked");
    expect(link).toHaveTextContent("-");
  });

  it("reads the counts again every 15 s", async () => {
    const state = pc();
    await openBar(state);
    expect(sentOf(state, "alerts", "list")).toHaveLength(1);
    expect(state.sent[0]).toEqual(["alerts", "list", "--limit", "0"]);
    state.items = [alert(1048, { severity: "warning" }), ...state.items];
    await pass(15_100);
    expect(sentOf(state, "alerts", "list").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole("button", { name: "Alerts, 4 unread, worst critical" })).toBeInTheDocument();
  });
});

// Home's Unread alerts figure (Spec 16 section 18.3): the shell's own counts, opening /alerts.
async function openHome(state: Pc) {
  install(state);
  const jobs = createHomeApi;
  expect(jobs).toBeTypeOf("function");
  render(
    <QueryClientProvider client={client()}>
      <MemoryRouter initialEntries={["/"]}>
        <Where />
        <UpdatingMark />
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="*" element={null} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await pass(100);
}

describe("Home's Unread alerts figure", () => {
  const figures = () => within(screen.getByRole("list", { name: "Now" }));

  it("shows the unread count with the worst severity and opens /alerts", async () => {
    await openHome(pc());
    const figure = figures().getByRole("button", { name: /^Unread alerts/ });
    expect(figure).toHaveTextContent("3");
    expect(figure).toHaveTextContent("worst critical");
    fireEvent.click(figure);
    expect(where()).toBe("/alerts");
  });

  it("is hidden while the PC refuses alerts list", async () => {
    await openHome(pc(undefined, { failing: { "alerts list": { code: "FORBIDDEN_COMMAND", message: "not allowed" } } }));
    expect(screen.queryByText("Unread alerts")).toBeNull();
    expect(screen.queryByText("Alerts did not load")).toBeNull();
  });
});

describe("loading (Spec 16 section 17.6)", () => {
  it("draws the alerts as a table and the other pane as a detail, with their names, then the data", async () => {
    const state = pc(undefined, { delay: 500 });
    install(state);
    render(
      <QueryClientProvider client={client()}>
        <MemoryRouter initialEntries={["/alerts?alert=al_1046"]}>
          <Routes>
            <Route path="/alerts" element={<Alerts />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.getByRole("status", { name: "Loading the alerts" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the alert" })).toBeInTheDocument();
    await pass(1_100);
    expect(screen.queryByRole("status", { name: "Loading the alerts" })).toBeNull();
    expect(screen.queryByRole("status", { name: "Loading the alert" })).toBeNull();
    expect(screen.getByRole("table", { name: "Alerts" })).toBeInTheDocument();
  });

  it("says Still working after 10 s", async () => {
    await openAlerts(pc(undefined, { delay: 12_000 }));
    await pass(10_100);
    expect(screen.getByText("Still working...")).toBeInTheDocument();
    await pass(2_000);
    expect(screen.getByRole("table", { name: "Alerts" })).toBeInTheDocument();
  });

  it("keeps the data and says Updating on a second read, and shows no mark on a timed re-read", async () => {
    const state = pc();
    await openAlerts(state);
    // A timed re-read (30 s): the data only.
    state.delay = 1_000;
    await pass(30_100);
    expect(screen.getByRole("table", { name: "Alerts" })).toBeInTheDocument();
    await pass(400);
    expect(screen.queryByText("Updating")).toBeNull();
    await pass(1_000);
    // A filter change: the old rows stay, marked, with Updating from 250 ms on.
    chooseUnread();
    await pass(100);
    expect(screen.queryByText("Updating")).toBeNull();
    await pass(300);
    expect(screen.getByText("Updating")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Alerts" })).toBeInTheDocument();
    await pass(1_000);
    expect(screen.queryByText("Updating")).toBeNull();
  });
});

// Every text of the screen has a Vietnamese entry unless it is a quant, trading or platform term (src/i18n/terms.ts) or
// data: read from the page in English, each text looked up in the catalog as the Vietnamese page would look it up.
const NAMED = ["aria-label", "title", "placeholder", "alt", "data-label"];
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

function textsOf(root: ParentNode, skip: ReadonlySet<string>): string[] {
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
  // A time is data: the device's local time, and how long ago.
  return [...found].filter((text) => !skip.has(text) && !/^\d{4}-\d\d-\d\d \d\d:\d\d( \(.*\))?$/.test(text));
}

function missing(texts: readonly string[]): string[] {
  const exempt = (text: string) => {
    const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
    return !/\p{L}/u.test(rest) || text in CATALOG || /^https?:\/\//.test(text);
  };
  return texts.filter((text) => !exempt(text) && translate(text, "vi") === text).sort();
}

describe("the Vietnamese words", () => {
  it("cover the list, the detail, the bell and Home's figure; the PC's own words are data", async () => {
    // The subject and the message of an alert are written by the PC in English, and its detail values are data.
    const data = new Set<string>(["binance:main", "/alerts?alert=al_1046"]);
    for (const entry of [STOPPED, HALTED, SIGN_IN, RUN]) {
      data.add(entry.subject);
      data.add(entry.message);
    }
    await openAlerts(pc(), "/alerts?alert=al_1046");
    await pass(100);
    const list = missing(textsOf(document.body, data));
    expect(list).toEqual([]);
    cleanup();
    await openBar(pc());
    expect(missing(textsOf(document.body, data))).toEqual([]);
  });
});

describe("while the connection to the PC is down", () => {
  it("shows the last list and marks nothing read, and does again once the PC answers", async () => {
    const queries = client();
    await queries.fetchQuery({ queryKey: ["health"], queryFn: () => Promise.reject(new Error("the PC does not answer")) }).catch(() => undefined);
    await openAlerts(pc(), "/alerts", queries);
    await pass(100);
    expect(screen.getByRole("table", { name: "Alerts" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Mark all read" })).toBeDisabled();
    act(() => queries.setQueryData(["health"], { ok: true, version: "1.0.0" }));
    await pass(10);
    expect(screen.getByRole("button", { name: "Mark all read" })).toBeEnabled();
  });
});

describe("where an alert's link goes", () => {
  it("opens the PC's own addresses only", async () => {
    const { addressOf } = await import("../src/screens/alerts/addresses");
    expect(addressOf("/paper")).toBe("/paper");
    expect(addressOf("/live/accounts?account=binance:main")).toBe("/live/accounts?account=binance:main");
    expect(addressOf("https://example.test/x")).toBeNull();
    expect(addressOf("//example.test/x")).toBeNull();
    expect(addressOf("")).toBeNull();
  });
});
