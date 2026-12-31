import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { LiveSlot, SlotChoice, SlotGate, SlotMode, SlotRun } from "../src/api/liveSlot";
import { assignArgv, assignConfirmArgv } from "../src/api/strategies";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import type { AccountStrategy, AssignPreview, AssignmentRow, Gate, StrategyRow } from "../src/design/contract/strategies";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { strategiesRoutes } from "../src/routes/strategies";
import { tradingRoutes } from "../src/routes/trading";
import { validAccount, validChoice, validTarget } from "../src/screens/switch-version/client";
import { changeReducer, initialChange, modeLock, pendingText as slotPendingText, stepBlockedText, stepReady, type RunAccount } from "../src/screens/switch-version/run";
import { blockedText, canConfirm, initialSwitchUi, switchReducer, typedMatches } from "../src/screens/switch-version/screen";
import { activeText, changeText, pendingText, rollbackTarget, versionOptions, versionSentence } from "../src/screens/switch-version/versions";
import { missing, textsOf } from "./i18n-words";

// The switch dialog (S-42, Spec 16 section 18.39) over the account detail and a strategy's runs view, the version lines of the
// account center and the account detail, on a fake PC that answers `connectors` and `strategies` with recorded documents.
// Only the `fake` connector and made-up accounts appear: no request leaves the test, no venue is read, and every account of
// the fake PC is its own invention.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

// ------------------------------------------------------------------------------------------------ the fixtures

const GATE = (gate: Gate["gate"], passed: boolean, detail: string): Gate => ({ gate, ok: passed, detail });

const SANDBOX_GATES: Gate[] = [
  GATE("reproducible", true, "r_5b0e8d64 on 0.3.1, 2026-12-01"),
  GATE("results_shown", true, "1 warning, 2 notes"),
  GATE("paper_stage", true, "14 of 14 days (session p_7c3e91d2)"),
  GATE("trade_diff", true, "3 orders, estimated cost 0.11 USDT"),
  GATE("limits", true, "3 orders pass the account's caps"),
  GATE("no_open_orders", true, "no open orders"),
];

const LIVE_GATES: Gate[] = [
  GATE("reproducible", true, "r_5b0e8d64 on 0.3.1, 2026-12-01"),
  GATE("results_shown", true, "1 warning, 2 notes"),
  GATE("paper_stage", true, "14 of 14 days and 100 decided bars (session p_7c3e91d2)"),
  GATE("sandbox_stage", true, "14 days and 23 fills on binance-sandbox:main"),
  GATE("holdout_looked_at", true, "1 look, 2026-12-01, web:trader"),
  GATE("trade_diff", true, "3 orders, estimated cost 0.11 USDT"),
  GATE("limits", true, "3 orders pass the account's caps"),
  GATE("no_open_orders", true, "no open orders"),
];

const BLOCKED_GATES: Gate[] = LIVE_GATES.map((gate) =>
  gate.gate === "paper_stage"
    ? GATE("paper_stage", false, "6 of 14 days and 6 of 100 decided bars (session p_7c3e91d2)")
    : gate.gate === "sandbox_stage"
      ? GATE("sandbox_stage", false, "crypto_core@3 has not run on a sandbox account of binance")
      : gate,
);

const BLOCK = { total_return: 0.4, sharpe_ratio: 1.2, annual_volatility: 0.14, max_drawdown: -0.16, fee_rate: 0.03, turnover: 9.8, cost_drag: 0.012, win_rate: 0.53, round_trips: 120 };

/** The three orders of a switch. The total is the command's own and is not their sum (0.08 + 0.07 + 0.05 = 0.20). */
const TRADES = [
  { symbol: "BTCUSDT", side: "SELL" as const, qty: "0.00031", value: "30.18", est_cost: "0.08" },
  { symbol: "ETHUSDT", side: "BUY" as const, qty: "0.0112", value: "41.80", est_cost: "0.07" },
  { symbol: "SOLUSDT", side: "BUY" as const, qty: "0.137", value: "31.72", est_cost: "0.05" },
];
const TOTAL = "0.77";

const strategyOf = (version: number | null, pending: AccountStrategy["pending"] = null): AccountStrategy | null =>
  version === null && pending === null ? null : { active: version === null ? null : { name: "crypto_core", version, since: "2026-10-04T00:00:00Z", due: false }, pending };

const ACCOUNT = (key: string, environment: "SANDBOX" | "LIVE", over: Record<string, unknown> = {}) => {
  const [connector = "", name = ""] = key.split(":");
  return {
    key, connector, account: name, environment, version: 1, fields: [], session: { present: true, expires_at: null }, pending: null,
    authenticated_at: "2026-12-10T08:00:00Z", live_enabled: environment === "LIVE", max_order_value: "50", max_orders_per_day: 20, max_notional_per_day: "500",
    caps_currency: "USDT", created_at: "2026-12-09T08:00:00Z", updated_at: "2026-12-10T08:00:00Z", halted: false, ...over,
  };
};

const SNAPSHOT = {
  key: "fake:main", account_id: "main", environment: "SANDBOX", currency: "USDT", cash: "1000.00", equity: "1100.00", buying_power: "1000.00", at: "2026-12-10T09:00:00Z",
  positions: [{ symbol: "BTCUSDT", qty: "0.00120", avg_price: "97100.00", market_price: "97350.10", market_value: "116.82" }],
};

const CORE: StrategyRow = {
  name: "crypto_core",
  created: "2026-10-01T00:00:00Z",
  versions: 3,
  newest: { version: 3, created: "2026-12-01T00:00:00Z", dataset: "majors_1d", interval: "1d", profile: "binance_spot", members: 2, method: "equal", metrics: BLOCK, warnings: 1, due: false },
  accounts: [],
  paper: [],
};

const HISTORY = (versions: number[]): AssignmentRow[] =>
  versions.map((version, at) => ({
    action: "assign",
    strategy: "crypto_core",
    version,
    effective_from: `2026-1${at}-04T00:00:00Z`,
    preview_id: `ap_0000000000000a${at}`,
    gates: [{ gate: "reproducible", ok: true, detail: "passed" }],
    by: "web:trader",
    at: `2026-1${at}-03T11:20:37Z`,
  }));

const CAPS = { spot: "yes" as const, perpetual: "later" as const, margin: "later" as const, short: "later" as const };
const VENUE = { venue: "binance", name: "Binance", group: "crypto_exchanges", region: "global", sandbox: "binance-sandbox", live: "binance", state: "built", capabilities: CAPS, market_data: { source: "binance", public: true } };
const CAPABILITIES = (environments: string[]) => ({ markets: [], order_types: ["MARKET", "LIMIT"], tifs: [], environments, supports_cancel: true, supports_partial_fill: true, supports_stream: false, instrument_source: "static", notes: "" });
const descriptor = (id: string, name: string, kind: string, venue: string, installed: boolean) => ({
  id, name, version: "1.0.0", description: `${name} for tests`, fields: [], auth_steps: [], capabilities: CAPABILITIES(kind === "live" ? ["LIVE"] : ["SANDBOX"]), halves: [], kind, venue, installed, install: null,
});
const CONNECTORS = [descriptor("binance", "Binance Spot", "live", "binance", true), descriptor("binance-sandbox", "Binance Spot (sandbox)", "sandbox", "binance", true), descriptor("fake", "Fake connector", "test", "fake", true)];

// ------------------------------------------------------------------------------------------------ the fake PC

interface Pc {
  calls: string[][];
  accounts: ReturnType<typeof ACCOUNT>[];
  /** What each account runs: the answer of `connectors accounts` and of `strategies assign`. */
  strategy: Record<string, AccountStrategy | null>;
  gates: Record<string, Gate[]>;
  history: Record<string, AssignmentRow[]>;
  /** The preview is forced not ok, whatever its gates say. */
  notOk: boolean;
  /** A confirm that is accepted makes the version active at once (a bar has passed); false: it waits for its bar. */
  effective: boolean;
  /** Held before the answer of a command. */
  hold: { preview?: () => Promise<void>; confirm?: () => Promise<void>; history?: () => Promise<void>; slot?: () => Promise<void> };
  /** What the next confirm answers instead of recording the switch. */
  refuse: Envelope | null;
  previewFails: Envelope | null;
  /** The id of the newest preview of each account and target: only this one is confirmed, as the service does. */
  issued: Map<string, string>;
  count: number;
  /** What `live slot` says of Paper and Live; undefined: a vth from before the choice. */
  modes: SlotMode[] | undefined;
  choices: SlotChoice[];
  /** Laid over what runs in the answer of `live slot`. */
  running: Partial<SlotRun>;
}

let pc: Pc;
const words = (argv: string[]) => argv.slice(0, 2).join(" ");
const callsOf = (command: string) => pc.calls.filter((argv) => words(argv) === command);
const isConfirm = (argv: string[]) => argv.includes("--confirm");
const previews = () => pc.calls.filter((argv) => (words(argv) === "strategies assign" || words(argv) === "strategies unassign") && !isConfirm(argv));
const confirms = () => pc.calls.filter((argv) => (words(argv) === "strategies assign" || words(argv) === "strategies unassign") && isConfirm(argv));

const optionOf = (argv: string[], name: string) => (argv.includes(name) ? (argv[argv.indexOf(name) + 1] ?? null) : null);

function targetOf(argv: string[]): string {
  return argv[1] === "unassign" ? "none" : argv.includes("--rollback") ? "rollback" : (argv[3] ?? "");
}

/** The version of the preview, with the choice of the command when it has one. */
function versionOf(target: string, argv: string[]): AssignPreview["to"] {
  const mode = optionOf(argv, "--mode");
  const symbol = optionOf(argv, "--symbol");
  const [strategy = "", version = "0"] = target.split("@");
  return { strategy, version: Number(version), ...(mode ? { run_mode: mode as "paper" | "live", symbols: symbol ? [symbol] : null } : {}) };
}

function previewOf(argv: string[], id: string, confirmed: boolean): AssignPreview {
  const account = argv[2] ?? "";
  const target = targetOf(argv);
  const live = pc.accounts.find((row) => row.key === account)?.environment === "LIVE";
  const from = pc.strategy[account]?.active ?? null;
  const gates = pc.gates[account] ?? (live ? LIVE_GATES : SANDBOX_GATES);
  const to = target === "none" ? null : target === "rollback" ? { strategy: "crypto_core", version: 1 } : versionOf(target, argv);
  return {
    preview_id: id,
    account,
    environment: live ? "LIVE" : "SANDBOX",
    action: target === "none" ? "unassign" : target === "rollback" ? "rollback" : "assign",
    from: from ? { strategy: from.name, version: from.version } : null,
    to,
    effective_from: "2026-12-12T00:00:00Z",
    gates: target === "none" ? [GATE("no_open_orders", true, "no open orders")] : gates,
    results: to ? { metrics: { out_of_sample: BLOCK, in_sample: BLOCK, equal_weight: BLOCK }, warnings: [{ code: "oos_ratio", severity: "warning", message: "The out-of-sample Sharpe is low.", detail: {} }] } : null,
    trades: target === "none" ? [] : TRADES,
    est_cost: target === "none" ? "0" : TOTAL,
    currency: "USDT",
    confirmed: confirmed ? { by: "web:trader", at: "2026-12-11T09:00:00Z" } : null,
    ok: !pc.notOk && gates.every((gate) => gate.ok),
  };
}

/** `live slot` of an account, from what the fake PC says it runs: the Run section of the account detail reads it. */
function slotOf(account: string): LiveSlot {
  const live = pc.accounts.find((row) => row.key === account)?.environment === "LIVE";
  const active = pc.strategy[account]?.active ?? null;
  const pending = pc.strategy[account]?.pending ?? null;
  return {
    account,
    environment: live ? "LIVE" : "SANDBOX",
    halted: false,
    slot: active
      ? {
          account, source: "strategy", name: active.name, strategy: `${active.name}@${active.version}`, version: active.version, members: 2, member_names: ["mom_demo", "rev_demo"],
          symbols: [], mode: live ? "live" : "paper", since: active.since, last_signal: null, record: null, gates: [], can_roll_back: (pc.history[account] ?? []).length > 1, later: false, ...pc.running,
        }
      : null,
    pending: pending ? { strategy: pending.name, version: pending.version, effective_from: pending.effective_from } : null,
    sources: [],
    ...(pc.modes ? { modes: pc.modes } : {}),
    source: null,
    choices: pc.choices,
    change: { assign: "strategies assign", stop: "strategies unassign", no_gates: false },
  };
}

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    switch (words(argv)) {
      case "connectors list":
        return ok({ connectors: CONNECTORS, venues: [VENUE] });
      case "connectors accounts":
        return ok({ accounts: pc.accounts.map((row) => ({ ...row, strategy: pc.strategy[row.key] ?? null })) });
      case "connectors account":
        return ok(SNAPSHOT);
      case "connectors orders":
        return ok({ key: argv[2], open_orders: [], history: [] });
      case "connectors fills":
        return ok({ key: argv[2], fills: [], cursor: null });
      case "connectors doctor":
        return ok({ key: argv[2], ok: true, checks: [{ name: "auth", ok: true, detail: "session valid", fix: "" }] });
      case "live drift":
        return ok({ audit_found: false, alert: { state: "ok" }, summary: { orders: 0, sent: 0 }, fills: { fill_rate: null, reasons: {} }, notes: [] });
      case "live slot":
        await pc.hold.slot?.();
        return ok(slotOf(argv[2] ?? ""));
      case "strategies list":
        return ok({ items: [CORE] });
      case "strategies history": {
        await pc.hold.history?.();
        return ok({ account: argv[2], items: pc.history[argv[2] ?? ""] ?? [] });
      }
      case "strategies show":
        return ok({ version: { strategy: "crypto_core", version: Number(argv[4] ?? 3), members: [{ alpha: "mom_demo", source_hash: "67be", params: {}, weight: 0.6, first_saved: "2026-01-01T00:00:00Z" }, { alpha: "rev_demo", source_hash: "67be", params: {}, weight: 0.4, first_saved: "2026-01-01T00:00:00Z" }] } });
      case "strategies assign":
      case "strategies unassign": {
        const key = `${argv[2]} ${targetOf(argv)}`;
        if (!isConfirm(argv)) {
          await pc.hold.preview?.();
          if (pc.previewFails) return pc.previewFails;
          pc.count += 1;
          const id = `ap_${String(pc.count).padStart(16, "0")}`;
          pc.issued.set(key, id);
          return ok(previewOf(argv, id, false));
        }
        await pc.hold.confirm?.();
        if (pc.refuse) return pc.refuse;
        const given = argv[argv.indexOf("--confirm") + 1] ?? "";
        if (pc.issued.get(key) !== given) return fail("STRATEGY_GATE", `${argv[2]} has changed since the preview (the versions, the positions or the decision bar). Preview again.`);
        const done = previewOf(argv, given, true);
        const account = argv[2] ?? "";
        pc.strategy[account] = !done.to
          ? strategyOf(null, { name: null, version: null, effective_from: done.effective_from })
          : pc.effective
            ? strategyOf(done.to.version)
            : strategyOf(pc.strategy[account]?.active?.version ?? null, { name: done.to.strategy, version: done.to.version, effective_from: done.effective_from });
        return ok(done);
      }
      default:
        return fail("UNEXPECTED", argv.join(" "));
    }
  },
  stream() {
    return { cancel() {}, done: Promise.resolve(ok({})) };
  },
};

let router: ReturnType<typeof createMemoryRouter>;

function Probe() {
  const here = useLocation();
  return (
    <>
      <output data-testid="address">{here.pathname + here.search}</output>
      <Outlet />
    </>
  );
}

function fresh(partial: Partial<Pc> = {}) {
  pc = {
    calls: [],
    accounts: [ACCOUNT("fake:main", "SANDBOX"), ACCOUNT("binance:main", "LIVE"), ACCOUNT("binance:alt", "LIVE")],
    strategy: { "fake:main": strategyOf(2), "binance:main": strategyOf(2), "binance:alt": strategyOf(1) },
    gates: {},
    history: { "fake:main": HISTORY([2, 1]), "binance:main": HISTORY([2, 1]), "binance:alt": HISTORY([1]) },
    notOk: false,
    effective: true,
    hold: {},
    refuse: null,
    previewFails: null,
    issued: new Map(),
    count: 0,
    modes: undefined,
    choices: [],
    running: {},
    ...partial,
  };
  setTransport(transport);
}

function mount(address: string) {
  router = createMemoryRouter([{ element: <Probe />, children: [...tradingRoutes, ...strategiesRoutes, { path: "*", element: <p>another page</p> }] }], { initialEntries: [address] });
  return render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
}

function open(address: string, partial: Partial<Pc> = {}) {
  fresh(partial);
  return mount(address);
}

const gateOf = () => {
  let release: () => void = () => undefined;
  const held = new Promise<void>((resolve) => (release = resolve));
  return { held: () => held, release };
};

const address = () => screen.getByTestId("address").textContent;
/** The dialog as it is now: asking again after "Preview again" or "Try again", which draw it anew. */
const dialog = async () => within(await screen.findByRole("dialog"));

const confirmButton = (scope: ReturnType<typeof within>) => scope.getByRole("button", { name: /^(Confirm|Switching)/ });
const press = (name: string | RegExp, scope: ReturnType<typeof within> | typeof screen = screen) => fireEvent.click(scope.getByRole("button", { name }));
const typeKey = (scope: ReturnType<typeof within>, value: string) => fireEvent.change(scope.getByRole("textbox"), { target: { value } });
/** The dialog once its preview is drawn. */
async function previewed(scope?: ReturnType<typeof within>) {
  const inside = scope ?? (await dialog());
  await inside.findByRole("table", { name: "Gates of this switch" });
  return inside;
}
const OLD = "crypto_core@2";

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
});

// ------------------------------------------------------------------------------------------------ what a dialog is for

describe("the pure rules of the dialog", () => {
  const preview = (over: Partial<AssignPreview> = {}): AssignPreview => ({ ...previewOf(["strategies", "assign", "binance:main", "crypto_core@3"], "ap_1", false), ...over });
  const live = () => preview({ environment: "LIVE", gates: LIVE_GATES });
  const ui = initialSwitchUi();

  it("enables Confirm for a passed preview of a sandbox account without a key, and for a live one only with its key typed exactly", () => {
    fresh();
    const sandbox = preview({ account: "fake:main", environment: "SANDBOX", gates: SANDBOX_GATES });
    expect(canConfirm(sandbox, ui, "fake:main", "crypto_core@3")).toBe(true);
    expect(canConfirm(live(), ui, "binance:main", "crypto_core@3")).toBe(false);
    for (const wrong of ["", "Binance:main", "binance:MAIN", "binance:main ", " binance:main", "binance:mai", "binance:main2", "binance", "binance:alt"]) {
      expect(typedMatches(live(), wrong), JSON.stringify(wrong)).toBe(false);
      expect(canConfirm(live(), { ...ui, typed: wrong }, "binance:main", "crypto_core@3"), JSON.stringify(wrong)).toBe(false);
    }
    expect(canConfirm(live(), { ...ui, typed: "binance:main" }, "binance:main", "crypto_core@3")).toBe(true);
  });

  it("never confirms a preview that is not ok, has a failed gate, belongs to another account or target, or is already confirmed", () => {
    fresh();
    const typed = { ...ui, typed: "binance:main" };
    expect(canConfirm(live(), typed, "binance:main", "crypto_core@3")).toBe(true);
    expect(canConfirm({ ...live(), ok: false }, typed, "binance:main", "crypto_core@3")).toBe(false);
    expect(canConfirm({ ...live(), gates: BLOCKED_GATES }, typed, "binance:main", "crypto_core@3")).toBe(false);
    expect(canConfirm(live(), typed, "binance:alt", "crypto_core@3")).toBe(false);
    expect(canConfirm(live(), typed, "binance:main", "rollback")).toBe(false);
    expect(canConfirm(live(), typed, "binance:main", "none")).toBe(false);
    expect(canConfirm({ ...live(), confirmed: { by: "x", at: "2026-12-11T09:00:00Z" } }, typed, "binance:main", "crypto_core@3")).toBe(false);
    expect(canConfirm(live(), { ...typed, confirming: true }, "binance:main", "crypto_core@3")).toBe(false);
    expect(canConfirm(live(), { ...typed, failure: { code: "STRATEGY_GATE", message: "x", problems: [], retryable: false, command: null } }, "binance:main", "crypto_core@3")).toBe(false);
  });

  it("types nothing while the confirm runs, and a new preview starts from nothing typed", () => {
    const typed = switchReducer(ui, { type: "typed", value: "binance:main" });
    const confirming = switchReducer(typed, { type: "confirm" });
    expect(switchReducer(confirming, { type: "typed", value: "x" }).typed).toBe("binance:main");
    expect(switchReducer(confirming, { type: "confirm" })).toBe(confirming);
    expect(switchReducer(confirming, { type: "again" })).toEqual(initialSwitchUi());
  });

  it("says in words which gates stopped it", () => {
    expect(blockedText({ ...live(), gates: BLOCKED_GATES, ok: false })).toBe("Confirm is off: Paper stage and Sandbox stage did not pass.");
    expect(blockedText({ ...live(), ok: false })).toBe("Confirm is off: the preview did not pass.");
    expect(blockedText(live())).toBeNull();
  });

  it("builds the argv of a preview and its confirm, and no other command starts with strategies assign or unassign", () => {
    expect(assignArgv("fake:main", "crypto_core@3")).toEqual(["strategies", "assign", "fake:main", "crypto_core@3"]);
    expect(assignArgv("fake:main", "rollback")).toEqual(["strategies", "assign", "fake:main", "--rollback"]);
    expect(assignArgv("fake:main", "none")).toEqual(["strategies", "unassign", "fake:main"]);
    expect(assignConfirmArgv("fake:main", "crypto_core@3", "ap_1")).toEqual(["strategies", "assign", "fake:main", "crypto_core@3", "--confirm", "ap_1"]);
    expect(assignConfirmArgv("fake:main", "rollback", "ap_1")).toEqual(["strategies", "assign", "fake:main", "--rollback", "--confirm", "ap_1"]);
    expect(assignConfirmArgv("fake:main", "none", "ap_1")).toEqual(["strategies", "unassign", "fake:main", "--confirm", "ap_1"]);
  });

  it("takes from the address only a version, rollback or none, for an account key", () => {
    for (const good of ["crypto_core@3", "rollback", "none", "a.b-c@12"]) expect(validTarget(good), good).toBe(true);
    for (const bad of ["", "--confirm", "crypto_core", "crypto_core@0", "crypto_core@x", "crypto_core@3 --confirm x", "@3", "ROLLBACK2"]) expect(validTarget(bad), bad).toBe(false);
    for (const good of ["fake:main", "binance-sandbox:main", "a.b:c_d"]) expect(validAccount(good), good).toBe(true);
    for (const bad of ["", "--rollback", "main", "fake:", "fake:main extra", "-x:main"]) expect(validAccount(bad), bad).toBe(false);
  });

  it("words the version line, a pending change, the choices and the roll back target", () => {
    expect(activeText(null)).toBe("No strategy");
    expect(activeText(strategyOf(null, { name: "crypto_core", version: 3, effective_from: "2026-12-08T00:00:00Z" }))).toBe("No version");
    expect(versionSentence(strategyOf(2, { name: "crypto_core", version: 3, effective_from: "2026-12-08T00:00:00Z" }))).toBe("crypto_core@2, @3 from 8 Dec 07:00");
    expect(pendingText(strategyOf(2, { name: null, version: null, effective_from: "2026-12-08T00:00:00Z" }))).toBe("Unassigned from 8 Dec 07:00");
    expect(rollbackTarget(HISTORY([2, 1]))).toEqual({ strategy: "crypto_core", version: 1 });
    expect(rollbackTarget(HISTORY([1]))).toBeNull();
    expect(changeText({ action: "rollback", strategy: "crypto_core", version: 1 })).toBe("Rolled back to crypto_core@1");
    const options = versionOptions([CORE], strategyOf(2));
    expect(options.map((option) => [option.value, option.disabled])).toEqual([["crypto_core@3", false], ["crypto_core@2", true], ["crypto_core@1", false]]);
  });
});

// ------------------------------------------------------------------------------------------------ each state of 18.39

describe("each state of the dialog", () => {
  it("checks the gates first: the loading part has its name, and there is no Confirm until the preview is there", async () => {
    const gate = gateOf();
    open("/live/accounts?account=fake:main&assign=crypto_core%403", { hold: { preview: gate.held } });
    const inside = await dialog();
    expect(inside.getByText("Checking the gates...")).toBeInTheDocument();
    expect(await inside.findByRole("status", { name: "Checking the gates" })).toBeInTheDocument();
    expect(inside.queryByRole("button", { name: /^Confirm/ })).toBeNull();
    expect(inside.getByRole("heading", { name: "Switch fake:main to crypto_core@3" })).toBeInTheDocument();
    gate.release();
    await previewed(inside);
    expect(inside.queryByText("Checking the gates...")).toBeNull();
  });

  it("passed, sandbox account: from and to, the badge, each gate in words in the command's order, the orders and their total from the command, the results", async () => {
    open("/live/accounts?account=fake:main&assign=crypto_core%403");
    const inside = await previewed();
    expect(inside.getByText("crypto_core@2 to crypto_core@3")).toBeInTheDocument();
    expect(inside.getByText("fake:main")).toBeInTheDocument();
    expect(inside.getByText("Sandbox")).toBeInTheDocument();
    expect(inside.getByText("Test money")).toBeInTheDocument();
    expect(inside.getByText(/^Takes effect at the bar that closes at \d\d Dec 2026 \d\d:\d\d .+ \/ (?:\d\d Dec 2026 )?00:00 UTC\.$/)).toBeInTheDocument();
    const rows = within(inside.getByRole("table", { name: "Gates of this switch" })).getAllByRole("row").slice(1);
    expect(rows.map((row) => within(row).getAllByRole("cell").map((cell) => cell.textContent))).toEqual([
      ["Reproducible", "Passed", "r_5b0e8d64 on 0.3.1, 2026-12-01"],
      ["Results shown", "Passed", "1 warning, 2 notes"],
      ["Paper stage", "Passed", "14 of 14 days (session p_7c3e91d2)"],
      ["Trade diff", "Passed", "3 orders, estimated cost 0.11 USDT"],
      ["Limits", "Passed", "3 orders pass the account's caps"],
      ["No open orders", "Passed", "no open orders"],
    ]);
    expect(inside.getByText("6 of 6 passed")).toBeInTheDocument();
    // The total is the command's `est_cost`, not the sum of the three orders.
    expect(inside.getByText(`3 orders, estimated cost ${TOTAL} USDT in total`)).toBeInTheDocument();
    expect(within(inside.getByRole("table", { name: "Orders of the switch" })).getAllByRole("row")).toHaveLength(4);
    expect(inside.getByText("Out of sample")).toBeInTheDocument();
    expect(inside.getByText("Results of crypto_core@3")).toBeInTheDocument();
    expect(inside.queryByRole("textbox")).toBeNull();
    expect(confirmButton(inside)).toBeEnabled();
  });

  it("blocked: the failed gates in words with what is missing, the orders still shown, Confirm off, and nothing to type", async () => {
    open("/live/accounts?account=binance:main&assign=crypto_core%403", { gates: { "binance:main": BLOCKED_GATES } });
    const inside = await previewed();
    expect(inside.getAllByText("Not passed")).toHaveLength(2);
    expect(inside.getByText("6 of 14 days and 6 of 100 decided bars (session p_7c3e91d2)")).toBeInTheDocument();
    expect(inside.getByText("crypto_core@3 has not run on a sandbox account of binance")).toBeInTheDocument();
    expect(inside.getByText("Confirm is off: Paper stage and Sandbox stage did not pass.")).toBeInTheDocument();
    expect(inside.getByText(`3 orders, estimated cost ${TOTAL} USDT in total`)).toBeInTheDocument();
    expect(inside.queryByRole("textbox")).toBeNull();
    expect(confirmButton(inside)).toBeDisabled();
    fireEvent.click(confirmButton(inside));
    expect(confirms()).toHaveLength(0);
  });

  it("is blocked when `ok` is false even though every gate shows passed, and never sends a confirm", async () => {
    open("/live/accounts?account=fake:main&assign=crypto_core%403", { notOk: true });
    const inside = await previewed();
    expect(confirmButton(inside)).toBeDisabled();
    expect(inside.getByText("Confirm is off: the preview did not pass.")).toBeInTheDocument();
    fireEvent.click(confirmButton(inside));
    expect(confirms()).toHaveLength(0);
  });

  it("error: the preview that failed says why and Try again asks for it once more", async () => {
    open("/live/accounts?account=fake:main&assign=crypto_core%403", { previewFails: fail("STRATEGY_NOT_FOUND", "No strategy named 'crypto_core'.") });
    const inside = await dialog();
    expect(await inside.findByText("The preview did not load")).toBeInTheDocument();
    expect(inside.getByText("No strategy named 'crypto_core'.")).toBeInTheDocument();
    expect(inside.queryByRole("button", { name: /^Confirm/ })).toBeNull();
    pc.previewFails = null;
    press("Try again", inside);
    await previewed();
    expect(previews()).toHaveLength(2);
  });

  it("confirmed: says what the account runs from which bar, with no Confirm left", async () => {
    open("/live/accounts?account=fake:main&assign=crypto_core%403");
    const inside = await previewed();
    press(/^Confirm/, inside);
    expect(await inside.findByText("Switch recorded")).toBeInTheDocument();
    expect(inside.getByText(/^fake:main runs crypto_core@3 from the bar that closes at \d\d Dec 2026 \d\d:\d\d .+ \/ (?:\d\d Dec 2026 )?00:00 UTC\.$/)).toBeInTheDocument();
    expect(inside.queryByRole("button", { name: /^Confirm/ })).toBeNull();
    expect(inside.getByText("Confirmed by web:trader. The account's history keeps the gates as they were.")).toBeInTheDocument();
  });

  it("an unassign says the positions stay and sends no orders; a roll back asks for the live account's key", async () => {
    open("/live/accounts?account=binance:main&assign=none");
    const unassign = await previewed();
    expect(unassign.getByText("No orders. The positions stay as they are.")).toBeInTheDocument();
    expect(unassign.getByText(/The positions stay as they are. The account runs no version/)).toBeInTheDocument();
    expect(unassign.queryByText("Out of sample")).toBeNull();
    cleanup();
    open("/live/accounts?account=binance:main&assign=rollback");
    const rollback = await previewed();
    expect(rollback.getByText("crypto_core@2 to crypto_core@1")).toBeInTheDocument();
    expect(rollback.getByRole("textbox", { name: "Type binance:main to confirm a live account" })).toHaveValue("");
    expect(confirmButton(rollback)).toBeDisabled();
  });

  it("tells that the account is halted: a switch sends nothing until it is resumed", async () => {
    open("/live/accounts?account=fake:main&assign=crypto_core%403", { accounts: [ACCOUNT("fake:main", "SANDBOX", { halted: true })] });
    const inside = await previewed();
    expect(await inside.findByText("fake:main is halted")).toBeInTheDocument();
    expect(inside.getByText(/New orders are refused until someone resumes it on the PC/)).toBeInTheDocument();
  });

  it("pages many orders and totals them from the command", async () => {
    const many = Array.from({ length: 120 }, (_, at) => ({ symbol: `S${String(at).padStart(3, "0")}USDT`, side: "BUY" as const, qty: "1", value: "10", est_cost: "0.01" }));
    const original = TRADES.splice(0, TRADES.length, ...many);
    try {
      open("/live/accounts?account=fake:main&assign=crypto_core%403");
      const inside = await previewed();
      expect(inside.getByText(`120 orders, estimated cost ${TOTAL} USDT in total`)).toBeInTheDocument();
      expect(inside.getByText("Showing 50 of 120 orders.")).toBeInTheDocument();
      press("Show 50 more", inside);
      expect(inside.getByText("Showing 100 of 120 orders.")).toBeInTheDocument();
    } finally {
      TRADES.splice(0, TRADES.length, ...original);
    }
  });
});

// ------------------------------------------------------------------------------------------------ Confirm, on the real client

describe("Confirm", () => {
  it("is off for a live account until its key is typed exactly: near misses, a prefix and the empty key keep it off", async () => {
    open("/live/accounts?account=binance:main&assign=crypto_core%403");
    const inside = await previewed();
    expect(inside.getByText("Live")).toBeInTheDocument();
    expect(inside.getByText("Real money")).toBeInTheDocument();
    expect(confirmButton(inside)).toBeDisabled();
    for (const wrong of ["", "Binance:main", "BINANCE:MAIN", "binance:main ", " binance:main", "binance:mai", "binance", "binance:alt", "binance:main2"]) {
      typeKey(inside, wrong);
      expect(confirmButton(inside), JSON.stringify(wrong)).toBeDisabled();
      fireEvent.click(confirmButton(inside));
    }
    expect(confirms()).toHaveLength(0);
    typeKey(inside, "binance:main");
    expect(confirmButton(inside)).toBeEnabled();
    typeKey(inside, "binance:main ");
    expect(confirmButton(inside)).toBeDisabled();
  });

  it("is off for a sandbox account with a gate failed, and a key typed for one live account never opens another's", async () => {
    open("/live/accounts?account=binance:main&assign=crypto_core%403");
    const first = await previewed();
    typeKey(first, "binance:main");
    expect(confirmButton(first)).toBeEnabled();
    // Another account is another dialog: nothing typed carries over, and the first account's key does not open it.
    await act(async () => void (await router.navigate("/live/accounts?account=binance:alt&assign=crypto_core%403")));
    const second = await waitFor(async () => {
      const inside = within(screen.getByRole("dialog"));
      await inside.findByRole("table", { name: "Gates of this switch" });
      expect(inside.getByRole("textbox")).toHaveValue("");
      return inside;
    });
    expect(confirmButton(second)).toBeDisabled();
    typeKey(second, "binance:main");
    expect(confirmButton(second)).toBeDisabled();
    typeKey(second, "binance:alt");
    expect(confirmButton(second)).toBeEnabled();
  });

  it("sends the preview's argv plus --confirm and the preview's own id, and the account's version line follows the answer", async () => {
    const gate = gateOf();
    open("/live/accounts?account=fake:main&assign=crypto_core%403");
    const inside = await previewed();
    // Before the answer the account runs what it did.
    pc.hold.confirm = gate.held;
    expect(screen.getAllByText(OLD).length).toBeGreaterThan(0);
    press(/^Confirm/, inside);
    await waitFor(() => expect(confirms()).toHaveLength(1));
    expect(confirms()[0]).toEqual(["strategies", "assign", "fake:main", "crypto_core@3", "--confirm", "ap_0000000000000001"]);
    expect(previews()[0]).toEqual(["strategies", "assign", "fake:main", "crypto_core@3"]);
    // The button keeps its words and its width while it works, and says what it does to a screen reader.
    expect(confirmButton(inside)).toHaveAttribute("aria-busy", "true");
    expect(confirmButton(inside)).toHaveAccessibleName("Switching... fake:main");
    expect(inside.getByRole("button", { name: "Cancel" })).toBeDisabled();
    expect(screen.getAllByText(OLD).length).toBeGreaterThan(0);
    expect(screen.queryAllByText("crypto_core@3").length).toBe(0);
    gate.release();
    expect(await inside.findByText("Switch recorded")).toBeInTheDocument();
    // `connectors accounts` is read again and shows the new active version.
    await waitFor(() => expect(screen.getAllByText("crypto_core@3").length).toBeGreaterThan(0));
    const reads = callsOf("connectors accounts").length;
    expect(reads).toBeGreaterThanOrEqual(2);
    press("Done", inside);
    expect(address()).toBe("/live/accounts?account=fake:main");
  });

  it("shows a change that waits for its bar as pending, with the version that runs until then", async () => {
    open("/live/accounts?account=fake:main&assign=crypto_core%403", { effective: false });
    const inside = await previewed();
    press(/^Confirm/, inside);
    expect(await inside.findByText("Switch recorded")).toBeInTheDocument();
    press("Done", inside);
    await waitFor(() => expect(screen.getAllByText(/^Next: crypto_core@3, from the bar that closes at /).length).toBeGreaterThan(0));
    expect(screen.getAllByText(OLD).length).toBeGreaterThan(0);
  });

  it("sends one confirm for two presses in the same instant, for a press while it runs and for a key held down", async () => {
    const gate = gateOf();
    open("/live/accounts?account=fake:main&assign=crypto_core%403");
    const inside = await previewed();
    pc.hold.confirm = gate.held;
    const button = confirmButton(inside);
    // Two clicks before the page can draw "Switching...": the second finds the first already on its way.
    act(() => {
      button.click();
      button.click();
    });
    await waitFor(() => expect(confirms()).toHaveLength(1));
    expect(confirmButton(inside)).toBeDisabled();
    for (let repeat = 0; repeat < 5; repeat += 1) {
      fireEvent.keyDown(confirmButton(inside), { key: "Enter", repeat: repeat > 0 });
      fireEvent.click(confirmButton(inside));
    }
    await act(async () => void (await new Promise((resolve) => setTimeout(resolve, 30))));
    expect(confirms()).toHaveLength(1);
    gate.release();
    expect(await inside.findByText("Switch recorded")).toBeInTheDocument();
    expect(confirms()).toHaveLength(1);
    expect(previews()).toHaveLength(1);
  });

  it("keeps the account's version when a gate refuses the confirm, offers Preview again, and never reuses the old id", async () => {
    open("/live/accounts?account=fake:main&assign=crypto_core%403");
    const inside = await previewed();
    pc.refuse = fail("STRATEGY_GATE", "fake:main has changed since the preview (the versions, the positions or the decision bar). Preview again.");
    press(/^Confirm/, inside);
    expect(await inside.findByText("Nothing changed: the switch was refused")).toBeInTheDocument();
    expect(inside.getByText(/has changed since the preview/)).toBeInTheDocument();
    expect(confirmButton(inside)).toBeDisabled();
    expect(screen.getAllByText(OLD).length).toBeGreaterThan(0);
    expect(screen.queryAllByText("crypto_core@3")).toHaveLength(0);
    expect(pc.strategy["fake:main"]?.active?.version).toBe(2);
    expect(confirms()).toHaveLength(1);
    expect(confirms()[0]?.at(-1)).toBe("ap_0000000000000001");
    // Preview again: the old preview is gone before the new answer arrives, and Confirm is off until it passes.
    const gate = gateOf();
    pc.refuse = null;
    pc.hold.preview = gate.held;
    press("Preview again", inside);
    const again = await dialog();
    expect(await again.findByText("Checking the gates...")).toBeInTheDocument();
    expect(again.queryByRole("button", { name: /^Confirm/ })).toBeNull();
    gate.release();
    await previewed();
    expect(confirmButton(again)).toBeEnabled();
    press(/^Confirm/, again);
    expect(await again.findByText("Switch recorded")).toBeInTheDocument();
    expect(confirms()).toHaveLength(2);
    expect(confirms()[1]?.at(-1)).toBe("ap_0000000000000002");
    expect(confirms().filter((argv) => argv.at(-1) === "ap_0000000000000001")).toHaveLength(1);
    expect(previews()).toHaveLength(2);
  });

  it("shows another error of the confirm as an error, says it is not known whether it was recorded, and offers Preview again", async () => {
    open("/live/accounts?account=fake:main&assign=crypto_core%403");
    const inside = await previewed();
    pc.refuse = fail("CONNECTOR_ERROR", "The venue did not answer.");
    press(/^Confirm/, inside);
    expect(await inside.findByText("The switch was not confirmed")).toBeInTheDocument();
    expect(inside.getByText(/The venue did not answer\. It is not known whether it was recorded: preview again to see what fake:main runs\./)).toBeInTheDocument();
    expect(inside.getByRole("button", { name: "Preview again" })).toBeInTheDocument();
    expect(confirmButton(inside)).toBeDisabled();
  });

  it("does not take an answer that does not say it was recorded for a switch", async () => {
    open("/live/accounts?account=fake:main&assign=crypto_core%403");
    const inside = await previewed();
    pc.refuse = ok({ ...previewOf(["strategies", "assign", "fake:main", "crypto_core@3"], "ap_0000000000000001", false) });
    press(/^Confirm/, inside);
    expect(await inside.findByText("The switch was not confirmed")).toBeInTheDocument();
    expect(inside.queryByText("Switch recorded")).toBeNull();
  });

  it("changes nothing by itself: a preview reads, and the dialog sends no order, cancel, halt, resume or enable", async () => {
    open("/live/accounts?account=binance:main&assign=crypto_core%403");
    const inside = await previewed();
    typeKey(inside, "binance:main");
    press(/^Confirm/, inside);
    await inside.findByText("Switch recorded");
    const sent = pc.calls.map((argv) => words(argv));
    for (const forbidden of ["connectors submit", "connectors cancel", "connectors halt", "connectors resume", "connectors enable", "connectors disable", "connectors add", "connectors remove", "connectors auth"]) {
      expect(sent, forbidden).not.toContain(forbidden);
    }
    expect(previews()).toHaveLength(1);
    expect(confirms()).toHaveLength(1);
  });

  it("refuses an address that is not a version, rollback or none before any command starts", async () => {
    open("/live/accounts?account=fake:main&assign=--confirm");
    const inside = await dialog();
    expect(await inside.findByText("The preview did not load")).toBeInTheDocument();
    expect(previews()).toHaveLength(0);
    expect(confirms()).toHaveLength(0);
  });
});

// ------------------------------------------------------------------------------------------------ the account detail

describe("the account detail", () => {
  /** The Run section once `live slot` answered: what the account runs, Change, Roll back and Stop. */
  const runCard = async () => {
    await screen.findByRole("button", { name: /^Change/ });
    return screen.getByRole("heading", { name: "Run" }).closest("section") ?? document.body;
  };

  it("shows what runs, its members and the last changes in the Run section, and no dialog until the address asks", async () => {
    open("/live/accounts?account=fake:main");
    const card = within(await runCard());
    expect(card.getByText(OLD)).toBeInTheDocument();
    expect(card.getByText("mom_demo, rev_demo")).toBeInTheDocument();
    expect(await screen.findByRole("table", { name: "Version history, newest first" })).toBeInTheDocument();
    // The Run section takes the Strategy block's place: what runs is said once.
    expect(screen.queryByRole("heading", { name: "Strategy" })).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(callsOf("strategies history")[0]).toEqual(["strategies", "history", "fake:main", "--limit", "10"]);
    expect(callsOf("live slot")[0]).toEqual(["live", "slot", "fake:main"]);
    expect(previews()).toHaveLength(0);
  });

  it("shows nothing running for an account that never ran a version, and the line of a change that waits", async () => {
    open("/live/accounts?account=fake:main", { strategy: { "fake:main": null } });
    expect(await screen.findByText("Nothing runs on this account")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Choose what to run" })).toBeEnabled();
    cleanup();
    open("/live/accounts?account=fake:main", { strategy: { "fake:main": strategyOf(2, { name: "crypto_core", version: 3, effective_from: "2026-12-12T00:00:00Z" }) } });
    expect(await screen.findByText(/^Next: crypto_core@3, from the bar that closes at /)).toBeInTheDocument();
    // Roll back is off while a change waits for its bar.
    expect(screen.getByRole("button", { name: /^Roll back/ })).toBeDisabled();
    expect(screen.getByText("Roll back is off while a change waits for its bar.")).toBeInTheDocument();
  });

  it("opens Roll back in the address, and the stop of the address previews with its own argv and confirms with that preview's id", async () => {
    open("/live/accounts?account=fake:main");
    await runCard();
    press(/^Roll back/);
    expect(address()).toBe("/live/accounts?account=fake:main&assign=rollback");
    let inside = await previewed();
    expect(previews()).toEqual([["strategies", "assign", "fake:main", "--rollback"]]);
    press(/^Confirm/, inside);
    await inside.findByText("Switch recorded");
    expect(confirms()).toEqual([["strategies", "assign", "fake:main", "--rollback", "--confirm", "ap_0000000000000001"]]);
    press("Done", inside);
    expect(address()).toBe("/live/accounts?account=fake:main");
    // The Run section reads `live slot` again after the switch and shows the version it rolled back to.
    await waitFor(() => expect(within(screen.getByRole("heading", { name: "Run" }).closest("section") ?? document.body).getByText("crypto_core@1")).toBeInTheDocument());
    cleanup();

    open("/live/accounts?account=fake:main&assign=none");
    inside = await previewed();
    expect(inside.getByRole("heading", { name: "Unassign fake:main" })).toBeInTheDocument();
    expect(previews()).toEqual([["strategies", "unassign", "fake:main"]]);
    press(/^Confirm/, inside);
    await inside.findByText("Switch recorded");
    expect(confirms()).toEqual([["strategies", "unassign", "fake:main", "--confirm", "ap_0000000000000001"]]);
    for (const argv of pc.calls.filter((call) => words(call).startsWith("strategies a") || words(call).startsWith("strategies u"))) {
      expect(["strategies assign", "strategies unassign"]).toContain(words(argv));
    }
  });

  it("turns Roll back off when there is no earlier version, and offers no Stop when nothing runs", async () => {
    open("/live/accounts?account=binance:alt");
    await runCard();
    expect(screen.getByRole("button", { name: /^Roll back/ })).toBeDisabled();
    expect(screen.getByText("No earlier version to roll back to.")).toBeInTheDocument();
    cleanup();
    open("/live/accounts?account=fake:main", { strategy: { "fake:main": null }, history: { "fake:main": [] } });
    await screen.findByText("No change yet. A confirmed switch, roll back or unassign is listed here.");
    await screen.findByText("Nothing runs on this account");
    expect(screen.queryByRole("button", { name: /^Stop/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Roll back/ })).toBeNull();
  });

  it("keeps the dialog's `assign` in the address: a reload opens it again and confirms nothing", async () => {
    open("/live/accounts?account=fake:main&assign=crypto_core%403");
    await previewed();
    expect(address()).toBe("/live/accounts?account=fake:main&assign=crypto_core%403");
    cleanup();
    fresh();
    mount("/live/accounts?account=fake:main&assign=crypto_core%403");
    const inside = await previewed();
    expect(inside.getByRole("heading", { name: "Switch fake:main to crypto_core@3" })).toBeInTheDocument();
    expect(confirms()).toHaveLength(0);
    expect(confirmButton(inside)).toBeEnabled();
    press("Cancel", inside);
    expect(address()).toBe("/live/accounts?account=fake:main");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(confirms()).toHaveLength(0);
  });

  it("offers Change in the Run section and puts the change flow in the address", async () => {
    open("/live/accounts?account=fake:main");
    await runCard();
    press(/^Change/);
    expect(address()).toBe("/live/accounts?account=fake:main&run=change");
    expect(await screen.findByRole("heading", { name: "Change what runs on fake:main" })).toBeInTheDocument();
    expect(previews()).toHaveLength(0);
  });

  it("keeps the first read's loading part, then the data on a second read with Updating", async () => {
    const first = gateOf();
    open("/live/accounts?account=fake:main", { hold: { history: first.held } });
    expect(await screen.findByRole("status", { name: "Loading the version history" })).toBeInTheDocument();
    first.release();
    await screen.findByRole("table", { name: "Version history, newest first" });
    expect(screen.queryByRole("status", { name: "Loading the version history" })).toBeNull();
    // A switch is read again from the account: the rows stay while it runs, and "Updating" says so.
    const second = gateOf();
    pc.hold.history = second.held;
    await act(async () => void (await router.navigate("/live/accounts?account=fake:main&assign=crypto_core%403")));
    const inside = await previewed();
    press(/^Confirm/, inside);
    await inside.findByText("Switch recorded");
    expect(await screen.findByText("Updating", {}, { timeout: 2000 })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Version history, newest first" })).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading the version history" })).toBeNull();
    second.release();
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
  });

  it("reads a loading part with its name for what runs, then the members", async () => {
    const gate = gateOf();
    open("/live/accounts?account=fake:main", { hold: { slot: gate.held } });
    expect(await screen.findByRole("status", { name: "Loading what runs" })).toBeInTheDocument();
    gate.release();
    await screen.findByText("mom_demo, rev_demo");
    expect(screen.queryByRole("status", { name: "Loading what runs" })).toBeNull();
  });
});

// ------------------------------------------------------------------------------------------------ the account center

describe("the version line of the account center", () => {
  it("shows crypto_core@2 in the Version of an account that runs it, a pending change beside it, and No strategy for one without", async () => {
    open("/live/accounts", {
      accounts: [ACCOUNT("binance:main", "LIVE"), ACCOUNT("binance-sandbox:main", "SANDBOX"), ACCOUNT("binance:alt", "LIVE")],
      strategy: {
        "binance:main": strategyOf(2),
        "binance-sandbox:main": strategyOf(2, { name: "crypto_core", version: 3, effective_from: "2026-12-12T00:00:00Z" }),
        "binance:alt": null,
      },
    });
    const table = await screen.findByRole("table", { name: "Accounts" });
    const row = (key: string) => within(table).getByText(key).closest("tr") as HTMLElement;
    await waitFor(() => expect(within(row("binance:main")).getByText("crypto_core@2")).toBeInTheDocument());
    expect(within(row("binance-sandbox:main")).getByText("crypto_core@2, @3 from 12 Dec 07:00")).toBeInTheDocument();
    expect(within(row("binance:alt")).getByText("No strategy")).toBeInTheDocument();
    expect(previews()).toHaveLength(0);
  });
});

// ------------------------------------------------------------------------------------------------ the strategy's runs view

describe("the strategy detail's runs view", () => {
  const SHOW = {
    version: { strategy: "crypto_core", version: 3, created: "2026-12-01T08:02:11Z", created_by: "web:trader", note: "", fit_run: "r_fit00001", refit_of: null, members: [], settings: { correlation: {}, weights: { method: "equal" }, walk_forward: {}, holdout_months: 6, warn: {} }, warnings: [], metrics: { out_of_sample: BLOCK, in_sample: BLOCK, equal_weight: BLOCK }, data: { dataset: "majors_1d", venue: { source: "binance", market: "spot-usdt" }, start: "2021-01-01", as_of: "2026-11-30" }, profile: { id: "binance_spot", content_hash: "abc" }, variants: 1, looks: [], windows: { refit_due: "2027-02-01" } },
    versions: [3, 2, 1].map((version) => ({ version, created: "2026-12-01T08:02:11Z", refit_of: null, members: 2, method: "equal", sharpe_ratio: 1.1, refit_due: "2027-02-01" })),
    stages: [],
    accounts: [{ account: "fake:main", environment: "SANDBOX", version: 2, state: "active", since: "2026-10-04T00:00:00Z" }],
    paper: [],
    reproduced: null,
    due: false,
  };

  async function openRuns(addressText: string, show: typeof SHOW = SHOW, partial: Partial<Pc> = {}) {
    fresh(partial);
    const base = transport.run;
    setTransport({
      ...transport,
      async run(argv, stdin) {
        if (words(argv) === "strategies show" && argv[2] === "crypto_core") {
          pc.calls.push(argv);
          return ok(show);
        }
        if (words(argv) === "runs show") {
          pc.calls.push(argv);
          return ok({ run: { id: argv[2], kind: "strategy_fit", state: "succeeded", metrics: { run: argv[2], folds: [], members: [], candidates: [], periods: {}, data: show.version.data, warnings: [] } }, book: null });
        }
        if (words(argv) === "runs list") return ok({ total: 0, page: 1, page_size: 10, items: [] });
        if (words(argv) === "alphas library" || words(argv) === "data list" || words(argv) === "profiles list") {
          pc.calls.push(argv);
          return ok({ items: [] });
        }
        return base(argv, stdin);
      },
    });
    return mount(addressText);
  }

  it("opens the dialog from the address with the account, previews it, and confirms with the preview's id; Cancel leaves the runs view", async () => {
    await openRuns("/research/strategies/crypto_core?view=runs&assign=crypto_core%403&account=fake:main");
    const inside = await previewed();
    expect(inside.getByRole("heading", { name: "Switch fake:main to crypto_core@3" })).toBeInTheDocument();
    expect(previews()).toEqual([["strategies", "assign", "fake:main", "crypto_core@3"]]);
    expect(confirms()).toHaveLength(0);
    press(/^Confirm/, inside);
    await inside.findByText("Switch recorded");
    expect(confirms()).toEqual([["strategies", "assign", "fake:main", "crypto_core@3", "--confirm", "ap_0000000000000001"]]);
    press("Done", inside);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(address()).toBe("/research/strategies/crypto_core?view=runs");
  });
  // ---------------------------------------------------------------------------- the buttons that open the dialog

  const RUNS = {
    ...SHOW,
    accounts: [
      { account: "binance:main", environment: "LIVE", version: 2, state: "active", since: "2026-10-04T00:00:00Z" },
      { account: "binance:alt", environment: "LIVE", version: 3, state: "active", since: "2026-11-04T00:00:00Z" },
      { account: "binance:next", environment: "LIVE", version: 3, state: "pending", since: "2026-12-12T00:00:00Z" },
    ],
  } as typeof SHOW;
  const accountsTable = async () => within(await screen.findByRole("table", { name: "Accounts on a version of crypto_core" }));
  const assignCalls = () => pc.calls.filter((argv) => argv[0] === "strategies" && (argv[1] === "assign" || argv[1] === "unassign"));

  it("Switch to @3 opens the dialog through the address with the account and the version, and the button sends no argv itself", async () => {
    await openRuns("/research/strategies/crypto_core?view=runs", RUNS);
    const table = await accountsTable();
    await screen.findByRole("heading", { name: "crypto_core@3" });
    expect(assignCalls()).toHaveLength(0);
    // Hold the dialog's preview: what is sent now is the pressing's own doing.
    const held = gateOf();
    pc.hold.preview = held.held;
    fireEvent.click(table.getByRole("button", { name: /Switch to @3/ }));
    expect(address()).toBe("/research/strategies/crypto_core?view=runs&assign=crypto_core%403&account=binance:main");
    const inside = await dialog();
    expect(inside.getByRole("heading", { name: "Switch binance:main to crypto_core@3" })).toBeInTheDocument();
    // The one argv is the dialog's preview (no `--confirm`), asked for by the dialog and held; nothing else of the family.
    await waitFor(() => expect(assignCalls()).toEqual([["strategies", "assign", "binance:main", "crypto_core@3"]]));
    expect(inside.queryByRole("button", { name: /^Confirm/ })).toBeNull();
    held.release();
    await previewed(inside);
    expect(confirms()).toHaveLength(0);
    press("Cancel", inside);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(address()).toBe("/research/strategies/crypto_core?view=runs");
    expect(confirms()).toHaveLength(0);
  });

  it("Roll back and Unassign of an account open the dialog with \"rollback\" and \"none\", and only the dialog's preview is sent", async () => {
    await openRuns("/research/strategies/crypto_core?view=runs", RUNS);
    let table = await accountsTable();
    fireEvent.click(table.getByRole("button", { name: /More changes of binance:main/ }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Roll back/ }));
    expect(address()).toBe("/research/strategies/crypto_core?view=runs&assign=rollback&account=binance:main");
    let inside = await previewed();
    expect(inside.getByRole("heading", { name: "Roll back binance:main" })).toBeInTheDocument();
    expect(assignCalls()).toEqual([["strategies", "assign", "binance:main", "--rollback"]]);
    press("Cancel", inside);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    table = await accountsTable();
    fireEvent.click(table.getByRole("button", { name: /More changes of binance:alt/ }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Unassign/ }));
    expect(address()).toBe("/research/strategies/crypto_core?view=runs&assign=none&account=binance:alt");
    inside = await previewed();
    expect(inside.getByRole("heading", { name: "Unassign binance:alt" })).toBeInTheDocument();
    expect(assignCalls()).toEqual([
      ["strategies", "assign", "binance:main", "--rollback"],
      ["strategies", "unassign", "binance:alt"],
    ]);
    expect(confirms()).toHaveLength(0);
    // Neither is a cancel, halt, resume or order of the account.
    expect(pc.calls.some((argv) => ["orders", "cancel", "halt", "resume"].some((word) => words(argv).includes(word)))).toBe(false);
  });

  it("offers no Switch on the version an account already runs, and none on an account whose change waits for its bar", async () => {
    await openRuns("/research/strategies/crypto_core?view=runs", RUNS);
    const table = await accountsTable();
    const rows = table.getAllByRole("row");
    const rowOf = (account: string) => within(rows.find((row) => within(row).queryByText(account)) as HTMLElement);
    expect(rowOf("binance:main").getByRole("button", { name: /Switch to @3/ })).toBeInTheDocument();
    expect(rowOf("binance:alt").queryByRole("button", { name: /Switch to @3/ })).toBeNull();
    expect(rowOf("binance:alt").getByRole("button", { name: /More changes of binance:alt/ })).toBeInTheDocument();
    expect(rowOf("binance:next").getByText("At the next bar")).toBeInTheDocument();
    expect(rowOf("binance:next").queryByRole("button", { name: /Switch to|More changes/ })).toBeNull();
    expect(assignCalls()).toHaveLength(0);
  });

  it("shows no change buttons when no account runs a version; Start paper is the header's button and the empty Paper sessions card's, not a switch", async () => {
    await openRuns("/research/strategies/crypto_core?view=runs", { ...SHOW, accounts: [] });
    await screen.findByText("No account runs a version of crypto_core. Switch an account puts one on it.");
    expect(screen.queryByRole("button", { name: /Switch to|More changes|Roll back|Unassign/ })).toBeNull();
    expect(screen.getAllByRole("button", { name: /Start paper/ })).toHaveLength(2);
    expect(assignCalls()).toHaveLength(0);
  });

  it("Switch an account lists the accounts of the venue, turns off the one that runs this version, and a pick opens the dialog", async () => {
    await openRuns("/research/strategies/crypto_core?view=runs", RUNS, { strategy: { "fake:main": strategyOf(2), "binance:main": strategyOf(2), "binance:alt": strategyOf(3) } });
    await screen.findByRole("heading", { name: "crypto_core@3" });
    const menu = await screen.findByRole("button", { name: /Switch an account/ });
    await waitFor(() => expect(menu).toBeEnabled());
    fireEvent.click(menu);
    // The venue is binance: the fake account is not offered.
    expect(screen.queryByRole("menuitem", { name: /fake:main/ })).toBeNull();
    expect(screen.getByRole("menuitem", { name: /binance:alt, Live/ })).toHaveAttribute("aria-disabled", "true");
    expect(assignCalls()).toHaveLength(0);
    fireEvent.click(screen.getByRole("menuitem", { name: /binance:main, Live/ }));
    expect(address()).toBe("/research/strategies/crypto_core?view=runs&assign=crypto_core%403&account=binance:main");
    await previewed();
    expect(assignCalls()).toEqual([["strategies", "assign", "binance:main", "crypto_core@3"]]);
  });

  it("turns Switch an account off while no account of the venue is offered, and sends nothing from the page", async () => {
    await openRuns("/research/strategies/crypto_core?view=runs", RUNS, { accounts: [ACCOUNT("fake:main", "SANDBOX")] });
    await screen.findByRole("heading", { name: "crypto_core@3" });
    await waitFor(() => expect(callsOf("connectors accounts").length).toBeGreaterThan(0));
    expect(screen.getByRole("button", { name: /Switch an account/ })).toBeDisabled();
    expect(assignCalls()).toHaveLength(0);
  });
});

// ------------------------------------------------------------------------------------------------ the symbol, and Paper or Live

describe("the choice of a symbol and of Paper or Live", () => {
  const part = (unit: "days" | "fills", done: number, total: number) => ({ unit, done, total });
  const slotGate = (gate: SlotGate["gate"], passed: boolean, parts: SlotGate["parts"] = []): SlotGate => ({ gate, ok: passed, parts, passed_on: passed ? "2026-12-01" : null, missing: passed ? null : "not yet" });
  const PASSED = [slotGate("reproduce", true), slotGate("paper", true, [part("days", 14, 14)])];
  const OPEN = [slotGate("reproduce", true), slotGate("paper", false, [part("days", 9, 14)])];
  const NEVER = [slotGate("reproduce", false), slotGate("paper", false, [part("days", 0, 14)])];
  const BOTH: SlotMode[] = [{ mode: "paper", available: true, reason: null }, { mode: "live", available: true, reason: null }];
  const REASON =
    "account 'fake:main' is not proved to be a demo account, and only a demo account may trade without a person: fake, binance-sandbox, each on its own demo host. No setting changes this. Nothing was sent.";
  const PAPER_ONLY: SlotMode[] = [{ mode: "paper", available: true, reason: null }, { mode: "live", available: false, reason: REASON }];

  const pickOf = (gates: SlotGate[], targets: SlotChoice["targets"] = { mode: "pick", symbols: ["BTCUSDT", "ETHUSDT", "VN30F1M"], futures: false }): SlotChoice => ({
    source: "strategy", name: "crypto_core", version: 3, strategy: "crypto_core@3", assign: "crypto_core@3", description: "", members: 1,
    metrics: { sharpe_ratio: 1.2, total_return: 0.4, max_drawdown: -0.16, win_rate: 0.53 }, targets, research_only: false, gates,
  });
  const account: RunAccount = { key: "fake:main", environment: "SANDBOX", halted: false, currency: "USDT", cash: "1000", buying_power: "1000", limits: [], modes: BOTH };
  const next = (inside: ReturnType<typeof within>) => inside.getByRole("button", { name: "Next" });

  /** The flow at its Target step, with crypto_core@3 picked. */
  async function toTarget(partial: Partial<Pc>) {
    open("/live/accounts?account=fake:main&run=change", partial);
    const inside = await dialog();
    fireEvent.click(inside.getByRole("radio", { name: "Strategy" }));
    press("Next", inside);
    fireEvent.click(inside.getByRole("button", { name: /^Choose a strategy/ }));
    fireEvent.click(await screen.findByRole("option", { name: /crypto_core@3/ }));
    press("Next", inside);
    return inside;
  }
  async function pickSymbol(inside: ReturnType<typeof within>, symbol: string) {
    fireEvent.click(inside.getByRole("button", { name: /^Choose the symbol/ }));
    fireEvent.click(await screen.findByRole("option", { name: new RegExp(`^${symbol}`) }));
  }

  it("takes a symbol of the version only, and forgets the symbol and the mode when the pick changes", () => {
    const choice = pickOf(PASSED);
    let ui = changeReducer(initialChange("strategy"), { type: "pick", name: "crypto_core" });
    expect(ui).toMatchObject({ mode: "paper", symbol: null });
    expect(stepReady("target", ui, choice, account)).toBe(false);
    expect(stepBlockedText("target", ui, choice, account)).toBe("Choose the symbol it trades.");
    expect(stepReady("target", { ...ui, symbol: "DOGEUSDT" }, choice, account)).toBe(false);
    ui = changeReducer(changeReducer(ui, { type: "symbol", symbol: "ETHUSDT" }), { type: "mode", mode: "live" });
    expect(stepReady("target", ui, choice, account)).toBe(true);
    expect(changeReducer(ui, { type: "pick", name: "crypto_core" })).toMatchObject({ symbol: "ETHUSDT", mode: "live" });
    expect(changeReducer(ui, { type: "pick", name: "other" })).toMatchObject({ symbol: null, mode: "paper" });
    expect(changeReducer(ui, { type: "source", source: "alpha" })).toMatchObject({ symbol: null, mode: "paper" });
    // A version with one fixed list, and a vth from before the choice, ask for no symbol.
    expect(stepReady("target", { ...ui, symbol: null }, pickOf(PASSED, { mode: "fixed", symbols: ["BTCUSDT"], futures: false }), account)).toBe(true);
    expect(stepReady("target", { ...ui, symbol: null }, choice, { ...account, modes: undefined })).toBe(true);
  });

  it("locks Paper until the version is reproduced, and Live until every gate passed and the account allows it", () => {
    expect(modeLock("paper", pickOf(OPEN), account)).toBeNull();
    expect(modeLock("paper", pickOf(NEVER), account)).toBe("Paper is off until the version reproduces its result.");
    expect(modeLock("live", pickOf(PASSED), account)).toBeNull();
    expect(modeLock("live", pickOf(OPEN), account)).toBe("Live is locked until every gate has passed: Paper 9 of 14 days.");
    // No gate that passed opens an account that is not a demo account, and a mode the PC does not name is off.
    expect(modeLock("live", pickOf(PASSED), { ...account, modes: PAPER_ONLY })).toBe(REASON);
    expect(modeLock("live", pickOf(PASSED), { ...account, modes: [] })).toBe("Live is not available on this account.");
    const live = { ...initialChange("strategy"), picked: "crypto_core", symbol: "BTCUSDT", mode: "live" as const };
    expect(stepReady("review", live, pickOf(OPEN), account, true)).toBe(false);
    expect(stepReady("review", live, pickOf(PASSED), account, true)).toBe(true);
    expect(stepReady("review", { ...live, mode: "paper" }, pickOf(OPEN), account, true)).toBe(true);
  });

  it("builds the argv with the choice; a roll back and the stop take none, and a symbol that reads as an option is refused", () => {
    const choice = { mode: "paper" as const, symbol: "ETHUSDT" };
    const argv = assignArgv("fake:main", "crypto_core@3", choice);
    expect(argv.slice(0, 4)).toEqual(["strategies", "assign", "fake:main", "crypto_core@3"]);
    expect(optionOf(argv, "--mode")).toBe("paper");
    expect(optionOf(argv, "--symbol")).toBe("ETHUSDT");
    expect(assignArgv("fake:main", "crypto_core@3", { mode: "live", symbol: null })).not.toContain("--symbol");
    expect(assignConfirmArgv("fake:main", "crypto_core@3", "ap_1", choice)).toEqual([...argv, "--confirm", "ap_1"]);
    expect(assignArgv("fake:main", "rollback", choice)).toEqual(["strategies", "assign", "fake:main", "--rollback"]);
    expect(assignArgv("fake:main", "none", choice)).toEqual(["strategies", "unassign", "fake:main"]);
    for (const symbol of ["--confirm", "-x", "", "BTC USDT"]) expect(validChoice({ mode: "paper", symbol }), symbol).toBe(false);
    expect(validChoice({ mode: "paper", symbol: "BTCUSDT" })).toBe(true);
  });

  it("goes through with one symbol on Paper while the paper gate is open, and sends the same choice with the preview and the confirm", async () => {
    const inside = await toTarget({ modes: BOTH, choices: [pickOf(OPEN)], effective: false });
    expect(next(inside)).toBeDisabled();
    // The search is over the symbols of the version.
    fireEvent.click(inside.getByRole("button", { name: /^Choose the symbol/ }));
    fireEvent.change(await screen.findByLabelText("Search Choose the symbol"), { target: { value: "eth" } });
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([expect.stringContaining("ETHUSDT")]);
    fireEvent.click(screen.getByRole("option", { name: /^ETHUSDT/ }));
    expect(inside.getByRole("button", { name: /^Choose the symbol/ })).toHaveTextContent("ETHUSDT");
    press("Next", inside);

    // Paper is chosen at first; Live says what is still open.
    expect(inside.getByRole("radio", { name: "Paper" })).toBeChecked();
    expect(inside.getByRole("radio", { name: "Live" })).toBeDisabled();
    expect(inside.getByText("It decides on every bar and sends no order. The Paper gate counts a session of vth paper start, not this run.")).toBeInTheDocument();
    expect(inside.getByText("Live is locked")).toBeInTheDocument();
    expect(inside.getAllByText("9 of 14 days").length).toBeGreaterThan(0);
    press("Next", inside);

    expect(await inside.findByRole("table", { name: "Gates of this switch" })).toBeInTheDocument();
    expect(inside.getByText("Paper: no order is sent").parentElement).toHaveTextContent("ETHUSDT");
    expect(inside.getByText("These are the orders it would send. On paper none of them is sent.")).toBeInTheDocument();
    press(/^Assign/, inside);
    expect(await inside.findByText("Assigned")).toBeInTheDocument();
    const asked = previews();
    expect(asked).toEqual([assignArgv("fake:main", "crypto_core@3", { mode: "paper", symbol: "ETHUSDT" })]);
    expect(confirms()).toEqual([[...(asked[0] ?? []), "--confirm", "ap_0000000000000001"]]);
  });

  it("offers Live on a demo account once every gate passed, with what it does", async () => {
    const inside = await toTarget({ modes: BOTH, choices: [pickOf(PASSED, { mode: "pick", symbols: ["VN30F1M"], futures: true })] });
    await pickSymbol(inside, "VN30F1M");
    expect(inside.getByText("Futures")).toBeInTheDocument();
    press("Next", inside);
    expect(inside.getByRole("radio", { name: "Paper" })).toBeChecked();
    fireEvent.click(inside.getByRole("radio", { name: "Live" }));
    expect(inside.getByText("Live sends orders to fake:main, within its limits. This is a demo account: no real money.")).toBeInTheDocument();
    expect(inside.queryByText("Live is locked")).toBeNull();
    press("Next", inside);
    await inside.findByRole("table", { name: "Gates of this switch" });
    expect(inside.getByText("Live: orders go to the demo venue")).toBeInTheDocument();
    expect(inside.queryByText(/On paper none of them is sent/)).toBeNull();
    expect(previews()).toEqual([assignArgv("fake:main", "crypto_core@3", { mode: "live", symbol: "VN30F1M" })]);
  });

  it("locks both while the version is not reproduced: Next stays off, with the reason", async () => {
    const inside = await toTarget({ modes: BOTH, choices: [pickOf(NEVER)] });
    await pickSymbol(inside, "BTCUSDT");
    press("Next", inside);
    expect(inside.getByRole("radio", { name: "Paper" })).toBeDisabled();
    expect(inside.getByRole("radio", { name: "Live" })).toBeDisabled();
    expect(inside.getByText("Paper is off until the version reproduces its result.")).toBeInTheDocument();
    expect(next(inside)).toBeDisabled();
    expect(previews()).toHaveLength(0);
  });

  it("locks Live with the PC's reason on an account that is not a demo account, whatever its gates say", async () => {
    const inside = await toTarget({ modes: PAPER_ONLY, choices: [pickOf(PASSED, { mode: "fixed", symbols: ["BTCUSDT"], futures: false })] });
    // One fixed list: the symbols are read only, as before.
    expect(inside.getByText("This strategy trades 1 symbol.")).toBeInTheDocument();
    press("Next", inside);
    expect(inside.getByRole("radio", { name: "Live" })).toBeDisabled();
    expect(inside.getByText(REASON)).toBeInTheDocument();
    press("Next", inside);
    await inside.findByRole("table", { name: "Gates of this switch" });
    expect(previews()).toEqual([assignArgv("fake:main", "crypto_core@3", { mode: "paper", symbol: null })]);
  });

  it("gives the steps of today for a vth without the choice: no picker, no mode, and the argv of before", async () => {
    const inside = await toTarget({ modes: undefined, choices: [pickOf(PASSED)] });
    expect(inside.queryByRole("button", { name: /^Choose the symbol/ })).toBeNull();
    expect(inside.getByText("BTCUSDT")).toBeInTheDocument();
    press("Next", inside);
    expect(inside.queryByRole("radio", { name: "Paper" })).toBeNull();
    expect(inside.getByText(/^The mode is the account's: a sandbox account asks for/)).toBeInTheDocument();
    press("Next", inside);
    await inside.findByRole("table", { name: "Gates of this switch" });
    expect(inside.queryByText(/no order is sent|demo venue/)).toBeNull();
    expect(previews()).toEqual([["strategies", "assign", "fake:main", "crypto_core@3"]]);
  });

  it("words a change that waits with its mode and its symbol, and one of an older vth without", () => {
    const at = "2026-12-12T00:00:00Z";
    expect(slotPendingText({ strategy: "crypto_core", version: 3, effective_from: at, run_mode: "paper", picked: ["ETHUSDT"] })).toMatch(/^Next: crypto_core@3 \(Paper ETHUSDT\), from the bar that closes at /);
    expect(slotPendingText({ strategy: "crypto_core", version: 3, effective_from: at, run_mode: "live", picked: null })).toMatch(/^Next: crypto_core@3 \(Live\), from /);
    expect(slotPendingText({ strategy: "crypto_core", version: 3, effective_from: at })).toMatch(/^Next: crypto_core@3, from /);
    expect(slotPendingText({ strategy: null, version: null, effective_from: at, run_mode: null, picked: null })).toMatch(/^Next: nothing \(stopped\), from /);
  });

  it("has a Vietnamese entry for every text of the new steps", async () => {
    const DATA = /^(fake:main|crypto_core.*|BTCUSDT|ETHUSDT|SOLUSDT|VN30F1M|USDT|SELL|BUY|not yet|ap_\w+|r_\w+.*|\d+ (orders|warning|days|of 14).*|no open orders|The out-of-sample Sharpe is low\.)$/;
    const seen: string[] = [];
    const look = () => seen.push(...textsOf(window.document.querySelector("[role=dialog]") ?? window.document.body));
    for (const [modes, gates] of [[BOTH, OPEN], [BOTH, NEVER], [PAPER_ONLY, PASSED], [BOTH, PASSED]] as const) {
      const inside = await toTarget({ modes, choices: [pickOf(gates, { mode: "pick", symbols: ["BTCUSDT"], futures: true })] });
      look();
      await pickSymbol(inside, "BTCUSDT");
      look();
      press("Next", inside);
      look();
      const live = inside.getByRole("radio", { name: "Live" });
      if (!(live as HTMLInputElement).disabled) fireEvent.click(live);
      look();
      if (gates !== NEVER) {
        press("Next", inside);
        await inside.findByRole("table", { name: "Gates of this switch" });
        look();
      }
      cleanup();
    }
    expect(missing([...new Set(seen)].filter((text) => !DATA.test(text)))).toEqual([]);
  });
});
