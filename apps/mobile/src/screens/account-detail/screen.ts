import type { ScreenState } from "../../design/contract/common";
import type { AccountFill, AccountHead, AccountSnapshot, DoctorCheck, DriftReport, OpenOrder } from "../../design/contract/connectors";

// What Account detail holds besides its data: the blocks, each its own ScreenState because each loads and fails on its own
// (Spec 16 section 18.19), and how many fills are asked for.

export type BlockName = "snapshot" | "orders" | "fills" | "doctor" | "drift";

export interface AccountBlocks {
  head: ScreenState<AccountHead>;
  snapshot: ScreenState<AccountSnapshot>;
  orders: ScreenState<OpenOrder[]>;
  fills: ScreenState<AccountFill[]>;
  doctor: ScreenState<DoctorCheck[]>;
  drift: ScreenState<DriftReport | null>;
}

/** Fills a page: every row is a card on the app, so a page is short. "Show more" asks for another page. */
export const FILLS_PAGE = 25;

/** What the page knows of the fills since it was opened. */
export interface FillsSeen {
  /** The answer it was worked out from. */
  from: readonly AccountFill[] | null;
  ids: ReadonlySet<string>;
  /** The fills that came while the page was open, newest first. */
  fresh: readonly AccountFill[];
}

export const NO_FILLS_SEEN: FillsSeen = { from: null, ids: new Set(), fresh: [] };

/** The fills after another answer: one that was not there and is not older than what was is new; "Show more" brings older ones. */
export function fillsSeen(before: FillsSeen, fills: readonly AccountFill[]): FillsSeen {
  const newest = before.from?.reduce((latest, fill) => Math.max(latest, Date.parse(fill.at)), 0) ?? Number.POSITIVE_INFINITY;
  const came = fills.filter((fill) => !before.ids.has(fill.fill_id) && Date.parse(fill.at) >= newest);
  return { from: fills, ids: new Set([...before.ids, ...fills.map((fill) => fill.fill_id)]), fresh: [...came, ...before.fresh] };
}

/** Whether "Show more" is offered: the last read returned as many fills as were asked for. */
export function hasMoreFills(fills: readonly AccountFill[], rows: number): boolean {
  return fills.length >= rows;
}
