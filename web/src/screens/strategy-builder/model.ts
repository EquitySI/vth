import type { LibraryRow } from "../../design/contract/alphas";
import type { ErrorView } from "../../design/contract/common";
import type {
  BuilderChoices,
  BuilderStep,
  Params,
  StrategyFit,
  StrategyFitRequest,
  StrategyJob,
  StrategyJobEvent,
  WalkMode,
  WeightMethod,
} from "../../design/contract/strategies";
import type { StepLineItem } from "../../design/primitives";
import { plural } from "../shared/format";
import { isBare, type BuilderPlace } from "./address";
import type { Product } from "./returns";

// What the person chose in the builder (Spec 16 section 18.37), the jobs it started and what they answered.
// Everything here is pure: the request that is sent, which steps are open, and what is out of date.

export const MAX_CANDIDATES = 40;
export const PAGE = 50;

export type FillAt = "NEXT_OPEN" | "NEXT_CLOSE";
export type JobStep = "correlation" | "fit";
export type SortKey = "name" | "total_return" | "sharpe_ratio" | "max_drawdown" | "win_rate";

export interface Filters {
  query: string;
  /** A dataset the alpha has run on; "" for any. */
  runOn: string;
  /** The lowest Sharpe shown; "" for any. */
  sharpe: string;
  /** The deepest drawdown shown, in percent; "" for any. */
  drawdown: string;
  tag: string;
  ticked: boolean;
}

export const NO_FILTERS: Filters = { query: "", runOn: "", sharpe: "", drawdown: "", tag: "", ticked: false };

/** The fields of the Combine step and the threshold of the Correlation step, as typed. */
export interface Settings {
  threshold: string;
  method: WeightMethod;
  cap: string;
  floor: string;
  max_change: string;
  mode: WalkMode;
  window_days: string;
  step_days: string;
  embargo_days: string;
  holdout_months: string;
  initial_cash: string;
  fill_at: FillAt;
  slippage_bps: string;
  max_gross_leverage: string;
}

/** The defaults of Spec 40 section 12, as the fields show them. None has been validated on data. */
export const DEFAULTS: Settings = {
  threshold: "0.7",
  method: "equal",
  cap: "0.20",
  floor: "0.01",
  max_change: "0.10",
  mode: "rolling",
  window_days: "252",
  step_days: "63",
  embargo_days: "0",
  holdout_months: "6",
  // GAP: Spec 40 section 12 gives no default for the backtest and risk settings; these are those of its
  // example request (section 11.2), which Spec 10 section 3 and Spec 09 section 2 define.
  initial_cash: "10000",
  fill_at: "NEXT_OPEN",
  slippage_bps: "5",
  max_gross_leverage: "1.0",
};

export interface Problem {
  field: string;
  message: string;
  /** The candidate a `candidates[i]` problem names. */
  alpha?: string | undefined;
}

export interface BuilderModel {
  step: BuilderStep;
  /** A strategy (fit, save, run) or a Returns view (research only). */
  product: Product;
  /** The one symbol the candidates of a Returns view trade. */
  target: string;
  dataset: string;
  profile: string;
  /** In the order they were ticked. */
  candidates: string[];
  /** Parameters other than the alpha's defaults, from a loaded fit. */
  params: Record<string, Params>;
  filters: Filters;
  sort: { key: SortKey; asc: boolean };
  shown: number;
  matrix: "recent" | "full";
  settings: Settings;
  /** The newest answer of the correlation check; a whole fit holds one too. */
  correlation: StrategyFit | null;
  fit: StrategyFit | null;
  /** The fit run the address names, loaded or not. */
  fitRun: string | null;
  /** Why the fit run of the address did not load. */
  fitError: ErrorView | null;
  /** A request that was sent and has no job yet. */
  sending: { kind: JobStep; names: string[] } | null;
  job: StrategyJob | null;
  /** A job that ended in an error. */
  failed: { kind: JobStep; error: ErrorView } | null;
  /** Of the last refused request. */
  refused: { kind: JobStep; error: ErrorView; problems: Problem[] } | null;
}

export function initialModel(choices: BuilderChoices, place: BuilderPlace, kept: BuilderModel | null = null): BuilderModel {
  const base: BuilderModel =
    kept && !isBare(place)
      ? // A request that had no job yet when the view closed is gone; a job is picked up again.
        { ...kept, sending: null, refused: null }
      : {
          step: "candidates",
          product: "strategy",
          target: "",
          dataset: choices.datasets[0]?.id ?? "",
          profile: choices.profiles[0]?.id ?? "",
          candidates: [],
          params: {},
          filters: NO_FILTERS,
          sort: { key: "sharpe_ratio", asc: false },
          shown: PAGE,
          matrix: "recent",
          settings: DEFAULTS,
          correlation: null,
          fit: null,
          fitRun: null,
          fitError: null,
          sending: null,
          job: null,
          failed: null,
          refused: null,
        };
  const fitRun = place.fit ?? base.fitRun;
  return {
    ...base,
    step: place.step ?? base.step,
    product: place.mode ?? (isBare(place) ? base.product : "strategy"),
    target: place.target ?? base.target,
    dataset: place.dataset ?? base.dataset,
    profile: place.profile ?? base.profile,
    candidates: place.candidates.length > 0 ? place.candidates.slice(0, MAX_CANDIDATES) : base.candidates,
    fitRun,
    fit: base.fit?.run === fitRun ? base.fit : null,
    fitError: null,
  };
}

export const placeOfModel = (model: BuilderModel): BuilderPlace => ({
  step: model.step,
  dataset: model.dataset || null,
  profile: model.profile || null,
  candidates: model.candidates,
  fit: model.fitRun,
  mode: model.product === "returns" ? "returns" : null,
  target: model.target.trim() || null,
});

// ------------------------------------------------------------------------------------------------ the actions

export type BuilderAction =
  | { type: "step"; step: BuilderStep }
  | { type: "product"; product: Product }
  | { type: "target"; target: string }
  | { type: "dataset"; id: string }
  | { type: "profile"; id: string }
  | { type: "toggle"; alpha: string }
  | { type: "tick"; alphas: readonly string[] }
  | { type: "untick-all" }
  | { type: "filter"; patch: Partial<Filters> }
  | { type: "sort"; key: string }
  | { type: "more" }
  | { type: "matrix"; which: "recent" | "full" }
  | { type: "setting"; patch: Partial<Settings> }
  | { type: "send"; kind: JobStep; names: string[] }
  | { type: "started"; job: StrategyJob }
  | { type: "refused"; error: ErrorView }
  | { type: "event"; event: StrategyJobEvent }
  | { type: "loaded"; fit: StrategyFit; place?: BuilderPlace | undefined }
  | { type: "missing"; error: ErrorView };

/** Whether a job runs or is on its way: the form is read-only. */
export const busy = (model: BuilderModel) => model.job !== null || model.sending !== null;

/** The problems of a refused request that a change to these fields answers. */
function answered(model: BuilderModel, ...fields: string[]): BuilderModel["refused"] {
  if (!model.refused) {
    return null;
  }
  const problems = model.refused.problems.filter((problem) => !fields.some((field) => problem.field === field || problem.field.startsWith(`${field}[`)));
  return problems.length === model.refused.problems.length ? model.refused : problems.length === 0 ? null : { ...model.refused, problems };
}

const withCandidates = (model: BuilderModel, candidates: string[]): BuilderModel => ({
  ...model,
  candidates,
  refused: answered(model, "candidates"),
  failed: null,
});

const FIELD_OF: Record<keyof Settings, string> = {
  threshold: "correlation.threshold",
  method: "weights.method",
  cap: "weights.cap",
  floor: "weights.floor",
  max_change: "weights.max_change",
  mode: "walk_forward.mode",
  window_days: "walk_forward.window_days",
  step_days: "walk_forward.step_days",
  embargo_days: "walk_forward.embargo_days",
  holdout_months: "holdout_months",
  initial_cash: "backtest.initial_cash",
  fill_at: "backtest.fill_at",
  slippage_bps: "backtest.slippage_bps",
  max_gross_leverage: "risk.max_gross_leverage",
};

export const fieldOf = (setting: keyof Settings) => FIELD_OF[setting];

export function builderReducer(model: BuilderModel, action: BuilderAction): BuilderModel {
  switch (action.type) {
    case "step":
      return { ...model, step: action.step };
    case "product":
      // A Returns view is made on the Candidates step: the other steps belong to a strategy.
      return busy(model) ? model : { ...model, product: action.product, step: action.product === "returns" ? "candidates" : model.step };
    case "target":
      return { ...model, target: action.target.toUpperCase() };
    case "dataset":
      return busy(model) ? model : { ...model, dataset: action.id, refused: answered(model, "dataset", "walk_forward.window_days"), failed: null };
    case "profile":
      return busy(model) ? model : { ...model, profile: action.id, refused: answered(model, "profile"), failed: null };
    case "toggle": {
      if (busy(model)) {
        return model;
      }
      if (model.candidates.includes(action.alpha)) {
        return withCandidates(model, model.candidates.filter((name) => name !== action.alpha));
      }
      return model.candidates.length >= MAX_CANDIDATES ? model : withCandidates(model, [...model.candidates, action.alpha]);
    }
    case "tick": {
      if (busy(model)) {
        return model;
      }
      const added = action.alphas.filter((name) => !model.candidates.includes(name));
      return withCandidates(model, [...model.candidates, ...added].slice(0, MAX_CANDIDATES));
    }
    case "untick-all":
      return busy(model) ? model : withCandidates(model, []);
    case "filter":
      return { ...model, filters: { ...model.filters, ...action.patch }, shown: PAGE };
    case "sort": {
      const key = action.key as SortKey;
      return { ...model, sort: { key, asc: model.sort.key === key ? !model.sort.asc : key === "name" } };
    }
    case "more":
      return { ...model, shown: model.shown + PAGE };
    case "matrix":
      return { ...model, matrix: action.which };
    case "setting": {
      if (busy(model)) {
        return model;
      }
      const fields = (Object.keys(action.patch) as (keyof Settings)[]).map(fieldOf);
      return { ...model, settings: { ...model.settings, ...action.patch }, refused: answered(model, ...fields), failed: null };
    }
    case "send":
      return { ...model, sending: { kind: action.kind, names: action.names }, failed: null, refused: null };
    case "started":
      return { ...model, sending: null, job: action.job };
    case "refused": {
      const kind = model.sending?.kind ?? "fit";
      const names = model.sending?.names ?? model.candidates;
      const problems = action.error.problems.map((problem) => {
        const at = /^candidates\[(\d+)\]/.exec(problem.field);
        return { ...problem, alpha: at ? names[Number(at[1])] : undefined };
      });
      return { ...model, sending: null, refused: { kind, error: action.error, problems } };
    }
    case "event": {
      const { event } = action;
      if (event.job.id !== model.job?.id) {
        return model;
      }
      if (event.type === "progress") {
        return { ...model, job: event.job };
      }
      const kind: JobStep = model.job.kind === "correlation" ? "correlation" : "fit";
      if (event.type === "failed") {
        return { ...model, job: null, failed: { kind, error: event.error } };
      }
      if (event.type === "cancelled" || event.result.kind === "holdout") {
        return { ...model, job: null };
      }
      const result = event.result.fit;
      return result.until === "correlation"
        ? { ...model, job: null, correlation: result }
        : { ...model, job: null, correlation: result, fit: result, fitRun: result.run, fitError: null, step: "results" };
    }
    case "loaded": {
      const { fit, place } = action;
      const request = fit.request;
      // What the address names was chosen after the fit and stays, so the results say they are out of date.
      return {
        ...model,
        dataset: place?.dataset ?? request.dataset,
        profile: place?.profile ?? request.profile,
        candidates: place && place.candidates.length > 0 ? place.candidates : request.candidates.map((candidate) => candidate.alpha),
        params: Object.fromEntries(request.candidates.map((candidate) => [candidate.alpha, candidate.params])),
        settings: settingsOf(request),
        correlation: fit,
        fit,
        fitRun: fit.run,
        fitError: null,
      };
    }
    case "missing":
      return { ...model, fitError: action.error };
  }
}

// ----------------------------------------------------------------------------------------------- the request

const fraction = (value: number) => (Number.isInteger(value * 100) ? value.toFixed(2) : String(value));

export function settingsOf(request: StrategyFitRequest): Settings {
  const { correlation, weights, walk_forward, backtest, risk } = request;
  const text = (value: unknown, otherwise: string) => (typeof value === "number" ? String(value) : otherwise);
  return {
    threshold: String(correlation.threshold),
    method: weights.method,
    cap: fraction(weights.cap),
    floor: fraction(weights.floor),
    max_change: fraction(weights.max_change),
    mode: walk_forward.mode,
    window_days: String(walk_forward.window_days),
    step_days: String(walk_forward.step_days),
    embargo_days: String(walk_forward.embargo_days),
    holdout_months: String(request.holdout_months),
    initial_cash: text(backtest.initial_cash, DEFAULTS.initial_cash),
    fill_at: backtest.fill_at === "NEXT_CLOSE" ? "NEXT_CLOSE" : "NEXT_OPEN",
    slippage_bps: text(backtest.slippage_bps, DEFAULTS.slippage_bps),
    max_gross_leverage: typeof risk.max_gross_leverage === "number" ? risk.max_gross_leverage.toFixed(1) : DEFAULTS.max_gross_leverage,
  };
}

const WHOLE: readonly (keyof Settings)[] = ["window_days", "step_days", "embargo_days", "holdout_months"];

/** The request the form describes, and the fields that hold no number (which are not sent). */
export function requestOf(model: BuilderModel, datasets: BuilderChoices["datasets"]): { request: StrategyFitRequest; problems: Problem[] } {
  const problems: Problem[] = [];
  const { settings } = model;
  const number = (key: keyof Settings) => {
    const typed = settings[key].trim();
    const value = typed === "" ? Number.NaN : Number(typed);
    const field = fieldOf(key);
    if (!Number.isFinite(value)) {
      problems.push({ field, message: `${field}: type a number.` });
    } else if (WHOLE.includes(key) && !Number.isInteger(value)) {
      problems.push({ field, message: `${field}: type a whole number.` });
    }
    return value;
  };
  const dataset = datasets.find((entry) => entry.id === model.dataset);
  const request: StrategyFitRequest = {
    dataset: model.dataset,
    profile: model.profile,
    start: dataset?.start ?? null,
    end: dataset?.end ?? null,
    candidates: model.candidates.map((alpha) => ({ alpha, params: model.params[alpha] ?? {} })),
    // window_days, min_days, unstable_gap and warn are not on the screen: the defaults of Spec 40 section 12.
    correlation: { threshold: number("threshold"), window_days: 252, min_days: 120, unstable_gap: 0.2 },
    weights: { method: settings.method, cap: number("cap"), floor: number("floor"), max_change: number("max_change") },
    walk_forward: { mode: settings.mode, window_days: number("window_days"), step_days: number("step_days"), embargo_days: number("embargo_days") },
    holdout_months: number("holdout_months"),
    warn: { oos_ratio: 0.5, min_years: 2.0, unstable_share: 0.5, risk_share: 0.5 },
    backtest: { initial_cash: number("initial_cash"), fill_at: settings.fill_at, slippage_bps: number("slippage_bps") },
    risk: { max_gross_leverage: number("max_gross_leverage") },
  };
  return { request, problems };
}

// -------------------------------------------------------------------------------------------- what is stale

const sameNames = (a: readonly string[], b: readonly string[]) => a.length === b.length && a.every((name) => b.includes(name));

/** What changed since the correlation check, in words; empty when it still holds. */
export function correlationChanges(model: BuilderModel): string[] {
  const checked = model.correlation?.request;
  if (!checked) {
    return [];
  }
  return [
    checked.dataset === model.dataset ? "" : "the dataset",
    checked.profile === model.profile ? "" : "the profile",
    sameNames(checked.candidates.map((candidate) => candidate.alpha), model.candidates) ? "" : "the candidates",
    checked.correlation.threshold === Number(model.settings.threshold) ? "" : "the threshold",
  ].filter(Boolean);
}

/** What changed since the fit, in words; empty when the form still describes it. */
export function fitChanges(model: BuilderModel): string[] {
  const fitted = model.fit?.request;
  if (!fitted) {
    return [];
  }
  const was = settingsOf(fitted);
  const moved = (keys: readonly (keyof Settings)[]) => keys.some((key) => (key === "method" || key === "mode" || key === "fill_at" ? was[key] !== model.settings[key] : Number(was[key]) !== Number(model.settings[key])));
  return [
    fitted.dataset === model.dataset ? "" : "the dataset",
    fitted.profile === model.profile ? "" : "the profile",
    sameNames(fitted.candidates.map((candidate) => candidate.alpha), model.candidates) ? "" : "the candidates",
    moved(["threshold"]) ? "the threshold" : "",
    moved(["method", "cap", "floor", "max_change"]) ? "the weights" : "",
    moved(["mode", "window_days", "step_days", "embargo_days", "holdout_months"]) ? "the walk-forward or holdout" : "",
    moved(["initial_cash", "fill_at", "slippage_bps", "max_gross_leverage"]) ? "the backtest or risk settings" : "",
  ].filter(Boolean);
}

/** "the candidates and the threshold" */
export const listed = (words: readonly string[]) => (words.length > 1 ? `${words.slice(0, -1).join(", ")} and ${words.at(-1)}` : (words[0] ?? ""));

/** The candidates the correlation check keeps that are still ticked; the one alpha of a strategy of one. */
export function keptMembers(model: BuilderModel): string[] | null {
  if (model.candidates.length === 1) {
    return model.candidates;
  }
  const checked = model.correlation?.candidates;
  return checked ? checked.filter((candidate) => candidate.next === "member" && model.candidates.includes(candidate.alpha)).map((candidate) => candidate.alpha) : null;
}

// -------------------------------------------------------------------------------------------------- the steps

export function stepItems(model: BuilderModel): StepLineItem[] {
  const count = model.candidates.length;
  const single = count === 1;
  const running = model.job?.kind === "correlation" ? "correlation" : model.job ? "fit" : model.sending?.kind;
  const candidates: StepLineItem = {
    id: "candidates",
    label: "Candidates",
    note: count === 0 ? "None ticked" : `${count} ticked`,
    state: count === 0 ? "todo" : "done",
  };
  if (model.product === "returns") {
    // A Returns view stops at the candidates: it has no weights, no fit and nothing to save.
    const locked = (id: BuilderStep, label: string): StepLineItem => ({ id, label, note: "A strategy's step", state: "locked" });
    return [candidates, locked("correlation", "Correlation"), locked("combine", "Combine"), locked("results", "Results")];
  }
  let correlation: StepLineItem;
  if (single) {
    correlation = { id: "correlation", label: "Correlation", note: "Skipped: one alpha", state: "skipped" };
  } else if (running === "correlation") {
    correlation = { id: "correlation", label: "Correlation", note: "Running", state: "todo" };
  } else if (model.correlation) {
    const stale = correlationChanges(model).length > 0;
    correlation = { id: "correlation", label: "Correlation", note: stale ? "Out of date" : "Checked", state: stale ? "stale" : "done" };
  } else {
    correlation = { id: "correlation", label: "Correlation", note: count === 0 ? "Needs ticks" : "Not checked", state: count === 0 ? "locked" : "todo" };
  }
  const open = single || (count > 1 && model.correlation !== null);
  const combine: StepLineItem = {
    id: "combine",
    label: "Combine",
    note: running === "fit" ? "Fitting" : open ? (model.fit ? "Set" : "Ready") : "Needs correlation",
    state: running === "fit" ? "todo" : open ? (model.fit ? "done" : "todo") : "locked",
  };
  const stale = fitChanges(model).length > 0;
  const results: StepLineItem = model.fit
    ? { id: "results", label: "Results", note: stale ? "Out of date" : "Fitted", state: stale ? "stale" : "done" }
    : { id: "results", label: "Results", note: model.fitRun ? "Loading" : "Needs a fit", state: model.fitRun ? "todo" : "locked" };
  return [candidates, correlation, combine, results];
}

// ------------------------------------------------------------------------------------------------ the library

const metric = (row: LibraryRow, key: string): number | null => (row.error ? null : (row.metrics?.[key] ?? null));

export function filtered(library: readonly LibraryRow[], model: Pick<BuilderModel, "filters" | "candidates">): LibraryRow[] {
  const { filters } = model;
  const words = filters.query.trim().toLowerCase();
  return library.filter((row) => {
    const sharpe = metric(row, "sharpe_ratio");
    const drawdown = metric(row, "max_drawdown");
    return (
      (words === "" || `${row.name} ${row.description} ${row.tags.join(" ")}`.toLowerCase().includes(words)) &&
      (filters.runOn === "" || row.datasets.includes(filters.runOn)) &&
      (filters.sharpe === "" || (sharpe !== null && sharpe >= Number(filters.sharpe))) &&
      (filters.drawdown === "" || (drawdown !== null && Math.abs(drawdown) * 100 <= Number(filters.drawdown))) &&
      (filters.tag === "" || row.tags.includes(filters.tag)) &&
      (!filters.ticked || model.candidates.includes(row.name))
    );
  });
}

/** The rows in the order asked for; an alpha without the figure goes last either way. */
export function sorted(rows: readonly LibraryRow[], sort: BuilderModel["sort"]): LibraryRow[] {
  const direction = sort.asc ? 1 : -1;
  return [...rows].sort((a, b) => {
    if (sort.key === "name") {
      return direction * a.name.localeCompare(b.name);
    }
    const x = metric(a, sort.key);
    const y = metric(b, sort.key);
    if (x === null || y === null) {
      return x === y ? a.name.localeCompare(b.name) : x === null ? 1 : -1;
    }
    return direction * (x - y) || a.name.localeCompare(b.name);
  });
}

export const hasFilters = (filters: Filters) => JSON.stringify(filters) !== JSON.stringify(NO_FILTERS);

/** "3 members, 1 duplicate, 1 unknown" of a correlation check. */
export function outcomeCounts(fit: StrategyFit): string {
  const count = (outcome: string) => fit.candidates.filter((candidate) => candidate.next === outcome).length;
  return [
    plural(count("member"), "member"),
    count("duplicate") > 0 ? plural(count("duplicate"), "duplicate") : "",
    count("unknown") > 0 ? `${count("unknown")} unknown` : "",
    count("zero_volatility") > 0 ? `${count("zero_volatility")} with no movement` : "",
    count("below_floor") > 0 ? `${count("below_floor")} below the floor` : "",
  ]
    .filter(Boolean)
    .join(", ");
}
