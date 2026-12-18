import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, renderHook } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { notify } from "../src/api/desktop";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import { deliver, noticeOf, notifyDesktop, splitFresh } from "../src/components/alerts/notify";
import { useAlertNotifications } from "../src/components/alerts/useAlertNotifications";
import type { Alert, AlertsCounts } from "../src/design/contract/alerts";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";
import { moreLine } from "../src/screens/workspace/toasts";

// The notification rules of Spec 16 section 18.34: the first answer after a start only records `newest`; a later `newest`
// (the numbers after `al_` compare) reads the unread alerts and notifies each new warning or critical alert once, at most
// three at once and then one line "and N more"; an info alert changes only the badge. The desktop app notifies through
// the system (`app_notify`), the browser shows a toast. The mark is this window's, in memory.

const invoke = vi.hoisted(() => vi.fn());
vi.mock("@tauri-apps/api/core", () => ({ invoke }));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code: "STORE_ERROR", message } });

const alert = (n: number, severity: Alert["severity"] = "warning", over: Partial<Alert> = {}): Alert => ({
  id: `al_${n}`,
  kind: "run_failed",
  severity,
  subject: `Subject ${n}`,
  message: `Message ${n}`,
  time: "2026-12-06T09:00:00Z",
  read: false,
  read_at: null,
  count: 1,
  ref: `r_${n}`,
  link: `/research/runs/r_${n}`,
  details: {},
  ...over,
});

const counts = (newest: string | null, unread = 1): AlertsCounts => ({ unread, worst: "warning", newest });

interface Pc {
  /** The unread alerts `alerts list --unread` answers, newest first. */
  unread: Alert[];
  sent: string[][];
  failList: boolean;
}

function install(state: Pc): void {
  const transport: Transport = {
    async run(argv) {
      state.sent.push(argv);
      if (argv[0] === "alerts" && argv[1] === "list") return state.failList ? fail("database is locked") : ok({ unread: state.unread.length, total: state.unread.length, worst: "warning", newest: state.unread[0]?.id ?? null, next: null, items: state.unread });
      if (argv[0] === "alerts" && argv[1] === "read") return ok({ marked: 1, unread: 0, worst: null, newest: null });
      return fail(`unexpected ${argv.join(" ")}`);
    },
    stream: () => ({ cancel() {}, done: Promise.resolve(ok({})) }),
  };
  setTransport(transport);
}

const listed = (state: Pc) => state.sent.filter((argv) => argv[0] === "alerts" && argv[1] === "list");

function mount(state: Pc, first: AlertsCounts | null, navigate: (address: string) => void = () => undefined) {
  install(state);
  const wrapper = ({ children }: { children: ReactNode }) =>
    createElement(QueryClientProvider, { client: new QueryClient({ defaultOptions: { queries: { retry: false } } }) }, children);
  return renderHook(({ at }: { at: AlertsCounts | null }) => useAlertNotifications(at, navigate), { wrapper, initialProps: { at: first } });
}

async function settle(ms = 50) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

const markDesktop = (on: boolean) => {
  if (on) {
    Object.defineProperty(window, "__TAURI_INTERNALS__", { value: {}, configurable: true });
  } else {
    Reflect.deleteProperty(window, "__TAURI_INTERNALS__");
  }
};

beforeEach(() => {
  vi.useFakeTimers();
  invoke.mockReset();
  invoke.mockResolvedValue(undefined);
  markDesktop(false);
});
afterEach(() => {
  cleanup();
  setTransport(null);
  markDesktop(false);
  vi.useRealTimers();
});

describe("the first answer after a start", () => {
  it("only records newest: an old alert never pops up", async () => {
    const state: Pc = { unread: [alert(10, "critical")], sent: [], failList: false };
    const view = mount(state, counts("al_10"));
    await settle();
    expect(listed(state)).toHaveLength(0);
    expect(view.result.current.alerts).toEqual([]);
    // The same newest again changes nothing.
    view.rerender({ at: { ...counts("al_10"), unread: 2 } });
    await settle();
    expect(listed(state)).toHaveLength(0);
    expect(view.result.current.alerts).toEqual([]);
  });

  it("waits for the first answer: no counts yet reads nothing", async () => {
    const state: Pc = { unread: [], sent: [], failList: false };
    const view = mount(state, null);
    await settle();
    expect(state.sent).toEqual([]);
    view.rerender({ at: counts("al_10") });
    await settle();
    expect(listed(state)).toHaveLength(0);
  });

  it("records a start with nothing in the store, so the first alert is new", async () => {
    const state: Pc = { unread: [alert(1, "warning")], sent: [], failList: false };
    const view = mount(state, counts(null, 0));
    await settle();
    view.rerender({ at: counts("al_1") });
    await settle();
    expect(listed(state)).toEqual([["alerts", "list", "--unread", "--limit", "20"]]);
    expect(view.result.current.alerts.map((entry) => entry.id)).toEqual(["al_1"]);
  });
});

describe("a later newest", () => {
  it("reads the unread alerts and gives a toast to each new warning and critical one, once", async () => {
    const state: Pc = { unread: [alert(12, "warning"), alert(11, "critical"), alert(10, "critical")], sent: [], failList: false };
    const view = mount(state, counts("al_10"));
    await settle();
    view.rerender({ at: counts("al_12", 3) });
    await settle();
    expect(listed(state)).toEqual([["alerts", "list", "--unread", "--limit", "20"]]);
    // al_10 is the one the window started with: not new.
    expect(view.result.current.alerts.map((entry) => entry.id)).toEqual(["al_12", "al_11"]);
    expect(view.result.current.more).toBe(0);
    // The next poll with the same newest asks nothing and adds nothing.
    view.rerender({ at: { ...counts("al_12", 3) } });
    await settle(15_000);
    expect(listed(state)).toHaveLength(1);
    expect(view.result.current.alerts).toHaveLength(2);
  });

  it("compares the numbers after al_, not the text: al_100 is later than al_99", async () => {
    const state: Pc = { unread: [alert(100, "critical"), alert(99, "critical")], sent: [], failList: false };
    const view = mount(state, counts("al_99"));
    await settle();
    view.rerender({ at: counts("al_100") });
    await settle();
    expect(listed(state)).toHaveLength(1);
    expect(view.result.current.alerts.map((entry) => entry.id)).toEqual(["al_100"]);
  });

  it("does not read the list for an older or equal newest", async () => {
    const state: Pc = { unread: [], sent: [], failList: false };
    const view = mount(state, counts("al_100"));
    await settle();
    view.rerender({ at: counts("al_99") });
    await settle();
    expect(listed(state)).toHaveLength(0);
  });

  it("changes only the badge for an info alert: nothing to notify", async () => {
    const state: Pc = { unread: [alert(11, "info"), alert(10, "info")], sent: [], failList: false };
    const view = mount(state, counts("al_10"));
    await settle();
    view.rerender({ at: counts("al_11", 2) });
    await settle();
    expect(view.result.current.alerts).toEqual([]);
    invoke.mockClear();
    expect(invoke).not.toHaveBeenCalled();
    // The mark moved: the info alert is not offered again after a later one.
    state.unread = [alert(12, "warning"), alert(11, "info")];
    view.rerender({ at: counts("al_12", 2) });
    await settle();
    expect(view.result.current.alerts.map((entry) => entry.id)).toEqual(["al_12"]);
  });

  it("shows at most three toasts and counts the rest for the line and N more", async () => {
    const many = [15, 14, 13, 12, 11].map((n) => alert(n, n % 2 ? "critical" : "warning"));
    const state: Pc = { unread: [...many, alert(10, "critical")], sent: [], failList: false };
    const view = mount(state, counts("al_10"));
    await settle();
    view.rerender({ at: counts("al_15", 6) });
    await settle();
    expect(view.result.current.alerts.map((entry) => entry.id)).toEqual(["al_15", "al_14", "al_13"]);
    expect(view.result.current.more).toBe(2);
    expect(moreLine(view.result.current.more)).toBe("and 2 more");
    // Closing one makes room for the next of the five.
    act(() => view.result.current.onDismiss("al_15"));
    expect(view.result.current.alerts.map((entry) => entry.id)).toEqual(["al_14", "al_13", "al_12"]);
    expect(view.result.current.more).toBe(1);
  });

  it("does not bring a dismissed toast back at the next poll", async () => {
    const state: Pc = { unread: [alert(11, "critical"), alert(10, "info")], sent: [], failList: false };
    const view = mount(state, counts("al_10"));
    await settle();
    view.rerender({ at: counts("al_11") });
    await settle();
    act(() => view.result.current.onDismiss("al_11"));
    view.rerender({ at: { ...counts("al_11") } });
    await settle(15_000);
    expect(view.result.current.alerts).toEqual([]);
  });

  it("asks again at the next poll when the list did not come", async () => {
    const state: Pc = { unread: [alert(11, "critical")], sent: [], failList: true };
    const view = mount(state, counts("al_10"));
    await settle();
    view.rerender({ at: counts("al_11") });
    await settle();
    expect(listed(state)).toHaveLength(1);
    expect(view.result.current.alerts).toEqual([]);
    state.failList = false;
    await settle(15_100);
    expect(listed(state)).toHaveLength(2);
    expect(view.result.current.alerts.map((entry) => entry.id)).toEqual(["al_11"]);
  });
});

describe("a toast", () => {
  it("opens its alert on a click: reads it and goes to its link, and closes", async () => {
    const state: Pc = { unread: [alert(11, "critical", { link: "/live/accounts?account=binance:main" }), alert(10, "info")], sent: [], failList: false };
    const navigate = vi.fn();
    const view = mount(state, counts("al_10"), navigate);
    await settle();
    view.rerender({ at: counts("al_11") });
    await settle();
    const shown = view.result.current.alerts[0] as Alert;
    act(() => view.result.current.onOpen(shown));
    await settle();
    expect(state.sent.filter((argv) => argv[1] === "read")).toEqual([["alerts", "read", "al_11"]]);
    expect(navigate).toHaveBeenCalledWith("/live/accounts?account=binance:main");
    expect(view.result.current.alerts).toEqual([]);
  });
});

describe("the desktop app", () => {
  it("calls app_notify for each new alert in the system's words, and shows no toast", async () => {
    markDesktop(true);
    const state: Pc = { unread: [alert(12, "critical", { subject: "binance:main halted", message: "Reason: halted from work phone." }), alert(11, "info"), alert(10, "warning")], sent: [], failList: false };
    const view = mount(state, counts("al_10"));
    await settle();
    view.rerender({ at: counts("al_12", 3) });
    await settle();
    expect(invoke).toHaveBeenCalledTimes(1);
    expect(invoke).toHaveBeenCalledWith("app_notify", { title: "Critical: binance:main halted", body: "Reason: halted from work phone." });
    expect(view.result.current.alerts).toEqual([]);
    // Once: the same newest again notifies nothing more.
    view.rerender({ at: { ...counts("al_12", 3) } });
    await settle(15_000);
    expect(invoke).toHaveBeenCalledTimes(1);
  });

  it("notifies at most three, then one line and N more", async () => {
    markDesktop(true);
    const state: Pc = { unread: [14, 13, 12, 11, 10].map((n) => alert(n, "warning")), sent: [], failList: false };
    const view = mount(state, counts("al_9"));
    await settle();
    view.rerender({ at: counts("al_14", 5) });
    await settle();
    expect(invoke.mock.calls.map((call) => call[1])).toEqual([
      { title: "Warning: Subject 14", body: "Message 14" },
      { title: "Warning: Subject 13", body: "Message 13" },
      { title: "Warning: Subject 12", body: "Message 12" },
      { title: "and 2 more", body: "" },
    ]);
  });

  it("notifies nothing for an info alert and ignores a refusal of the system", async () => {
    markDesktop(true);
    invoke.mockRejectedValue("the notification service is not running");
    await expect(notifyDesktop([alert(1, "critical")])).resolves.toBeUndefined();
    invoke.mockClear();
    const state: Pc = { unread: [alert(11, "info"), alert(10, "info")], sent: [], failList: false };
    const view = mount(state, counts("al_10"));
    await settle();
    view.rerender({ at: counts("al_11") });
    await settle();
    expect(invoke).not.toHaveBeenCalled();
  });
});

describe("notify.ts", () => {
  it("sends the app's command app_notify with the title and the body", async () => {
    await notify("Critical: x", "y");
    expect(invoke).toHaveBeenCalledWith("app_notify", { title: "Critical: x", body: "y" });
  });

  it("takes the desktop path in the app and the toast path in a browser", async () => {
    const toast = vi.fn();
    markDesktop(false);
    expect(deliver([alert(1, "critical")], toast)).toBe(false);
    expect(toast).toHaveBeenCalledTimes(1);
    expect(invoke).not.toHaveBeenCalled();
    toast.mockClear();
    markDesktop(true);
    expect(deliver([alert(1, "critical")], toast)).toBe(true);
    await settle();
    expect(toast).not.toHaveBeenCalled();
    expect(invoke).toHaveBeenCalledWith("app_notify", { title: "Critical: Subject 1", body: "Message 1" });
  });

  it("splits the newest first into three and the rest", () => {
    const split = splitFresh([alert(1), alert(4), alert(2), alert(3)]);
    expect(split.shown.map((entry) => entry.id)).toEqual(["al_4", "al_3", "al_2"]);
    expect(split.more).toBe(1);
  });

  it("writes the title as the severity and the subject, and the body as the PC's message", () => {
    expect(noticeOf(alert(5, "critical", { subject: "binance:main halted", message: "m" }))).toEqual({ title: "Critical: binance:main halted", body: "m" });
    expect(noticeOf(alert(6, "warning"))).toEqual({ title: "Warning: Subject 6", body: "Message 6" });
  });
});

describe("the Vietnamese words of the toasts", () => {
  it("have an entry for every text the toast draws", () => {
    const words = ["Open", "Dismiss", "New alerts", "Critical", "Warning", "and 3 more"];
    const exempt = (text: string) => {
      const rest = [...TERMS].reduce((left, term) => left.replace(new RegExp(`\\b${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`, "giu"), " "), text);
      return !/\p{L}/u.test(rest) || text in CATALOG;
    };
    const lacking = words.filter((text) => !exempt(text) && translate(text, "vi") === text);
    expect(lacking).toEqual([]);
  });
});
