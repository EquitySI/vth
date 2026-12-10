import { AppState } from "react-native";
import { act, cleanup, fireEvent, screen, within } from "@testing-library/react-native";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { GroupCard, Skeleton, UpdatingMark } from "../../../design/primitives";
import { UPDATING_WAIT_MS } from "../../../design/primitives/updatingmark";
import { CommandError, RemoteError } from "../../../api/errors";
import type { ConnectorAccount, PaperStatus, Run } from "../../../api/types";
import { useConnection } from "../../../connection/provider";
import { useAlertCounts } from "../../../features/alerts/AlertCountsProvider";
import { setWidth } from "../../app-shell/__tests__/width";
import { Overview } from "../Overview";
import { PAPER_REFRESH_MS, RECENT_REFRESH_MS } from "../overview";

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return {
    // The tab is focused while it is mounted; `blur` below stops it.
    useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]),
    useRouter: jest.fn(),
  };
});
jest.mock("../../../connection/provider", () => ({ useConnection: jest.fn() }));
jest.mock("../../../features/alerts/AlertCountsProvider", () => ({ useAlertCounts: jest.fn() }));

// Home (S-03, Spec 30 section 6.10.2): three figures, the live accounts and the five latest runs from the PC, each
// source on its own.

const account = (key: string, overrides: Partial<ConnectorAccount> = {}): ConnectorAccount => ({
  key,
  connector: "demo",
  account: key,
  environment: "SANDBOX",
  version: 1,
  fields: [],
  session: { present: true, expires_at: null },
  pending: null,
  authenticated_at: "2026-12-01T00:00:00Z",
  live_enabled: false,
  max_order_value: null,
  max_orders_per_day: null,
  max_notional_per_day: null,
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
  halted: false,
  ...overrides,
});

const run = (id: string, alpha = "momentum"): Run => ({
  id,
  kind: "backtest",
  alpha,
  source_hash: null,
  dataset: "d",
  profile: "p",
  state: "succeeded",
  created: new Date().toISOString(),
  duration_ms: 10,
  error: null,
  dataset_fingerprint: null,
  request: {},
  metrics: { total_return: 0.12, sharpe_ratio: 1.4 },
  diagnostics: null,
  events: null,
});

const PAPER: PaperStatus = {
  session: {
    id: "s1",
    started_at: "2026-12-01T00:00:00Z",
    alpha: "carry",
    params: "",
    profile: "p",
    feed: "f",
    interval: "1h",
    config: "",
    risk: "",
    max_order_value: null,
    max_orders_per_bar: 1,
  },
  control_state: "running",
  flatten_on_stop: false,
  stop_file: false,
  last_bar: "2026-12-02T01:00:00Z",
  equity: 101234.5,
  cash: 1000,
  drawdown: -0.02,
  positions: [],
  counts: { bars: 3, fills: 1, decisions: 2 },
  events: [],
};

type Answer = () => Promise<unknown>;
const ok = (data: unknown): Answer => () => Promise.resolve({ ok: true, schema: "vt.test.v1", data });

const answers: Record<string, Answer> = {};
const ACCOUNTS = "connectors accounts";
const PAPER_KEY = "paper status";
const RUNS = "runs list";
const run$ = jest.fn((argv: string[]) => answers[argv.slice(0, 2).join(" ")]?.() ?? Promise.reject(new Error("no answer")));

function defaults() {
  answers[ACCOUNTS] = ok({ accounts: [account("demo:a"), account("demo:b", { live_enabled: true, environment: "LIVE" })] });
  answers[PAPER_KEY] = ok(PAPER);
  answers[RUNS] = ok({ total: 6, page: 1, page_size: 5, items: ["r1", "r2", "r3", "r4", "r5"].map((id) => run(id)) });
}

let appStateHandlers: ((state: string) => void)[] = [];
let restoreAppState: (() => void) | undefined;

/** `AppState.currentState` as the app reads it when it opens (the jest setup of React Native makes it a function). */
function setAppState(current: string) {
  const original = AppState.currentState;
  Object.defineProperty(AppState, "currentState", { value: current, configurable: true, writable: true });
  restoreAppState = () => Object.defineProperty(AppState, "currentState", { value: original, configurable: true, writable: true });
}

beforeEach(() => {
  jest.clearAllMocks();
  defaults();
  appStateHandlers = [];
  jest.spyOn(AppState, "addEventListener").mockImplementation(((_type: string, handler: (state: string) => void) => {
    appStateHandlers.push(handler);
    return { remove: () => (appStateHandlers = appStateHandlers.filter((h) => h !== handler)) };
  }) as never);
  (useConnection as jest.Mock).mockReturnValue({ state: "connected", transport: { run: run$, stream: jest.fn() } });
  (useAlertCounts as jest.Mock).mockReturnValue({ counts: { unread: 5, worst: "critical", newest: "a1" }, state: "ready", refresh: jest.fn() });
  setWidth(390);
});

afterEach(async () => {
  restoreAppState?.();
  restoreAppState = undefined;
  jest.restoreAllMocks();
  jest.useRealTimers();
  await cleanup();
});

const open = (onOpen = jest.fn()) => renderIn(<><Overview onOpen={onOpen} /><UpdatingMark /></>);
const figure = (label: string) => screen.getByRole("button", { name: new RegExp(`^${label}`) });
const calls = (key: string) => run$.mock.calls.filter(([argv]) => argv.slice(0, 2).join(" ") === key).length;

describe("Home's three figures, accounts and runs", () => {
  it("shows Live accounts, Paper and Unread alerts, and no jobs figure", async () => {
    await open();

    const live = within(figure("Live accounts"));
    expect(live.getByText("2")).toBeTruthy();
    const paper = within(figure("Paper"));
    expect(paper.getByText("Running")).toBeTruthy();
    expect(paper.getByText(/equity/)).toBeTruthy();
    const alerts = within(figure("Unread alerts"));
    expect(alerts.getByText("5")).toBeTruthy();
    expect(alerts.getByText("worst critical")).toBeTruthy();
    expect(screen.queryByText(/jobs?/i)).toBeNull();
  });

  it("lists the live accounts with their status", async () => {
    await open();

    expect(screen.getByRole("button", { name: /Open account demo:a$/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Open account demo:b$/ })).toBeTruthy();
    expect(screen.getByText("Live money")).toBeTruthy();
    expect(screen.getByText("Sandbox")).toBeTruthy();
  });

  it("lists the five latest runs and asks the PC for no more", async () => {
    await open();

    for (const id of ["r1", "r2", "r3", "r4", "r5"]) {
      expect(screen.getByRole("button", { name: new RegExp(`Open run ${id}$`) })).toBeTruthy();
    }
    expect(run$).toHaveBeenCalledWith(["runs", "list", "--page-size", "5"], expect.anything());
    expect(screen.getAllByRole("button", { name: /Open run r\d$/ })).toHaveLength(5);
  });

  it("opens each place from its figure and its rows", async () => {
    const onOpen = jest.fn();
    await open(onOpen);

    await fireEvent.press(figure("Live accounts"));
    await fireEvent.press(figure("Paper"));
    await fireEvent.press(figure("Unread alerts"));
    await fireEvent.press(screen.getByRole("button", { name: /Open run r1$/ }));

    expect(onOpen.mock.calls.map(([address]) => address)).toEqual(["/trading", "/paper", "/alerts", "/runs/r1"]);
  });

  it.each([
    ["the accounts", ACCOUNTS, "Live accounts did not load"],
    ["paper", PAPER_KEY, "Paper did not load"],
    ["the latest runs", RUNS, "Latest runs did not load"],
  ])("says %s did not load and keeps the others", async (_name, key, title) => {
    answers[key] = () => Promise.reject(new CommandError("STORE_ERROR", "The store is locked"));

    await open();

    expect(await screen.findByText(title)).toBeTruthy();
    expect(screen.getByText("The store is locked")).toBeTruthy();
    // The two other sources still show their data.
    const shown = [
      key !== ACCOUNTS ? screen.queryByRole("button", { name: /Open account demo:a$/ }) : null,
      key !== PAPER_KEY ? within(figure("Paper")).queryByText("Running") : null,
      key !== RUNS ? screen.queryByRole("button", { name: /Open run r1$/ }) : null,
    ].filter(Boolean);
    expect(shown).toHaveLength(2);
    expect(screen.queryByText("Home did not load")).toBeNull();
  });

  it("offers Try again for the source that failed, and reads only that one again", async () => {
    answers[RUNS] = () => Promise.reject(new RemoteError("NETWORK", "no route"));
    await open();
    expect(await screen.findByText("Latest runs did not load")).toBeTruthy();
    const before = { accounts: calls(ACCOUNTS), paper: calls(PAPER_KEY), runs: calls(RUNS) };

    answers[RUNS] = ok({ total: 1, page: 1, page_size: 5, items: [run("r9")] });
    await fireEvent.press(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("button", { name: /Open run r9$/ })).toBeTruthy();
    expect(calls(RUNS)).toBe(before.runs + 1);
    expect(calls(ACCOUNTS)).toBe(before.accounts);
    expect(calls(PAPER_KEY)).toBe(before.paper);
  });

  it("shows one error when every source failed, and the empty text for an empty PC", async () => {
    answers[ACCOUNTS] = () => Promise.reject(new RemoteError("SERVER", "boom"));
    answers[PAPER_KEY] = () => Promise.reject(new RemoteError("SERVER", "boom"));
    answers[RUNS] = () => Promise.reject(new RemoteError("SERVER", "boom"));
    // The alerts' counts are the app's own poll: they do not stop the screen saying the PC did not answer.
    await open();
    expect(await screen.findByText("Home did not load")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Live accounts/ })).toBeNull();
  });

  it("says where to start on a PC with no account, no paper session and no run", async () => {
    answers[ACCOUNTS] = ok({ accounts: [] });
    answers[PAPER_KEY] = () => Promise.reject(new CommandError("PAPER_ERROR", "no paper session"));
    answers[RUNS] = ok({ total: 0, page: 1, page_size: 5, items: [] });
    await open();

    expect(await screen.findByText("Nothing here yet.")).toBeTruthy();
    expect(screen.getByText("On the PC, choose Generate examples.")).toBeTruthy();
  });
});

describe("the bell of the alerts (Spec 30 section 14.9)", () => {
  it("is in a phone's header with the unread count and the worst severity", async () => {
    const onOpen = jest.fn();
    await open(onOpen);

    const bell = screen.getByRole("button", { name: "Alerts, 5 unread, worst critical" });
    await fireEvent.press(bell);
    expect(onOpen).toHaveBeenCalledWith("/alerts");
  });

  it("is not in a tablet's header: the side rail has it", async () => {
    setWidth(768);
    await open();
    expect(screen.queryByRole("button", { name: /^Alerts, / })).toBeNull();
  });

  it("shows no count at 0", async () => {
    (useAlertCounts as jest.Mock).mockReturnValue({ counts: { unread: 0, worst: null, newest: null }, state: "ready", refresh: jest.fn() });
    await open();
    expect(screen.getByRole("button", { name: /^Alerts/ })).toBeTruthy();
  });

  it("is hidden, with its figure, when the PC runs a vth without alerts (FORBIDDEN_COMMAND)", async () => {
    (useAlertCounts as jest.Mock).mockReturnValue({ counts: null, state: "forbidden", refresh: jest.fn() });
    await open();

    expect(screen.queryByRole("button", { name: /^Alerts/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Unread alerts/ })).toBeNull();
    expect(figure("Live accounts")).toBeTruthy();
  });
});

describe("while Home loads and while it reads again", () => {
  it("loads each list as the grouped skeleton of the app", async () => {
    // The reference: the kit's own grouped skeleton in a grouped card.
    await renderIn(
      <GroupCard>
        <Skeleton label="Loading" shape="grouped" rows={3} />
      </GroupCard>,
    );
    const reference = JSON.stringify(screen.getByLabelText("Loading").toJSON());
    await cleanup();

    answers[ACCOUNTS] = () => new Promise(() => undefined);
    answers[RUNS] = () => new Promise(() => undefined);
    await open();

    const accounts = JSON.stringify(screen.getByLabelText("Loading live accounts").toJSON());
    expect(accounts.replace("Loading live accounts", "Loading")).toBe(reference);
    const runs = screen.getByLabelText("Loading latest runs");
    expect(JSON.stringify(runs.toJSON()).replace("Loading latest runs", "Loading")).not.toBe("");
    // The paper figure has its own placeholder: a bar where the number will be.
    expect(screen.queryByText("Updating")).toBeNull();
  });

  it("keeps the data on a refresh the person asked for and says Updating", async () => {
    jest.useFakeTimers();
    await open();
    await act(async () => undefined);
    expect(screen.getByRole("button", { name: /Open run r1$/ })).toBeTruthy();

    let finish: (value: unknown) => void = () => undefined;
    answers[RUNS] = () =>
      new Promise((resolve) => {
        finish = resolve;
      });
    // The app comes back to the front: every source is read again at once, and Home keeps what it shows.
    await act(async () => {
      appStateHandlers.forEach((handler) => handler("background"));
    });
    await act(async () => {
      appStateHandlers.forEach((handler) => handler("active"));
    });
    await act(async () => {
      jest.advanceTimersByTime(UPDATING_WAIT_MS + 10);
    });

    expect(screen.getByRole("button", { name: /Open run r1$/ })).toBeTruthy();
    expect(screen.getByText("Updating")).toBeTruthy();

    await act(async () => {
      finish({ ok: true, schema: "vt.test.v1", data: { total: 1, page: 1, page_size: 5, items: [run("r7")] } });
    });
    expect(screen.getByRole("button", { name: /Open run r7$/ })).toBeTruthy();
    expect(screen.queryByText("Updating")).toBeNull();
  });
});

describe("no request in the background (Spec 30 section 6.8)", () => {
  it("reads paper every 15 s and the latest runs every 30 s while the tab is focused and the app active", async () => {
    jest.useFakeTimers();
    await open();
    await act(async () => undefined);
    const start = { paper: calls(PAPER_KEY), runs: calls(RUNS), accounts: calls(ACCOUNTS) };
    expect(start).toEqual({ paper: 1, runs: 1, accounts: 1 });

    await act(async () => {
      jest.advanceTimersByTime(PAPER_REFRESH_MS + 100);
    });
    expect(calls(PAPER_KEY)).toBe(2);
    expect(calls(RUNS)).toBe(1);

    await act(async () => {
      jest.advanceTimersByTime(RECENT_REFRESH_MS - PAPER_REFRESH_MS);
    });
    expect(calls(RUNS)).toBe(2);
    // The accounts are read when Home opens, not on a timer.
    expect(calls(ACCOUNTS)).toBe(1);
  });

  it("sends nothing while the app is in the background, and reads again at once when it returns", async () => {
    jest.useFakeTimers();
    await open();
    await act(async () => undefined);
    const paper = calls(PAPER_KEY);

    await act(async () => {
      appStateHandlers.forEach((handler) => handler("background"));
    });
    const afterBackground = run$.mock.calls.length;
    await act(async () => {
      jest.advanceTimersByTime(10 * 60_000);
    });
    expect(run$.mock.calls.length).toBe(afterBackground);
    expect(calls(PAPER_KEY)).toBe(paper);

    await act(async () => {
      appStateHandlers.forEach((handler) => handler("active"));
    });
    expect(calls(PAPER_KEY)).toBe(paper + 1);
    expect(calls(RUNS)).toBe(2);
  });

  it("starts no timer when the app is in the background as Home opens", async () => {
    jest.useFakeTimers();
    setAppState("background");
    await open();
    await act(async () => undefined);
    const first = run$.mock.calls.length;

    await act(async () => {
      jest.advanceTimersByTime(5 * 60_000);
    });
    expect(run$.mock.calls.length).toBe(first);
    expect(jest.getTimerCount()).toBeLessThanOrEqual(1);
  });
});
