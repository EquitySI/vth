import type { RiskForm } from "../../components/RiskPanel";
import type { AlphaParam, CompareResult, Problem, RunRequest, SaveResult, StudioEvent, StudioOpen, StudioOptions, StudioRun, StudioSetup, StudioView, ValidateResult } from "../../design/contract/alphas";
import type { ErrorView } from "../../design/contract/common";
import type { MarketSymbols, Universe } from "../../design/contract/universe";
import type { CodeMark } from "../../design/primitives";

// What Alpha Studio keeps: the data (the file's view, what the options are, the answer of Validate), and
// what the person set: the tab, how many problems are drawn, the edits to the run setup, which calls are
// out, and the notice they left. Every change is a pure function or an action of one reducer, so the gallery
// builds each state from the code the screen runs.

export type StudioTab = "problems" | "validate" | "output" | "result";

const STUDIO_TABS: readonly StudioTab[] = ["problems", "validate", "output", "result"];

/** The panel an address names (?panel=validate); undefined lets the file decide. */
export function panelOf(query: URLSearchParams): StudioTab | undefined {
  return STUDIO_TABS.find((tab) => tab === query.get("panel"));
}

/** Problems drawn at first, and added by each "Show more": 120 warnings do not make a 120-row list. */
export const PROBLEM_PAGE = 50;

// ------------------------------------------------------------------------------------------ the data

export interface StudioModel {
  view: StudioView;
  options: StudioOptions;
  /** The markets with their symbol lists: what the data of the alpha means now. */
  markets: MarketSymbols[];
  /** The answer of Validate for the code that is open; null until it was asked. */
  validate: ValidateResult | null;
  /** The file as it was read: what the editor is given. It changes only when the file is read again or rewritten by Change data,
   * never with a save or a key: the editor holds the text typed, and a value written back over it is the bug of #623. */
  loaded: string;
  /** Counts the readings of the file; the editor starts again from `loaded` when it moves. */
  generation: number;
}

/** The money every market of a universe is in, `null` while they differ or none is picked. */
export function universeCurrency(universe: Pick<Universe, "markets">, markets: readonly MarketSymbols[]): string | null {
  const money = new Set(universe.markets.flatMap((id) => markets.filter((market) => market.id === id).map((market) => market.currency)));
  return money.size === 1 ? ([...money][0] ?? null) : null;
}

/** The profiles an alpha with a universe is offered when the file is opened: the ones in the money of its markets. A run with a
 * profile that does not fit is refused by the command, naming the markets (Spec 27 section 15.7), and its answer wins. */
export function fittingProfiles(options: StudioOptions, universe: Universe | null, markets: readonly MarketSymbols[]): string[] {
  const currency = universe === null ? null : universeCurrency(universe, markets);
  return currency === null ? options.profiles : options.profiles.filter((id) => options.currencies[id] === currency);
}

export function modelOf(open: StudioOpen, markets: MarketSymbols[], generation = 0): StudioModel {
  const view = open.studio;
  const currency = view.universe === null ? null : universeCurrency(view.universe, markets);
  const profiles = fittingProfiles(open.options, view.universe, markets);
  const profile = profiles.includes(view.profile) ? view.profile : (profiles[0] ?? view.profile);
  const money = currency ?? open.options.currencies[profile] ?? view.currency;
  const studio = money === view.currency && profile === view.profile ? view : { ...view, profile, currency: money, capital: money === view.currency ? view.capital : capitalFor(money) };
  return { view: studio, options: { ...open.options, profiles }, markets, validate: null, loaded: studio.code, generation };
}

/** The starting capital in a currency: one VN30 contract is about 180 million VND, so 10,000 would never trade. */
export const capitalFor = (currency: string | null): number => (currency === "VND" ? 2_000_000_000 : 10_000);

export function withUniverse(model: StudioModel, universe: Universe): StudioModel {
  return { ...model, view: { ...model.view, universe } };
}

export function withProblems(model: StudioModel, problems: Problem[]): StudioModel {
  return { ...model, view: { ...model.view, problems } };
}

export function withValidate(model: StudioModel, validate: ValidateResult): StudioModel {
  return { ...model, validate };
}

/** The file was written: it is the file on disk now, and what was checked before is the same code. */
export function withSaved(model: StudioModel, saved: SaveResult, code: string): StudioModel {
  return { ...model, view: { ...model.view, code, dirty: false, source_hash: saved.source_hash, etag: saved.etag } };
}

/** The profiles and money that fit the data (`alphas save --data`). A change of money takes the new starting capital; markets
 * of two currencies leave the money as it was. The file on disk has the new `data=`, so the code and the etag are its own. */
export function withSetup(model: StudioModel, setup: StudioSetup): StudioModel {
  const { view } = model;
  const profile = setup.profiles.includes(view.profile) ? view.profile : (setup.profiles[0] ?? "");
  const currency = setup.currency ?? view.currency;
  const capital = currency === view.currency ? view.capital : setup.capital;
  return {
    ...model,
    options: { ...model.options, profiles: setup.profiles },
    loaded: setup.code,
    generation: model.generation + 1,
    view: { ...view, code: setup.code, etag: setup.etag, source_hash: setup.etag, universe: setup.universe, profile, capital, currency },
  };
}

export function startedRun(model: StudioModel): StudioModel {
  return { ...model, view: { ...model.view, run: { state: "running", percent: 0, run_id: null, metrics: null, error: null, output: [] } } };
}

/** The run did not start: the file has no run of this session again. */
export function resetRun(model: StudioModel): StudioModel {
  return { ...model, view: { ...model.view, run: { state: "idle", percent: 0, run_id: null, metrics: null, error: null, output: [] } } };
}

function withLine(run: StudioRun, line: string): string[] {
  return line === "" || run.output[run.output.length - 1] === line ? run.output : [...run.output, line];
}

/** A message of the streamed backtest applied to the run: its progress, its result or its failure. */
export function applyStudioEvent(model: StudioModel, event: StudioEvent): StudioModel {
  const { run } = model.view;
  const next: StudioRun =
    event.type === "progress"
      ? { ...run, state: "running", percent: event.percent, run_id: event.run_id ?? run.run_id, metrics: null, error: null, output: withLine(run, event.line) }
      : event.type === "finished"
        ? { state: "succeeded", percent: 100, run_id: event.run_id, metrics: event.metrics, error: null, output: withLine(run, event.line) }
        : { state: "failed", percent: run.percent, run_id: event.run_id, metrics: null, error: event.error, output: withLine(run, event.line) };
  return { ...model, view: { ...model.view, run: next } };
}

export function errorCount(problems: readonly Problem[]): number {
  return problems.filter((problem) => problem.severity === "error").length;
}

export function warningCount(problems: readonly Problem[]): number {
  return problems.filter((problem) => problem.severity === "warning").length;
}

/** The problems in the order of the file, the first `pages` pages of them. */
export function visibleProblems(problems: readonly Problem[], pages: number): { rows: Problem[]; total: number } {
  const ordered = [...problems].sort((a, b) => a.line - b.line || a.column - b.column);
  return { rows: ordered.slice(0, pages * PROBLEM_PAGE), total: ordered.length };
}

/** The marks in the gutter: all of them, so a line past the first page still shows its mark. */
export function marksOf(problems: readonly Problem[]): CodeMark[] {
  return problems.map((problem) => ({ line: problem.line, severity: problem.severity, message: problem.message }));
}

/** The tab that opens with the file: what the person most needs to see. */
export function initialTab(view: StudioView): StudioTab {
  if (view.run.state === "running" || view.run.state === "failed") {
    return "output";
  }
  if (view.problems.length > 0) {
    return "problems";
  }
  return view.run.state === "succeeded" ? "result" : "problems";
}

// ------------------------------------------------------------------------------------------ the run setup

/** What the person typed in the run setup: only what differs from the file's own values. */
export interface FormEdits {
  profile?: string;
  dataset?: string;
  capital?: string;
  params: Record<string, string>;
}

export interface FormValues {
  profile: string;
  /** The dataset of an alpha with no universe; "" for none. */
  dataset: string;
  capital: string;
  params: Record<string, string>;
}

export function textOf(value: unknown): string {
  return value === null || value === undefined ? "" : String(value);
}

export function formOf(view: StudioView, edits: FormEdits): FormValues {
  return {
    profile: edits.profile ?? view.profile,
    dataset: edits.dataset ?? view.dataset ?? "",
    capital: edits.capital ?? String(view.capital),
    params: Object.fromEntries(view.param_specs.map((spec) => [spec.name, edits.params[spec.name] ?? textOf(view.params[spec.name] ?? spec.default)])),
  };
}

export type ParsedParam = { ok: true; value: unknown } | { ok: false; message: string };

export function parseParam(spec: Pick<AlphaParam, "type" | "choices">, text: string): ParsedParam {
  const value = text.trim();
  switch (spec.type) {
    case "int":
      return /^-?\d+$/.test(value) ? { ok: true, value: Number(value) } : { ok: false, message: "A whole number, for example 24." };
    case "float":
      return value !== "" && Number.isFinite(Number(value)) ? { ok: true, value: Number(value) } : { ok: false, message: "A number, for example 0.5." };
    case "bool":
      return value === "true" || value === "false" ? { ok: true, value: value === "true" } : { ok: false, message: "True or false." };
    default:
      return { ok: true, value: text };
  }
}

export function parseCapital(text: string): ParsedParam {
  const value = Number(text.trim().replace(/,/g, ""));
  return text.trim() !== "" && Number.isFinite(value) && value > 0 ? { ok: true, value } : { ok: false, message: "A number above 0, for example 10000." };
}

/** What is wrong with the run setup, by field. */
export function formErrors(view: StudioView, form: FormValues): Record<string, string> {
  const errors: Record<string, string> = {};
  if (view.universe !== null && view.universe.markets.length === 0) {
    errors["data"] = "Choose at least one symbol.";
  }
  if (view.universe === null && form.dataset === "" && view.own_data === null) {
    errors["data"] = "Choose a dataset.";
  }
  if (form.profile === "") {
    errors["profile"] = "No profile fits the data of this alpha.";
  }
  const capital = parseCapital(form.capital);
  if (!capital.ok) {
    errors["capital"] = capital.message;
  }
  for (const spec of view.param_specs) {
    const parsed = parseParam(spec, form.params[spec.name] ?? "");
    if (!parsed.ok) {
      errors[`param:${spec.name}`] = parsed.message;
    }
  }
  return errors;
}

/** The request Run backtest sends, or null while the setup has an error. */
export function runRequest(view: StudioView, form: FormValues, risk: Record<string, unknown> = {}): RunRequest | null {
  if (Object.keys(formErrors(view, form)).length > 0) {
    return null;
  }
  const capital = parseCapital(form.capital);
  const params: Record<string, unknown> = {};
  for (const spec of view.param_specs) {
    const parsed = parseParam(spec, form.params[spec.name] ?? "");
    params[spec.name] = parsed.ok ? parsed.value : spec.default;
  }
  return {
    alpha: view.alpha,
    code: view.code,
    // An alpha with a universe sends no dataset: the run reads the universe the alpha has saved (`backtest --alpha NAME`).
    dataset: view.universe === null && form.dataset !== "" ? form.dataset : null,
    profile: form.profile,
    capital: capital.ok && typeof capital.value === "number" ? capital.value : view.capital,
    params,
    risk,
  };
}

// ------------------------------------------------------------------------------------------ what blocks Run

export interface Busy {
  lint: boolean;
  validate: boolean;
  save: boolean;
  run: boolean;
  /** Change data is out: "Use this data" is saving the universe. */
  data: boolean;
  /** Compare with risk controls is running. */
  compare: boolean;
}

/** Why Run backtest is off, in words, or null when it can start. A lint error blocks it (Spec 16 section 18.7). */
export function runBlock(view: StudioView, form: FormValues, busy: Busy): string | null {
  if (view.run.state === "running" || busy.run) {
    return "A backtest is running.";
  }
  const errors = errorCount(view.problems);
  if (errors > 0) {
    return `Fix ${errors === 1 ? "the error" : `the ${errors} errors`} under Problems first.`;
  }
  const bad = formErrors(view, form);
  const first = Object.values(bad)[0];
  return first === undefined ? null : `Run setup: ${first.charAt(0).toLowerCase()}${first.slice(1)}`;
}

// ------------------------------------------------------------------------------------------ what the person set

export type StudioNotice =
  | { kind: "saved" }
  | { kind: "conflict"; message: string }
  | { kind: "failed"; what: "lint" | "validate" | "save" | "run" | "data" | "compare"; error: ErrorView };

export interface StudioLocal {
  /** The text in the editor, once it differs from the loaded file by a key; null until then. The editor shows the loaded file. */
  text: string | null;
  tab: StudioTab;
  problemPages: number;
  /** The line a problem pointed to, drawn as chosen in the code. */
  chosenLine: number | null;
  form: FormEdits;
  busy: Busy;
  notice: StudioNotice | null;
  /** The question "Discard your changes?" is open. */
  confirmDiscard: boolean;
  /** The data being chosen in the "Change data" dialog; null while it is shut. */
  picking: Universe | null;
  /** The risk controls as typed (percent fields as percent text). */
  risk: RiskForm;
  /** The answer of the last Compare with risk controls; null until it was asked. */
  compare: CompareResult | null;
}

export type StudioAction =
  | { type: "opened"; tab: StudioTab }
  | { type: "tab"; tab: StudioTab }
  | { type: "text"; value: string }
  | { type: "dataset"; value: string }
  | { type: "moreProblems" }
  | { type: "chooseLine"; line: number | null }
  | { type: "pickData"; value: Universe }
  | { type: "closeData" }
  | { type: "risk"; value: RiskForm }
  | { type: "compared"; result: CompareResult }
  | { type: "newSetup" }
  | { type: "profile"; value: string }
  | { type: "capital"; value: string }
  | { type: "param"; name: string; value: string }
  | { type: "started"; what: keyof Busy }
  | { type: "done"; what: keyof Busy }
  | { type: "saved" }
  | { type: "conflict"; message: string }
  | { type: "failed"; what: "lint" | "validate" | "save" | "run" | "data" | "compare"; error: ErrorView }
  | { type: "clearNotice" }
  | { type: "askDiscard" }
  | { type: "cancelDiscard" };

export function initialStudioLocal(tab: StudioTab = "problems"): StudioLocal {
  return {
    text: null,
    tab,
    problemPages: 1,
    chosenLine: null,
    form: { params: {} },
    busy: { lint: false, validate: false, save: false, run: false, data: false, compare: false },
    notice: null,
    confirmDiscard: false,
    picking: null,
    risk: {},
    compare: null,
  };
}

export function studioReducer(local: StudioLocal, action: StudioAction): StudioLocal {
  switch (action.type) {
    case "opened":
      // The file was read again: what was typed and what was said about the old one are gone.
      return { ...initialStudioLocal(action.tab) };
    case "tab":
      return { ...local, tab: action.tab };
    case "text":
      return { ...local, text: action.value };
    case "dataset":
      return { ...local, form: { ...local.form, dataset: action.value } };
    case "moreProblems":
      return { ...local, problemPages: local.problemPages + 1 };
    case "chooseLine":
      return { ...local, chosenLine: action.line };
    case "pickData":
      return { ...local, picking: action.value };
    case "closeData":
      return { ...local, picking: null };
    case "risk":
      return { ...local, risk: action.value };
    case "compared":
      return { ...local, compare: action.result, tab: "result", busy: { ...local.busy, compare: false } };
    case "newSetup":
      // The profile and capital typed were for other money.
      return { ...local, form: { params: local.form.params } };
    case "profile":
      return { ...local, form: { ...local.form, profile: action.value } };
    case "capital":
      return { ...local, form: { ...local.form, capital: action.value } };
    case "param":
      return { ...local, form: { ...local.form, params: { ...local.form.params, [action.name]: action.value } } };
    case "started":
      return { ...local, busy: { ...local.busy, [action.what]: true }, notice: action.what === "save" ? null : local.notice, compare: action.what === "run" ? null : local.compare };
    case "done":
      return { ...local, busy: { ...local.busy, [action.what]: false } };
    case "saved":
      return { ...local, busy: { ...local.busy, save: false }, notice: { kind: "saved" } };

    case "conflict":
      return { ...local, busy: { ...local.busy, save: false }, notice: { kind: "conflict", message: action.message } };
    case "failed":
      return { ...local, busy: { ...local.busy, [action.what]: false }, notice: { kind: "failed", what: action.what, error: action.error } };
    case "clearNotice":
      return { ...local, notice: null };
    case "askDiscard":
      return { ...local, confirmDiscard: true };
    case "cancelDiscard":
      return { ...local, confirmDiscard: false };
  }
}
