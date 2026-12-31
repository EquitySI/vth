// The community catalog of one repository (PLG-29, the accepted plan's addendum 3 as changed by addendum 4): seven kinds
// of entry, each with a cover, a summary, versions and what it needs. The Plugins page lists them and a detail page
// shows one. What this machine has of an entry (installed, current, pinned, update) stays in PLG-05's `CatalogEntry`;
// these fields are merged with it by `id` (`CommunityEntry` for the listing and the detail, `CatalogEntry` for the
// machine). The tier is never stored: `tierOf(id)` in `pluginIds.ts` derives it, and only that file splits or builds an id.
//
// A field the accepted plan lacks is marked `GAP:` and raised in the PR text; nothing is invented silently.

import type { IsoTime } from "./common";
import type { JsPermission } from "./jsPlugins";

/** The plugin kinds, one chip each (Spec 41 CCR-41-16 and CCR-41-37, `plugin_kind` of the listing): a market profile, a
 * connector, a dataset (a recipe or a source package), an execution algorithm, an execution profile, a chat harness and
 * a page. The catalog index of version 1 named a page `js` and a source package `source`; the listing still gives that
 * name as `kind`, and the page shows the plugin kind. This file is the one place that lists the kinds and their words:
 * the marketplace, the chips and the Plugins page read them here. */
export type CatalogKind = "profile" | "connector" | "dataset" | "execution" | "execution-profile" | "harness" | "page";

/** The kinds, in chip order. */
export const CATALOG_KINDS: readonly CatalogKind[] = ["profile", "connector", "dataset", "execution", "execution-profile", "harness", "page"];

/** The word on a kind's chip. A market profile (the fees, lots and hours of a market) and an execution profile (how an
 * order is worked) are two things, so neither is called a profile alone. */
export const KIND_LABEL: Record<CatalogKind, string> = {
  profile: "Market profile",
  connector: "Connector",
  dataset: "Dataset",
  execution: "Execution algorithm",
  "execution-profile": "Execution profile",
  harness: "Chat harness",
  page: "Page",
};

/** The icon of a kind's chip (a name of this design's icon set): a shape beside the word, never colour alone. */
export const KIND_ICON = {
  profile: "sliders",
  connector: "plug",
  dataset: "database",
  execution: "layers",
  "execution-profile": "clock",
  harness: "bot",
  page: "puzzle",
} as const satisfies Record<CatalogKind, string>;

/** The kind a text names, or null when this page has no such kind: a later vth lists kinds that this one does not know. */
export const knownKind = (text: string): CatalogKind | null => CATALOG_KINDS.find((kind) => kind === text) ?? null;

/** The group the change API knows a kind by: a page is `js`, a connector, an execution algorithm and a chat harness are
 * Python packages, a market profile, an execution profile and a dataset recipe their own (a source package of the dataset
 * kind changes as `python`). */
export function kindFamily(kind: CatalogKind): "js" | "python" | "profile" | "dataset" | "execution-profile" {
  switch (kind) {
    case "page":
      return "js";
    case "execution":
    case "connector":
    case "harness":
      return "python";
    case "profile":
      return "profile";
    case "execution-profile":
      return "execution-profile";
    case "dataset":
      return "dataset";
  }
}

/** One image of an entry: a repository file, 1280 x 720 (`assets/cover.webp`, `assets/screenshot-1.webp` ...). The page
 * never loads an image from the internet; the real page shows it with `<img>`. GAP: `tone` is not in the plan: it is
 * what this design needs to draw a mock picture from tokens instead of adding a binary file. */
export interface EntryImage {
  /** The path in the repository, under the entry's folder. */
  path: string;
  /** The alt text, 10 to 140 characters. */
  alt: string;
  bytes: number;
  width: 1280;
  height: 720;
  /** Mock only: which of the six chart tones the mock picture takes (0 to 5). */
  tone: number;
}

/** One version of an entry. `commit` is the 40-character commit; null for a built-in profile, which has no folder and
 * no commit of its own and names the market id it ships under instead (`built_in`). */
export interface EntryVersion {
  version: string;
  /** Withdrawn by its author: not offered by default. */
  yanked: boolean;
  released: IsoTime;
  commit: string | null;
  /** A profile that ships with vth: its market id (`binance_perp`); null for everything else. */
  built_in: string | null;
  /** The folder of the version in the repository, no scheme; null for a built-in profile. */
  folder: string | null;
}

/** The files of an entry that the listing and the detail are built from: `entry.json` (id, kind, title, summary, tags,
 * license, support_url, hosts, permissions, versions, native, wheels, distribution, imports_as, market_id) and
 * `assets/cover.webp`. GAP: the plan's catalog line carries `title`, `summary` and `kind`; this design assumes it also
 * carries the cover, the tags, the license, the support link, the hosts and the permissions, so the list needs no
 * second read per row. */
export interface CommunityEntry {
  /** `<owner>/<name>` (page, profile, dataset) or `<owner>.<slug>` (package); the owner and the tier come from `pluginIds.ts`. */
  id: string;
  kind: CatalogKind;
  /** At most 60 characters. */
  title: string;
  /** At most 140 characters, plain text. */
  summary: string;
  /** 1 to 8 tags. */
  tags: string[];
  /** An SPDX identifier. */
  license: string;
  /** Where to ask for help: plain text; the page makes it a link with `rel="noopener noreferrer"`. */
  support_url: string;
  /** The git address of the repository the entry lives in: the by-hand line of a package names it. GAP: the plan's
   * catalog line says where the entry is by its folder and commit; the page builds no address, so this design assumes
   * the entry carries the repository's git address. */
  repo_url: string;
  cover: EntryImage;
  /** The hosts the entry connects to, as origins (`wss://host`, `https://host`). */
  hosts: string[];
  permissions: JsPermission[];
  /** The newest version that is not withdrawn. */
  latest: string;
  /** Newest first. */
  versions: EntryVersion[];
  /** A package with compiled code (Rust or C++): it installs from a wheel built per platform by the repository's CI. */
  native: boolean;
  wheels: WheelRef[];
  /** A package: the pip distribution name (`vth-community-kimnt93-ppo`). Null otherwise. */
  distribution: string | null;
  /** A package: the module it imports as. Null otherwise. */
  imports_as: string | null;
  /** A profile: the market id the file installs as (`vn_stock_tight`). Null otherwise. */
  market_id: string | null;
}

/** One prebuilt wheel of a native package (addendum 4): the file under `wheels/<id>/<version>/`. */
export interface WheelRef {
  /** `linux-x86_64`, `linux-aarch64`, `macos-arm64`, `windows-x86_64`. */
  platform: string;
  file: string;
  bytes: number;
  sha256: string;
}

/** A section of the changelog: one version, plain text with its line breaks kept. At most 20,000 characters in all. */
export interface ChangelogSection {
  version: string;
  released: IsoTime;
  text: string;
}

/** One download a dataset recipe makes. Symbols are listed or named by a group, never both. */
export interface DatasetRequest {
  source: string;
  market: string;
  interval: string;
  symbols: string[] | null;
  group: string | null;
  start: string;
}

/** What a dataset entry does when it is installed: at most 4 requests and 200 symbols, over its hosts. Never a live feed. */
export interface DatasetRecipe {
  requests: DatasetRequest[];
  hosts: string[];
  /** What leaves this computer, in a sentence. */
  sends: string;
  live_feed: false;
}

/** What the page shows under an item: the command, the same thing by hand, and why the click and the command cannot
 * work here (null when they can). Built by `entryLines` from the id, kind, version and commit; never from author text. */
export interface InstallLines {
  cli: string;
  manual: string[];
  refusal: string | null;
}

/** An entry with everything its detail page reads. */
export interface CommunityDetail {
  entry: CommunityEntry;
  /** 2 to 6 images. */
  screenshots: EntryImage[];
  /** Plain text, at most 8,000 characters (`DESCRIPTION.txt`). */
  description: string;
  changelog: ChangelogSection[];
  needs: { hosts: string[]; permissions: JsPermission[]; credentials: string[]; sends: string };
  recipe: DatasetRecipe | null;
  /** The YAML text shown in a profile's review, as plain text. Null for another kind. */
  profile_file: string | null;
}
