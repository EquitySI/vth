import type { SetupAnswer, SetupAsk, SetupLookahead, SetupParamRow, SetupPlan, SetupSpec } from "../../../api/alphas";
import { formatCount } from "../../shared/format";
import { periodRange, type PeriodKey } from "./setupTime";

// What the Setup tab keeps: the values the person typed (texts, so a number outside the bounds is shown as typed and
// refused, never pulled back), the grid, the period, the profiles and the dataset, and the run of the matrix as it moves.
// The checks, the size of the run and its cost are not worked out here: `alphas setup` answers them for the setup the
// draft asks (`askOf`), so the tab and the engine never disagree.

export interface GridDraft {
  on: boolean;
  from: string;
  to: string;
}

export interface Draft {
  values: Record<string, string>;
  grid: Record<string, GridDraft>;
  start: string;
  end: string;
  profiles: string[];
  /** The dataset of an alpha that has no data of its own; null for one that has. */
  dataset: string | null;
  /** The bar of the run, one of the bars the data can run at. */
  bar: string;
  /** The profile and the leverage (as typed) of each leg, by leg id. */
  legProfiles: Record<string, string>;
  legLeverage: Record<string, string>;
}

/** One cell of the matrix as the run sends it. */
export type CellStatus =
  | { status: "queued" }
  | { status: "running"; done: number; total: number }
  | { status: "done"; sharpe: number | null; trials: number; best: string; run_id: string | null }
  | { status: "refused"; reason: string };

export type RunMode = "one" | "grid";

export interface RunView {
  /** `checking`: the look-ahead check that comes before the run. */
  phase: "idle" | "checking" | "starting" | "running" | "done" | "failed";
  mode: RunMode;
  cells: Record<string, CellStatus>;
  /** The message of a run that did not start or stopped. */
  failure: string | null;
  /** The runs the matrix stored. */
  runs: string[];
}

export interface Model {
  draft: Draft;
  /** The run above the cap waits for this answer: how many trials it is. */
  confirm: { mode: RunMode; trials: number } | null;
  run: RunView;
  /** What the look-ahead check said, by the setup and the code it was asked for (`lookaheadKey`). */
  lookahead: Record<string, SetupLookahead>;
}

export const fmt = (value: number): string => String(Number(value.toFixed(6)));

const isNumeric = (param: SetupParamRow) => param.kind === "int" || param.kind === "float";

/** A value as the person edits it: `true`, `0.5`, `fast`. */
export function valueText(value: unknown): string {
  return typeof value === "number" ? fmt(value) : value === null || value === undefined ? "" : String(value);
}

export function initialDraft(answer: SetupAnswer): Draft {
  const { spec, setup } = answer;
  const legs = new Map((setup.legs ?? []).map((leg) => [leg.id, leg]));
  return {
    values: Object.fromEntries(spec.params.map((param) => [param.name, valueText(setup.values[param.name] ?? param.default)])),
    grid: Object.fromEntries(
      spec.params.map((param) => {
        const chosen = setup.grid[param.name];
        const from = chosen?.[0] ?? param.grid_from ?? param.min;
        const to = chosen?.[1] ?? param.grid_to ?? param.max;
        return [param.name, { on: chosen !== undefined, from: from === null ? "" : fmt(from), to: to === null ? "" : fmt(to) }];
      }),
    ),
    start: setup.start ?? "",
    end: setup.end ?? "",
    profiles: [...setup.profiles],
    dataset: spec.dataset,
    bar: setup.bar ?? spec.time.bar,
    legProfiles: Object.fromEntries(spec.legs.map((leg) => [leg.id, legs.get(leg.id)?.profile ?? leg.profile])),
    legLeverage: Object.fromEntries(spec.legs.map((leg) => [leg.id, fmt(legs.get(leg.id)?.leverage ?? leg.leverage)])),
  };
}

export const initialRun: RunView = { phase: "idle", mode: "one", cells: {}, failure: null, runs: [] };

export function initialModel(answer: SetupAnswer): Model {
  return { draft: initialDraft(answer), confirm: null, run: initialRun, lookahead: {} };
}

/** A typed number, or NaN when the text is empty or not a number. */
export function num(text: string): number {
  return text.trim() === "" ? Number.NaN : Number(text);
}

/** The parameters whose grid is ticked, with a range that reads as two numbers. */
export function gridOf(spec: SetupSpec, draft: Draft): Record<string, [number, number]> {
  const out: Record<string, [number, number]> = {};
  for (const param of spec.params) {
    const grid = draft.grid[param.name];
    if (!grid?.on) {
      continue;
    }
    if (isNumeric(param)) {
      const from = num(grid.from);
      const to = num(grid.to);
      if (Number.isFinite(from) && Number.isFinite(to)) {
        out[param.name] = [from, to];
      }
    } else {
      // A choice or a flag runs every value it has; the range is not read.
      out[param.name] = [0, 0];
    }
  }
  return out;
}

/** The values that differ from the code's default: only those go to the command. */
function changedValues(spec: SetupSpec, draft: Draft): Record<string, string> {
  const out: Record<string, string> = {};
  for (const param of spec.params) {
    const text = draft.values[param.name] ?? "";
    if (text !== valueText(param.default)) {
      out[param.name] = text;
    }
  }
  return out;
}

/** The legs whose profile or leverage differs from what the code declares. */
function changedLegs(spec: SetupSpec, draft: Draft): Record<string, { profile?: string; leverage?: string }> {
  const out: Record<string, { profile?: string; leverage?: string }> = {};
  for (const leg of spec.legs) {
    const profile = draft.legProfiles[leg.id] ?? leg.profile;
    const leverage = (draft.legLeverage[leg.id] ?? "").trim();
    const set = {
      ...(profile !== leg.profile ? { profile } : {}),
      ...(leverage !== "" && leverage !== fmt(leg.leverage) ? { leverage } : {}),
    };
    if (Object.keys(set).length > 0) {
      out[leg.id] = set;
    }
  }
  return out;
}

/** The setup the draft asks `alphas setup` about. No ticked grid asks for none (`--grid none`): one trial a cell, so
 * the count the tab shows is the engine's for the grid as it is. No profile asks for none, which the engine refuses. */
export function askOf(spec: SetupSpec, draft: Draft, mode: RunMode): SetupAsk {
  const grid = gridOf(spec, draft);
  const searching = mode === "grid" && Object.keys(grid).length > 0;
  return {
    dataset: draft.dataset,
    values: changedValues(spec, draft),
    grid: searching ? grid : {},
    start: draft.start.trim() || null,
    end: draft.end.trim() || null,
    profiles: spec.legs.length > 0 ? null : draft.profiles,
    bar: draft.bar === spec.time.bar ? null : draft.bar,
    legs: changedLegs(spec, draft),
    mode: searching ? "grid" : "one",
  };
}

/** The setup the look-ahead check is asked about: the values as they are, so a grid does not ask again. */
export const lookaheadAskOf = (spec: SetupSpec, draft: Draft): SetupAsk => askOf(spec, draft, "one");

/** Names one setup of one version of the code: an answer of the look-ahead check holds for that and nothing else. */
export const lookaheadKey = (spec: SetupSpec, draft: Draft, code: string): string => JSON.stringify([code, lookaheadAskOf(spec, draft)]);

/** Whether Run grid has a grid to run: at least one parameter ticked. */
export const hasGrid = (spec: SetupSpec, draft: Draft) => Object.keys(gridOf(spec, draft)).length > 0;

// ------------------------------------------------------------------------------------------------ the matrix

export interface Cell {
  key: string;
  symbol: string;
  profile: string;
}

/** The cells of the matrix, as the engine names them (`symbol|profile`); with legs, one cell whose profile joins the legs'. */
export function cellsOf(spec: SetupSpec, draft: Draft): Cell[] {
  if (spec.legs.length > 0) {
    const profile = spec.legs.map((leg) => draft.legProfiles[leg.id] ?? leg.profile).join(" + ");
    const symbol = spec.symbols[0] ?? spec.name;
    return [{ key: `${symbol}|${profile}`, symbol, profile }];
  }
  return spec.symbols.flatMap((symbol) => draft.profiles.map((profile) => ({ key: `${symbol}|${profile}`, symbol, profile })));
}

/** The matrix has more than one cell: several symbols, or several profiles. */
export const hasMatrix = (spec: SetupSpec, draft: Draft) => cellsOf(spec, draft).length > 1;

/** "12 runs x 48 trials = 576 trials, about 9 min". */
export function planText(plan: SetupPlan): string {
  const seconds = plan.seconds_estimate;
  const about = seconds < 90 ? `about ${Math.max(1, Math.round(seconds))} s` : `about ${Math.round(seconds / 60)} min`;
  if (plan.trials === 1) {
    return `1 trial, ${about}`;
  }
  if (plan.cells === 1) {
    return `${formatCount(plan.trials)} trials in 1 run, ${about}`;
  }
  const per = plan.trials_per_cell === 1 ? "1 trial" : `${formatCount(plan.trials_per_cell)} trials`;
  return `${formatCount(plan.cells)} runs x ${per} = ${formatCount(plan.trials)} trials, ${about}`;
}

/** How the matrix says a finished cell: "Best of 48 trials". */
export const bestOf = (trials: number) => `Best of ${formatCount(trials)} ${trials === 1 ? "trial" : "trials"}`;

const numberOr = (value: unknown, fallback: number | null): number | null => (typeof value === "number" && Number.isFinite(value) ? value : fallback);

/** A cell of a `cell` event, as the matrix draws it. */
export function cellOf(raw: Record<string, unknown>): CellStatus {
  switch (raw.status) {
    case "running":
      return { status: "running", done: numberOr(raw.done, 0) ?? 0, total: numberOr(raw.total, 0) ?? 0 };
    case "done":
      return {
        status: "done",
        sharpe: numberOr(raw.sharpe, null),
        trials: numberOr(raw.trials, 0) ?? 0,
        best: String(raw.best ?? ""),
        run_id: typeof raw.run_id === "string" ? raw.run_id : null,
      };
    case "refused":
      return { status: "refused", reason: String(raw.reason ?? "") };
    default:
      return { status: "queued" };
  }
}

// ------------------------------------------------------------------------------------------------ the changes

export type Action =
  | { type: "value"; name: string; text: string }
  | { type: "gridOn"; name: string; on: boolean }
  | { type: "gridRange"; name: string; end: "from" | "to"; text: string }
  | { type: "start"; text: string }
  | { type: "end"; text: string }
  | { type: "period"; spec: SetupSpec; period: PeriodKey }
  | { type: "bar"; bar: string }
  | { type: "legProfile"; leg: string; profile: string }
  | { type: "legLeverage"; leg: string; text: string }
  | { type: "dataset"; name: string }
  | { type: "profileAdd"; name: string }
  | { type: "profileRemove"; name: string }
  | { type: "ask"; mode: RunMode; trials: number }
  | { type: "cancelAsk" }
  | { type: "checking"; mode: RunMode }
  | { type: "checked"; key: string; found: SetupLookahead }
  | { type: "starting"; mode: RunMode; cells: readonly Cell[] }
  | { type: "started" }
  | { type: "cell"; key: string; cell: CellStatus }
  | { type: "finished"; runs: string[] }
  | { type: "failed"; message: string };

export function reducer(model: Model, action: Action): Model {
  const { draft, run } = model;
  const edit = (next: Partial<Draft>): Model => ({ ...model, draft: { ...draft, ...next } });
  switch (action.type) {
    case "value":
      return edit({ values: { ...draft.values, [action.name]: action.text } });
    case "gridOn":
      return edit({ grid: { ...draft.grid, [action.name]: { ...(draft.grid[action.name] ?? { from: "", to: "" }), on: action.on } } });
    case "gridRange":
      return edit({ grid: { ...draft.grid, [action.name]: { ...(draft.grid[action.name] ?? { on: true, from: "", to: "" }), [action.end]: action.text } } });
    case "start":
      return edit({ start: action.text });
    case "end":
      return edit({ end: action.text });
    case "period": {
      const range = periodRange(action.spec.time, action.period);
      return range ? edit(range) : model;
    }
    case "bar":
      return edit({ bar: action.bar });
    case "legProfile":
      return edit({ legProfiles: { ...draft.legProfiles, [action.leg]: action.profile } });
    case "legLeverage":
      return edit({ legLeverage: { ...draft.legLeverage, [action.leg]: action.text } });
    case "dataset":
      return edit({ dataset: action.name });
    case "profileAdd":
      return draft.profiles.includes(action.name) ? model : edit({ profiles: [...draft.profiles, action.name] });
    case "profileRemove":
      // The last one may go too: the engine refuses a run with no profile, and the checks say so.
      return edit({ profiles: draft.profiles.filter((name) => name !== action.name) });
    case "ask":
      return { ...model, confirm: { mode: action.mode, trials: action.trials } };
    case "cancelAsk":
      return { ...model, confirm: null };
    case "checking":
      return { ...model, confirm: null, run: { ...initialRun, phase: "checking", mode: action.mode } };
    case "checked":
      return { ...model, run: initialRun, lookahead: { ...model.lookahead, [action.key]: action.found } };
    case "starting":
      return {
        ...model,
        confirm: null,
        run: { phase: "starting", mode: action.mode, cells: Object.fromEntries(action.cells.map((cell) => [cell.key, { status: "queued" }])), failure: null, runs: [] },
      };
    case "started":
      return { ...model, run: { ...run, phase: "running" } };
    case "cell":
      return { ...model, run: { ...run, phase: "running", cells: { ...run.cells, [action.key]: action.cell } } };
    case "finished":
      return { ...model, run: { ...run, phase: "done", runs: action.runs } };
    case "failed":
      return { ...model, run: { ...run, phase: "failed", failure: action.message } };
  }
}

/** Run is off while a check refuses the setup, the look-ahead check of this setup too; the cap of a grid is the grid's
 * own check. */
export function refusedFor(answer: SetupAnswer, mode: RunMode, lookahead?: SetupLookahead | null): string[] {
  const refused = answer.checks.filter((check) => check.severity === "refused" && (mode === "grid" || check.kind !== "cap")).map((check) => check.text);
  return lookahead?.status === "refused" ? [...refused, lookahead.text] : refused;
}

/** Why a run is off, in one line beside the buttons; null when it can run. A setup the engine could not check is not
 * run on the answer it gave before. */
export function runBlock(refused: readonly string[], unchecked = false): string | null {
  if (unchecked) {
    return "Run is off: this setup could not be checked.";
  }
  if (refused.length === 0) {
    return null;
  }
  return refused.length === 1 ? "Run is off: 1 check is refused above." : `Run is off: ${refused.length} checks are refused above.`;
}
