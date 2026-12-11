import type { ErrorView } from "../../design/contract/common";
import type { PaperControl, PaperQuery } from "../../design/contract/paper";

// What the Paper screen holds besides its data: the open table tab, how many rows and events are
// shown, and the control flow (ask, confirm, send, fail). Every control asks first (Spec 16 section 12.2).

/** Rows of a table per page: 50 on the PC, fewer on the app, where every row is a card. */
export const ROWS_PAGE = 50;
export const APP_ROWS_PAGE = 20;
export const EVENTS_PAGE = 8;

export type PaperTab = PaperQuery["table"];

export interface PaperUi {
  tab: PaperTab;
  /** How many rows "Show more" adds. */
  page: number;
  /** Rows of the table asked for (`--limit`): a page more each time. */
  rows: number;
  events: number;
  /** The control the confirmation sheet is about. */
  confirming: PaperControl | null;
  /** A control was sent and the PC has not answered yet. */
  sending: PaperControl | null;
  failure: { control: PaperControl; error: ErrorView } | null;
}

export type PaperAction =
  | { type: "tab"; tab: PaperTab }
  | { type: "moreRows" }
  | { type: "moreEvents" }
  | { type: "ask"; control: PaperControl }
  | { type: "cancel" }
  | { type: "send" }
  | { type: "sent" }
  | { type: "failed"; error: ErrorView };

export function initialPaperUi(page = ROWS_PAGE, tab: PaperTab = "fills"): PaperUi {
  return { tab, page, rows: page, events: EVENTS_PAGE, confirming: null, sending: null, failure: null };
}

export function paperReducer(ui: PaperUi, action: PaperAction): PaperUi {
  switch (action.type) {
    case "tab":
      return ui.tab === action.tab ? ui : { ...ui, tab: action.tab, rows: ui.page };
    case "moreRows":
      return { ...ui, rows: ui.rows + ui.page };
    case "moreEvents":
      return { ...ui, events: ui.events + EVENTS_PAGE };
    case "ask":
      // One control at a time: while one is on its way, another cannot be asked.
      return ui.sending ? ui : { ...ui, confirming: action.control, failure: null };
    case "cancel":
      return { ...ui, confirming: null };
    case "send":
      return ui.confirming ? { ...ui, confirming: null, sending: ui.confirming, failure: null } : ui;
    case "sent":
      return { ...ui, sending: null };
    case "failed":
      return ui.sending ? { ...ui, sending: null, failure: { control: ui.sending, error: action.error } } : ui;
  }
}

export function queryOf(ui: PaperUi): PaperQuery {
  return { table: ui.tab, limit: ui.rows };
}

/** The open table is the part of the view a person wants back, so it is in the address. */
export function paperTabOf(query: URLSearchParams): PaperTab {
  return query.get("table") === "decisions" ? "decisions" : "fills";
}

export function paperAddressOf(tab: PaperTab): string {
  return tab === "fills" ? "/paper" : `/paper?table=${tab}`;
}
