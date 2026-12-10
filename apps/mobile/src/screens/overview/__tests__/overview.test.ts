import type { AlertsCounts } from "../../../design/contract/alerts";
import type { ErrorView } from "../../../design/contract/common";
import type { LiveAccount, PaperSummary, RecentRun } from "../../../design/contract/overview";
import { emptyState, errorState, fullState, loadingState } from "../../shared/state";
import { alertsForbidden, bellOf } from "../alertsModel";
import { liveSummary, needsSignInTitle, canHalt } from "../home";
import { CARDS, alertsStateOf, anySlow, firstError, liveCounts, loadingCards, overviewMode, type OverviewCards } from "../overview";

const AT = "2026-12-10T10:00:00Z";
const error = (code = "NETWORK"): ErrorView => ({ code, message: `${code} message`, problems: [], retryable: true, command: null });
const accounts: LiveAccount[] = [
  { key: "a", environment: "LIVE", status: "live" },
  { key: "b", environment: "SANDBOX", status: "halted" },
  { key: "c", environment: "SANDBOX", status: "needs_auth" },
  { key: "d", environment: "SANDBOX", status: "ready" },
];
const PAPER: PaperSummary = { state: "running", session_id: "s", equity: 1, drawdown: 0, last_bar: AT, alpha: "x", curve: null };
const COUNTS: AlertsCounts = { unread: 3, worst: "warning", newest: "a3" };

const cards = (overrides: Partial<OverviewCards> = {}): OverviewCards => ({
  live: fullState(accounts, AT),
  paper: fullState(PAPER, AT),
  recent: fullState<RecentRun[]>([], AT),
  alerts: fullState(COUNTS, AT),
  ...overrides,
});

describe("Home has the sources the phone can read", () => {
  it("has the accounts, paper, the latest runs and the alerts, and no jobs", () => {
    expect(CARDS).toEqual(["live", "paper", "recent", "alerts"]);
  });
});

describe("what the whole screen shows", () => {
  it("shows the placeholders while the PC's sources load, whatever the alerts say", () => {
    const loading = cards({ live: loadingState(), paper: loadingState(), recent: loadingState() });
    expect(overviewMode(loading)).toBe("loading");
    expect(overviewMode({ ...loading, paper: fullState(PAPER, AT) })).toBe("cards");
  });

  it("shows one error when every source of the PC failed, whatever the alerts say", () => {
    const failed = cards({ live: errorState(error()), paper: errorState(error("TIMEOUT")), recent: errorState(error()) });
    expect(overviewMode(failed)).toBe("error");
    expect(firstError(failed)?.code).toBe("NETWORK");
    expect(overviewMode({ ...failed, paper: fullState(PAPER, AT) })).toBe("cards");
  });

  it("keeps the old data on a failed refresh, so that is not an error screen", () => {
    expect(overviewMode(cards({ live: errorState(error(), fullState(accounts, AT)) }))).toBe("cards");
  });

  it("says where to start only when the PC has no account, no paper session and no run", () => {
    const none = cards({ live: emptyState([], AT), paper: emptyState({ ...PAPER, state: "none" }, AT), recent: emptyState([], AT) });
    expect(overviewMode(none)).toBe("empty");
    expect(overviewMode({ ...none, recent: fullState([], AT) })).toBe("cards");
  });

  it("says the whole screen is slow when a source that loads has taken long", () => {
    expect(anySlow(loadingCards())).toBe(false);
    expect(anySlow(loadingCards(true))).toBe(true);
    expect(anySlow(cards())).toBe(false);
  });
});

describe("the alerts' counts as a source of Home", () => {
  it("is loading until the app's poll answered", () => {
    expect(alertsStateOf(null, "loading", AT).status).toBe("loading");
  });

  it("is full with unread alerts and empty without", () => {
    expect(alertsStateOf(COUNTS, "ready", AT).status).toBe("full");
    expect(alertsStateOf({ unread: 0, worst: null, newest: null }, "ready", AT).status).toBe("empty");
  });

  it("keeps the last counts, marked stale, when a poll failed", () => {
    const state = alertsStateOf(COUNTS, "error", AT);
    expect(state.data).toEqual(COUNTS);
    expect(state.stale).toBe(true);
    expect(alertsStateOf(null, "error", AT).status).toBe("error");
  });

  it("is the error FORBIDDEN_COMMAND for a PC without alerts", () => {
    const state = alertsStateOf(null, "forbidden", AT);
    expect(alertsForbidden(state)).toBe(true);
    expect(bellOf(state, true).hidden).toBe(true);
  });
});

describe("the bell", () => {
  it("shows the count and the worst severity, and dims with the last count when the link is down", () => {
    expect(bellOf(fullState(COUNTS, AT), true)).toEqual({ hidden: false, unread: 3, worst: "warning", dimmed: false });
    expect(bellOf(fullState(COUNTS, AT), false).dimmed).toBe(true);
    expect(bellOf(alertsStateOf(COUNTS, "error", AT), true)).toMatchObject({ unread: 3, dimmed: true });
  });

  it("has no badge before the first answer", () => {
    expect(bellOf(loadingState(), true)).toEqual({ hidden: false, unread: 0, worst: null, dimmed: false });
  });
});

describe("the accounts in words", () => {
  it("counts each status and leaves out a part at 0", () => {
    expect(liveCounts(accounts)).toEqual({ live: 1, halted: 1, needsAuth: 1, ready: 1 });
    expect(liveSummary(accounts)).toBe("1 trading, 1 halted, 1 needs sign-in, 1 ready");
    expect(liveSummary([])).toBe("");
    expect(liveSummary([accounts[2]!, { ...accounts[2]!, key: "e" }])).toBe("2 need sign-in");
  });

  it("titles the sign-in notice", () => {
    expect(needsSignInTitle(1)).toBe("1 account needs sign-in");
    expect(needsSignInTitle(2)).toBe("2 accounts need sign-in");
  });

  it("offers a halt for an account that is not halted (NEXT-52 adds the button)", () => {
    expect(canHalt({ status: "ready" })).toBe(true);
    expect(canHalt({ status: "halted" })).toBe(false);
  });
});
