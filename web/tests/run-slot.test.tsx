import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { LiveSlot, SlotChoice, SlotGate, SlotRun } from "../src/api/liveSlot";
import { type Envelope, type Transport, setTransport } from "../src/api/transport";
import type { AssignPreview } from "../src/design/contract/strategies";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as catalog } from "../src/i18n/vi";
import { I18nProvider } from "../src/lib/i18n";
import { tradingRoutes } from "../src/routes/trading";
import { changeReducer, gateProgress, gateState, initialChange, stepReady, type RunAccount } from "../src/screens/switch-version/run";

// The Run slot of an account (`live slot`, Spec 40 section 10) on a fake PC that answers with documents of the shape the
// command sends: the card in each state, each gate as numbers (not started, partial, passed), the five-step change flow
// (Source, Pick, Target, Mode, Review) that previews `strategies assign KEY NAME@V` and confirms that preview's id, and the
// stop through `strategies unassign`. No path without the gates is drawn. Only the `fake` connector appears.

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

const part = (unit: "days" | "bars" | "fills", done: number, total: number) => ({ unit, done, total });
const gate = (name: SlotGate["gate"], passed: boolean, parts: SlotGate["parts"] = [], missing = "not yet"): SlotGate => ({
  gate: name,
  ok: passed,
  parts,
  passed_on: passed ? "2026-12-01" : null,
  missing: passed ? null : missing,
});

/** The two gates of a sandbox account, passed. */
const SANDBOX_PASSED = [gate("reproduce", true), gate("paper", true, [part("days", 14, 14)])];
/** The five gates of a live account: one passed, two counted part of the way, two not started. */
const LIVE_PARTIAL = [
  gate("reproduce", true),
  gate("paper", false, [part("days", 9, 14)], "paper: 9 of 14 days"),
  gate("bars", false, [part("bars", 40, 100)], "paper: 40 of 100 bars"),
  gate("sandbox", false, [part("days", 0, 7), part("fills", 0, 10)], "no sandbox run yet"),
  gate("holdout", false, [], "the holdout was not looked at"),
];
const LIVE_PASSED = [
  gate("reproduce", true),
  gate("paper", true, [part("days", 14, 14)]),
  gate("bars", true, [part("bars", 100, 100)]),
  gate("sandbox", true, [part("days", 7, 7), part("fills", 10, 10)]),
  gate("holdout", true),
];

const METRICS = { sharpe_ratio: 1.21, total_return: 0.4, max_drawdown: -0.16, win_rate: 0.53 };

const RUN = (over: Partial<SlotRun> = {}): SlotRun => ({
  account: "fake:main",
  source: "strategy",
  name: "crypto_core",
  strategy: "crypto_core@2",
  version: 2,
  members: 2,
  member_names: ["mom_demo", "rev_demo"],
  symbols: ["BTCUSDT", "ETHUSDT"],
  mode: "paper",
  since: "2026-12-04T00:00:00Z",
  last_signal: { at: "2026-12-10T00:00:00Z", text: "BTCUSDT +0.4000, ETHUSDT +0.2000" },
  record: { preview_id: "ap_00000000000000a1", by: "web:trader", at: "2026-12-03T11:20:37Z", gates_passed: 2, gates_total: 2, no_gates: false },
  gates: SANDBOX_PASSED,
  can_roll_back: true,
  later: false,
  ...over,
});

const choice = (over: Partial<SlotChoice>): SlotChoice => ({
  source: "strategy",
  name: "crypto_core",
  version: 3,
  strategy: "crypto_core@3",
  assign: "crypto_core@3",
  description: "two alphas",
  members: 2,
  metrics: METRICS,
  targets: { mode: "fixed", symbols: [], futures: false },
  research_only: false,
  gates: SANDBOX_PASSED,
  ...over,
});

const ALPHAS: SlotChoice[] = [
  choice({ source: "alpha", name: "mom_demo", version: 1, strategy: "mom_solo@1", assign: "mom_solo@1", members: 1, description: "" }),
  choice({
    source: "alpha",
    name: "rev_demo",
    version: null,
    strategy: null,
    assign: null,
    members: 1,
    description: "",
    gates: [gate("reproduce", false, [], "No strategy of rev_demo alone is saved."), gate("paper", false, [part("days", 0, 14)], "No strategy of rev_demo alone is saved.")],
  }),
];

const ACCOUNT = (key: string, environment: "SANDBOX" | "LIVE", over: Record<string, unknown> = {}) => {
  const [connector = "", name = ""] = key.split(":");
  return {
    key, connector, account: name, environment, version: 1, fields: [], session: { present: true, expires_at: null }, pending: null,
    authenticated_at: "2026-12-10T08:00:00Z", live_enabled: environment === "LIVE", max_order_value: "50", max_orders_per_day: 20, max_notional_per_day: "500",
    caps_currency: "USDT", created_at: "2026-12-09T08:00:00Z", updated_at: "2026-12-10T08:00:00Z", halted: false, strategy: null, ...over,
  };
};
const SNAPSHOT = { key: "fake:main", account_id: "main", environment: "SANDBOX", currency: "USDT", cash: "1000.00", equity: "1100.00", buying_power: "1000.00", at: "2026-12-10T09:00:00Z", positions: [] };
const CAPABILITIES = { markets: [], order_types: ["MARKET"], tifs: [], environments: ["SANDBOX", "LIVE"], supports_cancel: true, supports_partial_fill: true, supports_stream: false, instrument_source: "static", notes: "" };
const CONNECTORS = [{ id: "fake", name: "Fake connector", version: "1.0.0", description: "Fake connector for tests", fields: [], auth_steps: [], capabilities: CAPABILITIES, halves: [], kind: "test", venue: "fake", installed: true, install: null }];

// ------------------------------------------------------------------------------------------------ the fake PC

interface Pc {
  calls: string[][];
  environment: "SANDBOX" | "LIVE";
  halted: boolean;
  slot: SlotRun | null;
  pending: LiveSlot["pending"];
  choices: { alpha: SlotChoice[]; strategy: SlotChoice[] };
  slotFails: boolean;
  previewGates: { gate: string; ok: boolean; detail: string }[];
  refuse: Envelope | null;
  stopFails: Envelope | null;
  count: number;
}

let pc: Pc;
const words = (argv: string[]) => argv.slice(0, 2).join(" ");
const callsOf = (command: string) => pc.calls.filter((argv) => words(argv) === command);

const slotDocument = (argv: string[]): LiveSlot => {
  const at = argv.indexOf("--choices");
  const source = at === -1 ? null : (argv[at + 1] as "alpha" | "strategy");
  const query = argv.includes("--query") ? (argv[argv.indexOf("--query") + 1] ?? "") : "";
  return {
    account: argv[2] ?? "",
    environment: pc.environment,
    halted: pc.halted,
    slot: pc.slot,
    pending: pc.pending,
    sources: [
      { source: "alpha", available: true, later: false, reason: null },
      { source: "strategy", available: true, later: false, reason: null },
      { source: "portfolio", available: false, later: true, reason: "A portfolio has no route in the engine yet: it is drawn for later." },
    ],
    source,
    choices: source ? pc.choices[source].filter((row) => row.name.includes(query)) : [],
    change: { assign: "strategies assign", stop: "strategies unassign", no_gates: false },
  };
};

const preview = (argv: string[], confirmed: boolean): AssignPreview => {
  const unassign = argv[1] === "unassign";
  const ref = unassign ? null : (argv[3] ?? "");
  const [strategy = "", version = "0"] = (ref ?? "").split("@");
  return {
    preview_id: `ap_${String(pc.count).padStart(16, "0")}`,
    account: argv[2] ?? "",
    environment: pc.environment,
    action: unassign ? "unassign" : "assign",
    from: pc.slot ? { strategy: pc.slot.strategy.split("@")[0] ?? "", version: pc.slot.version } : null,
    to: unassign ? null : { strategy, version: Number(version) },
    effective_from: "2026-12-12T00:00:00Z",
    gates: unassign ? [{ gate: "trade_diff", ok: true, detail: "no orders: the positions stay as they are" }] : (pc.previewGates as AssignPreview["gates"]),
    results: null,
    trades: [],
    est_cost: "0.00",
    currency: "USDT",
    confirmed: confirmed ? { by: "web:trader", at: "2026-12-11T09:00:00Z" } : null,
    ok: unassign || pc.previewGates.every((row) => row.ok),
  };
};

const transport: Transport = {
  async run(argv) {
    pc.calls.push(argv);
    switch (words(argv)) {
      case "connectors list":
        return ok({ connectors: CONNECTORS, venues: [] });
      case "connectors accounts":
        return ok({ accounts: [ACCOUNT("fake:main", pc.environment, { halted: pc.halted })] });
      case "connectors account":
        return ok({ ...SNAPSHOT, environment: pc.environment });
      case "connectors orders":
        return ok({ key: argv[2], open_orders: [], history: [] });
      case "connectors fills":
        return ok({ key: argv[2], fills: [], cursor: null });
      case "connectors doctor":
        return ok({ key: argv[2], ok: true, checks: [{ name: "auth", ok: true, detail: "session valid", fix: "" }] });
      case "live drift":
        return ok({ audit_found: false, alert: { state: "ok" }, summary: { orders: 0, sent: 0 }, fills: { fill_rate: null, reasons: {} }, notes: [] });
      case "live slot":
        return pc.slotFails ? fail("NETWORK", "Cannot reach the PC.") : ok(slotDocument(argv));
      case "strategies history":
        return ok({ account: argv[2], items: [] });
      case "strategies list":
        return ok({ items: [] });
      case "strategies assign":
      case "strategies unassign": {
        const confirm = argv.includes("--confirm");
        if (!confirm) {
          pc.count += 1;
          return ok(preview(argv, false));
        }
        if (argv[1] === "unassign" && pc.stopFails) return pc.stopFails;
        if (pc.refuse) return pc.refuse;
        const done = preview(argv, true);
        pc.pending = { strategy: done.to?.strategy ?? null, version: done.to?.version ?? null, effective_from: done.effective_from };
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

function Probe() {
  const here = useLocation();
  return (
    <>
      <output data-testid="address">{here.pathname + here.search}</output>
      <Outlet />
    </>
  );
}

function open(address: string, partial: Partial<Pc> = {}) {
  pc = {
    calls: [],
    environment: "SANDBOX",
    halted: false,
    slot: RUN(),
    pending: null,
    choices: { alpha: ALPHAS, strategy: [choice({})] },
    slotFails: false,
    previewGates: [
      { gate: "reproducible", ok: true, detail: "r_5b0e8d64" },
      { gate: "paper_stage", ok: true, detail: "14 of 14 days" },
      { gate: "no_open_orders", ok: true, detail: "no open orders" },
    ],
    refuse: null,
    stopFails: null,
    count: 0,
    ...partial,
  };
  setTransport(transport);
  const router = createMemoryRouter([{ element: <Probe />, children: [...tradingRoutes, { path: "*", element: <p>another page</p> }] }], { initialEntries: [address] });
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

const address = () => screen.getByTestId("address").textContent;
const press = (name: string | RegExp, scope: ReturnType<typeof within> | typeof screen = screen) => fireEvent.click(scope.getByRole("button", { name }));
const runCard = async () => within((await screen.findByRole("heading", { name: "Run" })).closest("section") ?? document.body);
const dialog = async () => within(await screen.findByRole("dialog"));

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  setTransport(null);
});

// ------------------------------------------------------------------------------------------------ the rules

describe("the rules of the change flow", () => {
  const account: RunAccount = { key: "fake:main", environment: "SANDBOX", halted: false, currency: "USDT", cash: "1000", buying_power: "1000", limits: [] };

  it("says each gate's progress as numbers and its state: not started, partial, passed", () => {
    const [reproduce, paper, bars, sandbox, holdout] = LIVE_PARTIAL as [SlotGate, SlotGate, SlotGate, SlotGate, SlotGate];
    expect(gateProgress(reproduce)).toBe("Reproduced");
    expect(gateProgress(paper)).toBe("9 of 14 days");
    expect(gateProgress(bars)).toBe("40 of 100 bars");
    expect(gateProgress(sandbox)).toBe("0 of 7 days and 0 of 10 fills");
    expect(gateProgress(holdout)).toBe("Not looked at");
    expect([reproduce, paper, sandbox, holdout].map(gateState)).toEqual(["passed", "partial", "none", "none"]);
  });

  it("takes a pick only with a saved version and every gate passed, and holds no direct path", () => {
    const ui = { ...initialChange(), picked: "x" };
    const unsaved = ALPHAS[1] as SlotChoice;
    expect(stepReady("pick", ui, unsaved, account)).toBe(false);
    expect(stepReady("mode", ui, choice({ gates: LIVE_PARTIAL }), account)).toBe(false);
    expect(stepReady("mode", ui, choice({}), account)).toBe(true);
    // The review also needs a passed preview, and the account typed in full for a live account.
    expect(stepReady("review", ui, choice({}), account, false)).toBe(false);
    expect(stepReady("review", ui, choice({}), account, true)).toBe(true);
    const live = { ...account, environment: "LIVE" as const };
    expect(stepReady("review", ui, choice({ gates: LIVE_PASSED }), live, true)).toBe(false);
    expect(stepReady("review", { ...ui, typed: "fake:main" }, choice({ gates: LIVE_PASSED }), live, true)).toBe(true);
    expect(Object.keys(initialChange())).not.toContain("noGates");
    // A portfolio is looked at, never taken.
    expect(stepReady("source", changeReducer(initialChange(), { type: "source", source: "portfolio" }), null, account)).toBe(false);
  });
});

// ------------------------------------------------------------------------------------------------ the card

describe("the Run card", () => {
  it("loading: a loading part with its name until `live slot` answers", async () => {
    open("/live/accounts?account=fake:main");
    expect(await screen.findByRole("status", { name: /Loading what runs/ })).toBeInTheDocument();
    await runCard();
  });

  it("empty: nothing runs, with Choose what to run, which opens the change flow in the address", async () => {
    open("/live/accounts?account=fake:main", { slot: null });
    const card = await runCard();
    expect(await card.findByText("Nothing runs on this account")).toBeInTheDocument();
    press("Choose what to run", card);
    expect(address()).toBe("/live/accounts?account=fake:main&run=change");
    expect(await screen.findByRole("dialog", { name: "Change what runs on fake:main" })).toBeInTheDocument();
  });

  it("a strategy: its version, members, mode, targets, last signal, gates as numbers and its record", async () => {
    open("/live/accounts?account=fake:main");
    const card = await runCard();
    expect(await card.findByText("crypto_core@2")).toBeInTheDocument();
    expect(card.getByText("mom_demo, rev_demo")).toBeInTheDocument();
    expect(card.getByText("BTCUSDT, ETHUSDT")).toBeInTheDocument();
    expect(card.getByText("Sandbox: orders go to the venue's sandbox, no real money")).toBeInTheDocument();
    expect(card.getByText("2 of 2 passed")).toBeInTheDocument();
    const gates = within(card.getByRole("table", { name: "Gates of what runs" }));
    expect(gates.getByText("14 of 14 days")).toBeInTheDocument();
    expect(gates.getAllByText("Passed")).toHaveLength(2);
    expect(card.getByText(/^Assigned .* by web:trader, preview ap_00000000000000a1, gates 2 of 2$/)).toBeInTheDocument();
    expect(callsOf("live slot")[0]).toEqual(["live", "slot", "fake:main"]);
  });

  it("an alpha: the alpha's name with the version that holds it alone, and no members line", async () => {
    open("/live/accounts?account=fake:main", { slot: RUN({ source: "alpha", name: "mom_demo", strategy: "mom_solo@1", version: 1, members: 1, member_names: ["mom_demo"] }) });
    const card = await runCard();
    expect(await card.findByText("mom_demo (mom_solo@1)")).toBeInTheDocument();
    expect(card.getByText("Alpha")).toBeInTheDocument();
    expect(card.queryByText("mom_demo, rev_demo")).toBeNull();
  });

  it("a live account: five gates, partial and not started counted as numbers", async () => {
    open("/live/accounts?account=fake:main", { environment: "LIVE", slot: RUN({ mode: "live", gates: LIVE_PARTIAL }) });
    const card = await runCard();
    const gates = within(await card.findByRole("table", { name: "Gates of what runs" }));
    expect(gates.getByText("9 of 14 days")).toBeInTheDocument();
    expect(gates.getByText("40 of 100 bars")).toBeInTheDocument();
    expect(gates.getByText("0 of 7 days and 0 of 10 fills")).toBeInTheDocument();
    expect(gates.getAllByText("In progress")).toHaveLength(2);
    expect(gates.getAllByText("Not started")).toHaveLength(2);
    expect(gates.getByText("Passed")).toBeInTheDocument();
    expect(card.getByText("1 of 5 passed")).toBeInTheDocument();
  });

  it("a change waiting for its bar, and a halted account, are said", async () => {
    open("/live/accounts?account=fake:main", { halted: true, pending: { strategy: "crypto_core", version: 3, effective_from: "2026-12-12T00:00:00Z" } });
    const card = await runCard();
    expect(await card.findByText(/^Next: crypto_core@3, from the bar that closes at /)).toBeInTheDocument();
    expect(card.getByText("Halted: it sends no order until someone resumes the account.")).toBeInTheDocument();
  });

  it("error: the message with Try again, which reads again", async () => {
    open("/live/accounts?account=fake:main", { slotFails: true });
    const card = await runCard();
    expect(await card.findByText("What runs did not load")).toBeInTheDocument();
    pc.slotFails = false;
    press("Try again", card);
    expect(await card.findByText("crypto_core@2")).toBeInTheDocument();
  });

  it("Roll back opens the switch dialog in the address; it is off with no earlier version", async () => {
    open("/live/accounts?account=fake:main");
    const card = await runCard();
    await card.findByText("crypto_core@2");
    press(/^Roll back/, card);
    expect(address()).toBe("/live/accounts?account=fake:main&assign=rollback");
    cleanup();
    open("/live/accounts?account=fake:main", { slot: RUN({ can_roll_back: false }) });
    const again = await runCard();
    await again.findByText("crypto_core@2");
    expect(again.getByRole("button", { name: /^Roll back/ })).toBeDisabled();
  });

  it("Stop asks first, then previews `strategies unassign` and confirms that preview's id", async () => {
    open("/live/accounts?account=fake:main");
    const card = await runCard();
    await card.findByText("crypto_core@2");
    press(/^Stop/, card);
    const asked = await dialog();
    expect(asked.getByText("Runs strategy crypto_core@2")).toBeInTheDocument();
    expect(pc.calls.filter((argv) => argv[1] === "unassign")).toHaveLength(0);
    press(/^Stop/, asked);
    await waitFor(() => expect(pc.calls.filter((argv) => argv[1] === "unassign")).toEqual([
      ["strategies", "unassign", "fake:main"],
      ["strategies", "unassign", "fake:main", "--confirm", "ap_0000000000000001"],
    ]));
    expect(await card.findByText(/^Next: nothing \(stopped\), from the bar that closes at /)).toBeInTheDocument();
  });

  it("a stop that fails says so, and the account runs what it did", async () => {
    open("/live/accounts?account=fake:main", { stopFails: fail("STRATEGY_GATE", "fake:main has changed since the preview. Preview again.") });
    const card = await runCard();
    await card.findByText("crypto_core@2");
    press(/^Stop/, card);
    press(/^Stop/, await dialog());
    expect(await card.findByText("It was not stopped")).toBeInTheDocument();
    expect(card.getByText("fake:main has changed since the preview. Preview again.")).toBeInTheDocument();
  });
});

// ------------------------------------------------------------------------------------------------ the change flow

async function toPick(source: "Alpha" | "Strategy" = "Strategy") {
  open("/live/accounts?account=fake:main&run=change");
  const inside = await dialog();
  expect(inside.getByText("Step 1 of 5")).toBeInTheDocument();
  fireEvent.click(inside.getByRole("radio", { name: source }));
  press("Next", inside);
  return inside;
}

async function pick(inside: ReturnType<typeof within>, label: RegExp) {
  fireEvent.click(inside.getByRole("button", { name: /^Choose an? (alpha|strategy)/ }));
  fireEvent.click(await screen.findByRole("option", { name: label }));
}

describe("the five-step change flow", () => {
  it("Source: a portfolio is drawn and not available, with the reason, and Next stays off", async () => {
    open("/live/accounts?account=fake:main&run=change");
    const inside = await dialog();
    fireEvent.click(inside.getByRole("radio", { name: "Portfolio (Not available yet)" }));
    expect(inside.getByText("A portfolio has no route in the engine yet: it is drawn for later.")).toBeInTheDocument();
    expect(inside.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("Pick: the alphas of `live slot --choices alpha`; one with no saved version of it alone cannot be chosen", async () => {
    const inside = await toPick("Alpha");
    expect(inside.getByText("Step 2 of 5")).toBeInTheDocument();
    await waitFor(() => expect(callsOf("live slot").some((argv) => argv.includes("--choices") && argv.includes("alpha"))).toBe(true));
    fireEvent.click(inside.getByRole("button", { name: /^Choose an alpha/ }));
    expect(await screen.findByRole("option", { name: /rev_demo/ })).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(await screen.findByRole("option", { name: /mom_demo/ }));
    expect(inside.getByRole("button", { name: "Next" })).toBeEnabled();
  });

  it("goes Source, Pick, Target, Mode, Review on a sandbox account and confirms the review's preview id", async () => {
    const inside = await toPick("Strategy");
    await pick(inside, /crypto_core@3/);
    press("Next", inside);
    expect(inside.getByText("Step 3 of 5")).toBeInTheDocument();
    expect(inside.getByText(/the symbols come from the version's dataset and its alphas/)).toBeInTheDocument();
    press("Next", inside);
    expect(inside.getByText("Step 4 of 5")).toBeInTheDocument();
    expect(within(inside.getByRole("table", { name: "Gates of the pick" })).getAllByText("Passed")).toHaveLength(2);
    press("Next", inside);
    expect(inside.getByText("Step 5 of 5")).toBeInTheDocument();
    expect(await inside.findByRole("table", { name: "Gates of this switch" })).toBeInTheDocument();
    expect(callsOf("strategies assign")).toEqual([["strategies", "assign", "fake:main", "crypto_core@3"]]);
    press(/^Assign/, inside);
    expect(await inside.findByText("Assigned")).toBeInTheDocument();
    expect(callsOf("strategies assign").at(-1)).toEqual(["strategies", "assign", "fake:main", "crypto_core@3", "--confirm", "ap_0000000000000001"]);
    press("Done", inside);
    expect(address()).toBe("/live/accounts?account=fake:main");
  });

  it("Mode: a live account is locked while a gate is open, with each open gate in numbers", async () => {
    const inside = await (async () => {
      open("/live/accounts?account=fake:main&run=change", { environment: "LIVE", choices: { alpha: ALPHAS, strategy: [choice({ gates: LIVE_PARTIAL })] } });
      const scope = await dialog();
      fireEvent.click(scope.getByRole("radio", { name: "Strategy" }));
      press("Next", scope);
      return scope;
    })();
    await pick(inside, /crypto_core@3/);
    press("Next", inside);
    press("Next", inside);
    expect(inside.getByText("Live is locked")).toBeInTheDocument();
    expect(inside.getByText(/^A live account takes it once every gate has passed: Paper 9 of 14 days; Decided bars 40 of 100 bars; Sandbox 0 of 7 days and 0 of 10 fills; Holdout look not looked at\.$/)).toBeInTheDocument();
    expect(inside.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("Review on a live account asks for the key typed in full before Assign is on", async () => {
    open("/live/accounts?account=fake:main&run=change", { environment: "LIVE", choices: { alpha: ALPHAS, strategy: [choice({ gates: LIVE_PASSED })] } });
    const inside = await dialog();
    fireEvent.click(inside.getByRole("radio", { name: "Strategy" }));
    press("Next", inside);
    await pick(inside, /crypto_core@3/);
    press("Next", inside);
    press("Next", inside);
    press("Next", inside);
    await inside.findByRole("table", { name: "Gates of this switch" });
    const assign = inside.getByRole("button", { name: /^Assign/ });
    expect(assign).toBeDisabled();
    fireEvent.change(inside.getByRole("textbox", { name: "Type fake:main to confirm a live account" }), { target: { value: "fake:mai" } });
    expect(assign).toBeDisabled();
    fireEvent.change(inside.getByRole("textbox", { name: "Type fake:main to confirm a live account" }), { target: { value: "fake:main" } });
    expect(assign).toBeEnabled();
  });

  it("a preview with a failed gate keeps Assign off; a refused confirm says nothing changed and goes back to the review", async () => {
    open("/live/accounts?account=fake:main&run=change", { previewGates: [{ gate: "no_open_orders", ok: false, detail: "1 open order" }] });
    let inside = await dialog();
    fireEvent.click(inside.getByRole("radio", { name: "Strategy" }));
    press("Next", inside);
    await pick(inside, /crypto_core@3/);
    for (let step = 0; step < 3; step += 1) press("Next", inside);
    await inside.findByText("1 open order");
    expect(inside.getByRole("button", { name: /^Assign/ })).toBeDisabled();
    cleanup();

    open("/live/accounts?account=fake:main&run=change", { refuse: fail("STRATEGY_GATE", "A gate fails: 1 open order") });
    inside = await dialog();
    fireEvent.click(inside.getByRole("radio", { name: "Strategy" }));
    press("Next", inside);
    await pick(inside, /crypto_core@3/);
    for (let step = 0; step < 3; step += 1) press("Next", inside);
    await inside.findByRole("table", { name: "Gates of this switch" });
    press(/^Assign/, inside);
    expect(await inside.findByText("Nothing changed: the assign was refused")).toBeInTheDocument();
    expect(inside.getByText("A gate fails: 1 open order")).toBeInTheDocument();
    press("Back to the review", inside);
    expect(await inside.findByText("Step 5 of 5")).toBeInTheDocument();
  });

  it("draws no path without the gates: no direct-run control and no 'no gates' words anywhere in the flow", async () => {
    open("/live/accounts?account=fake:main&run=change", { environment: "LIVE", choices: { alpha: ALPHAS, strategy: [choice({ gates: LIVE_PASSED })] } });
    const inside = await dialog();
    const none = () => {
      expect(screen.queryByRole("checkbox")).toBeNull();
      expect(screen.queryByText(/no gates/i)).toBeNull();
      expect(screen.queryByText(/directly/i)).toBeNull();
      expect(screen.queryByText(/live run --alpha/)).toBeNull();
    };
    none();
    fireEvent.click(inside.getByRole("radio", { name: "Alpha" }));
    press("Next", inside);
    await pick(inside, /mom_demo/);
    none();
    press("Next", inside);
    press("Next", inside);
    none();
    for (const argv of pc.calls) expect(argv).not.toContain("--no-gates");
  });
});

// ------------------------------------------------------------------------------------------------ the words

const NAMES = ["title", "placeholder", "alt", "data-label"];
function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  const walker = window.document.createTreeWalker(root as Node, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (text !== "" && !node.parentElement?.closest("[translate=no], script, style, output")) found.add(text);
  }
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no]")) continue;
    for (const name of NAMES) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));
const KEPT = Object.entries(catalog)
  .filter(([key, to]) => key === to && key.includes("{}"))
  .map(([key]) => new RegExp(`^${key.split("{}").map((part) => part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("[\\s\\S]+?")}$`));
function missing(texts: readonly string[]): string[] {
  return texts
    .filter((text) => {
      const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
      return /\p{L}/u.test(rest) && translate(text, "vi") === text && !(text in catalog) && !KEPT.some((pattern) => pattern.test(text));
    })
    .sort();
}
/** Data the PC sent: keys, names, ids, symbols and the signal's own text. */
const DATA = /^(fake:main|crypto_core@\d|mom_demo.*|rev_demo|mom_demo, rev_demo|BTCUSDT.*|ap_\w+|r_\w+|Fake connector.*|main|USDT|Updated \d\d:\d\d:\d\d UTC|two alphas|1 open order|14 of 14 days|no open orders|paper: .*|no sandbox run yet|the holdout was not looked at|No strategy of rev_demo alone is saved\.|\/live\/.*)$/;

describe("the Vietnamese words", () => {
  it("covers the Run card of a live account with partial gates and a waiting change", async () => {
    open("/live/accounts?account=fake:main", { environment: "LIVE", slot: RUN({ mode: "live", gates: LIVE_PARTIAL }), pending: { strategy: null, version: null, effective_from: "2026-12-12T00:00:00Z" } });
    const card = await runCard();
    await card.findByRole("table", { name: "Gates of what runs" });
    expect(missing(textsOf(card.getByRole("table", { name: "Gates of what runs" }).closest("section") ?? window.document.body).filter((text) => !DATA.test(text)))).toEqual([]);
  });

  it("covers each step of the change flow", async () => {
    open("/live/accounts?account=fake:main&run=change", { environment: "LIVE", choices: { alpha: ALPHAS, strategy: [choice({ gates: LIVE_PARTIAL })] } });
    const inside = await dialog();
    const seen: string[] = [...textsOf(window.document.querySelector("[role=dialog]") ?? window.document.body)];
    fireEvent.click(inside.getByRole("radio", { name: "Portfolio (Not available yet)" }));
    seen.push(...textsOf(window.document.querySelector("[role=dialog]") ?? window.document.body));
    fireEvent.click(inside.getByRole("radio", { name: "Alpha" }));
    press("Next", inside);
    await pick(inside, /mom_demo/);
    seen.push(...textsOf(window.document.querySelector("[role=dialog]") ?? window.document.body));
    press("Next", inside);
    seen.push(...textsOf(window.document.querySelector("[role=dialog]") ?? window.document.body));
    press("Next", inside);
    seen.push(...textsOf(window.document.querySelector("[role=dialog]") ?? window.document.body));
    expect(missing([...new Set(seen)].filter((text) => !DATA.test(text)))).toEqual([]);
  });
});
