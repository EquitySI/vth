import type { CatalogItem, CatalogListing, ChangeJobState } from "../../api/plugins";
import { shownName } from "../../design/contract/pluginIds";
import { formatAgo } from "../shared/format";
import { isCommit, shortCommit } from "./model";

// What the Plugins page says around its list (UX11-20): when the catalog was checked and from where, the command that
// shows which git this PC has, where an installed profile or dataset went, the sentence a package needs after it
// changed, and the versions that came out while the page was open. Pure functions.

/** The command a person copies to see which git this PC has. */
export const GIT_VERSION_COMMAND = "git --version";

/** After a package changed: what loads it. */
export const RESTART_TEXT = "Restart vth serve, the desktop app and any paper, live or exec run to load the change.";

/** How often the page reads the catalog again to find a new version. The server keeps its copy for ten minutes, so a
 * read here reaches the repository at most that often. */
export const NEWS_POLL_MS = 5 * 60_000;

/** A repository address as a person opens it: without `.git` or a slash at its end. */
export const repoText = (url: string): string => url.replace(/\.git$/, "").replace(/\/$/, "");

export interface Checked {
  /** "12 min ago", or null when the catalog was never checked. */
  when: string | null;
  /** The repository, or null when the catalog lists nothing to name it by. */
  repo: string | null;
  /** The first characters of the commit of the catalog, or null when the server names none. */
  commit: string | null;
}

/** "Checked 12 min ago from https://github.com/EquitySI/vth-plugins at commit 3f9a7c1", in parts so each is read on its
 * own. */
export function checkedOf(listing: CatalogListing, now: Date): Checked {
  const repo = listing.entries.find((item) => item.repo_url)?.repo_url ?? null;
  return {
    when: listing.checked_at ? formatAgo(listing.checked_at, now) : null,
    repo: repo === null ? null : repoText(repo),
    commit: isCommit(listing.revision) ? shortCommit(listing.revision) : null,
  };
}

/** Where an installed profile or dataset is listed, and the words that say so. */
export interface AddedTo {
  text: string;
  address: string;
  /** The button that goes there. */
  open: string;
}

const PLACES = {
  dataset: { place: "Datasets", address: "/research/datasets", open: "Open Datasets" },
  profile: { place: "Profiles", address: "/research/profiles", open: "Open Profiles" },
} as const;

/** "Added to Datasets: kimnt93/vn30 is in the list as a community dataset.", and where its button goes; null for any
 * other kind. */
export function addedTo(item: Pick<CatalogItem, "kind" | "id" | "tier"> | null): AddedTo | null {
  if (item === null || (item.kind !== "dataset" && item.kind !== "profile")) {
    return null;
  }
  const { place, address, open } = PLACES[item.kind];
  const community = item.tier === "official" ? "" : "community ";
  return { text: `Added to ${place}: ${shownName(item.id, item.tier)} is in the list as a ${community}${item.kind}.`, address, open };
}

/** A package change that ended asks for a restart when its result says so. */
export function needsRestart(job: Pick<ChangeJobState, "result">): boolean {
  const result = job.result as { restart_required?: unknown } | null;
  return result?.restart_required === true;
}

/** The latest version of each item, by id. */
export const latestOf = (listing: CatalogListing): Map<string, string> => new Map(listing.entries.map((item) => [item.id, item.latest]));

/** The items whose latest version changed since the last read (an item new to the catalog is not news). */
export function newVersions(before: ReadonlyMap<string, string>, listing: CatalogListing): string[] {
  return listing.entries.filter((item) => before.has(item.id) && before.get(item.id) !== item.latest).map((item) => item.id);
}

/** "kimnt93/vn30 1.1.0, yahoo-chart 1.0.1" for the notice. */
export function newsText(ids: readonly string[], listing: CatalogListing | null): string {
  return ids
    .flatMap((id) => {
      const item = listing?.entries.find((candidate) => candidate.id === id);
      return item ? [`${shownName(item.id, item.tier)} ${item.latest}`] : [];
    })
    .join(", ");
}
