// The marketplace (UX-06, card vth-design#33 requirement 5): one place to browse what can be installed, built on top
// of the catalog the Plugins page already reads. An entry is a plugin, a dataset or a profile, an execution algorithm
// or a board; it has a source (Official - EquitySI or Community), versions, and what it adds. A board is a JS view that
// opens as a tab at the end of a section's tab row (Live or Research) once it is installed.
//
// Names (owner decision 2026-12-16): a data plugin is shown as a dataset name only, with no broker field. An official
// entry (owner `equitysi`) has no prefix (`binance_ohlcv_1m`); a community entry is `<username>.<name>`
// (`kimnt93.dnse_ohlcv_1d`, a profile `kimnt93.vietnam_stock_t3`). The id of a community entry has exactly one dot,
// the id of an official one has none. `displayId` in `screens/plugins/ids.ts` is the one place that builds it.
//
// A field the accepted plan lacks is marked `GAP:` and raised in the PR text; nothing is invented silently.

import type { IsoTime } from "./common";
import type { JsPermission } from "./jsPlugins";
import type { ChangeJob, ChangeRequest, ChangeReview, CatalogSource } from "./pluginCatalog";

/** The four kinds a person filters by. GAP: the community catalog has six (`CatalogKind`); the marketplace folds the
 * data sources, the profiles and the datasets into Data and leaves the broker kind to the Packages tab. */
export type MarketKind = "plugin" | "data" | "execution" | "board";

export const MARKET_KINDS: readonly MarketKind[] = ["plugin", "data", "execution", "board"];

export const MARKET_KIND_LABEL: Record<MarketKind, string> = {
  plugin: "Plugin",
  data: "Data",
  execution: "Execution",
  board: "Board",
};

/** What a Data entry is: a dataset, or a profile (a market's trading rules). Null for the other kinds. */
export type DataShape = "dataset" | "profile";

/** The two sections whose tab row a board can join. */
export type BoardSection = "live" | "research";

/** The part of a manifest that makes a plugin a board (`board` in `vth-plugin.json`). GAP: the plugin manifest of the
 * accepted plan (`vth.plugin.v1`) has no `board` key; this design assumes it can name the section and the tab label. */
export interface BoardManifest {
  section: BoardSection;
  /** The word on the tab: "Market board". */
  label: string;
  /** The plugin that draws the view (`equitysi/market-board`): the tab opens that plugin's own page in its chrome. */
  view: string;
}

export interface MarketVersion {
  version: string;
  /** Withdrawn by its author: only shown behind Show yanked. */
  yanked: boolean;
  released: IsoTime;
}

/** One entry of the marketplace. */
export interface MarketEntry {
  /** What a card, an address and the install are keyed by: `binance_ohlcv_1m` (official) or `kimnt93.dnse_ohlcv_1d`. */
  id: string;
  /** `equitysi` for an official entry, else the author's username. */
  owner: string;
  /** The part after the owner: `dnse_ohlcv_1d`. */
  name: string;
  kind: MarketKind;
  /** Data only: a dataset or a profile. */
  shape: DataShape | null;
  /** The card's title: at most 60 characters. */
  title: string;
  /** One line, at most 140 characters, plain text. */
  summary: string;
  /** A name of this design's icon set and one of the six chart tones: the compact tile of the card. */
  icon: string;
  tone: number;
  /** How many installs it has: the Popular order. */
  installs: number;
  /** The newest version that is not withdrawn. */
  latest: string;
  /** Newest first. */
  versions: MarketVersion[];
  /** When the newest version came out: the Newest order. */
  released: IsoTime;
  /** A board: the section it joins and its tab. Null for every other entry. */
  board: BoardManifest | null;
  permissions: JsPermission[];
  /** Exact origins the entry connects to. */
  hosts: string[];
  /** What leaves this computer, in a sentence. */
  sends: string;
  /** The longer text of the detail: plain text. */
  description: string;
}

/** A board that is installed: the tab of its section reads it. */
export interface InstalledBoard {
  /** The entry's id. */
  id: string;
  section: BoardSection;
  /** The tab's word. */
  label: string;
  version: string;
  /** The plugin crashed: the tab stays and opens the crashed state. */
  state: "ok" | "crashed";
}

/** The marketplace as one read. */
export interface MarketListing {
  entries: MarketEntry[];
  /** The installed version by entry id. */
  installed: Readonly<Record<string, string>>;
  /** The boards that are installed, with the state of each. */
  boards: InstalledBoard[];
  source: CatalogSource;
}

export interface MarketplaceApi {
  /** Reads what the repository lists and what this PC holds; never polled. */
  list(signal?: AbortSignal): Promise<MarketListing>;
  /** Reads the change and what it does; changes nothing. */
  prepare(request: ChangeRequest, signal?: AbortSignal): Promise<ChangeReview>;
  /** Runs a prepared change. Rejects with a refusal (`ChangeRefusal`) when it does nothing. */
  apply(confirm_id: string, signal?: AbortSignal): Promise<ChangeJob>;
  /** The state of a running change; the page asks again every second while it runs. */
  job(id: string, signal?: AbortSignal): Promise<ChangeJob>;
}
