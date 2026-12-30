/** The `vth` commands of the alphas area: one function per command the UI uses. */
import type { Schemas } from "./client";
import { opt, run } from "./cli";
import type { MarketSymbols, Universe } from "../design/contract/universe";

type Obj = Record<string, unknown>;
const json = (v: unknown) => JSON.stringify(v);

export * from "./alphas-types";

// -- alphas, editor ---------------------------------------------------------------------------

export const alphasList = async () => (await run<{ items: Schemas["AlphaModel"][] }>(["alphas", "list"])).items;

export const alphaSource = (name: string) => run<Schemas["AlphaSource"]>(["alphas", "source", name]);

/** `alphas show NAME` (`vt.alphas.show.v1`): the alpha with its lookback, tags and parameters, and its universe, which is
 * `null` for an alpha over `instruments` (Spec 27 section 15.7). */
export interface AlphaShown {
  name: string;
  description: string;
  file: string | null;
  source_hash: string | null;
  data: Obj | null;
  lookback: number | null;
  tags: string[];
  params: Schemas["ParamModel"][];
  universe: Universe | null;
  /** Who first saved a source under this name; null when that is not known, absent from an older PC. An agent that was
   * deleted has no name. */
  owner?: { kind: "person" | "agent"; id: string; name: string | null } | null;
}

export const alphaShow = (name: string) => run<AlphaShown>(["alphas", "show", name]);

/** `data markets list` (`vt.data.markets.v1`, Spec 27 section 15.6): every broker market with its symbol list. The PC
 * ranks a market that has no list yet, from the source's public market data, and keeps it. */
export const universeMarkets = async () => (await run<{ items: MarketSymbols[] }>(["data", "markets", "list"])).items;

export const deleteAlpha = (name: string) => run(["alphas", "delete", name]);

export const lintSource = (source: string) =>
  run<{ ok: boolean; diagnostics: Schemas["ValidateResponse"]["diagnostics"] }>(["alphas", "lint", "-"], source);

export const suggestName = () => run<{ name: string }>(["alphas", "suggest-name"]);

export const libraryRows = async () => (await run<{ items: Schemas["LibraryRow"][] }>(["alphas", "library"])).items;

export const poolOf = (alphas: string[]) => run<Schemas["PoolResult"]>(["alphas", "pool", ...alphas]);

export const newAlphaPreview = (b: { name?: string | null; template: string; data?: Obj | null }) =>
  run<Schemas["AlphaPreview"]>(["alphas", "new", ...(b.name ? [b.name] : []), "--template", b.template, "--show", ...opt("data", b.data ? json(b.data) : "")]);

export const createAlpha = (b: { name?: string | null; template: string; data?: Obj | null }) =>
  run<Schemas["AlphaSource"]>(["alphas", "new", ...(b.name ? [b.name] : []), "--template", b.template, ...opt("data", b.data ? json(b.data) : "")]);

// -- the run setup (`vth alphas setup NAME`, `vt.alphas.setup.v1`, UX-08g) -----------------------

/** A parameter as the code declares it: its bounds, step and grid are null when the code gives none (`ranges=`). */
export interface SetupParamRow {
  name: string;
  kind: string;
  default: unknown;
  choices: unknown[] | null;
  min: number | null;
  max: number | null;
  step: number | null;
  grid_from: number | null;
  grid_to: number | null;
}

export interface SetupDatasetRow {
  name: string;
  installed: boolean;
  symbols: string[];
  fields: string[];
  bar: string | null;
  stamped: string;
  read_at: string;
  alignment: string | null;
  dropped_bars: number;
  first: string | null;
  last: string | null;
}

export interface SetupTargetRow {
  id: string;
  venue: string;
  kind: string;
  symbol: string;
  data_symbol: string | null;
  declared: boolean;
  fills_at: string | null;
  profile: string | null;
  status: string;
  backtest: boolean;
  live: boolean;
  funding_not_modelled: boolean;
}

export interface SetupLegRow {
  id: string;
  target: string;
  side: string;
  profile: string;
  weight: number;
  leverage: number;
  funding: string | null;
  dataset: string | null;
  bar: string;
}

export interface SetupProfileRow {
  name: string;
  tier: string;
  currency: string | null;
  fee_bps: number | null;
  slippage_bps: number | null;
  leverage_cap: number | null;
  perp: boolean;
  /** Always null: funding is not modelled, and never drawn as zero. */
  funding_bps: number | null;
  funding: string;
  close_rule: string | null;
}

export interface SetupSpec {
  name: string;
  summary: string;
  /** The code declares ranges, targets or legs; false: only its parameters and data were read. */
  declared: boolean;
  file: string;
  source_hash: string;
  params: SetupParamRow[];
  datasets: SetupDatasetRow[];
  dataset: string | null;
  targets: SetupTargetRow[];
  time: {
    data_start: string | null;
    data_end: string | null;
    start: string | null;
    end: string | null;
    bars: string[];
    bar: string;
    warmup_bars: number;
    warmup_derived: boolean;
    timezone: string;
  };
  legs: SetupLegRow[];
  profiles: SetupProfileRow[];
  chosen_profiles: string[];
  symbols: string[];
  lookahead: string;
}

/** The setup the answer was worked out for: the defaults with what was asked. */
export interface SetupChosen {
  values: Record<string, unknown>;
  grid: Record<string, [number, number]>;
  start: string | null;
  end: string | null;
  profiles: string[];
  symbols: string[];
  /** The bar of the run, one of `spec.time.bars`. */
  bar?: string;
  /** Each leg's profile and leverage: the declared ones with what was asked. */
  legs?: { id: string; profile: string; leverage: number }[];
}

export interface SetupPlan {
  mode: "one" | "grid";
  cells: number;
  trials_per_cell: number;
  trials: number;
  seconds_estimate: number;
  soft_cap: number;
  hard_cap: number;
  needs_confirm: boolean;
}

/** A refusal keeps the run from starting; a flag runs and says what is left out. */
export interface SetupCheck {
  id: string;
  kind: string;
  severity: "refused" | "flagged";
  text: string;
  /** Why, as a word: `above_cap` for a leg's leverage above its profile's cap. */
  reason?: string;
}

export interface SetupAnswer {
  declared: boolean;
  spec: SetupSpec;
  setup: SetupChosen;
  plan: SetupPlan;
  plans: { one: SetupPlan; grid: SetupPlan };
  checks: SetupCheck[];
  /** The look-ahead check of the setup (`--lookahead`); null or absent when it was not asked. */
  lookahead?: SetupLookahead | null;
}

/** What `--lookahead` found. A refused one also adds the check `lookahead:CELL` to `checks`. */
export interface SetupLookahead {
  status: "passed" | "refused" | "skipped";
  cells_checked: number;
  bars_tested: number;
  seconds: number;
  text: string;
}

/** What the person changed from the code's defaults. `grid` null: the grid the code declares; an empty grid: none
 * (`--grid none`). `profiles` null: the code's; an empty list: none (`--profile none`), which the engine refuses. */
export interface SetupAsk {
  dataset?: string | null;
  values?: Record<string, string>;
  grid?: Record<string, [number, number]> | null;
  start?: string | null;
  end?: string | null;
  profiles?: string[] | null;
  mode: "one" | "grid";
  /** The bar of the run; null: the code's. */
  bar?: string | null;
  /** A leg's profile id or leverage that replaces the declared one, by leg id. */
  legs?: Record<string, { profile?: string; leverage?: string }>;
  /** Where the run of the matrix goes (`--on auto | main | ID`); only a run takes it. */
  on?: string[];
}

/** The argv of `alphas setup NAME` for `ask`; with `run`, the run of its matrix (`--confirm` above the cap). */
export function alphaSetupArgv(name: string, ask: SetupAsk, run?: { confirm: boolean }): string[] {
  return [
    "alphas",
    "setup",
    name,
    ...opt("dataset", ask.dataset),
    ...Object.entries(ask.values ?? {}).flatMap(([key, value]) => ["--param", `${key}=${value}`]),
    ...(ask.grid && Object.keys(ask.grid).length === 0 ? ["--grid", "none"] : Object.entries(ask.grid ?? {}).flatMap(([key, [from, to]]) => ["--grid", `${key}=${from}..${to}`])),
    ...opt("from", ask.start),
    ...opt("to", ask.end),
    ...(ask.profiles && ask.profiles.length === 0 ? ["--profile", "none"] : (ask.profiles ?? []).flatMap((profile) => ["--profile", profile])),
    ...opt("bar", ask.bar),
    ...Object.entries(ask.legs ?? {}).flatMap(([leg, set]) => [
      ...(set.profile !== undefined ? ["--leg-profile", `${leg}=${set.profile}`] : []),
      ...(set.leverage !== undefined ? ["--leg-leverage", `${leg}=${set.leverage}`] : []),
    ]),
    "--mode",
    ask.mode,
    ...(run ? ["--run", ...(run.confirm ? ["--confirm"] : []), ...(ask.on ?? [])] : []),
  ];
}

/** The argv that checks the setup of `ask` for look-ahead: it runs nothing, and always on the main. */
export const alphaLookaheadArgv = (name: string, ask: SetupAsk): string[] => [...alphaSetupArgv(name, ask), "--lookahead"];

export const alphaSetup = (name: string, ask: SetupAsk) => run<SetupAnswer>(alphaSetupArgv(name, ask));
