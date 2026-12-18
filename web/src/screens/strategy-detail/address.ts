import type { AssignTarget, DetailTab } from "../../design/contract/strategies";

// The detail's address (Spec 16 section 13.2):
// /strategies/crypto_core?version=3&view=runs&compare=2, and over the runs view the switch dialog with
// `assign` and the private `account` key.

export const TABS: readonly DetailTab[] = ["results", "members", "versions", "runs"];

export interface DetailPlace {
  /** null: the newest. */
  version: number | null;
  view: DetailTab;
  /** The other version of Compare. */
  compare: number | null;
  /** The open switch dialog. */
  assign: { target: AssignTarget; account: string } | null;
}

export const START: DetailPlace = { version: null, view: "results", compare: null, assign: null };

const positive = (text: string | null) => (text && /^[1-9]\d*$/.test(text) ? Number(text) : null);

export function detailPlaceOf(query: URLSearchParams): DetailPlace {
  const target = query.get("assign");
  const account = query.get("account");
  const assign = target && account ? { target, account } : null;
  const view = TABS.find((tab) => tab === query.get("view")) ?? "results";
  const compare = positive(query.get("compare"));
  // The switch dialog is over the runs view, and Compare is part of the versions view.
  const shown = assign ? "runs" : compare !== null && !query.get("view") ? "versions" : view;
  return { version: positive(query.get("version")), view: shown, compare: shown === "versions" ? compare : null, assign };
}

export function detailAddress(name: string, place: Partial<DetailPlace> = {}): string {
  const { version, view, compare, assign } = { ...START, ...place };
  const parts = [
    version === null ? null : `version=${version}`,
    view === "results" ? null : `view=${view}`,
    compare === null || view !== "versions" ? null : `compare=${compare}`,
    assign && view === "runs" ? `assign=${encodeURIComponent(assign.target)}` : null,
    // A colon is the way an account's key is written in an address (Spec 16 section 13.2).
    assign && view === "runs" ? `account=${encodeURIComponent(assign.account).replaceAll("%3A", ":")}` : null,
  ].filter((part) => part !== null);
  return `/research/strategies/${encodeURIComponent(name)}${parts.length > 0 ? `?${parts.join("&")}` : ""}`;
}
