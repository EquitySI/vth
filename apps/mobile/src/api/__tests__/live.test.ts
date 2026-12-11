import { ApiError } from "../../design/contract/common";
import { failure } from "../../screens/runs/__tests__/pc";
import { SENT_WORDS, doctor, fill, haltChange, livePc, wordsOf } from "../../screens/trading-shared/__tests__/pc";
import { argv } from "../argv";
import { createLiveApi, driftOf, haltedHead, lastOrderOf, parseVersion, strategyOf } from "../live";

// The calls of the Live tab: each is a read, the one `connectors halt`, or a paper control (Spec 30 sections 4.1, 6.10.8
// and 13.2). A recorded PC answers; no venue is called.

const DEVICE = "Pixel 9";

describe("the account list", () => {
  it("reads `connectors accounts` once and gives each account one status", async () => {
    const pc = livePc();

    const heads = await createLiveApi(pc.transport, DEVICE).accounts();

    expect(pc.sent()).toEqual([argv.connectorsAccounts()]);
    expect(heads.map((head) => [head.key, head.status])).toEqual([
      ["binance:main", "live"],
      ["okx-sandbox:test", "needs_auth"],
      ["bybit:main", "ready"],
      ["binance-sandbox:main", "halted"],
      ["fake:main", "ready"],
    ]);
  });

  it("offers Halt on every account but a halted one", async () => {
    const heads = await createLiveApi(livePc().transport, DEVICE).accounts();

    expect(heads.filter((head) => !head.can_halt).map((head) => head.key)).toEqual(["binance-sandbox:main"]);
    expect(heads.every((head) => head.can_halt === !head.halted)).toBe(true);
  });

  it("turns the version text of a row into the version line", () => {
    expect(strategyOf({ active: "crypto_core@2", pending: "crypto_core@3" })).toEqual({
      active: { name: "crypto_core", version: 2, since: "", due: false },
      pending: { name: "crypto_core", version: 3, effective_from: "" },
    });
    expect(strategyOf({ active: null, pending: null })).toBeNull();
    expect(strategyOf(null)).toBeNull();
    expect(strategyOf({ active: { name: "a", version: 1, since: "2026-12-01T00:00:00Z", due: true }, pending: null })?.active).toEqual({ name: "a", version: 1, since: "2026-12-01T00:00:00Z", due: true });
    expect(parseVersion("core@x")).toBeNull();
    expect(parseVersion("@2")).toBeNull();
  });

  it("applies a halt to a row", () => {
    const halted = haltedHead({ halted: false, status: "live" as const, can_halt: true, updated_at: "a" }, "b");
    expect(halted).toEqual({ halted: true, status: "halted", can_halt: false, updated_at: "b" });
    expect(haltedHead({ halted: false, status: "live" as const, can_halt: true, updated_at: "a" }, null).updated_at).toBe("a");
  });
});

describe("the figures of a Live card", () => {
  it("reads `connectors account` and `connectors orders` of the account, and the last order is the newest one sent", async () => {
    const pc = livePc();

    const figures = await createLiveApi(pc.transport, DEVICE).figures({ key: "binance:main", status: "live" });

    expect(pc.sent()).toEqual(expect.arrayContaining([argv.connectorsAccount("binance:main"), argv.connectorsOrders("binance:main")]));
    expect(pc.sent()).toHaveLength(2);
    expect(figures).toMatchObject({ currency: "USDT", equity: "529.32", open_orders: 1, positions: 1 });
    expect(figures.last_order).toMatchObject({ side: "SELL", symbol: "ETHUSDT" });
  });

  it("never asks the venue about an account that needs a sign-in", async () => {
    const pc = livePc();

    await expect(createLiveApi(pc.transport, DEVICE).figures({ key: "okx-sandbox:test", status: "needs_auth" })).rejects.toBeInstanceOf(ApiError);

    expect(pc.sent()).toEqual([]);
  });

  it("never asks the venue about a halted account that was never signed in", async () => {
    const pc = livePc();
    const head = { key: "okx-sandbox:test", status: "halted" as const, session: { present: false, expires_at: null }, authenticated_at: null };

    await expect(createLiveApi(pc.transport, DEVICE).figures(head)).rejects.toBeInstanceOf(ApiError);

    expect(pc.sent()).toEqual([]);
  });

  it("fails on its own: the error is the CLI's message", async () => {
    const pc = livePc({ "connectors account": failure("CONNECTOR_NETWORK", "The venue did not answer.") });

    await expect(createLiveApi(pc.transport, DEVICE).figures({ key: "binance:main", status: "live" })).rejects.toMatchObject({
      view: { code: "CONNECTOR_NETWORK", message: "The venue did not answer." },
    });
  });

  it("finds no last order in an audit that sent none", () => {
    expect(lastOrderOf([])).toBeNull();
    expect(lastOrderOf([{ at: "2026-12-01T00:00:00Z", action: "submit", sent: true, dry_run: true, request: { symbol: "A", side: "BUY" } }])).toBeNull();
    expect(lastOrderOf([{ at: "2026-12-01T00:00:00Z", action: "cancel", sent: true, dry_run: false }])).toBeNull();
  });
});

describe("the account center", () => {
  it("reads `connectors list` with its venues and gives every connector its venue, kind and package", async () => {
    const pc = livePc();

    const list = await createLiveApi(pc.transport, DEVICE).list();

    expect(pc.sent()).toEqual([argv.connectorsList()]);
    expect(list.venues).toHaveLength(10);
    expect(list.connectors.find((item) => item.id === "bybit")).toMatchObject({ kind: "live", venue: "bybit", installed: false, install: "vector-trading-connectors" });
    expect(list.connectors.find((item) => item.id === "bybit-sandbox")).toMatchObject({ kind: "sandbox", venue: "bybit", installed: true });
  });

  it("shows an older PC with no venues as no venues", async () => {
    const pc = livePc({ "connectors list": { connectors: [] } });

    expect((await createLiveApi(pc.transport, DEVICE).list()).venues).toEqual([]);
  });
});

describe("one account", () => {
  it("reads the account, its open orders, its fills, the doctor and the drift, each by its own call", async () => {
    const pc = livePc({ "connectors fills": { key: "binance:main", fills: [fill("F1", 90), fill("F2", 60)], cursor: "c2" } });
    const api = createLiveApi(pc.transport, DEVICE);

    const snapshot = await api.snapshot("binance:main");
    const open = await api.openOrders("binance:main");
    const checks = await api.doctor("binance:main");
    const drift = await api.drift("binance:main");

    expect(snapshot).toMatchObject({ currency: "USDT", equity: "529.32" });
    expect(open).toHaveLength(1);
    expect(checks.map((check) => check.name)).toEqual(["auth", "clock"]);
    expect(drift).toMatchObject({ alert: "ok", weighted_bps: 3.2, fill_rate: 1, orders: 4, sent: 4 });
    expect(pc.sent()).toEqual([argv.connectorsAccount("binance:main"), argv.connectorsOrders("binance:main", true), argv.connectorsDoctor("binance:main"), argv.liveDrift("binance:main")]);
  });

  it("walks the fills to their head with the cursor and keeps the newest first", async () => {
    const pages = [
      { key: "k", fills: [fill("F1", 90), fill("F2", 80)], cursor: "c1" },
      { key: "k", fills: [fill("F3", 70)], cursor: "c2" },
      { key: "k", fills: [], cursor: "c2" },
    ];
    const pc = livePc({ "connectors fills": () => pages.shift() });

    const fills = await createLiveApi(pc.transport, DEVICE).fills("binance:main", 2);

    expect(fills.map((item) => item.fill_id)).toEqual(["F3", "F2"]);
    expect(pc.sent()).toEqual([argv.connectorsFills("binance:main", null), argv.connectorsFills("binance:main", "c1"), argv.connectorsFills("binance:main", "c2")]);
  });

  it("stops walking the fills after ten pages", async () => {
    const pc = livePc({ "connectors fills": (call: string[]) => ({ key: "k", fills: [fill(`F${call.length}`, 1)], cursor: `c${Math.random()}` }) });

    await createLiveApi(pc.transport, DEVICE).fills("binance:main", 5);

    expect(pc.count("connectors fills")).toBe(10);
  });

  it("takes the document of a doctor that found a failing check as its answer", async () => {
    const pc = livePc({ "connectors doctor": () => ({ ok: false, schema: "vt.connectors.doctor.v1", data: doctor("binance:main", true), error: { code: "DOCTOR_FAILED", message: "a check failed" } }) });

    const checks = await createLiveApi(pc.transport, DEVICE).doctor("binance:main");

    expect(checks.find((check) => !check.ok)).toMatchObject({ name: "clock", fix: "Set the PC clock." });
  });

  it("reads a drift with nothing known as a dash with its reason, and no audit as no report", () => {
    expect(driftOf({ audit_found: true, alert: { state: "unknown" }, fills: { fill_rate: null, reason: "no fill journal" }, summary: { orders: 2, sent: 2, arrival_slippage_bps: { weighted_bps: null } } })).toMatchObject({ weighted_bps: null, fill_rate: null, reason: "no fill journal" });
    expect(driftOf({ audit_found: false })).toBeNull();
  });

  it("says the account is not listed when its key is not there", async () => {
    await expect(createLiveApi(livePc().transport, DEVICE).head("nope:main")).rejects.toMatchObject({ view: { code: "CONNECTOR_ACCOUNT_NOT_FOUND" } });
  });
});

describe("the halt", () => {
  it("sends one `connectors halt` with the device named in the reason, and answers once the PC reports the account halted", async () => {
    const pc = livePc();

    const answer = await createLiveApi(pc.transport, DEVICE).halt("binance:main");

    expect(pc.sent()).toEqual([["connectors", "halt", "--reason", `halted from ${DEVICE}`, "--", "binance:main"]]);
    expect(answer.key).toBe("binance:main");
  });

  it("is not a halt when the PC answers another account or one not halted", async () => {
    const other = livePc({ "connectors halt": haltChange("fake:main") });
    await expect(createLiveApi(other.transport, DEVICE).halt("binance:main")).rejects.toMatchObject({ view: { code: "HALT_NOT_CONFIRMED" } });

    const open = livePc({ "connectors halt": { ...haltChange("binance:main"), account: { halted: false } } });
    await expect(createLiveApi(open.transport, DEVICE).halt("binance:main")).rejects.toMatchObject({ view: { code: "HALT_NOT_CONFIRMED" } });
  });

  it("rejects with the CLI's message and problems verbatim", async () => {
    const pc = livePc({ "connectors halt": () => ({ ok: false, schema: "vt.error.v1", error: { code: "CONNECTOR_CONFIG", message: "The halt file cannot be written.", details: { problems: ["disk full"] } } }) });

    await expect(createLiveApi(pc.transport, DEVICE).halt("binance:main")).rejects.toMatchObject({
      view: { code: "CONNECTOR_CONFIG", message: "The halt file cannot be written.", problems: [{ field: "", message: "disk full" }] },
    });
  });
});

describe("paper", () => {
  const query = { table: "fills" as const, limit: 20 };

  it("reads the status, the table of the open tab and the equity chart", async () => {
    const pc = livePc();

    const view = await createLiveApi(pc.transport, DEVICE).paperView(query);

    expect(pc.sent()).toEqual(expect.arrayContaining([argv.paperStatus(), argv.paperTable("fills", 20), argv.paperEquityTable(300)]));
    expect(view.status.session).toMatchObject({ id: "p_406287ca", alpha: "mom_demo", strategy: null });
    expect(view.table?.name).toBe("fills");
    expect(view.equity?.name).toBe("equity");
  });

  it("answers no session as an answer, and reads no table then", async () => {
    const pc = livePc({ "paper status": failure("PAPER_ERROR", "no paper session") });

    const view = await createLiveApi(pc.transport, DEVICE).paperView(query);

    expect(view.status.session).toBeNull();
    expect(pc.sent()).toEqual([argv.paperStatus()]);
  });

  it("keeps the status when a table does not load", async () => {
    const pc = livePc({ "paper table": failure("SERVER", "busy") });

    const view = await createLiveApi(pc.transport, DEVICE).paperView(query);

    expect(view.status.session).not.toBeNull();
    expect(view.table).toBeNull();
    expect(view.equity).toBeNull();
  });

  it("reads the version a session runs, from the text or the object", async () => {
    const withText = livePc({ "paper status": { ...livePcStatus(), session: { ...livePcStatus().session, strategy: "crypto_core@2" } } });
    expect((await createLiveApi(withText.transport, DEVICE).paperView(query)).status.session?.strategy).toEqual({ name: "crypto_core", version: 2 });
    const withObject = livePc({ "paper status": { ...livePcStatus(), session: { ...livePcStatus().session, strategy: { name: "crypto_core", version: 3 } } } });
    expect((await createLiveApi(withObject.transport, DEVICE).paperView(query)).status.session?.strategy).toEqual({ name: "crypto_core", version: 3 });
  });

  it.each([
    ["pause", argv.paperPause(), "paused"],
    ["resume", argv.paperResume(), "running"],
    ["stop", argv.paperStop(false), "stopped"],
    ["stop_flatten", argv.paperStop(true), "stopped"],
  ] as const)("sends %s once and answers the status as the PC has it", async (control, expected, state) => {
    const pc = livePc();

    const view = await createLiveApi(pc.transport, DEVICE).paperControl(control, query);

    expect(pc.sent().filter((call) => call[0] === "paper" && call[1] !== "status" && call[1] !== "table")).toEqual([expected]);
    expect(view.status.control_state).toBe(state);
  });
});

describe("what the Live tab may send", () => {
  it("is a read, the halt or a paper control: every call of a full walk is on the list", async () => {
    const pc = livePc({ "connectors fills": { key: "k", fills: [fill("F1", 5)], cursor: null } });
    const api = createLiveApi(pc.transport, DEVICE);
    const heads = await api.accounts();
    await api.list();
    for (const head of heads.filter((item) => item.status !== "needs_auth")) {
      await api.figures(head);
    }
    await api.head("binance:main");
    await api.snapshot("binance:main");
    await api.openOrders("binance:main");
    await api.fills("binance:main", 25);
    await api.doctor("binance:main");
    await api.drift("binance:main");
    await api.halt("binance:main");
    await api.paperView({ table: "decisions", limit: 20 });
    for (const control of ["pause", "resume", "stop", "stop_flatten"] as const) {
      await api.paperControl(control, { table: "fills", limit: 20 });
    }

    const words = new Set(pc.sent().map(wordsOf));
    expect([...words].filter((word) => !SENT_WORDS.includes(word))).toEqual([]);
    // The write commands the phone never sends: none of them has a builder.
    const sentText = pc.sent().map((call) => call.join(" "));
    for (const refused of ["connectors resume", "connectors enable", "connectors disable", "connectors add", "connectors submit", "connectors cancel", "connectors remove", "connectors auth", "strategies assign"]) {
      expect(sentText.filter((text) => text.startsWith(refused))).toEqual([]);
    }
  });
});

function livePcStatus() {
  return {
    session: { id: "p_1", started_at: "2026-12-01T00:00:00Z", alpha: "mom_demo", params: "{}", profile: "binance_spot", feed: "f", interval: "60m", config: "{}", risk: "{}", max_order_value: 2000, max_orders_per_bar: 50 },
    control_state: "running",
    flatten_on_stop: false,
    stop_file: false,
    last_bar: null,
    equity: 1,
    cash: 1,
    drawdown: 0,
    positions: [],
    counts: { bars: 1, fills: 0, decisions: 0 },
    events: [],
  };
}
