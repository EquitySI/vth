import type { Runtime } from "../protocol";

/** The runtime of an installed plugin from its entry (Spec 41 section 8.1): the contract allows a `.js` entry only to a
 *  worker plugin and a `.html` entry only to an iframe plugin (`manifest.py`, the same suffixes, case and all), and the
 *  server refuses a manifest where they disagree, so the suffix is the same fact as the manifest's `runtime` (the list
 *  item of `vt.plugins.js.list.v1` has no `runtime` field). Null for any other entry: the tab starts nothing. The server
 *  gate re-checks the installed manifest. */
export function runtimeOf(entry: string): Runtime | null {
  if (entry.endsWith(".js")) return "worker";
  if (entry.endsWith(".html")) return "iframe";
  return null;
}

/** The largest script a worker plugin may have: 1 MB, as the server's install check (`WORKER_ENTRY_MAX_BYTES`). */
export const WORKER_SCRIPT_MAX_BYTES = 1_000_000;
