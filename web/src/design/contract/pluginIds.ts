// The id of a plugin or a package (PLG-25, the accepted plan's addendum 2 answers 1 and 2, with addendum 4: the
// official owner is `equitysi`). One id string keys a row, an address and a mock store; nothing outside this file
// splits it or builds it, so the display is the only place that knows the two spellings, and `shownParts` is the only rule
// for the name a person reads: `drawdown-chart` for an official one, `kimnt93/trading-stats` for any other.
//
// - JS plugin: `<owner>/<name>` (`kimnt93/dnse-data`), the address is `/plugins/<owner>/<name>`.
// - Python package: `<owner>.<slug>` (`kimnt93.ppo`); the display and the commands also take `kimnt93/ppo`.
// - A built-in source of core (`binance`, `yahoo`, `dnse`, `tradingview`, `synthetic`) is not a package: it has no
//   owner and no namespace, and the page calls it "built in".

/** The owner of the official plugins and packages: the lower-cased login of the EquitySI organisation. `vth` is
 * reserved and is only the Python import root, never an owner. */
export const OFFICIAL_OWNER = "equitysi";

/** The owners and sources the badge tells apart. */
export type OwnerTier = "official" | "community" | "built_in";

/** The id of a JS plugin. */
export const jsPluginId = (owner: string, name: string): string => `${owner}/${name}`;

/** The id of a Python package. */
export const pythonPackageId = (owner: string, slug: string): string => `${owner}.${slug}`;

/** The full id as commands, the steps by hand and the search take it: `kimnt93/ppo` for `kimnt93.ppo`, and a JS id as it
 * is. The name a page shows is `shownName`. */
export const displayId = (id: string): string => id.replace(/^([a-z0-9-]+)\.(?=[a-z])/, "$1/");

/** The owner part of an id (`kimnt93`); a built-in source (an id with neither `/` nor `.`) has none. */
export function ownerOf(id: string): string | null {
  const found = /^([a-z0-9-]+)[/.]/.exec(id);
  return found?.[1] ?? null;
}

/** The part after the owner (`ppo`, `dnse-data`). */
export function slugOf(id: string): string {
  const found = /^[a-z0-9-]+[/.](.+)$/.exec(id);
  return found?.[1] ?? id;
}

/** Official when the owner is the maintainers' own; built in when there is no owner at all. */
export function tierOf(id: string): OwnerTier {
  const owner = ownerOf(id);
  if (owner === null) {
    return "built_in";
  }
  return owner === OFFICIAL_OWNER ? "official" : "community";
}

/** The name a page shows, in its two parts: an official plugin has no owner in it, any other has. The tier is the one
 * that draws the mark, so the two cannot disagree; `null` is a tier that is not known, and gives the full id. */
export function shownParts(id: string, tier: OwnerTier | null = tierOf(id)): { owner: string | null; name: string } {
  return { owner: tier === "official" ? null : ownerOf(id), name: slugOf(id) };
}

/** The same as one text: `drawdown-chart`, or `kimnt93/trading-stats`. */
export function shownName(id: string, tier: OwnerTier | null = tierOf(id)): string {
  const { owner, name } = shownParts(id, tier);
  return owner === null ? name : `${owner}/${name}`;
}
