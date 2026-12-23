import type { DatasetRow } from "../../design/contract/datasets";
import { missingOf } from "../datasets/format";
import { defaultStart, startError } from "../datasets/start";

// The download form (S-14, `?dataset=<id>`): the dataset, which symbols of its list (the
// missing ones or all), the range and whether it is kept live, then Check (`data download --check`) and Start. Pure
// functions with tests.

export type Scope = "missing" | "all";

export interface ListDraft {
  dataset: string;
  /** Null: "Missing only" when some are missing, else all of the list. */
  scope: Scope | null;
  /** "": the default first day of the bar size. */
  start: string;
  end: string;
  live: boolean;
}

/** `data download --check`: what the download would do, from this machine only (`services/download_plan.py`). */
export interface DownloadPlan {
  dataset_id: string;
  mode: string;
  missing_only: boolean;
  interval: string;
  held: { symbol: string; start: string; end: string; rows: number }[];
  missing: string[];
  requests: { source: string; market: string; symbols: string[]; start: string; end: string; chunks: number }[];
  chunks: number;
  rows: number;
  warnings: string[];
  refusals: { field: string; message: string }[];
}

export type Check = { status: "idle" } | { status: "checking" } | { status: "ok"; plan: DownloadPlan } | { status: "failed"; message: string };

export interface ListForm {
  draft: ListDraft;
  check: Check;
}

export type ListFormAction =
  | { type: "edit"; change: Partial<ListDraft> }
  | { type: "checking" }
  | { type: "checked"; plan: DownloadPlan }
  | { type: "failed"; message: string };

export const firstDraft = (dataset: string): ListDraft => ({ dataset, scope: null, start: "", end: "", live: false });

export function listFormReducer(model: ListForm, action: ListFormAction): ListForm {
  switch (action.type) {
    case "edit":
      // A change to the form needs a new Check.
      return { draft: { ...model.draft, ...action.change }, check: { status: "idle" } };
    case "checking":
      return { ...model, check: { status: "checking" } };
    case "checked":
      return { ...model, check: { status: "ok", plan: action.plan } };
    case "failed":
      return { ...model, check: { status: "failed", message: action.message } };
  }
}

/** The datasets the form can download: a broker market's, one per bar size. */
export const listRows = (rows: readonly DatasetRow[]): DatasetRow[] => rows.filter((row) => row.kind === "market");

/** The symbols of the list the dataset does not hold; every one of the list while nothing is downloaded. */
export const missingIn = (row: DatasetRow): string[] => (row.file === null ? [...row.listed] : missingOf(row));

/** What is fetched: the missing symbols when some are missing and the person did not pick all, else all of the list. */
export function scopeOf(draft: ListDraft, row: DatasetRow): Scope {
  const missing = missingIn(row).length;
  return row.file === null || missing === 0 ? "all" : (draft.scope ?? "missing");
}

export const startOf = (draft: ListDraft, row: DatasetRow, now: string): string => draft.start.trim() || defaultStart(row.interval, now);

export interface FieldErrors {
  start?: string;
  end?: string;
}

const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** What is wrong with the dates before anything is sent, and the date a refused Check named. */
export function fieldErrors(model: ListForm, now: string): FieldErrors {
  const errors: FieldErrors = {};
  const start = model.draft.start.trim();
  const end = model.draft.end.trim();
  const startWrong = start ? startError(start, now) : null;
  if (startWrong) {
    errors.start = startWrong;
  }
  if (end && (!DAY.test(end) || Number.isNaN(Date.parse(end)))) {
    errors.end = "Write the day as YYYY-MM-DD.";
  } else if (end && start && end < start) {
    errors.end = "To is before From.";
  }
  if (model.check.status === "ok") {
    for (const refusal of model.check.plan.refusals) {
      if (refusal.field === "start" || refusal.field === "end") {
        errors[refusal.field] ??= refusal.message;
      }
    }
  }
  return errors;
}

/** `data download --id ID --start DAY [--end DAY] [--missing-only]`: the download the form starts; `check` asks only what it
 * would do (it reads this machine, so it never takes `--on`). */
export function listArgv(draft: ListDraft, row: DatasetRow, now: string, options: { check?: boolean; on?: readonly string[] } = {}): string[] {
  const end = draft.end.trim();
  return [
    "data",
    "download",
    "--id",
    row.id,
    "--start",
    startOf(draft, row, now),
    ...(end ? ["--end", end] : []),
    ...(scopeOf(draft, row) === "missing" ? ["--missing-only"] : []),
    ...(options.check ? ["--check"] : (options.on ?? [])),
  ];
}

/** Start is on once a Check said yes to this form and the placement does not block it. */
export function canStart(model: ListForm, blocked: string | null): boolean {
  return model.check.status === "ok" && model.check.plan.refusals.length === 0 && blocked === null;
}

/** The dataset a `?dataset=` names when the form can download it, else the first one it can. */
export function pickedRow(rows: readonly DatasetRow[], asked: string): DatasetRow | null {
  return rows.find((row) => row.id === asked) ?? rows[0] ?? null;
}

/** The first and the last day the requests of a plan ask for; null when it asks for nothing. */
export function planRange(plan: Pick<DownloadPlan, "requests">): { start: string; end: string } | null {
  const starts = plan.requests.map((request) => request.start).sort();
  const ends = plan.requests.map((request) => request.end).sort();
  const start = starts[0];
  const end = ends.at(-1);
  return start && end ? { start, end } : null;
}

/** The bytes the plan's rows take on disk, from what a row of the dataset's file takes now; null while there is no file to
 * tell it from. */
export function planSize(plan: Pick<DownloadPlan, "rows">, row: Pick<DatasetRow, "size_bytes" | "rows">): number | null {
  return row.size_bytes === null || !row.rows ? null : Math.round((plan.rows * row.size_bytes) / row.rows);
}
