import {
  actionsLog,
  denyProposal,
  listGrants,
  listProposals,
  PROPOSALS_LIMIT,
  revokeAll as revokeAllGrants,
  revokeGrant,
  type CallRow,
  type Grant,
  type GrantState as RealGrantState,
  type Proposal,
  type RevokeResult as GrantsResult,
} from "../../api/exportAct";
import { connectionBase, createKey, listKeys, revokeAll as revokeAllKeys, revokeKey, showKey, type ExportKeyRow as RealKey } from "../../api/exportKeys";
import { viewed } from "../../api/settings";
import type {
  ActingCall,
  ConnectionsApi,
  CreatedKey,
  ExportKeyRow,
  ExportTopic,
  GrantRow,
  GrantsRevoked,
  GrantState,
  ProposalRow,
  ProposalState,
} from "../../design/contract/connections";

// The calls of Connections (S-28) over the commands of Spec 38, as they are today: `export keys list|show|create|revoke`,
// `export act list|revoke` and `export actions list|deny|log`. The page reads and revokes; it makes no grant and
// confirms nothing (Spec 38 section 7.4). Each call rejects with an error the screen shows verbatim.

const LOG_LIMIT = 200;

/** The names of the keys of the last read, so a proposal or a call shows its key's name. */
let names = new Map<string, string>();
const nameOf = (id: string | null): string => (id === null ? "" : (names.get(id) ?? id));

const GRANT_STATE: Record<RealGrantState, GrantState> = { active: "active", expired: "expired", revoked: "revoked", "key inactive": "key_inactive" };

export function keyOf(row: RealKey): ExportKeyRow {
  return { ...row, topics: row.topics as ExportTopic[], uses: null };
}

/** A grant as the screen reads it: its symbols a list, its state a word of the contract, its usage of today. */
export function grantOf(grant: Grant, keyName: (id: string) => string): GrantRow {
  return {
    id: grant.id,
    key_id: grant.key_id,
    key_name: keyName(grant.key_id),
    account: grant.account,
    mode: grant.mode,
    allow_cancel: grant.allow_cancel,
    max_order_value: grant.max_order_value,
    max_orders_per_day: grant.max_orders_per_day,
    max_notional_per_day: grant.max_notional_per_day,
    max_pending: grant.max_pending,
    symbols: Object.entries(grant.symbols).map(([symbol, entry]) => ({ symbol, base: entry.base, quote: entry.quote, max_qty: entry.max_qty })),
    quote: grant.quote,
    tifs: grant.tifs,
    created_at: grant.created_at,
    expires_at: grant.expires_at,
    revoked_at: grant.revoked_at,
    state: GRANT_STATE[grant.state] ?? "key_inactive",
    usage: { orders_today: grant.usage.orders, notional_today: grant.usage.notional, pending: grant.usage.pending },
  };
}

const DECIDERS = ["terminal", "key", "gateway"] as const;

export function proposalOf(proposal: Proposal, keyName: (id: string) => string): ProposalRow {
  const outcome = proposal.outcome;
  return {
    id: proposal.id,
    key_id: proposal.key_id,
    key_name: keyName(proposal.key_id),
    grant_id: proposal.grant_id,
    account: proposal.account,
    action: proposal.action,
    symbol: proposal.symbol,
    qty: proposal.qty,
    limit_price: proposal.limit_price,
    tif: proposal.tif,
    order_value: proposal.order_value,
    quote: proposal.quote,
    target: proposal.target,
    state: proposal.state as ProposalState,
    created_at: proposal.created_at,
    expires_at: proposal.expires_at,
    decided_at: proposal.decided_at,
    decided_by: DECIDERS.find((who) => who === proposal.decided_by) ?? null,
    outcome: outcome ? { code: outcome.code ?? null, message: outcome.message ?? null } : null,
  };
}

export function callOf(call: CallRow, keyName: (id: string) => string): ActingCall {
  return {
    seq: call.seq,
    at: call.at,
    key_id: call.key_id ?? "",
    key_name: call.key_id === null ? "" : keyName(call.key_id),
    tool: call.tool,
    proposal_id: call.proposal_id,
    result: call.result,
    peer: call.peer,
  };
}

/** What a revoke of grants left behind: the orders that may still rest at the venue, each by account and client order id. */
export function revokedOf(result: GrantsResult): GrantsRevoked {
  return {
    revoked: result.revoked,
    voided: result.voided.length,
    in_flight: result.in_flight.map((proposal) => proposal.id),
    maybe_open: result.maybe_open.map((proposal) => ({ account: proposal.account, client_order_id: proposal.client_order_id })),
  };
}

/** The key as the one-time dialog shows it. The `events_with_key` address is left out: it would put the key in a query
 * the dialog never shows, and the key is held here once. */
export async function created(input: Parameters<ConnectionsApi["createKey"]>[0]): Promise<CreatedKey> {
  const made = await createKey({ name: input.name, topics: input.topics, origins: input.origins, expiresDays: input.expires_days, base: connectionBase() });
  return {
    id: made.id,
    name: made.name,
    key: made.key,
    hint: made.hint,
    topics: made.topics,
    origins: made.origins,
    created_at: made.created_at,
    expires_at: made.expires_at,
    urls: { events: made.events, events_with_key: null, mcp: made.mcp },
    curl: made.curl,
    mcp_config: { url: made.mcp, headers: { Authorization: made.header.replace(/^Authorization: /, "") } },
  };
}

export const connectionsApi: ConnectionsApi = {
  load: () =>
    viewed(async () => {
      const [keys, grants, proposals, log] = await Promise.all([
        listKeys(),
        listGrants(true),
        listProposals({ limit: PROPOSALS_LIMIT }),
        actionsLog({ limit: LOG_LIMIT }),
      ]);
      names = new Map(keys.map((key) => [key.id, key.name]));
      return {
        keys: keys.map(keyOf),
        grants: grants.map((grant) => grantOf(grant, nameOf)),
        proposals: proposals.map((proposal) => proposalOf(proposal, nameOf)),
        log: log.map((call) => callOf(call, nameOf)),
      };
    }, "export keys list"),
  createKey: (input) => viewed(() => created(input), "export keys create"),
  clients: (id) => viewed(async () => (await showKey(id)).uses, "export keys show"),
  revokeKey: (id) => viewed(() => revokeKey(id), "export keys revoke"),
  revokeAllKeys: () => viewed(() => revokeAllKeys(), "export keys revoke"),
  revokeGrant: (id) => viewed(async () => revokedOf(await revokeGrant(id)), "export act revoke"),
  revokeAllGrants: () => viewed(async () => revokedOf(await revokeAllGrants()), "export act revoke"),
  denyProposal: (id) => viewed(async () => proposalOf((await denyProposal(id)).proposal, nameOf), "export actions deny"),
};
