import type { DatasetDetail, DatasetJob, DatasetRow } from "../../design/contract/datasets";
import { formatCount, formatDateTime } from "../shared/format";
import type { ExploreAddress, View } from "./address";
import type { FilterDraft } from "./filters";

// The explorer's own state: the filter and the days being typed, the query being typed, the place each view
// was left at, what the side panel has opened, and what a finished job changed. What is looked at lives in
// the address.

/** The Table view pages by 50 rows (Spec 16 section 18.13). */
export const PAGE_ROWS = 50;

export interface ExploreModel {
  /** Null until the person touches the builder: it then follows the dataset's columns. */
  draft: FilterDraft | null;
  /** The days as typed, until they are days. */
  period: { from: string | null; to: string | null };
  /** Where a view was left: an address holds one view's state, and switching back brings it. */
  places: Partial<Record<View, ExploreAddress>>;
  /** The text of the editor, and the address's query it was typed over. */
  typed: { from: string; text: string } | null;
  /** The symbol the statistics show; null is the first. */
  statsSymbol: string | null;
  /** The one sentence a screen reader hears when a job ends or fails. */
  announcement: { text: string; tone: "success" | "info" | "danger" } | null;
  /** What the last update changed, to mark it. */
  changed: ("rows" | "end")[];
}

export type ExploreAction =
  | { type: "draft"; draft: FilterDraft }
  | { type: "period"; which: "from" | "to"; text: string | null }
  | { type: "clear-period" }
  | { type: "leave"; place: ExploreAddress }
  | { type: "typed"; from: string; text: string }
  | { type: "stats-symbol"; symbol: string }
  | { type: "announce"; text: string; tone: "success" | "info" | "danger"; changed?: ("rows" | "end")[] }
  | { type: "dismiss" };

const NO_PERIOD = { from: null, to: null };

export function initialExploreModel(): ExploreModel {
  return { draft: null, period: NO_PERIOD, places: {}, typed: null, statsSymbol: null, announcement: null, changed: [] };
}

export function exploreReducer(model: ExploreModel, action: ExploreAction): ExploreModel {
  switch (action.type) {
    case "draft":
      return { ...model, draft: action.draft };
    case "period":
      return { ...model, period: { ...model.period, [action.which]: action.text } };
    case "clear-period":
      return { ...model, period: NO_PERIOD };
    case "leave":
      return { ...model, period: NO_PERIOD, places: { ...model.places, [action.place.view]: action.place } };
    case "typed":
      return { ...model, typed: { from: action.from, text: action.text } };
    case "stats-symbol":
      return { ...model, statsSymbol: action.symbol };
    case "announce":
      return { ...model, announcement: { text: action.text, tone: action.tone }, changed: action.changed ?? model.changed };
    case "dismiss":
      return { ...model, announcement: null };
  }
}

/** The editor's text: what was typed over this address, else the query that ran, else a first query. */
export function editorText(model: Pick<ExploreModel, "typed">, ran: string, starter: string): string {
  return model.typed && model.typed.from === ran ? model.typed.text : ran || starter;
}

// ---------------------------------------------------------------------------------------------
// What the address `/research/datasets/<id>` opens: `data show` and the download or refresh that runs for it in this window, or,
// for a row that has no file, "Not downloaded yet".

export type DatasetPage =
  | { dataset: DatasetDetail; job: DatasetJob | null }
  | { dataset: null; row: DatasetRow };

/** What an update that ended changed on the page that was open, to announce once and to mark in the facts. */
export function refreshNote(before: DatasetDetail, after: DatasetDetail): { text: string; tone: "success"; changed: ("rows" | "end")[] } {
  const changed: ("rows" | "end")[] = [];
  if (after.rows !== before.rows) {
    changed.push("rows");
  }
  if (after.end !== before.end) {
    changed.push("end");
  }
  return { text: `${after.id} was updated: ${formatCount(after.rows)} rows, last bar ${formatDateTime(after.end)}.`, tone: "success", changed };
}
