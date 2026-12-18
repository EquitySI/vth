// The Python packages of the Plugins page (S-27, Spec 16 section 18.26, Spec 37). Since PLG-05 they are rows of the
// catalog of vth-community (see pluginCatalog.ts: `CatalogEntry` carries `provides`, `source`, `status` and `error`,
// which were the fields of the old `PluginItem`). What stays here is the source of an installed package.
//
// Mock addresses are written without their scheme, as in every area of this design.

/** Where an installed package came from, from its `direct_url.json` (Spec 37 section 3); a user and password are
 * removed from every address. `null`: not installed, or installed from a package index. */
export type PluginSource =
  | { kind: "git"; url: string; commit: string }
  | { kind: "folder"; path: string; editable: boolean }
  | { kind: "other"; url: string }
  | null;
