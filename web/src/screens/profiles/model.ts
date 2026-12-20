import type { ProfileSource } from "../../api/profiles";
import { BACKTEST_SLIPPAGE_BPS, type ProfileFields, type ProfileKind, type ProfileRow, type ProfileValidation } from "../../design/contract/profiles";

// The state of Profiles that is not the server's. What a person would want back after a reload is in the address
// (the open profile, the picked ones, the search, the kind filter and the sort): ProfilesAddress, read from and
// written to the query. The rest (the validator, the shown count and the page) is local. Pure functions, so every
// transition has a test; the container only wires them to the API and the router.

export const PAGE_SIZE = 25;
export const COMPARE_LIMIT = 3;
export const COST_NOTIONAL = 10_000;

/** The trade a round trip is worked out on: 10,000 of the account currency, or 100 million dong, because
 * 10,000 VND buys nothing. */
export function costNotional(currency: string): number {
  return currency === "VND" ? 100_000_000 : COST_NOTIONAL;
}

export const SORT_KEYS = [
  "id",
  "kind",
  "currency",
  "fee",
  "short",
  "leverage",
  "lot",
  "settlement",
  "file",
  "valid",
] as const;
export type SortKey = (typeof SORT_KEYS)[number];

export type KindFilter = "all" | ProfileKind;

export const KIND_WORDS: Record<ProfileKind, string> = { spot: "Spot", stock: "Stocks", future: "Futures" };

export type SourceFilter = "all" | ProfileSource["tier"];

export const SOURCE_WORDS: Record<ProfileSource["tier"], string> = { official: "Official", community: "Community" };

/** Where a row comes from; a row without the fields (an older server, a test) is official. */
export function sourceOf(row: ProfileRow): ProfileSource {
  const sourced = row as ProfileRow & Partial<ProfileSource>;
  return { tier: sourced.tier === "community" ? "community" : "official", owner: sourced.owner ?? null, plugin: sourced.plugin ?? null };
}

export function isSource(value: string): value is SourceFilter {
  return value === "all" || value === "official" || value === "community";
}

export interface ProfilesAddress {
  /** The profile whose rules are open; null: none asked for. */
  profile: string | null;
  /** The profiles picked to compare, in the order they were picked. */
  compare: string[];
  q: string;
  kind: KindFilter;
  /** Official or community (from a plugin); "all" is both. */
  source: SourceFilter;
  sort: SortKey | null;
  asc: boolean;
}

export const EMPTY_ADDRESS: ProfilesAddress = { profile: null, compare: [], q: "", kind: "all", source: "all", sort: null, asc: true };

export function isKind(value: string): value is KindFilter {
  return value === "all" || value === "spot" || value === "stock" || value === "future";
}

function isSortKey(value: string): value is SortKey {
  return (SORT_KEYS as readonly string[]).includes(value);
}

/** Pick or unpick a profile. The open one is closed, so the differences take its place once there are two. */
export function togglePick(address: ProfilesAddress, id: string): ProfilesAddress {
  const picked = address.compare.includes(id)
    ? address.compare.filter((other) => other !== id)
    : address.compare.length < COMPARE_LIMIT
      ? [...address.compare, id]
      : address.compare;
  return { ...address, compare: picked, profile: null };
}

/** The column that was pressed: the same one again turns the order round. */
export function sortBy(address: ProfilesAddress, key: string): ProfilesAddress {
  if (!isSortKey(key)) {
    return address;
  }
  return address.sort === key ? { ...address, asc: !address.asc } : { ...address, sort: key, asc: true };
}

/** The profiles that match: the kind, and the id, the description, the currency or the file has the text. */
export function filterProfiles(items: readonly ProfileRow[], filter: { q: string; kind: KindFilter; source?: SourceFilter }): ProfileRow[] {
  const needle = filter.q.trim().toLowerCase();
  return items.filter((item) => {
    if (filter.source && filter.source !== "all" && sourceOf(item).tier !== filter.source) {
      return false;
    }
    // A file that does not load has no rules, so it is of no kind here.
    if (filter.kind !== "all" && (!item.profile || item.kind !== filter.kind)) {
      return false;
    }
    return (
      needle === "" ||
      [item.id, item.profile?.description ?? "", item.profile?.currency ?? "", item.file].some((text) => text.toLowerCase().includes(needle))
    );
  });
}

function valueOf(item: ProfileRow, key: SortKey): string | number | null {
  if (key === "id") {
    return item.id;
  }
  if (key === "file") {
    return item.builtin ? 0 : 1;
  }
  if (key === "valid") {
    return item.valid ? 0 : 1;
  }
  const p = item.profile;
  if (!p) {
    return null;
  }
  switch (key) {
    case "kind":
      return KIND_WORDS[item.kind];
    case "currency":
      return p.currency;
    case "fee":
      return p.taker_fee_bps;
    case "short":
      return p.allow_short ? 1 : 0;
    case "leverage":
      return p.max_leverage;
    case "lot":
      return p.lot_size;
    case "settlement":
      return item.settlement_days;
  }
}

/** The list in the order asked for. A file that does not load has no rules, so it stays last either way; without
 * a sort the order is the server's. */
export function sortProfiles(items: readonly ProfileRow[], sort: SortKey | null, asc: boolean): ProfileRow[] {
  if (sort === null) {
    return [...items];
  }
  const turn = asc ? 1 : -1;
  return [...items].sort((a, b) => {
    const left = valueOf(a, sort);
    const right = valueOf(b, sort);
    if (left === null || right === null) {
      return left === right ? 0 : left === null ? 1 : -1;
    }
    const order = typeof left === "number" && typeof right === "number" ? left - right : String(left).localeCompare(String(right));
    return order * turn;
  });
}

/** The profile that is open: the one asked for, else the first of the list. */
export function openProfile(items: readonly ProfileRow[], selected: string | null): ProfileRow | null {
  return items.find((item) => item.id === selected) ?? items[0] ?? null;
}

/** The picked profiles that exist, in the order they were picked. */
export function comparedRows(items: readonly ProfileRow[], ids: readonly string[]): ProfileRow[] {
  return ids.flatMap((id) => items.find((item) => item.id === id) ?? []).slice(0, COMPARE_LIMIT);
}

export type Panel = { kind: "compare"; rows: ProfileRow[] } | { kind: "sheet"; row: ProfileRow } | null;

/** What sits beside the list on the PC: the differences once two or more are picked and no row was opened since,
 * else the rules of the open profile (the first of the list until one is). */
export function panelOf(items: readonly ProfileRow[], listed: readonly ProfileRow[], address: ProfilesAddress): Panel {
  const compared = comparedRows(items, address.compare);
  if (address.profile === null && compared.length >= 2) {
    return { kind: "compare", rows: compared };
  }
  const row = items.find((item) => item.id === address.profile) ?? listed[0] ?? items[0];
  return row ? { kind: "sheet", row } : null;
}

/** The rows of the list: filtered by the address, then in its order. */
export function listedProfiles(items: readonly ProfileRow[], address: ProfilesAddress): ProfileRow[] {
  return sortProfiles(filterProfiles(items, address), address.sort, address.asc);
}

export type Layout = "pc" | "tablet" | "phone";

/** The profile whose rules are drawn, for the view and for reading its file: the one asked for, else (not on the
 * phone, which shows the list first) the first of the list. None on the PC while the differences are shown. */
export function openedRow(items: readonly ProfileRow[], address: ProfilesAddress, layout: Layout): ProfileRow | null {
  const listed = listedProfiles(items, address);
  if (layout === "pc") {
    const panel = panelOf(items, listed, address);
    return panel?.kind === "sheet" ? panel.row : null;
  }
  const asked = items.find((item) => item.id === address.profile) ?? null;
  return asked ?? (layout === "phone" ? null : (listed[0] ?? items[0] ?? null));
}

export interface RoundTrip {
  fees: number;
  slippage: number;
  total: number;
}

/** Buy `notional` and sell it again as market orders: two taker fees and the backtest's slippage twice. */
export function roundTrip(profile: Pick<ProfileFields, "taker_fee_bps">, notional: number = COST_NOTIONAL): RoundTrip {
  // Four decimals: enough for any fee in basis points, and no 11.000000000000002 on screen.
  const round = (value: number) => Math.round(value * 10_000) / 10_000;
  const fees = round((2 * notional * profile.taker_fee_bps) / 10_000);
  const slippage = round((2 * notional * BACKTEST_SLIPPAGE_BPS) / 10_000);
  return { fees, slippage, total: round(fees + slippage) };
}

export function counts(items: readonly ProfileRow[]): { builtin: number; custom: number; invalid: number } {
  return {
    builtin: items.filter((item) => item.builtin).length,
    custom: items.filter((item) => !item.builtin).length,
    invalid: items.filter((item) => !item.valid).length,
  };
}

// ------------------------------------------------------------------------------------------------ local state

export interface ValidatorState {
  /** The YAML text of a profile, as typed or pasted. */
  text: string;
  status: "idle" | "busy" | "done" | "failed";
  /** The person pressed Validate: an empty text now says so. */
  attempted: boolean;
  result: ProfileValidation | null;
  /** The text the answer in `result` is for. */
  checked: string | null;
  /** What the server said when it could not check the text, verbatim. */
  failure: string | null;
}

export const PAGE_SIZES: readonly number[] = [10, 20, 50, 100];

export interface ProfilesLocal {
  /** How many rows of the list are drawn (the app adds a page at a time). */
  shown: number;
  /** The page of the PC's table, from 1, and its size. */
  page: number;
  size: number;
  /** The Check a profile dialog is open. Closing it keeps what it said. */
  validatorOpen: boolean;
  validator: ValidatorState;
}

export const INITIAL_VALIDATOR: ValidatorState = { text: "", status: "idle", attempted: false, result: null, checked: null, failure: null };

export function initialLocal(): ProfilesLocal {
  return { shown: PAGE_SIZE, page: 1, size: 20, validatorOpen: false, validator: INITIAL_VALIDATOR };
}

export type ProfilesAction =
  | { type: "more" }
  /** The filter or the sort changed: the list starts from its first page. */
  | { type: "firstPage" }
  | { type: "page"; page: number }
  | { type: "pageSize"; size: number }
  | { type: "openValidator" }
  | { type: "closeValidator" }
  | { type: "text"; text: string }
  | { type: "attempt" }
  | { type: "validating" }
  | { type: "validated"; text: string; result: ProfileValidation }
  | { type: "validateFailed"; text: string; message: string };

export function profilesReducer(local: ProfilesLocal, action: ProfilesAction): ProfilesLocal {
  switch (action.type) {
    case "more":
      return { ...local, shown: local.shown + PAGE_SIZE };
    case "firstPage":
      return { ...local, shown: PAGE_SIZE, page: 1 };
    case "page":
      return { ...local, page: Math.max(1, action.page) };
    case "pageSize":
      return { ...local, size: action.size, page: 1 };
    case "openValidator":
      return { ...local, validatorOpen: true };
    case "closeValidator":
      return { ...local, validatorOpen: false };
    case "text":
      return { ...local, validator: { ...INITIAL_VALIDATOR, text: action.text } };
    case "attempt":
      return { ...local, validator: { ...local.validator, attempted: true } };
    case "validating":
      return { ...local, validator: { ...local.validator, status: "busy", attempted: true, result: null, checked: null, failure: null } };
    case "validated":
      // An answer for a text the person has since changed is not the answer to what is on screen.
      return local.validator.text !== action.text
        ? local
        : { ...local, validator: { ...local.validator, status: "done", result: action.result, checked: action.text, failure: null } };
    case "validateFailed":
      return local.validator.text !== action.text
        ? local
        : { ...local, validator: { ...local.validator, status: "failed", result: null, checked: null, failure: action.message } };
  }
}

/** What is wrong with the text, in words that say what to do; undefined when it can be sent. */
export function textProblem(validator: Pick<ValidatorState, "text" | "attempted">): string | undefined {
  return validator.text.trim() === "" && validator.attempted ? "Paste the YAML of a profile." : undefined;
}

export function canValidate(validator: Pick<ValidatorState, "text" | "status">): boolean {
  return validator.status !== "busy" && validator.text.trim() !== "";
}

// ---------------------------------------------------------------------------------------------- the address

/** The address a view keeps in the query (Spec 16 section 13.2): `useAddressState` holds these keys, and a value at
 * its default is left out. */
export const ADDRESS_DEFAULTS = { profile: "", compare: [] as string[], q: "", kind: "all", source: "all", sort: "", dir: "asc" };

export type ProfilesQuery = { profile: string; compare: string[]; q: string; kind: string; source: string; sort: string; dir: string };

/** The view an address state asks for: anything this screen does not know is left out. */
export function addressOf(state: ProfilesQuery): ProfilesAddress {
  return {
    profile: state.profile === "" ? null : state.profile,
    compare: [...new Set(state.compare.filter(Boolean))].slice(0, COMPARE_LIMIT),
    q: state.q,
    kind: isKind(state.kind) ? state.kind : "all",
    source: isSource(state.source) ? state.source : "all",
    sort: isSortKey(state.sort) ? state.sort : null,
    asc: state.dir !== "desc",
  };
}

/** The keys to write for a view, for `useAddressState`'s setter. */
export function queryOf(address: ProfilesAddress): ProfilesQuery {
  return {
    profile: address.profile ?? "",
    compare: address.compare,
    q: address.q,
    kind: address.kind,
    source: address.source,
    sort: address.sort ?? "",
    dir: address.asc ? "asc" : "desc",
  };
}
