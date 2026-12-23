import type { DatasetRow } from "../../design/contract/datasets";
import type { Tone } from "../../design/primitives";
import { missingOf } from "./format";

// The state of a dataset in words, its actions, and the addresses the datasets section links to.

/** The symbol list of a market (S-48, `/research/datasets/lists/<market>`) is built: a market row and its dataset page link to it. */
export const SYMBOL_LIST_PAGE = true;

export function statusText(row: Pick<DatasetRow, "state" | "job">): string {
  switch (row.state) {
    case "downloading":
      // A download another window or a terminal started has no percent here.
      return row.job ? `Downloading ${row.job.percent} %` : "Downloading";
    case "failed":
      return "Failed";
    case "downloaded":
      return "Downloaded";
    case "not_downloaded":
      return "Not downloaded";
  }
}

export const STATUS_TONE: Record<DatasetRow["state"], Tone> = {
  downloading: "info",
  failed: "danger",
  downloaded: "success",
  not_downloaded: "default",
};

export type RowAction = "cancel" | "download" | "missing" | "open" | "refresh" | "symbols" | "plugin" | "follow" | "export" | "delete";

/** What a row offers (Spec 16 section 18.12), in the order it is drawn. A market row is downloaded by its id, and while it
 * lacks symbols of its list it offers those in place of Update; a dataset of another kind keeps Open, Refresh, Export and
 * Delete. */
export function actionsOf(row: DatasetRow): RowAction[] {
  const market = row.kind === "market";
  const symbols: RowAction[] = market && SYMBOL_LIST_PAGE ? ["symbols"] : [];
  switch (row.state) {
    case "downloading":
      return ["cancel"];
    case "not_downloaded":
      return market ? ["download", ...symbols] : [];
    case "failed":
      return market ? ["download", ...symbols] : row.file === null ? [] : ["open", ...(row.refreshable ? (["refresh"] as const) : []), "export", "delete"];
    case "downloaded":
      return ["open", ...(market && missingOf(row).length > 0 ? (["missing"] as const) : row.refreshable ? (["refresh"] as const) : []), ...symbols, "export", "delete"];
  }
}

export function actionLabel(row: DatasetRow, action: RowAction): string {
  switch (action) {
    case "cancel":
      return "Cancel";
    case "missing":
      return `Download ${missingOf(row).length} missing`;
    case "open":
      return "Open";
    case "refresh":
      return "Refresh";
    case "symbols":
      return "Symbols";
    case "plugin":
      return "Plugin";
    case "follow":
      return "Follow";
    case "export":
      return "Export";
    case "delete":
      return "Delete";
    case "download":
      return row.state === "failed" ? "Download again" : "Download";
  }
}

/** The row menu of the list: the actions of the row but Open (the menu's own first item), and Open its plugin for a dataset a
 * plugin installed. */
export function rowMenuOf(row: DatasetRow & { plugin?: string | null }): RowAction[] {
  const actions = actionsOf(row).filter((action) => action !== "open");
  return row.plugin ? [...actions.filter((action) => action !== "export" && action !== "delete"), "plugin", ...actions.filter((action) => action === "export" || action === "delete")] : actions;
}

/** An action as the row menu words it. */
export function menuLabel(row: DatasetRow, action: RowAction): string {
  switch (action) {
    case "cancel":
      return "Cancel download";
    case "refresh":
      return "Update";
    case "symbols":
      return "Open its symbol list";
    case "plugin":
      return "Open its plugin";
    default:
      return actionLabel(row, action);
  }
}

/** The detail of the plugin that installed a dataset (`owner/name`), in the marketplace. */
export const pluginAddress = (plugin: string): string => `/plugins/marketplace?item=${plugin.split("/").map(encodeURIComponent).join("/")}`;

/** The download form with a dataset picked (S-14, `?dataset=`). */
export const downloadAddress = (id: string | null): string => (id ? `${DOWNLOAD_ADDRESS}?dataset=${encodeURIComponent(id)}` : DOWNLOAD_ADDRESS);

/** The symbol list of a broker's market (S-48). */
export const symbolListAddress = (market: string): string => `/research/datasets/lists/${encodeURIComponent(market)}`;

export const datasetAddress = (id: string): string => `/research/datasets/${encodeURIComponent(id)}`;

/** The download form (S-14). */
export const DOWNLOAD_ADDRESS = "/research/datasets/download";
