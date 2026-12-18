import type { DatasetRow } from "../../design/contract/datasets";
import type { Tone } from "../../design/primitives";

// The state of a dataset in words, its actions, and the addresses the datasets section links to.

/** The symbol list of a market (S-48, `/research/datasets/lists/<market>`) is built: a market row and its dataset page link to it. */
export const SYMBOL_LIST_PAGE = true;

export function statusText(row: Pick<DatasetRow, "state" | "job">): string {
  switch (row.state) {
    case "downloading":
      return `Downloading ${row.job?.percent ?? 0} %`;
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

export type RowAction = "cancel" | "download" | "open" | "refresh" | "symbols" | "export" | "delete";

/** What a row offers (Spec 16 section 18.12), in the order it is drawn. A market row is downloaded by its id; a dataset
 * of another kind keeps Open, Refresh, Export and Delete. */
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
      return ["open", ...(row.refreshable ? (["refresh"] as const) : []), ...symbols, "export", "delete"];
  }
}

export function actionLabel(row: DatasetRow, action: RowAction): string {
  switch (action) {
    case "cancel":
      return "Cancel";
    case "open":
      return "Open";
    case "refresh":
      return "Refresh";
    case "symbols":
      return "Symbols";
    case "export":
      return "Export";
    case "delete":
      return "Delete";
    case "download":
      return row.state === "failed" ? "Download again" : "Download";
  }
}

/** The symbol list of a broker's market (S-48). */
export const symbolListAddress = (market: string): string => `/research/datasets/lists/${encodeURIComponent(market)}`;

export const datasetAddress = (id: string): string => `/research/datasets/${encodeURIComponent(id)}`;

/** The download form for a venue that is no broker market (S-14). */
export const DOWNLOAD_ADDRESS = "/research/datasets/download";
