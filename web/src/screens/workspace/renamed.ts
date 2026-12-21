// The old addresses of the app and where each is served now (the URL tree of UX-08c, as UX11-16 and UX11-18 changed
// it). A link, a bookmark, an alert or a reply of an agent that still names an old address opens the same page: the
// route of the old address replaces itself with the new one, its query and fragment kept.

import { isEssentialName } from "../../design/contract/pluginData";
import { OFFICIAL_OWNER } from "../../design/contract/pluginIds";

/** The query of `params` as a string with its `?`, empty when it has none. */
function queryOf(params: URLSearchParams): string {
  const text = params.toString();
  return text === "" ? "" : `?${text}`;
}

/** What `?panel=` of the old alpha studio is called now: the `?tab=` of `/research/alphas/:name`. */
function tabOfPanel(panel: string): string {
  if (panel === "result" || panel === "results") {
    return "results";
  }
  if (panel === "request" || panel === "optimize") {
    return "optimize";
  }
  return ["problems", "validate", "output", "code", "lint"].includes(panel) ? "code" : "setup";
}

/** The page of the plugin that added an old board (`/research/boards/<id>`, `/live/boards/<id>`): a board id is the
 * plugin's, `<owner>.<name>` or an official `<name>`, written with `_` where the plugin's name has `-`. A board no plugin
 * names opens Plugins. */
export function boardPage(id: string): string {
  const dot = id.indexOf(".");
  const owner = dot === -1 ? OFFICIAL_OWNER : id.slice(0, dot);
  const name = (dot === -1 ? id : id.slice(dot + 1)).replace(/_/g, "-");
  const word = /^[a-z0-9][a-z0-9-]*$/;
  if (!word.test(owner) || !word.test(name) || (dot === -1 && !isEssentialName(name))) {
    return "/plugins";
  }
  return `/plugins/${owner}/${name}`;
}

/** The address an old one is now served at, with its query and fragment kept: `/alphas` became `/research/alphas`,
 * `/connectors` became `/live/accounts`, `/trading` became `/live`, `/bots*` became `/agents*`, `/agents/schedules*`
 * and `/bots/schedules*` became `/schedules*`. null when the address is not an old one. */
export function renamedAddress(address: string): string | null {
  const hash = address.indexOf("#");
  const fragment = hash === -1 ? "" : address.slice(hash);
  const body = hash === -1 ? address : address.slice(0, hash);
  const end = body.indexOf("?");
  const path = end === -1 ? body : body.slice(0, end);
  const raw = end === -1 ? "" : body.slice(end);
  const query = new URLSearchParams(raw);
  // The query as it was written, where the new address keeps it whole.
  const rest = `${raw === "?" ? "" : raw}${fragment}`;
  const word = (root: string): boolean => path === root || path.startsWith(`${root}/`);

  if (path === "/trading") {
    return `/live${rest}`;
  }
  // Schedules has its own place in the left bar (UX11-16): the schedules of every agent, at /schedules and its runs.
  for (const root of ["/agents/schedules", "/bots/schedules"]) {
    if (word(root)) {
      return `/schedules${path.slice(root.length)}${rest}`;
    }
  }
  if (word("/bots")) {
    return `/agents${path.slice("/bots".length)}${rest}`;
  }
  if (path === "/research") {
    return `/research/summary${rest}`;
  }
  if (path === "/alphas" && query.get("alpha")) {
    // The old studio opened an alpha with ?alpha=: its page now.
    const name = query.get("alpha") ?? "";
    query.delete("alpha");
    return `/research/alphas/${encodeURIComponent(name)}${queryOf(query)}${fragment}`;
  }
  if (path.startsWith("/alphas/") && path !== "/alphas/new" && query.has("panel")) {
    const panel = query.get("panel") ?? "";
    query.delete("panel");
    if (panel !== "" && !query.has("tab")) {
      query.set("tab", tabOfPanel(panel));
    }
    return `/research${path}${queryOf(query)}${fragment}`;
  }
  for (const root of ["/alphas", "/strategies", "/runs", "/datasets", "/profiles", "/optimize"]) {
    if (word(root)) {
      return `/research${path}${rest}`;
    }
  }
  if (path === "/ohlcv") {
    // The OHLCV store's address (D-122): the datasets that are downloaded.
    query.set("state", "downloaded");
    return `/research/datasets${queryOf(query)}${fragment}`;
  }
  if (path === "/connectors") {
    return `/live/accounts${rest}`;
  }
  if (path === "/connections") {
    query.delete("view");
    return `/live/connectors${queryOf(new URLSearchParams([["view", "export"], ...query]))}${fragment}`;
  }
  if (path === "/paper") {
    // The paper sessions are runs of the kind paper (plan decision 3): the Runs list filtered to them.
    return `/research/runs?kind=paper${fragment}`;
  }
  if (path === "/settings" && query.has("section")) {
    const section = query.get("section");
    query.delete("section");
    if (section === "data") {
      // The data of the old Settings is the Storage panel of Datasets.
      query.set("panel", "storage");
      return `/research/datasets${queryOf(query)}${fragment}`;
    }
    if (section && !query.has("tab")) {
      query.set("tab", section);
    }
    return `/settings${queryOf(query)}${fragment}`;
  }
  const board = /^\/(?:research|live)\/boards\/([^/]+)$/.exec(path);
  if (board) {
    return `${boardPage(decodeURIComponent(board[1] ?? ""))}${fragment}`;
  }
  return null;
}

/** The old addresses the route table serves only to send them on, as route paths. */
export const RENAMED_PATHS: readonly string[] = [
  "/agents/schedules/*",
  "/alphas/*",
  "/bots/*",
  "/connections",
  "/connectors",
  "/datasets/*",
  "/live/boards/:id",
  "/ohlcv",
  "/optimize/*",
  "/paper",
  "/profiles/*",
  "/research",
  "/research/boards/:id",
  "/runs/*",
  "/strategies/*",
  "/trading",
];
