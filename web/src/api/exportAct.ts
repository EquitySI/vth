/** Act grants and their proposals through the gateway (`vth export act ...` and `vth export actions ...`,
 *  Spec 38 section 7.4). The page lists, denies and revokes. There is no function that creates a grant
 *  or confirms a proposal: only a person in a terminal does that, and the gateway refuses both. */
import { useQuery } from "@tanstack/react-query";
import { flag, opt, run } from "./cli";

export const PROPOSAL_STATES = [
  "PENDING", "WITHDRAWN", "DENIED", "EXPIRED", "VOIDED", "CONFIRMED", "CHECKED", "SENT", "FAILED", "UNKNOWN",
] as const;
export type ProposalState = (typeof PROPOSAL_STATES)[number];
export type GrantState = "active" | "expired" | "revoked" | "key inactive";

export interface GrantSymbol {
  base: string;
  quote: string;
  max_qty: string;
}

export interface Usage {
  orders: number;
  notional: string;
  pending: number;
}

/** One row of `export act list` (`vt.export.act.grants.v1`); decimals are strings in `quote`. */
export interface Grant {
  id: string;
  key_id: string;
  account: string;
  mode: "dry-run" | "send";
  allow_cancel: boolean;
  max_order_value: string;
  max_orders_per_day: number;
  max_notional_per_day: string;
  max_pending: number;
  symbols: Record<string, GrantSymbol>;
  quote: string;
  tifs: string[];
  created_at: string;
  expires_at: string;
  revoked_at: string | null;
  state: GrantState;
  usage: Usage;
}

/** The fixed keys a proposal's outcome may hold. */
export interface Outcome {
  code?: string;
  message?: string;
  would_submit?: unknown;
  problems?: unknown;
  status?: string;
  duplicate?: boolean;
  venue_order_id?: string | null;
}

/** One proposal (`Proposal.to_dict`); it never holds a body, a digest, a nonce or a code. */
export interface Proposal {
  id: string;
  key_id: string;
  grant_id: string;
  account: string;
  action: "order" | "cancel";
  request_id: string;
  mode: "dry-run" | "send";
  quote: string;
  symbol: string | null;
  side: string | null;
  type: string | null;
  qty: string | null;
  limit_price: string | null;
  tif: string | null;
  reduce_only: boolean | null;
  target: string | null;
  client_order_id: string;
  order_value: string | null;
  state: ProposalState;
  created_at: string;
  expires_at: string;
  decided_at: string | null;
  decided_by: string | null;
  outcome: Outcome | null;
}

/** One row of the acting-call log (`vt.export.actions.log.v1`). */
export interface CallRow {
  seq: number;
  at: string;
  key_id: string | null;
  tool: string;
  proposal_id: string | null;
  result: string;
  peer: string;
  detail: Record<string, unknown>;
}

/** `export act revoke` (`vt.export.act.revoke.v1`). */
export interface RevokeResult {
  revoked: string[];
  voided: string[];
  in_flight: Proposal[];
  maybe_open: Proposal[];
}

/** `export actions show` and `deny` (`vt.export.action.v1`). */
export interface ActionResult {
  proposal: Proposal;
  calls: CallRow[];
}

const ACT = ["export", "act"] as const;
const ACTIONS = ["export", "actions"] as const;

const PROPOSAL_ID_RE = /^p[0-9a-f]{12}$/;
const GRANT_ID_RE = /^g_[0-9a-f]{10}$/;
const KEY_ID_RE = /^k_[0-9a-f]{10}$/;

/** An id goes into argv as a positional or option value; one that does not have the store's format
 *  (for example `--all`) could be read as an option, so it is refused before anything is sent. */
function checked(id: string, format: RegExp, what: string): string {
  if (!format.test(id)) throw new Error(`not a ${what} id; nothing was sent`);
  return id;
}

export const listGrants = async (all = false): Promise<Grant[]> =>
  (await run<{ grants: Grant[] }>([...ACT, "list", ...flag("all", all), "--json"])).grants;

export const revokeGrant = async (id: string): Promise<RevokeResult> => run<RevokeResult>([...ACT, "revoke", checked(id, GRANT_ID_RE, "grant"), "--json"]);

export const revokeKeyGrants = async (keyId: string): Promise<RevokeResult> =>
  run<RevokeResult>([...ACT, "revoke", "--key", checked(keyId, KEY_ID_RE, "key"), "--json"]);

export const revokeAll = (): Promise<RevokeResult> => run<RevokeResult>([...ACT, "revoke", "--all", "--json"]);

export interface ProposalFilter {
  state?: ProposalState;
  key?: string;
  limit?: number;
}

export const listProposals = async (filter: ProposalFilter = {}): Promise<Proposal[]> =>
  (await run<{ proposals: Proposal[] }>([
    ...ACTIONS, "list", ...opt("state", filter.state), ...opt("key", filter.key), ...opt("limit", filter.limit), "--json",
  ])).proposals;

export const showProposal = async (id: string): Promise<ActionResult> => run<ActionResult>([...ACTIONS, "show", checked(id, PROPOSAL_ID_RE, "proposal"), "--json"]);

export const denyProposal = async (id: string): Promise<ActionResult> => run<ActionResult>([...ACTIONS, "deny", checked(id, PROPOSAL_ID_RE, "proposal"), "--json"]);

export interface LogFilter {
  key?: string;
  since?: string;
  limit?: number;
}

export const actionsLog = async (filter: LogFilter = {}): Promise<CallRow[]> =>
  (await run<{ calls: CallRow[] }>([
    ...ACTIONS, "log", ...opt("key", filter.key), ...opt("since", filter.since), ...opt("limit", filter.limit), "--json",
  ])).calls;

// -- terminal commands the user may copy ------------------------------------------------------------
//
// A copied command is pasted into a shell. Every value from the server is checked against the format
// the store itself enforces (`act_rules.py`); those formats hold only letters, digits and `._:-`, never
// start with `-`, and so cannot add shell syntax or an option. A value that fails gets no command.

export const CLI = "vth";
const ACCOUNT_RE = /^[a-z0-9][a-z0-9_-]*:[A-Za-z0-9][A-Za-z0-9._-]*$/;
const CLIENT_ORDER_ID_RE = /^mcp-p[0-9a-f]{12}$/;

/** The help line: a person creates a grant in a terminal. Shown, never run. */
export const GRANT_HELP =
  `${CLI} export act grant KEY ACCOUNT --symbol SYMBOL=MAX_QTY --max-order-value N --max-orders-per-day N --max-notional-per-day N`;

export const confirmCommand = (proposalId: string): string | null =>
  PROPOSAL_ID_RE.test(proposalId) ? `${CLI} export actions confirm ${proposalId}` : null;

export const cancelCommand = (account: string, clientOrderId: string): string | null =>
  ACCOUNT_RE.test(account) && CLIENT_ORDER_ID_RE.test(clientOrderId)
    ? `${CLI} connectors cancel ${account} --client-order-id ${clientOrderId}`
    : null;

export const openOrdersCommand = (account: string): string | null =>
  ACCOUNT_RE.test(account) ? `${CLI} connectors orders ${account} --open` : null;

export const fillsCommand = (account: string): string | null => (ACCOUNT_RE.test(account) ? `${CLI} connectors fills ${account}` : null);

export const UNKNOWN_COMMAND = `${CLI} export actions list --state UNKNOWN`;

// -- queries ---------------------------------------------------------------------------------------

export const REFRESH_MS = 5000;

/** The most `export actions list` returns (newest first, no paging). */
export const PROPOSALS_LIMIT = 200;

export const actQueries = {
  grants: ["export-act-grants"] as const,
  proposals: ["export-act-proposals"] as const,
  proposal: (id: string) => ["export-act-proposal", id] as const,
};

/** Every 5 s while the page is visible: react-query stops the interval in a hidden tab. */
export const useGrants = () =>
  useQuery({ queryKey: actQueries.grants, queryFn: () => listGrants(true), refetchInterval: REFRESH_MS });

export const useProposals = () =>
  useQuery({ queryKey: actQueries.proposals, queryFn: () => listProposals({ limit: PROPOSALS_LIMIT }), refetchInterval: REFRESH_MS });

export const useProposal = (id: string | null) =>
  useQuery({ queryKey: actQueries.proposal(id ?? ""), enabled: id !== null, queryFn: () => showProposal(id!), refetchInterval: REFRESH_MS });
