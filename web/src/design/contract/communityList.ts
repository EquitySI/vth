// What the Plugins page reads of the community catalog besides PLG-05's two lists (PLG-29): the entries of the six kinds
// (`CommunityEntry`, for the listing and the detail) and what this machine holds of the two kinds PLG-05 has no list for,
// the profiles and the datasets. A plugin or a package keeps its machine state in `CatalogEntry`; the page merges by `id`.
//
// A field the accepted plan lacks is marked `GAP:` and raised in the PR text; nothing is invented silently.

import type { CommunityEntry } from "./communityCatalog";
import type { CatalogSource } from "./pluginCatalog";

/** The community listing as one read. GAP: the plan's `catalog` call lists plugins and packages by kind; this design
 * assumes one more read returns every entry of the repository (the six kinds) with its cover, and the built-in profiles
 * of core merged in, as PLG-05 assumes for the built-in data sources. */
export interface CommunityListing {
  /** Plugins, packages, profiles and datasets; the built-in data sources of core are not in it. */
  entries: CommunityEntry[];
  /** GAP: the plan has no list of installed profiles and datasets (a profile is a file in `profiles_dir`, a dataset is
   * what its job downloaded); this design assumes the host reports the installed version by id. A built-in profile has no
   * version of its own and is not here. */
  installed: Readonly<Record<string, string>>;
  /** The images that have not arrived or could not be read, by entry id: a runtime fact of the page (an `<img>` that is
   * loading or that failed), not of the repository. An id that is not here shows its picture. GAP: the plan says the page
   * never loads an image from the internet and says nothing of a failed read; this design draws the picture, its loading
   * block and the failed box with the alt text and "Image unavailable". */
  images: Readonly<Record<string, "loading" | "failed">>;
  /** The repository the listing was read from and when. GAP: the plan's catalog line carries the commit it was read at;
   * this design assumes the listing says it for the profile and dataset tabs, which have no PLG-05 list to read it from. */
  source: CatalogSource;
}

export interface CommunityListApi {
  /** ["plugins", "community"]: reads what this machine knows; never polled. */
  list(signal?: AbortSignal): Promise<CommunityListing>;
}
