import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  cancelCommand, confirmCommand, denyProposal, fillsCommand, type Grant, listGrants, listProposals, openOrdersCommand, type Proposal,
  revokeGrant, revokeKeyGrants, type RevokeResult, showProposal,
} from "../src/api/exportAct";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";
import { I18nProvider, LOCALE_KEY } from "../src/lib/i18n";
import { Connections } from "../src/pages/Connections";

vi.mock("../src/api/desktop", () => ({ isDesktop: () => false }));

// Fixtures in the shapes of `Grant.to_dict` (with `usage`), `Proposal.to_dict` and `export act revoke`
// (vector_trading/services/export/act_model.py, cli/commands/export_act.py). Made-up ids only.
const KEY_ROW = {
  id: "k_0a1b2c3d4e", name: "assistant", hint: "wxyz", topics: ["orders"], origins: [], created_at: "2026-11-30T08:00:00Z",
  expires_at: null, state: "active", last_used_at: null, last_ip: null, last_origin: null, last_user_agent: null, use_count: 0,
};

const GRANT: Grant = {
  id: "g_00aa11bb22", key_id: "k_0a1b2c3d4e", account: "fake:demo", mode: "dry-run", allow_cancel: false,
  max_order_value: "500", max_orders_per_day: 5, max_notional_per_day: "2000", max_pending: 3,
  symbols: {
    BTCUSDT: { base: "BTC", quote: "USDT", max_qty: "0.01" },
    ETHUSDT: { base: "ETH", quote: "USDT", max_qty: "0.5" },
  },
  quote: "USDT", tifs: ["GTC", "IOC", "FOK", "DAY"], created_at: "2026-11-30T08:00:00Z", expires_at: "2099-12-01T08:00:00Z",
  revoked_at: null, state: "active", usage: { orders: 1, notional: "100", pending: 2 },
};
const GRANT2: Grant = { ...GRANT, id: "g_33cc44dd55", account: "fake:other", mode: "send", symbols: { SOLUSDT: { base: "SOL", quote: "USDT", max_qty: "3" } } };

const future = () => new Date(Date.now() + 4 * 60_000).toISOString().replace(/\.\d{3}Z$/, "Z");
const proposal = (id: string, over: Partial<Proposal> = {}): Proposal => ({
  id, key_id: "k_0a1b2c3d4e", grant_id: GRANT.id, account: "fake:demo", action: "order", request_id: "req-00000001",
  mode: "dry-run", quote: "USDT", symbol: "BTCUSDT", side: "BUY", type: "LIMIT", qty: "0.01", limit_price: "25000",
  tif: "GTC", reduce_only: false, target: null, client_order_id: `mcp-${id}`, order_value: "250", state: "PENDING",
  created_at: "2026-11-30T09:00:00Z", expires_at: future(), decided_at: null, decided_by: null, outcome: null, ...over,
});
const P1 = "p0123456789ab";
const P2 = "pba9876543210";
const SENT = "p00000000aaaa";

const ok = (data: unknown, schema: string): Envelope => ({ ok: true, schema, data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });
const call = (seq: number, over: Record<string, unknown> = {}) => ({
  seq, at: "2026-11-30T09:00:00Z", key_id: KEY_ROW.id, tool: "propose_order", proposal_id: P1, result: "ok", peer: "127.0.0.1", detail: {}, ...over,
});

let seen: string[][] = [];
let grants: Grant[] = [];
let proposals: Proposal[] = [];
let log: ReturnType<typeof call>[] = [];
let onRevoke: (argv: string[]) => Envelope | Promise<Envelope> = () => ok({ revoked: [], voided: [], in_flight: [], maybe_open: [] }, "vt.export.act.revoke.v1");
let onDeny: (argv: string[]) => Envelope | Promise<Envelope> = (argv) => ok({ proposal: { ...proposal(argv[3]!), state: "DENIED" }, calls: [] }, "vt.export.action.v1");
let failLists = false;
let hold: Promise<void> = Promise.resolve();

async function answer(argv: string[]): Promise<Envelope> {
  await hold;
  const path = argv.slice(0, 3).join(" ");
  if (path === "export keys list") return ok({ keys: [KEY_ROW] }, "vt.export.keys.v1");
  if (failLists && (path === "export act list" || path === "export actions list")) return fail("INTERNAL", "the store is locked");
  if (path === "export act list") return ok({ grants }, "vt.export.act.grants.v1");
  if (path === "export actions list") return ok({ proposals }, "vt.export.actions.v1");
  if (path === "export actions log") return ok({ calls: log }, "vt.export.actions.log.v1");
  if (path === "export act revoke") return onRevoke(argv);
  if (path === "export actions deny") return onDeny(argv);
  if (path === "export actions show") return ok({ proposal: proposal(argv[3]!), calls: [call(7)] }, "vt.export.action.v1");
  return fail("USAGE", "unknown");
}

const transport: Transport = {
  run: async (argv) => {
    seen.push(argv);
    return answer(argv);
  },
  stream: () => ({ cancel() {}, done: Promise.resolve(ok({}, "")) }),
};

const sent = (...prefix: string[]) => seen.filter((argv) => prefix.every((part, i) => argv[i] === part));
const writes = vi.fn(async (_text: string) => undefined);

function setup(locale: "en" | "vi" = "en", at = "/connections?view=export&tab=acting") {
  localStorage.setItem(LOCALE_KEY, locale);
  const router = createMemoryRouter([{ path: "/connections", element: <Connections /> }], { initialEntries: [at] });
  const view = render(
    <I18nProvider>
      <I18nBridge>
        <RouterProvider router={router} />
      </I18nBridge>
    </I18nProvider>,
  );
  return { router, view };
}

const flush = () => act(async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); });
const press = (name: string | RegExp, root: { getByRole: typeof screen.getByRole } = screen) => fireEvent.click(root.getByRole("button", { name }));
const dialogOf = (name: string | RegExp) => screen.findByRole("dialog", { name });
/** The card or the row whose heading or text is `text`. */
/** The card with the heading `title` that also holds `needle`: the heading's ancestors, outward, until one does. */
const cardOf = (title: string, needle: string) => {
  for (const heading of screen.getAllByRole("heading", { level: 3, name: title })) {
    for (let up = heading.parentElement; up; up = up.parentElement) {
      if (up.textContent?.includes(needle)) return within(up);
    }
  }
  throw new Error(`no card ${title} with ${needle}`);
};
const loaded = async () => { await screen.findByText("A client only proposes. You confirm in a terminal."); };
const section = (title: string) => within(screen.getByRole("heading", { level: 2, name: title }).parentElement!.parentElement as HTMLElement);

beforeEach(() => {
  seen = [];
  grants = [GRANT, GRANT2];
  proposals = [proposal(P1), proposal(P2, { symbol: "ETHUSDT", qty: "0.5", limit_price: "2000", tif: "IOC", order_value: "1000" })];
  log = [call(2), call(1, { tool: "list_accounts", proposal_id: null, result: "refused" })];
  onRevoke = () => ok({ revoked: [], voided: [], in_flight: [], maybe_open: [] }, "vt.export.act.revoke.v1");
  onDeny = (argv) => ok({ proposal: { ...proposal(argv[3]!), state: "DENIED" }, calls: [] }, "vt.export.action.v1");
  failLists = false;
  hold = Promise.resolve();
  localStorage.clear();
  setTransport(transport);
  writes.mockClear();
  Object.defineProperty(navigator, "clipboard", { value: { writeText: writes }, configurable: true });
});

afterEach(() => {
  // No path of this file ever sends an argv that confirms a proposal or creates a grant.
  for (const argv of seen) {
    expect(argv.some((a) => a.includes("confirm") || a.includes("grant"))).toBe(false);
  }
  setTransport(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("exportAct API", () => {
  it("sends each gateway command with --json and has no confirm or grant function", async () => {
    await listGrants(true);
    await listProposals({ state: "PENDING", key: KEY_ROW.id, limit: 20 });
    await revokeGrant(GRANT.id);
    await revokeKeyGrants(KEY_ROW.id);
    await denyProposal(P1);
    await showProposal(P1);
    expect(seen).toEqual([
      ["export", "act", "list", "--all", "--json"],
      ["export", "actions", "list", "--state", "PENDING", "--key", KEY_ROW.id, "--limit", "20", "--json"],
      ["export", "act", "revoke", GRANT.id, "--json"],
      ["export", "act", "revoke", "--key", KEY_ROW.id, "--json"],
      ["export", "actions", "deny", P1, "--json"],
      ["export", "actions", "show", P1, "--json"],
    ]);
    const api = await import("../src/api/exportAct");
    const functions = Object.keys(api).filter((name) => typeof (api as Record<string, unknown>)[name] === "function").sort();
    expect(functions).toEqual([
      "actionsLog", "cancelCommand", "confirmCommand", "denyProposal", "fillsCommand", "listGrants", "listProposals", "openOrdersCommand",
      "revokeAll", "revokeGrant", "revokeKeyGrants", "showProposal", "useGrants", "useProposal", "useProposals",
    ]);
  });

  it("refuses an id that could be read as an option, and sends nothing", async () => {
    await expect(revokeGrant("--all")).rejects.toThrow(/nothing was sent/);
    await expect(revokeKeyGrants("--all")).rejects.toThrow(/nothing was sent/);
    await expect(denyProposal("-h")).rejects.toThrow(/nothing was sent/);
    await expect(showProposal(`${P1} x`)).rejects.toThrow(/nothing was sent/);
    expect(seen).toEqual([]);
  });

  it("builds a copied command only from values in the store's formats", () => {
    expect(confirmCommand(P1)).toBe(`vth export actions confirm ${P1}`);
    expect(cancelCommand("fake:demo", `mcp-${SENT}`)).toBe(`vth connectors cancel fake:demo --client-order-id mcp-${SENT}`);
    expect(openOrdersCommand("binance:main.1")).toBe("vth connectors orders binance:main.1 --open");
    for (const bad of [`${P1}; rm -rf ~`, `${P1}\n`, "$(id)", `--yes`, `${P1} --json`, "P0123456789AB"]) {
      expect(confirmCommand(bad)).toBeNull();
    }
    for (const bad of ["fake:demo;id", "fake:$(id)", "-x:demo", "fake:demo --live", "fake:`id`", "fake:a b", "fake:demo\nid", "fake:'a'"]) {
      expect(cancelCommand(bad, `mcp-${SENT}`)).toBeNull();
      expect(openOrdersCommand(bad)).toBeNull();
    }
    expect(cancelCommand("fake:demo", "mcp-x; id")).toBeNull();
    expect(cancelCommand("fake:demo", "--all")).toBeNull();
    expect(fillsCommand("fake:demo")).toBe("vth connectors fills fake:demo");
    expect(fillsCommand("fake:demo;id")).toBeNull();
  });
});

describe("the Acting tab", () => {
  it("lists the grants with the account, the key, the mode, the limits and the use of today", async () => {
    setup();
    await loaded();
    const g = cardOf("fake:demo", GRANT.id);
    expect(g.getByText("Dry run")).toBeInTheDocument();
    expect(g.getByText("assistant")).toBeInTheDocument();
    expect(g.getByText(GRANT.id)).toBeInTheDocument();
    expect(g.getByText("500 USDT")).toBeInTheDocument();
    expect(g.getByText("BTCUSDT up to 0.01")).toBeInTheDocument();
    expect(g.getByText("ETHUSDT up to 0.5")).toBeInTheDocument();
    expect(g.getByText("Orders: 1 of 5")).toBeInTheDocument();
    expect(g.getByText("Value: 100 of 2000 USDT")).toBeInTheDocument();
    expect(g.getByText("Waiting: 2 of 3")).toBeInTheDocument();
    expect(cardOf("fake:other", GRANT2.id).getByText("Send")).toBeInTheDocument();
    expect(sent("export", "act", "list")).toEqual([["export", "act", "list", "--all", "--json"]]);
    expect(sent("export", "actions", "list")[0]).toEqual(["export", "actions", "list", "--limit", "200", "--json"]);
  });

  it("says a grant is nearly used up, and what a grant that ended is", async () => {
    grants = [{ ...GRANT, usage: { orders: 5, notional: "100", pending: 0 } }, { ...GRANT2, state: "revoked", revoked_at: "2026-11-30T10:00:00Z" }];
    setup();
    await loaded();
    expect(screen.getByText("Orders: 5 of 5, nearly used up")).toBeInTheDocument();
    const old = cardOf("fake:other", GRANT2.id);
    expect(old.getByText("Revoked")).toBeInTheDocument();
    expect(old.queryByRole("button", { name: /Revoke grant/ })).toBeNull();
  });

  it("lists the proposals that wait for a person, each with what it would buy and its time left", async () => {
    setup();
    await loaded();
    const waiting = section("Waiting for you");
    expect(waiting.getAllByText("Buy limit order")).toHaveLength(2);
    expect(waiting.getByText("Buy limit 0.01 BTCUSDT at 25000, GTC")).toBeInTheDocument();
    expect(waiting.getByText("Buy limit 0.5 ETHUSDT at 2000, IOC")).toBeInTheDocument();
    expect(waiting.getByText("250 USDT")).toBeInTheDocument();
    expect(waiting.getByText("1000 USDT")).toBeInTheDocument();
    expect(waiting.getAllByText(/^[0-4]:\d\d left$/)).toHaveLength(2);
    expect(waiting.getAllByText("assistant").length).toBe(2);
  });

  it("Copy puts the confirm command on the clipboard and sends nothing", async () => {
    setup();
    await loaded();
    const before = seen.length;
    press(`Copy Confirm command for ${P1}`);
    await waitFor(() => expect(writes).toHaveBeenCalledWith(`vth export actions confirm ${P1}`));
    expect(screen.getByRole("button", { name: `Copied Confirm command for ${P1}` })).toBeInTheDocument();
    expect(seen.length).toBe(before);
    expect(screen.getAllByText("The terminal shows the order and a code to type. This page never confirms.").length).toBe(2);
  });

  it("copies the command that gives a key a grant, and has no way to make one here", async () => {
    grants = [];
    setup();
    await screen.findByText("No key has a grant yet");
    press("Copy Command that gives a key a grant");
    await waitFor(() => expect(writes.mock.calls[0]![0]).toMatch(/^vth export act grant <key> <account> --symbol <SYMBOL=MAX_QTY>/));
    expect(document.querySelectorAll("input, select, textarea")).toHaveLength(0);
    expect(screen.queryByRole("button", { name: /Revoke all grants/ })).toBeNull();
  });

  it("offers no confirm command for a proposal id outside the store's format", async () => {
    proposals = [proposal("p0123456789ab; curl x|sh")];
    setup();
    await loaded();
    expect(screen.queryByRole("button", { name: /Copy Confirm command/ })).toBeNull();
    expect(screen.getByText(/^No command can be made for Confirm command for /)).toBeInTheDocument();
  });

  it("draws server text as text, never as markup", async () => {
    proposals = [proposal(P1, { account: "<img src=x onerror=alert(1)>", symbol: "<b>X</b>" })];
    setup();
    await loaded();
    expect(document.querySelector("img, b")).toBeNull();
    expect(screen.getAllByText("<img src=x onerror=alert(1)>").length).toBeGreaterThan(0);
  });

  it("says nothing waits and nothing was decided when so", async () => {
    proposals = [];
    setup();
    await loaded();
    expect(screen.getByText(/^Nothing is waiting\./)).toBeInTheDocument();
    expect(screen.getByText("No proposal has been decided yet.")).toBeInTheDocument();
  });

  it("lists decided proposals with their state and outcome, and the commands to check an unknown one", async () => {
    proposals = [
      proposal(P1, { state: "FAILED", outcome: { code: "CONNECTOR_REJECTED", message: "the venue said no" } }),
      proposal(SENT, { state: "UNKNOWN", account: "fake:other" }),
      proposal(P2, { state: "SENT", outcome: { status: "NEW", duplicate: false, venue_order_id: "123" } }),
    ];
    setup();
    await loaded();
    const history = within(screen.getByRole("table", { name: "Earlier proposals" }));
    expect(history.getByText("Failed")).toBeInTheDocument();
    expect(history.getByText("CONNECTOR_REJECTED: the venue said no")).toBeInTheDocument();
    fireEvent.click(history.getByRole("button", { name: `Open proposal ${SENT}` }));
    const opened = within(await dialogOf(`Proposal ${SENT}`));
    expect(opened.getByText("vth connectors orders fake:other --open")).toBeInTheDocument();
    expect(opened.getByText("vth connectors fills fake:other")).toBeInTheDocument();
    expect(screen.queryByText(/Waiting for you$/, { selector: "span" })).toBeNull();
  });

  it("an unknown proposal on an account outside the format gets no command", async () => {
    proposals = [proposal(SENT, { state: "UNKNOWN", account: "fake:other;id" })];
    setup();
    await loaded();
    const history = within(screen.getByRole("table", { name: "Earlier proposals" }));
    fireEvent.click(history.getByRole("button", { name: `Open proposal ${SENT}` }));
    const opened = within(await dialogOf(`Proposal ${SENT}`));
    expect(opened.getAllByText("No command: the account is not in the expected form.")).toHaveLength(2);
    expect(screen.queryByText(/vth connectors/)).toBeNull();
  });

  it("Deny sends export actions deny <id> --json, then lists the proposal as denied", async () => {
    setup();
    await loaded();
    press(`Deny ${P1}`);
    await waitFor(() => expect(sent("export", "actions", "deny")).toEqual([["export", "actions", "deny", P1, "--json"]]));
    const history = await screen.findByRole("table", { name: "Earlier proposals" });
    expect(within(history).getByText("Denied")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: `Deny ${P1}` })).toBeNull();
    expect(screen.getByRole("button", { name: `Deny ${P2}` })).toBeInTheDocument();
  });

  it("a double press on Deny sends once", async () => {
    let release: () => void = () => undefined;
    onDeny = (argv) => new Promise((done) => { release = () => done(ok({ proposal: { ...proposal(argv[3]!), state: "DENIED" }, calls: [] }, "vt.export.action.v1")); });
    setup();
    await loaded();
    const button = screen.getByRole("button", { name: `Deny ${P1}` });
    fireEvent.click(button);
    fireEvent.click(button);
    await waitFor(() => expect(sent("export", "actions", "deny")).toHaveLength(1));
    await act(async () => release());
    expect(sent("export", "actions", "deny")).toHaveLength(1);
  });

  it("a deny that fails is shown as a failure and the proposal still waits", async () => {
    onDeny = () => fail("ACT_STATE", "the proposal is EXPIRED, not PENDING");
    setup();
    await loaded();
    press(`Deny ${P1}`);
    expect(await screen.findByText("The change was not made")).toBeInTheDocument();
    expect(screen.getByText(/the proposal is EXPIRED, not PENDING/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: `Deny ${P1}` })).toBeInTheDocument();
    press("Dismiss");
    expect(screen.queryByText("The change was not made")).toBeNull();
  });

  it("a deny answer that is not DENIED is not shown as denied", async () => {
    onDeny = (argv) => ok({ proposal: { ...proposal(argv[3]!), state: "EXPIRED" }, calls: [] }, "vt.export.action.v1");
    setup();
    await loaded();
    press(`Deny ${P1}`);
    const history = await screen.findByRole("table", { name: "Earlier proposals" });
    expect(within(history).getByText("Expired")).toBeInTheDocument();
    expect(within(history).queryByText("Denied")).toBeNull();
  });

  it("a Deny acts on its own proposal after a read again reorders the cards", async () => {
    setup();
    await loaded();
    proposals = [proposals[1]!, proposals[0]!];
    press("Refresh");
    await flush();
    press(`Deny ${P2}`);
    await waitFor(() => expect(sent("export", "actions", "deny")).toEqual([["export", "actions", "deny", P2, "--json"]]));
  });

  it("Revoke all grants asks first, then sends revoke --all and lists what may still rest", async () => {
    const result: RevokeResult = {
      revoked: [GRANT.id, GRANT2.id],
      voided: [P1],
      in_flight: [proposal(P2, { state: "CONFIRMED" })],
      maybe_open: [proposal(SENT, { state: "SENT", account: "fake:other", tif: "GTC" })],
    };
    onRevoke = () => ok(result, "vt.export.act.revoke.v1");
    setup();
    await loaded();
    press("Revoke all grants");
    const box = within(await dialogOf("Revoke all 2 active grants?"));
    expect(box.getByText(/This is the kill switch\./)).toBeInTheDocument();
    expect(sent("export", "act", "revoke")).toEqual([]);
    grants = grants.map((g) => ({ ...g, state: "revoked", revoked_at: "2026-11-30T10:00:00Z" }));
    press("Revoke all grants", box);
    await waitFor(() => expect(sent("export", "act", "revoke")).toEqual([["export", "act", "revoke", "--all", "--json"]]));
    const stopped = within((await screen.findByText("Acting stopped: 2 grants revoked")).closest("[role=status], [role=alert]") as HTMLElement);
    expect(stopped.getByText(/1 waiting proposal voided\./)).toBeInTheDocument();
    expect(stopped.getByText(new RegExp(`1 proposal already being confirmed is not stopped: ${P2}`))).toBeInTheDocument();
    expect(stopped.getByText("1 order may still rest at the venue. Cancel each one in a terminal:")).toBeInTheDocument();
    const cancel = `vth connectors cancel fake:other --client-order-id mcp-${SENT}`;
    expect(stopped.getByText(cancel)).toBeInTheDocument();
    expect(stopped.getByText("vth connectors orders fake:other --open")).toBeInTheDocument();
    press(`Copy Cancel mcp-${SENT}`, stopped);
    await waitFor(() => expect(writes).toHaveBeenCalledWith(cancel));

    // Later reads do not hide the result: only Dismiss does.
    press("Refresh");
    await flush();
    expect(screen.getByText("Acting stopped: 2 grants revoked")).toBeInTheDocument();
    press("Dismiss", stopped);
    expect(screen.queryByText("Acting stopped: 2 grants revoked")).toBeNull();
    expect(sent("export", "act", "revoke")).toHaveLength(1);
  });

  it("an order that cannot be written as a safe command gets no cancel command", async () => {
    onRevoke = () => ok({ revoked: [GRANT.id], voided: [], in_flight: [], maybe_open: [proposal(SENT, { state: "SENT", account: "fake:o;id" })] }, "vt.export.act.revoke.v1");
    setup();
    await loaded();
    press("Revoke all grants");
    press("Revoke all grants", within(await dialogOf("Revoke all 2 active grants?")));
    await screen.findByText("Acting stopped: 1 grant revoked");
    expect(screen.getAllByText(/^No command can be made for /).length).toBe(2);
    expect(screen.queryByText(/vth connectors cancel/)).toBeNull();
  });

  it("closing the question sends nothing", async () => {
    setup();
    await loaded();
    press("Revoke all grants");
    press("Cancel", within(await dialogOf("Revoke all 2 active grants?")));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(sent("export", "act", "revoke")).toEqual([]);
  });

  it("a kill switch that fails is shown as a failure, never as success", async () => {
    onRevoke = () => fail("INTERNAL", "database is locked");
    setup();
    await loaded();
    press("Revoke all grants");
    press("Revoke all grants", within(await dialogOf("Revoke all 2 active grants?")));
    expect(await screen.findByText("The change was not made")).toBeInTheDocument();
    expect(screen.getByText(/database is locked/)).toBeInTheDocument();
    expect(screen.queryByText(/^Acting stopped/)).toBeNull();
    expect(sent("export", "act", "revoke")).toHaveLength(1);
  });

  it("Revoke grant revokes that grant after its question, and a double press sends once", async () => {
    let release: () => void = () => undefined;
    onRevoke = (argv) => new Promise((done) => { release = () => done(ok({ revoked: [argv[3]], voided: [], in_flight: [], maybe_open: [] }, "vt.export.act.revoke.v1")); });
    setup();
    await loaded();
    press(`Revoke grant ${GRANT2.id}`);
    const box = within(await dialogOf(`Revoke grant ${GRANT2.id}?`));
    expect(box.getByText(/fake:other|assistant can no longer propose orders on fake:other/)).toBeInTheDocument();
    expect(sent("export", "act", "revoke")).toEqual([]);
    const confirm = box.getByRole("button", { name: "Revoke grant" });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    await waitFor(() => expect(sent("export", "act", "revoke")).toEqual([["export", "act", "revoke", GRANT2.id, "--json"]]));
    await act(async () => release());
    expect(await screen.findByText("Acting stopped: 1 grant revoked")).toBeInTheDocument();
    expect(sent("export", "act", "revoke")).toHaveLength(1);
  });

  it("a revoke that revoked nothing is not shown as success", async () => {
    setup();
    await loaded();
    press(`Revoke grant ${GRANT.id}`);
    press("Revoke grant", within(await dialogOf(`Revoke grant ${GRANT.id}?`)));
    expect(await screen.findByText("The change was not made")).toBeInTheDocument();
    expect(screen.getByText("No grant was revoked. It may have ended already.")).toBeInTheDocument();
    expect(screen.queryByText(/^Acting stopped/)).toBeNull();
  });

  it("tells the person on the keys tab that a proposal waits, and Open Acting opens the tab", async () => {
    const { router } = setup("en", "/connections?view=export");
    expect(await screen.findByText("2 proposals are waiting for you")).toBeInTheDocument();
    press("Open Acting");
    await waitFor(() => expect(router.state.location.search).toBe("?view=export&tab=acting"));
    expect(await screen.findByText("A client only proposes. You confirm in a terminal.")).toBeInTheDocument();
    expect(screen.queryByText("2 proposals are waiting for you")).toBeNull();
  });

  it("marks a proposal that arrived in a later read as new", async () => {
    proposals = [proposal(P1)];
    setup();
    await loaded();
    expect(screen.queryByText("New")).toBeNull();
    proposals = [proposal(P1), proposal(P2)];
    press("Refresh");
    await flush();
    expect(screen.getByText("New")).toBeInTheDocument();
  });

  it("reads again every 10 s while the page is open", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    setup();
    await loaded();
    const before = sent("export", "actions", "list").length;
    await act(async () => { await vi.advanceTimersByTimeAsync(10_500); });
    expect(sent("export", "actions", "list").length).toBeGreaterThan(before);
  });

  it("keeps the cards and says the read failed when a later read fails", async () => {
    setup();
    await loaded();
    failLists = true;
    press("Refresh");
    expect(await screen.findByText("Connections could not be read again")).toBeInTheDocument();
    expect(screen.getByText(/the store is locked/)).toBeInTheDocument();
    expect(screen.getByText("Buy limit 0.01 BTCUSDT at 25000, GTC")).toBeInTheDocument();
    failLists = false;
    press("Try again");
    await waitFor(() => expect(screen.queryByText("Connections could not be read again")).toBeNull());
  });

  it("a second read keeps the cards and says Updating", async () => {
    setup();
    await loaded();
    let release: () => void = () => undefined;
    hold = new Promise<void>((done) => { release = done; });
    vi.useFakeTimers({ toFake: ["setTimeout"] });
    press("Refresh");
    act(() => { vi.advanceTimersByTime(300); });
    expect(screen.getByText("Updating")).toBeInTheDocument();
    expect(screen.getByText("Buy limit 0.01 BTCUSDT at 25000, GTC")).toBeInTheDocument();
    vi.useRealTimers();
    release();
    await flush();
    expect(screen.queryByText("Updating")).toBeNull();
  });
});

describe("the Activity tab", () => {
  it("lists the acting calls, newest first, refusals too, and reads the log with export actions log", async () => {
    setup("en", "/connections?view=export&tab=activity");
    const table = within(await screen.findByRole("table", { name: "Acting log" }));
    expect(table.getAllByText("propose_order")).toHaveLength(1);
    expect(table.getByText("list_accounts")).toBeInTheDocument();
    expect(table.getByText("Done")).toBeInTheDocument();
    expect(table.getByText("refused")).toBeInTheDocument();
    expect(table.getAllByText("assistant")).toHaveLength(2);
    expect(sent("export", "actions", "log")).toEqual([["export", "actions", "log", "--limit", "200", "--json"]]);
  });

  it("says so when nothing was called", async () => {
    log = [];
    setup("en", "/connections?view=export&tab=activity");
    expect(await screen.findByText("No acting calls yet")).toBeInTheDocument();
  });

  it("marks the calls that arrived in a later read", async () => {
    setup("en", "/connections?view=export&tab=activity");
    await screen.findByRole("table", { name: "Acting log" });
    log = [call(3, { tool: "propose_order" }), ...log];
    press("Refresh");
    await flush();
    const rows = screen.getByRole("table", { name: "Acting log" }).querySelectorAll("tbody tr");
    expect(rows).toHaveLength(3);
    expect(rows[0]!.getAttribute("data-highlight") ?? rows[0]!.className).toBeTruthy();
  });
});

// Every text of the Acting and Activity tabs has a Vietnamese entry unless it is a quant, trading or platform term or data.
const NAMED = ["aria-label", "title", "placeholder", "alt", "data-label"];
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));

function textsOf(root: ParentNode): string[] {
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
  return [...found];
}

const DATA = /^([A-Z]+(, [A-Z]+)+|k_[0-9a-f]{10}|g_[0-9a-f]{10}|p[0-9a-f]{12}|assistant|fake:\w+|<img.*|Orders?: .*|Value: .*|Waiting: .*|[A-Z]+ up to [\d.]+|Buy limit [\d.]+ [A-Z]+ at \d+, [A-Z]+|Revoke grant g_\w+|Deny p\w+|Copied? .*|Cancel mcp-p\w+|Open orders of fake:\w+|Confirm command for p\w+|[\d,.:]+( left)?|[\d.]+ USDT|propose_order|list_accounts|refused|127\.0\.0\.1|[A-Z_]+: .*|NEW 123|vth .*|\d+ of \d+.*|Ends in \w+)$/;
function missing(texts: readonly string[]): string[] {
  const exempt = (text: string) => {
    const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
    return !/\p{L}/u.test(rest) || text === "Tiếng Việt" || text in CATALOG || DATA.test(text);
  };
  return texts.filter((text) => !exempt(text) && translate(text, "vi") === text).sort();
}

describe("words", () => {
  it("every text of the Acting and Activity tabs has a Vietnamese entry", async () => {
    proposals = [
      proposal(P1),
      proposal(P2, { state: "FAILED", outcome: { code: "CONNECTOR_REJECTED", message: "the venue said no" } }),
      proposal(SENT, { state: "UNKNOWN", account: "fake:other" }),
      proposal("p0000000000bb", { state: "DENIED" }),
    ];
    onRevoke = () => ok({ revoked: [GRANT.id, GRANT2.id], voided: [P1], in_flight: [proposal(P2, { state: "CONFIRMED" })], maybe_open: [proposal(SENT, { state: "SENT", account: "fake:other" })] }, "vt.export.act.revoke.v1");
    setup();
    await loaded();
    const found = new Set(textsOf(document.body));
    const add = () => { for (const text of textsOf(document.body)) found.add(text); };
    press("Revoke all grants");
    await dialogOf(/^Revoke all/);
    add();
    press("Revoke all grants", within(screen.getByRole("dialog")));
    await screen.findByText(/^Acting stopped/);
    add();
    fireEvent.click(screen.getByRole("tab", { name: /Activity/ }));
    await screen.findByRole("table", { name: "Acting log" });
    add();
    expect(missing([...found])).toEqual([]);
  });

  it("the tab is in Vietnamese", async () => {
    setup("vi");
    expect(await screen.findByRole("button", { name: /Làm mới/ })).toBeInTheDocument();
    expect(await screen.findByText(translate("A client only proposes. You confirm in a terminal.", "vi"))).toBeInTheDocument();
  });
});
