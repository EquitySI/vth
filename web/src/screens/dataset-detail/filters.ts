import type { ColumnInfo, DataFilter, FilterOp } from "../../design/contract/datasets";
import { takesNoValue, type Filter } from "./address";

// The filter builder of the Table view (Spec 16 section 18.13): the operators of Spec 27 section 5 for each
// kind of column, what a filter says as a chip, and how a new one joins those that are on. The period of the
// bars is not a filter: it is `--from` and `--to`.

export type ColumnKind = "time" | "number" | "text";

export function kindOf(column: ColumnInfo): ColumnKind {
  if (column.dtype.startsWith("Date") || column.dtype.startsWith("TIMESTAMP")) {
    return "time";
  }
  return /^(Float|Int|UInt|Decimal|DOUBLE|BIGINT)/.test(column.dtype) ? "number" : "text";
}

export const OP_WORDS: Record<FilterOp, string> = {
  eq: "equal to",
  ne: "not equal to",
  gt: "above",
  ge: "at least",
  lt: "below",
  le: "at most",
  in: "is one of",
  not_in: "is not one of",
  between: "between",
  contains: "contains",
  starts_with: "starts with",
  is_null: "is empty",
  not_null: "is not empty",
};

const ORDERED: readonly FilterOp[] = ["gt", "ge", "lt", "le", "between", "eq", "ne", "in", "not_in", "is_null", "not_null"];

export const OPS_OF: Record<ColumnKind, readonly FilterOp[]> = {
  number: ORDERED,
  time: ORDERED,
  text: ["eq", "ne", "in", "not_in", "contains", "starts_with", "is_null", "not_null"],
};

/** The columns a filter can name: every one but the bar's time, which the period narrows. */
export function filterColumns(columns: readonly ColumnInfo[]): ColumnInfo[] {
  return columns.filter((column) => column.name !== "datetime");
}

export interface FilterDraft {
  column: string;
  op: FilterOp;
  value: string;
  /** The person pressed Add: what is wrong is said now. */
  attempted: boolean;
}

export function draftFor(columns: readonly ColumnInfo[], column: string): FilterDraft {
  const choices = filterColumns(columns);
  const found = choices.find((item) => item.name === column) ?? choices.find((item) => item.name === "close") ?? choices[0];
  const kind = found ? kindOf(found) : "text";
  return { column: found?.name ?? "", op: OPS_OF[kind][0] ?? "eq", value: "", attempted: false };
}

const DAY = /^\d{4}-\d{2}-\d{2}$/;

const parts = (value: string): string[] =>
  value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);

export function draftError(columns: readonly ColumnInfo[], draft: FilterDraft): string | null {
  const column = columns.find((item) => item.name === draft.column);
  if (!column) {
    return "Pick a column.";
  }
  if (takesNoValue(draft.op)) {
    return null;
  }
  const kind = kindOf(column);
  const values = draft.op === "in" || draft.op === "not_in" || draft.op === "between" ? parts(draft.value) : [draft.value.trim()].filter(Boolean);
  if (values.length === 0) {
    return "Give a value.";
  }
  if (draft.op === "between" && values.length !== 2) {
    return "Give two values with a comma between them.";
  }
  if (kind === "time" && values.some((value) => !DAY.test(value) || Number.isNaN(Date.parse(`${value}T00:00:00Z`)))) {
    return "Write the day as 2024-03-01.";
  }
  if (kind === "number" && values.some((value) => !Number.isFinite(Number(value)))) {
    return "Write a number, such as 40000.";
  }
  return null;
}

/** The filters with the draft added: a value joins the list of an `is one of`, the same condition on the
 * same column is replaced. */
export function addFilter(filters: readonly Filter[], draft: FilterDraft): Filter[] {
  const listed = draft.op === "in" || draft.op === "not_in" || draft.op === "between";
  let value = takesNoValue(draft.op) ? "" : listed ? parts(draft.value).join(",") : draft.value.trim();
  const same = filters.findIndex((filter) => filter.column === draft.column && filter.op === draft.op);
  const old = filters[same];
  if (old && (draft.op === "in" || draft.op === "not_in")) {
    value = [...new Set([...parts(old.value), ...parts(value)])].join(",");
  }
  const next: Filter = { column: draft.column, op: draft.op, value };
  return old ? filters.map((filter, at) => (at === same ? next : filter)) : [...filters, next];
}

/** The entry of `--filters`: a list for `is one of` and `between`, null where there is no value. */
export function requestFilter(filter: Filter): DataFilter {
  const listed = filter.op === "in" || filter.op === "not_in" || filter.op === "between";
  return { column: filter.column, op: filter.op, value: takesNoValue(filter.op) ? null : listed ? parts(filter.value) : filter.value };
}

const figure = (value: string): string =>
  value !== "" && Number.isFinite(Number(value)) ? new Intl.NumberFormat("en-US", { maximumFractionDigits: 6 }).format(Number(value)) : value;

export function chipText(filter: Filter): string {
  const words = OP_WORDS[filter.op];
  if (takesNoValue(filter.op)) {
    return `${filter.column} ${words}`;
  }
  const values = parts(filter.value).map(figure);
  const value = filter.op === "between" ? values.join(" and ") : filter.op === "in" || filter.op === "not_in" ? values.join(", ") : figure(filter.value);
  return `${filter.column} ${words} ${value}`;
}
