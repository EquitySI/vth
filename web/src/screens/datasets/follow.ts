import { run } from "../../api/cli";
import { viewed } from "../../api/settings";
import type { DatasetRow } from "../../design/contract/datasets";

// The follow list (`data follow`, Spec 27 section 4.2): a followed dataset is kept current by `vth serve` until the person
// turns it off. Off is the default of every dataset; the switch of its row menu is the only thing here that turns one on.

export type FollowState = "starting" | "running" | "waiting" | "missing" | "stopped";

/** An item of `vt.data.follow.v1`. */
export interface FollowItem {
  dataset: string;
  since: string;
  state: FollowState;
  restarts: number;
  error: string | null;
  next_try: string | null;
}

export interface FollowList {
  /** Whether a `vth serve` keeps the followed datasets current now. */
  running: boolean;
  items: FollowItem[];
}

/** A row with its follow, when it has one. */
export type Followed = { follow?: FollowItem | undefined };

export const readFollows = () => viewed(() => run<FollowList>(["data", "follow", "--list"]), "data follow");

export const setFollow = (id: string, on: boolean) => viewed(() => run<FollowList>(["data", on ? "follow" : "unfollow", id]), on ? "data follow" : "data unfollow");

/** The rows with the follow of each. */
export function withFollows(rows: DatasetRow[], list: FollowList | null): (DatasetRow & Followed)[] {
  const follows = new Map(list?.items.map((item) => [item.dataset, item]));
  return follows.size === 0 ? rows : rows.map((row) => (follows.has(row.id) ? { ...row, follow: follows.get(row.id) } : row));
}

/** Whether a row has the switch: a dataset that can be updated from its source, and any that is followed, so that it can always be
 * turned off. */
export const canFollow = (row: DatasetRow & Followed): boolean => row.follow !== undefined || (row.state === "downloaded" && row.refreshable);

/** Why a followed dataset is not kept current now; null while its feed runs or starts. */
export function followTrouble(item: FollowItem): string | null {
  switch (item.state) {
    case "running":
    case "starting":
      return null;
    case "waiting":
      return `The feed ended and starts again by itself: ${item.error ?? "no reason was given."}`;
    case "missing":
      return "The dataset is not downloaded. Its feed starts once it is.";
    case "stopped":
      return "No vth serve runs on this PC, so no new bars arrive. Start it to go on.";
  }
}
