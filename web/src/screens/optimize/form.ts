import type {
  AlphaParam,
  GridMode,
  GridParam,
  OptimizeAlpha,
  OptimizeOptions,
  OptimizeRequest,
  OptimizeView,
  ParamType,
  SplitMode,
} from "../../design/contract/optimize";
import { formatCount, plural } from "../shared/format";
import { MAX_RANGE_VALUES, countOfRow, gridProduct, rangeValues } from "./grid";

// The form that starts an optimization (S-11, /optimize): what the person typed, what is wrong with it, the
// number of combinations it makes, and the request it becomes. Pure functions, so every rule has a test; the
// container only wires them to the API.

export const DEFAULT_MAX_COMBOS = 5000;
export const DEFAULT_MIN_TRADES = 20;
export const MAX_JOBS = 16;

export type ParamField = "fixed" | "list" | "from" | "to" | "step";

export interface ParamDraft {
  name: string;
  type: ParamType;
  /** The alpha's default, as text: shown under the name. */
  defaultText: string;
  mode: GridMode;
  fixed: string;
  list: string;
  from: string;
  to: string;
  step: string;
}

export type DraftField =
  | "start"
  | "end"
  | "profile"
  | "objective"
  | "constraint"
  | "minTrades"
  | "splitMode"
  | "trainShare"
  | "splitDate"
  | "maxCombos"
  | "jobs";

export interface FormDraft {
  alpha: string;
  /** The days to search, as typed; the alpha's whole data at first. */
  start: string;
  end: string;
  profile: string;
  objective: string;
  params: ParamDraft[];
  constraint: string;
  minTrades: string;
  splitMode: SplitMode;
  /** The share of the bars the search uses, 0.7: the rest checks the result. */
  trainShare: string;
  splitDate: string;
  maxCombos: string;
  jobs: string;
}

/** What the server said about the grid the form describes. */
export type PreviewState =
  | { kind: "idle" }
  | { kind: "checking" }
  | { kind: "ok"; combinations: number }
  | { kind: "refused"; message: string; field: "grid" | "constraint" | "other" };

export interface FormModel {
  draft: FormDraft;
  preview: PreviewState;
  starting: boolean;
  /** What the server said when it refused to start, verbatim. */
  failure: string | null;
}

// ------------------------------------------------------------------------------------------------ the draft

function textOf(value: unknown): string {
  return typeof value === "boolean" ? (value ? "true" : "false") : value === null || value === undefined ? "" : String(value);
}

/** The first number of the alpha gets a range around its default; the others stay at their default. */
function paramDraft(param: AlphaParam, searched: boolean): ParamDraft {
  const numeric = param.type === "int" || param.type === "float";
  const base = typeof param.default === "number" ? param.default : 0;
  const factors = param.type === "int" ? [0.6, 2.4, 0.6] : [0.5, 1.5, 0.5];
  const [from, to, step] = factors.map((factor) => {
    const value = base * factor;
    return param.type === "int" ? Math.max(1, Math.round(value)) : Math.round(value * 1000) / 1000;
  });
  const fixed = textOf(param.default);
  return {
    name: param.name,
    type: param.type,
    defaultText: fixed,
    mode: searched && numeric && base > 0 ? "range" : "fixed",
    fixed,
    list: fixed,
    from: String(from ?? ""),
    to: String(to ?? ""),
    step: String(step ?? ""),
  };
}

export function paramsOfAlpha(alpha: OptimizeAlpha): ParamDraft[] {
  let searched = true;
  return alpha.params.map((param) => {
    const draft = paramDraft(param, searched);
    searched = searched && draft.mode !== "range";
    return draft;
  });
}

export function initialDraft(options: OptimizeOptions, alphaName?: string): FormDraft {
  const alpha = options.alphas.find((candidate) => candidate.name === alphaName) ?? options.alphas[0];
  return {
    alpha: alpha?.name ?? "",
    start: alpha?.data.start ?? "",
    end: alpha?.data.end ?? "",
    profile: options.profiles[0] ?? "",
    objective: options.objectives[0]?.key ?? "sharpe_ratio",
    params: alpha ? paramsOfAlpha(alpha) : [],
    constraint: "",
    minTrades: String(DEFAULT_MIN_TRADES),
    splitMode: "fraction",
    trainShare: "0.7",
    splitDate: "2024-02-14",
    maxCombos: String(DEFAULT_MAX_COMBOS),
    jobs: "1",
  };
}

/** The form filled from a request: the settings of an earlier optimization, to start again with changes. */
export function draftFromRequest(request: OptimizeRequest, options: OptimizeOptions): FormDraft {
  const base = initialDraft(options, request.alpha);
  const alpha = options.alphas.find((candidate) => candidate.name === request.alpha);
  const rows = new Map(request.grid.map((row) => [row.param, row]));
  const params = base.params.map((draft): ParamDraft => {
    const row = rows.get(draft.name);
    if (!row) {
      return { ...draft, mode: "fixed" };
    }
    const [first, second, third] = row.values;
    return {
      ...draft,
      mode: row.mode,
      fixed: row.mode === "fixed" ? textOf(first) : draft.fixed,
      list: row.mode === "list" ? row.values.map(textOf).join(", ") : draft.list,
      from: row.mode === "range" ? textOf(first) : draft.from,
      to: row.mode === "range" ? textOf(second) : draft.to,
      step: row.mode === "range" ? textOf(third) : draft.step,
    };
  });
  return {
    ...base,
    alpha: alpha?.name ?? base.alpha,
    start: request.alpha === alpha?.name ? request.start : base.start,
    end: request.alpha === alpha?.name ? request.end : base.end,
    profile: options.profiles.includes(request.profile) ? request.profile : base.profile,
    objective: request.objective,
    params,
    constraint: request.constraint ?? "",
    minTrades: String(request.min_trades),
    splitMode: request.split.mode,
    trainShare: request.split.mode === "fraction" ? textOf(request.split.value) : base.trainShare,
    splitDate: request.split.mode === "date" ? textOf(request.split.value) : base.splitDate,
    maxCombos: String(request.max_combos),
    jobs: String(request.jobs),
  };
}

/** The request of an optimization that already ran (`runs show`): what "Start again" fills the form with. */
export function requestOfView(view: OptimizeView): OptimizeRequest {
  return {
    alpha: view.alpha,
    start: view.start,
    end: view.end,
    profile: view.profile,
    objective: view.objective,
    grid: view.grid,
    constraint: view.constraint,
    min_trades: view.min_trades,
    split: view.split,
    max_combos: DEFAULT_MAX_COMBOS,
    jobs: 1,
  };
}

// ------------------------------------------------------------------------------------------------ checking

type Parsed = { value: unknown } | { error: string };

const EXAMPLE: Record<ParamType, string> = { int: "20", float: "0.15", bool: "true", str: "fast" };

function parseValue(text: string, type: ParamType): Parsed {
  const trimmed = text.trim();
  if (type === "int") {
    return /^-?\d+$/.test(trimmed) ? { value: Number(trimmed) } : { error: `"${trimmed}" is not a whole number. Enter one, for example ${EXAMPLE.int}.` };
  }
  if (type === "float") {
    return trimmed !== "" && Number.isFinite(Number(trimmed))
      ? { value: Number(trimmed) }
      : { error: `"${trimmed}" is not a number. Enter one, for example ${EXAMPLE.float}.` };
  }
  if (type === "bool") {
    const lower = trimmed.toLowerCase();
    return lower === "true" || lower === "false" ? { value: lower === "true" } : { error: `"${trimmed}" is not true or false. Enter true or false.` };
  }
  return trimmed === "" ? { error: "Enter a value." } : { value: trimmed };
}

export interface ParamValues {
  values: unknown[];
  problems: Partial<Record<ParamField, string>>;
}

/** The values one parameter searches, and what is wrong with the fields it uses. */
export function valuesOfParam(param: ParamDraft): ParamValues {
  const problems: Partial<Record<ParamField, string>> = {};
  if (param.mode === "fixed") {
    const parsed = parseValue(param.fixed, param.type);
    if ("error" in parsed) {
      return { values: [], problems: { fixed: parsed.error } };
    }
    return { values: [parsed.value], problems };
  }
  if (param.mode === "list") {
    const items = param.list.split(",").map((item) => item.trim()).filter((item) => item !== "");
    if (items.length === 0) {
      return { values: [], problems: { list: "Enter at least one value, separated by commas, for example 8, 10, 12." } };
    }
    const values: unknown[] = [];
    for (const item of items) {
      const parsed = parseValue(item, param.type);
      if ("error" in parsed) {
        return { values: [], problems: { list: parsed.error } };
      }
      values.push(parsed.value);
    }
    return { values, problems };
  }
  const from = parseValue(param.from, param.type);
  const to = parseValue(param.to, param.type);
  const step = parseValue(param.step, param.type);
  if ("error" in from) {
    problems.from = from.error;
  }
  if ("error" in to) {
    problems.to = to.error;
  }
  if ("error" in step) {
    problems.step = step.error;
  }
  if ("value" in from && "value" in to && "value" in step) {
    const [a, b, c] = [Number(from.value), Number(to.value), Number(step.value)];
    if (!(c > 0)) {
      problems.step = "The step must be more than 0.";
    } else if (b < a) {
      problems.to = "To must not be less than From.";
    } else if ((b - a) / c + 1 > MAX_RANGE_VALUES) {
      problems.step = `This range has more than ${formatCount(MAX_RANGE_VALUES)} values. Raise the step.`;
    } else {
      return { values: rangeValues(a, b, c), problems };
    }
  }
  return { values: [], problems };
}

/** The rows of the grid as the request sends them; a row with a problem is left out. */
export function gridOf(draft: FormDraft): GridParam[] {
  return draft.params.flatMap((param): GridParam[] => {
    const { values, problems } = valuesOfParam(param);
    if (Object.keys(problems).length > 0) {
      return [];
    }
    if (param.mode === "range") {
      return [{ param: param.name, mode: "range", values: [Number(param.from), Number(param.to), Number(param.step)] }];
    }
    return [{ param: param.name, mode: param.mode, values }];
  });
}

function isDay(typed: string): boolean {
  const text = typed.trim();
  const time = Date.parse(`${text}T00:00:00Z`);
  return /^\d{4}-\d{2}-\d{2}$/.test(text) && !Number.isNaN(time) && new Date(time).toISOString().startsWith(text);
}

/** "Data: binance_spot_1d and binance_perp_1d, 42 symbols" */
export function dataText(data: OptimizeAlpha["data"]): string {
  return `Data: ${data.datasets.join(" and ")}, ${plural(data.symbols, "symbol")}`;
}

/** What is wrong with each field, keyed `<param>.<field>` for a parameter and by its name for the rest. */
export function problemsOf(draft: FormDraft): Record<string, string> {
  const problems: Record<string, string> = {};
  for (const param of draft.params) {
    for (const [field, message] of Object.entries(valuesOfParam(param).problems)) {
      problems[`${param.name}.${field}`] = message;
    }
  }
  if (!/^\d+$/.test(draft.minTrades.trim())) {
    problems.minTrades = "Enter a whole number, 0 or more.";
  }
  if (!/^\d+$/.test(draft.maxCombos.trim()) || Number(draft.maxCombos) < 1) {
    problems.maxCombos = "Enter a whole number, 1 or more.";
  }
  const jobs = Number(draft.jobs.trim());
  if (!/^\d+$/.test(draft.jobs.trim()) || jobs < 1 || jobs > MAX_JOBS) {
    problems.jobs = `Enter a whole number from 1 to ${MAX_JOBS}.`;
  }
  if (draft.splitMode === "fraction") {
    const share = Number(draft.trainShare.trim());
    if (draft.trainShare.trim() === "" || !Number.isFinite(share) || share < 0.1 || share > 0.9) {
      problems.trainShare = "Enter a share from 0.1 to 0.9, for example 0.7: the search uses 70 % of the bars.";
    }
  }
  for (const field of ["start", "end"] as const) {
    if (!isDay(draft[field])) {
      problems[field] = "Enter a date as YYYY-MM-DD.";
    }
  }
  if (!problems.start && !problems.end && draft.end.trim() <= draft.start.trim()) {
    problems.end = "Period to must be after Period from.";
  }
  if (draft.splitMode === "date") {
    if (!isDay(draft.splitDate)) {
      problems.splitDate = "Enter a date as YYYY-MM-DD, for example 2024-02-14.";
    }
  }
  return problems;
}

/** The number of combinations before the constraint: the product of the values of each parameter. */
export function localCount(draft: FormDraft): number | null {
  if (draft.params.length === 0) {
    return null;
  }
  const grid = gridOf(draft);
  return grid.length === draft.params.length ? gridProduct(grid) : null;
}

/** The request the form sends, or null while a field has a problem. */
export function requestOf(draft: FormDraft): OptimizeRequest | null {
  if (Object.keys(problemsOf(draft)).length > 0) {
    return null;
  }
  const constraint = draft.constraint.trim();
  return {
    alpha: draft.alpha,
    start: draft.start.trim(),
    end: draft.end.trim(),
    profile: draft.profile,
    objective: draft.objective,
    grid: gridOf(draft),
    constraint: constraint === "" ? null : constraint,
    min_trades: Number(draft.minTrades),
    split:
      draft.splitMode === "off"
        ? { mode: "off", value: null }
        : draft.splitMode === "date"
          ? { mode: "date", value: draft.splitDate.trim() }
          : { mode: "fraction", value: Number(draft.trainShare) },
    max_combos: Number(draft.maxCombos),
    jobs: Number(draft.jobs),
  };
}

/** Which ranges to narrow when the grid is too big: the parameters with the most values first. */
export function narrowHint(draft: FormDraft): string | null {
  const counts = gridOf(draft)
    .map((row) => ({ name: row.param, count: countOfRow(row) }))
    .filter((entry) => entry.count > 1)
    .sort((a, b) => b.count - a.count);
  const first = counts[0];
  if (!first) {
    return null;
  }
  const list = counts.map((entry) => `${entry.name} has ${plural(entry.count, "value")}`).join(", ");
  return `${list}. Narrow ${first.name} first.`;
}

// ------------------------------------------------------------------------------------------------ Start

export interface StartState {
  enabled: boolean;
  /** Why Start is off, in words that say what to do; null when it is on. */
  reason: string | null;
}

export function startState(model: FormModel): StartState {
  const problems = Object.keys(problemsOf(model.draft)).length;
  if (model.starting) {
    return { enabled: false, reason: "Starting the optimization..." };
  }
  if (problems > 0) {
    return { enabled: false, reason: `Fix ${plural(problems, "field")} marked above to start.` };
  }
  if (model.preview.kind === "refused") {
    return { enabled: false, reason: "The grid is refused. Change it as the message above says." };
  }
  if (model.preview.kind !== "ok") {
    return { enabled: false, reason: "Counting the combinations..." };
  }
  return { enabled: true, reason: null };
}

// ------------------------------------------------------------------------------------------------ the model

export function initialModel(draft: FormDraft): FormModel {
  return { draft, preview: { kind: "idle" }, starting: false, failure: null };
}

export type FormAction =
  | { type: "alpha"; alpha: OptimizeAlpha }
  | { type: "field"; field: DraftField; value: string }
  | { type: "param"; name: string; field: ParamField; value: string }
  | { type: "mode"; name: string; mode: GridMode }
  | { type: "checking" }
  | { type: "previewed"; combinations: number }
  | { type: "refused"; message: string; field: "grid" | "constraint" | "other" }
  | { type: "starting" }
  | { type: "startFailed"; message: string };

function edited(model: FormModel, draft: FormDraft): FormModel {
  // A new setting makes the last count stale: it is asked for again.
  return { ...model, draft, preview: { kind: "idle" }, failure: null };
}

export function formReducer(model: FormModel, action: FormAction): FormModel {
  const { draft } = model;
  switch (action.type) {
    case "alpha":
      return edited(model, {
        ...draft,
        alpha: action.alpha.name,
        start: action.alpha.data.start,
        end: action.alpha.data.end,
        params: paramsOfAlpha(action.alpha),
        constraint: "",
      });
    case "field":
      return edited(model, { ...draft, [action.field]: action.field === "splitMode" ? (action.value as SplitMode) : action.value });
    case "param":
      return edited(model, {
        ...draft,
        params: draft.params.map((param) => (param.name === action.name ? { ...param, [action.field]: action.value } : param)),
      });
    case "mode":
      return edited(model, {
        ...draft,
        params: draft.params.map((param) => (param.name === action.name ? { ...param, mode: action.mode } : param)),
      });
    case "checking":
      return { ...model, preview: { kind: "checking" } };
    case "previewed":
      return { ...model, preview: { kind: "ok", combinations: action.combinations } };
    case "refused":
      return { ...model, preview: { kind: "refused", message: action.message, field: action.field } };
    case "starting":
      return { ...model, starting: true, failure: null };
    case "startFailed":
      return { ...model, starting: false, failure: action.message };
  }
}

/** The line under the parameters: how many combinations the grid makes, in words. */
export function countText(model: FormModel): string {
  const { preview } = model;
  if (preview.kind === "ok") {
    return plural(preview.combinations, "combination");
  }
  if (preview.kind === "refused") {
    return "Refused";
  }
  const local = localCount(model.draft);
  if (preview.kind === "checking" || local === null) {
    return "Counting combinations...";
  }
  return `Up to ${plural(local, "combination")}`;
}
