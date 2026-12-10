import type { BookCheck, BookChoices, BookConfig, BookLeg } from "../../design/contract/overview";

// The Book backtest form's state (Spec 16 section 18.33, Spec 10 section 13): what the person typed, the
// check of those values, and the rules for when Start is on. Values are kept as typed (text); `configOf`
// turns them into the book the engine takes, `formOf` the other way.

export interface LegForm {
  id: string;
  profile: string;
  dataset: string;
  kind: "alpha" | "hedge";
  alpha: string;
  /** The alpha's parameters as typed. */
  params: Record<string, string>;
  hedgeLeg: string;
  ratio: string;
  symbol: string;
  /** The leg's share of the cash in percent: 80 is 0.8. */
  weight: string;
  maxGrossLeverage: string;
  /** Percent. */
  maxAssetWeight: string;
  /** Percent. */
  maxDrawdown: string;
}

export interface BookForm {
  name: string;
  currency: string;
  initialCash: string;
  start: string;
  end: string;
  fillAt: "NEXT_OPEN" | "NEXT_CLOSE";
  legs: LegForm[];
  /** Percent. */
  maxNetExposure: string;
  maxGrossLeverage: string;
  /** Percent. */
  maxDrawdown: string;
}

export type CheckStatus = "idle" | "checking" | "done";

export interface BookModel {
  form: BookForm;
  check: { status: CheckStatus; result: BookCheck | null; /** The values the result is for. */ for: string | null };
  /** Start was pressed and the job is being made. */
  starting: boolean;
  /** Why the job could not be made, until the next try. */
  startError: string | null;
}

export const MAX_LEGS = 2;

// --- numbers as typed -------------------------------------------------------------------------

function number(text: string): number | null {
  const value = text.trim().replace(/,/g, "");
  if (value === "") {
    return null;
  }
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

const grouped = (value: number) => new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(value);
const percentText = (fraction: number | undefined | null) => (fraction === undefined || fraction === null ? "" : String(Number((fraction * 100).toFixed(6))));
const fractionOf = (text: string) => {
  const value = number(text);
  return value === null ? null : Number((value / 100).toFixed(10));
};

function paramValue(text: string): string | number | boolean {
  if (text === "true" || text === "false") {
    return text === "true";
  }
  const value = number(text);
  return value === null ? text : value;
}

// --- form and book ----------------------------------------------------------------------------

export function legOf(leg: BookLeg): LegForm {
  return {
    id: leg.id,
    profile: leg.profile,
    dataset: leg.dataset,
    kind: leg.hedge ? "hedge" : "alpha",
    alpha: leg.alpha ?? "",
    params: Object.fromEntries(Object.entries(leg.params).map(([name, value]) => [name, String(value)])),
    hedgeLeg: leg.hedge?.leg ?? "",
    ratio: leg.hedge ? String(leg.hedge.ratio) : "1",
    symbol: leg.hedge?.symbol ?? "",
    weight: percentText(leg.weight),
    maxGrossLeverage: leg.risk.max_gross_leverage === undefined ? "" : String(leg.risk.max_gross_leverage),
    maxAssetWeight: percentText(leg.risk.max_asset_weight),
    maxDrawdown: percentText(leg.risk.max_portfolio_dd_pct),
  };
}

export function formOf(book: BookConfig): BookForm {
  return {
    name: book.name,
    currency: book.currency,
    initialCash: grouped(book.initial_cash),
    start: book.start,
    end: book.end,
    fillAt: book.fill_at,
    legs: book.legs.map(legOf),
    maxNetExposure: percentText(book.risk.max_net_exposure),
    maxGrossLeverage: book.risk.max_gross_leverage === null ? "" : String(book.risk.max_gross_leverage),
    maxDrawdown: percentText(book.risk.max_drawdown_pct),
  };
}

function risk(leg: LegForm): BookLeg["risk"] {
  const gross = number(leg.maxGrossLeverage);
  const asset = fractionOf(leg.maxAssetWeight);
  const drawdown = fractionOf(leg.maxDrawdown);
  return {
    ...(gross === null ? {} : { max_gross_leverage: gross }),
    ...(leg.kind === "alpha" && asset !== null ? { max_asset_weight: asset } : {}),
    ...(drawdown === null ? {} : { max_portfolio_dd_pct: drawdown }),
  };
}

/** The book the form describes. A field that is not a number goes in as 0 (or as no limit), and the check
 * says so: `localProblems` names it first. */
export function configOf(form: BookForm): BookConfig {
  return {
    name: form.name.trim(),
    currency: form.currency,
    initial_cash: number(form.initialCash) ?? 0,
    interval: "1d",
    start: form.start.trim(),
    end: form.end.trim(),
    fill_at: form.fillAt,
    legs: form.legs.map<BookLeg>((leg) => ({
      id: leg.id.trim(),
      profile: leg.profile,
      dataset: leg.dataset,
      alpha: leg.kind === "alpha" ? leg.alpha : null,
      params: leg.kind === "alpha" ? Object.fromEntries(Object.entries(leg.params).map(([name, value]) => [name, paramValue(value)])) : {},
      hedge: leg.kind === "hedge" ? { leg: leg.hedgeLeg, ratio: number(leg.ratio) ?? 0, symbol: leg.symbol } : null,
      weight: fractionOf(leg.weight) ?? 0,
      risk: risk(leg),
    })),
    risk: {
      max_net_exposure: fractionOf(form.maxNetExposure),
      max_gross_leverage: number(form.maxGrossLeverage),
      max_drawdown_pct: fractionOf(form.maxDrawdown),
    },
  };
}

export function blankLeg(id: string): LegForm {
  return {
    id,
    profile: "",
    dataset: "",
    kind: "alpha",
    alpha: "",
    params: {},
    hedgeLeg: "",
    ratio: "1",
    symbol: "",
    weight: "100",
    maxGrossLeverage: "",
    maxAssetWeight: "",
    maxDrawdown: "",
  };
}

/** A new book: one leg, the first currency the profiles have. */
export function blankForm(choices: BookChoices): BookForm {
  return {
    name: "",
    currency: choices.profiles[0]?.currency ?? "",
    initialCash: "",
    start: "",
    end: "",
    fillAt: "NEXT_OPEN",
    legs: [blankLeg("leg_1")],
    maxNetExposure: "",
    maxGrossLeverage: "",
    maxDrawdown: "",
  };
}

/** The defaults of an alpha's parameters, as typed. */
export function paramsOf(alpha: string, choices: BookChoices): Record<string, string> {
  const found = choices.alphas.find((entry) => entry.name === alpha);
  return Object.fromEntries((found?.params ?? []).map((param) => [param.name, param.default]));
}

// --- the model --------------------------------------------------------------------------------

export function serialize(form: BookForm): string {
  return JSON.stringify(form);
}

export function initialModel(form: BookForm): BookModel {
  return { form, check: { status: "idle", result: null, for: null }, starting: false, startError: null };
}

export type BookAction =
  | { type: "book"; patch: Partial<Omit<BookForm, "legs">> }
  | { type: "leg"; index: number; patch: Partial<LegForm> }
  | { type: "addLeg" }
  | { type: "removeLeg"; index: number }
  | { type: "checking" }
  | { type: "checked"; result: BookCheck; for: string }
  | { type: "checkFailed"; message: string; for: string }
  | { type: "starting" }
  | { type: "startFailed"; message: string };

function renamed(legs: LegForm[], index: number, patch: Partial<LegForm>): LegForm[] {
  const before = legs[index]?.id ?? "";
  const next = legs.map((leg, at) => (at === index ? { ...leg, ...patch } : leg));
  // A hedge leg that names this leg follows its new id.
  return patch.id !== undefined && patch.id !== before
    ? next.map((leg) => (leg.kind === "hedge" && leg.hedgeLeg === before ? { ...leg, hedgeLeg: patch.id ?? "" } : leg))
    : next;
}

export function bookReducer(model: BookModel, action: BookAction): BookModel {
  const { form } = model;
  switch (action.type) {
    case "book":
      return { ...model, form: { ...form, ...action.patch } };
    case "leg":
      return { ...model, form: { ...form, legs: renamed(form.legs, action.index, action.patch) } };
    case "addLeg": {
      if (form.legs.length >= MAX_LEGS) {
        return model;
      }
      const second = { ...blankLeg("leg_2"), weight: "20" };
      return { ...model, form: { ...form, legs: [...form.legs.map((leg) => ({ ...leg, weight: "80" })), second] } };
    }
    case "removeLeg": {
      if (form.legs.length <= 1) {
        return model;
      }
      const legs = form.legs.filter((_, at) => at !== action.index).map((leg) => ({ ...leg, weight: "100", kind: "alpha" as const }));
      return { ...model, form: { ...form, legs } };
    }
    case "checking":
      return { ...model, check: { ...model.check, status: "checking" } };
    case "checked":
      return { ...model, check: { status: "done", result: action.result, for: action.for } };
    case "checkFailed":
      return { ...model, check: { status: "done", result: { ok: false, problems: [{ field: "check", message: action.message }] }, for: action.for } };
    case "starting":
      return { ...model, starting: true, startError: null };
    case "startFailed":
      return { ...model, starting: false, startError: action.message };
  }
}

/** Start is on only when the last check passed for exactly these values. */
export function checkIsCurrent(model: BookModel): boolean {
  return model.check.status === "done" && model.check.for === serialize(model.form);
}

export function canStart(model: BookModel): boolean {
  return checkIsCurrent(model) && model.check.result?.ok === true && !model.starting;
}

/** The weights as the person sees them: percent, summed. */
export function weightTotal(form: BookForm): number {
  return Number(form.legs.reduce((sum, leg) => sum + (number(leg.weight) ?? 0), 0).toFixed(6));
}

/** Every leg has a profile and a dataset: the least the check needs. */
export function canCheck(form: BookForm): boolean {
  return form.legs.length > 0 && form.legs.every((leg) => leg.profile !== "" && leg.dataset !== "");
}

// --- problems under their fields --------------------------------------------------------------

/** What the form can say before it asks the engine: a value that is not a number. */
export function localProblems(form: BookForm): BookCheck["problems"] {
  const problems: BookCheck["problems"] = [];
  const bad = (text: string) => text.trim() !== "" && number(text) === null;
  if (number(form.initialCash) === null) {
    problems.push({ field: "initial_cash", message: "Enter the initial cash as a number, like 1000000000." });
  }
  const limits: [string, string, string][] = [
    [form.maxNetExposure, "risk.max_net_exposure", "Enter the net exposure limit as a percentage, like 30."],
    [form.maxGrossLeverage, "risk.max_gross_leverage", "Enter the gross leverage limit as a number, like 2."],
    [form.maxDrawdown, "risk.max_drawdown_pct", "Enter the drawdown limit as a percentage, like 25."],
  ];
  for (const [text, field, message] of limits) {
    if (bad(text)) {
      problems.push({ field, message });
    }
  }
  form.legs.forEach((leg, at) => {
    if (number(leg.weight) === null || (number(leg.weight) ?? 0) <= 0) {
      problems.push({ field: `legs[${at}].weight`, message: "Enter the weight as a percentage above 0, like 80." });
    }
    if (leg.kind === "hedge" && bad(leg.ratio)) {
      problems.push({ field: `legs[${at}].hedge.ratio`, message: "Enter the hedge ratio as a number above 0, like 1." });
    }
  });
  return problems;
}

/** The problems of a check by the field they name; a field can carry several. */
export function problemsByField(problems: readonly { field: string; message: string }[]): Record<string, string> {
  const by: Record<string, string[]> = {};
  for (const problem of problems) {
    (by[problem.field] ??= []).push(problem.message);
  }
  return Object.fromEntries(Object.entries(by).map(([field, messages]) => [field, messages.join(" ")]));
}

/** The leg a problem names: legs[1].hedge.symbol is leg 1 (0-based). */
function legIndexOf(field: string): number | null {
  const match = /^legs\[(\d+)\]/.exec(field);
  return match ? Number(match[1]) : null;
}

const BOOK_FIELD: Record<string, string> = {
  check: "Check",
  name: "Name",
  currency: "Currency",
  initial_cash: "Initial cash",
  start: "Start",
  end: "End",
  interval: "Interval",
  legs: "Legs",
  "risk.max_net_exposure": "Max net exposure",
  "risk.max_gross_leverage": "Max gross leverage",
  "risk.max_drawdown_pct": "Max drawdown",
};

const LEG_FIELD: Record<string, string> = {
  profile: "profile",
  currency: "profile",
  dataset: "dataset",
  alpha: "alpha",
  weight: "weight",
  "hedge.leg": "hedged leg",
  "hedge.ratio": "ratio",
  "hedge.symbol": "symbol",
};

/** A field path in words: "Leg hedge: symbol". */
export function describeField(field: string, form: BookForm): string {
  const index = legIndexOf(field);
  if (index === null) {
    return BOOK_FIELD[field] ?? field;
  }
  const rest = field.replace(/^legs\[\d+\]\.?/, "");
  const leg = form.legs[index];
  return `Leg ${leg ? leg.id || index + 1 : index + 1}: ${LEG_FIELD[rest] ?? rest}`;
}

/** The fields the form draws a control for; a problem with any other is only in the summary. */
export function placedFields(form: BookForm): Set<string> {
  const fields = new Set(["name", "currency", "initial_cash", "start", "end", "legs", "risk.max_net_exposure", "risk.max_gross_leverage", "risk.max_drawdown_pct"]);
  form.legs.forEach((leg, at) => {
    for (const name of ["profile", "currency", "dataset", "weight"]) {
      fields.add(`legs[${at}].${name}`);
    }
    for (const name of leg.kind === "alpha" ? ["alpha"] : ["hedge.leg", "hedge.ratio", "hedge.symbol"]) {
      fields.add(`legs[${at}].${name}`);
    }
  });
  return fields;
}
