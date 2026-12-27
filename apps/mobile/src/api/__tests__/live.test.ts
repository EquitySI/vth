import { ApiError } from "../../design/contract/common";
import { failure } from "../../screens/shared/__tests__/pc";
import { SENT_WORDS, doctor, fill, haltChange, livePc, wordsOf } from "../../screens/trading-shared/__tests__/pc";
import { argv } from "../argv";
import { createLiveApi, driftOf, haltedHead, lastOrderOf, liveAccountOf, parseVersion, strategyOf } from "../live";
import type { ConnectorAccount } from "../types";

// The calls of the Live tab: each is a read or the one `connectors halt` (Spec 30 sections 4.1 and
// 13.2). A recorded PC answers; no venue is called.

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

  it("tells halted, needing a sign-in, trading and ready accounts apart", () => {
    const row = { key: "demo:main", environment: "SANDBOX", halted: false, live_enabled: false, pending: null, session: { present: true, expires_at: null }, authenticated_at: "2026-12-01T00:00:00Z" } as ConnectorAccount;
    const statusOf = (over: object) => liveAccountOf({ ...row, ...over }).status;
    expect(statusOf({ halted: true, live_enabled: true })).toBe("halted");
    expect(statusOf({ session: { present: false, expires_at: null }, authenticated_at: null })).toBe("needs_auth");
    expect(statusOf({ pending: { step_id: "s", started_at: "x", expires_at: null } })).toBe("needs_auth");
    expect(statusOf({ live_enabled: true })).toBe("live");
    expect(liveAccountOf(row)).toEqual({ key: "demo:main", environment: "SANDBOX", status: "ready" });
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

describe("what the Live tab may send", () => {
  it("is a read or the halt: every call of a full walk is on the list", async () => {
    const pc = livePc({ "connectors fills": { key: "k", fills: [fill("F1", 5)], cursor: null } });
    const api = createLiveApi(pc.transport, DEVICE);
    const heads = await api.accounts();
    await api.states();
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

    const words = new Set(pc.sent().map(wordsOf));
    expect([...words].filter((word) => !SENT_WORDS.includes(word))).toEqual([]);
    // The write commands the phone never sends: none of them has a builder.
    const sentText = pc.sent().map((call) => call.join(" "));
    for (const refused of ["connectors resume", "connectors enable", "connectors disable", "connectors add", "connectors submit", "connectors cancel", "connectors remove", "connectors auth", "strategies assign"]) {
      expect(sentText.filter((text) => text.startsWith(refused))).toEqual([]);
    }
  });
});
