import type { Decimal, IsoTime } from "./common";

// The data of the Connections screen (S-28, Spec 16 section 18.27, Spec 38, PC only): the export keys that let
// a program read this PC's orders, accounts, executions, paper trading and runs, and the grants that let a key
// propose orders over MCP. A phone never creates or sees an export key (Spec 16 row 30).
//
// Sources: `export keys list|show|create|revoke` (vt.export.keys.v1, vt.export.key.v1, vt.export.revoke.v1),
// `export act list|revoke` and `export actions list|deny|log` (gateway commands, Spec 38 sections 7.4.1 to
// 7.4.3). `export act grant` and `export actions confirm` are never gateway commands: the page copies them.
// Mock addresses are written without their scheme, as in every area of this design.

/** The five topics of Spec 38 section 3.1. */
export type ExportTopic = "orders" | "accounts" | "executions" | "paper" | "runs";

export type KeyState = "active" | "revoked" | "expired";

/** A client of a key: one row of `export keys show` `uses[]` (Spec 38 section 2.3), at most 50 per key. */
export interface KeyUse {
  ip: string;
  /** "" when the request had none. */
  origin: string;
  user_agent: string;
  route: string;
  first_seen: IsoTime;
  last_seen: IsoTime;
  count: number;
}

/** One row of `export keys list`. The key and its hash are never in it. */
export interface ExportKeyRow {
  id: string;
  name: string;
  /** The last four characters of the key. */
  hint: string;
  topics: ExportTopic[];
  /** Exact web origins that may call with this key; empty: every browser page on a foreign origin is refused. */
  origins: string[];
  created_at: IsoTime;
  expires_at: IsoTime | null;
  state: KeyState;
  last_used_at: IsoTime | null;
  last_ip: string | null;
  last_origin: string | null;
  last_user_agent: string | null;
  use_count: number;
  /** The clients of the key (`export keys show ID`, at most 50). `export keys list` has none, so the design's one read
   * with the row becomes one read when the clients dialog opens (Spec 16 section 13.4): null until then. */
  uses: KeyUse[] | null;
}

/** What a person fills in to make a key (Spec 38 section 2.2). */
export interface NewKey {
  /** 1 to 64 characters, `^[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}$`, unique among keys that are not revoked. */
  name: string;
  /** A non-empty subset of the five topics. */
  topics: ExportTopic[];
  origins: string[];
  /** 1 to 3650, or null for a key that does not expire. */
  expires_days: number | null;
}

/** `export keys create` (vt.export.key.v1). `key` is returned this once and the app keeps only its hash. */
export interface CreatedKey {
  id: string;
  name: string;
  key: string;
  hint: string;
  topics: ExportTopic[];
  origins: string[];
  created_at: IsoTime;
  expires_at: IsoTime | null;
  urls: { events: string; events_with_key: string | null; mcp: string };
  /** A curl command that sends the key in a header. */
  curl: string;
  /** The JSON an MCP client is configured with. */
  mcp_config: { url: string; headers: { Authorization: string } };
}

/** `export keys revoke` (vt.export.revoke.v1). */
export interface KeysRevoked {
  revoked: number;
  ids: string[];
}

export type GrantMode = "dry-run" | "send";
/** `key_inactive`: the grant is fine and its key is revoked or expired, so it does nothing. */
export type GrantState = "active" | "expired" | "revoked" | "key_inactive";

export interface GrantSymbol {
  symbol: string;
  base: string;
  quote: string;
  /** The most one order may buy. */
  max_qty: Decimal;
}

/** One grant (Spec 38 section 7.4.1): what one key may propose on one account. Never edited, only revoked. */
export interface GrantRow {
  id: string;
  key_id: string;
  key_name: string;
  /** `<connector>:<account>`. */
  account: string;
  mode: GrantMode;
  allow_cancel: boolean;
  max_order_value: Decimal;
  max_orders_per_day: number;
  max_notional_per_day: Decimal;
  max_pending: number;
  symbols: GrantSymbol[];
  /** The one quote currency of every symbol and of the value limits. */
  quote: string;
  tifs: string[];
  created_at: IsoTime;
  expires_at: IsoTime;
  revoked_at: IsoTime | null;
  state: GrantState;
  // GAP: `export act list` shows "today's usage" and Spec 38 gives no field names. The design assumes these three.
  usage: { orders_today: number; notional_today: Decimal; pending: number };
}

/** The ten states of a proposal (Spec 38 section 7.4.2). */
export type ProposalState =
  | "PENDING"
  | "WITHDRAWN"
  | "DENIED"
  | "EXPIRED"
  | "VOIDED"
  | "CONFIRMED"
  | "CHECKED"
  | "SENT"
  | "FAILED"
  | "UNKNOWN";

/** One proposal of an AI client: a buy limit order or a cancel, waiting for a person to confirm in a terminal. */
export interface ProposalRow {
  id: string;
  key_id: string;
  key_name: string;
  grant_id: string;
  account: string;
  action: "order" | "cancel";
  // GAP: Spec 38 says no gateway output holds the body, digest, nonce or code and does not list the row of
  // `export actions list`. The design assumes the order's own fields come with it, and never those four.
  symbol: string | null;
  qty: Decimal | null;
  limit_price: Decimal | null;
  tif: string | null;
  /** `qty x limit_price` in the grant's quote: the most the order can pay. */
  order_value: Decimal | null;
  quote: string;
  /** For a cancel: the proposal id of the order it cancels. */
  target: string | null;
  state: ProposalState;
  created_at: IsoTime;
  expires_at: IsoTime;
  decided_at: IsoTime | null;
  decided_by: "terminal" | "key" | "gateway" | null;
  /** The error `code` and `message`, or the dry run's result; free text is never stored. */
  outcome: { code: string | null; message: string | null } | null;
}

/** One row of `export actions log` (the `calls` table, Spec 38 section 7.4.6): every acting call, refusals included. */
export interface ActingCall {
  seq: number;
  at: IsoTime;
  key_id: string;
  key_name: string;
  tool: string;
  proposal_id: string | null;
  /** `ok` or an error code. */
  result: string;
  /** The client address, `terminal` or `gateway`. */
  peer: string;
}

export interface ConnectionsView {
  keys: ExportKeyRow[];
  grants: GrantRow[];
  proposals: ProposalRow[];
  log: ActingCall[];
}

/** An order a grant revoke may leave at the venue (Spec 38 section 7.4.1). */
export interface RestingOrder {
  account: string;
  /** `mcp-<proposal id>`. */
  client_order_id: string;
}

/** `export act revoke` (Spec 38 sections 7.4.1 and 7.4.7). */
export interface GrantsRevoked {
  revoked: string[];
  /** Pending proposals that were voided. */
  voided: number;
  /** Proposals already confirmed whose venue call was running: not stopped. */
  in_flight: string[];
  /** `SENT` orders with `GTC` or `DAY` and no cancel: they may still rest at the venue. */
  maybe_open: RestingOrder[];
}

export interface ConnectionsApi {
  /** Keys, grants, proposals and the acting log, as the four reads answer. */
  load(signal?: AbortSignal): Promise<ConnectionsView>;
  createKey(input: NewKey, signal?: AbortSignal): Promise<CreatedKey>;
  revokeKey(id: string, signal?: AbortSignal): Promise<KeysRevoked>;
  /** `export keys show ID`: the clients of one key, read when its dialog opens. */
  clients(id: string, signal?: AbortSignal): Promise<KeyUse[]>;
  /** `export keys revoke --all`. */
  revokeAllKeys(signal?: AbortSignal): Promise<KeysRevoked>;
  /** `export act revoke GRANT_ID`. */
  revokeGrant(id: string, signal?: AbortSignal): Promise<GrantsRevoked>;
  /** `export act revoke --all`: the kill switch. */
  revokeAllGrants(signal?: AbortSignal): Promise<GrantsRevoked>;
  /** `export actions deny ID`. */
  denyProposal(id: string, signal?: AbortSignal): Promise<ProposalRow>;
}
