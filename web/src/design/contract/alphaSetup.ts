// The data of the alpha's Setup tab (UX-07 point 4): what an alpha declares about itself in its code, read
// WITHOUT running it, and the run that starts from it. The code is the single source of truth: the tab shows
// what the code declares, a value can be changed only inside the declared bounds, and what the code does not
// declare cannot be edited.
//
// GAP: the app does not serve such a declaration (a SPEC) yet. Detected from the code today: the parameters
// with their default and choices, the datasets and the lookback. New and drawn as an Example: min, max and
// step, the targets, the legs and the run matrix. The whole tab says so.

/** `alphas setup <name>`: the declaration. */
export interface SetupParam {
  name: string;
  kind: "int" | "float" | "choice" | "bool";
  default: number | string | boolean;
  /** Detected from the code today: the choices of a parameter that has them. */
  choices: string[] | null;
  // GAP: the bounds are not in the code's declaration yet.
  min: number | null;
  max: number | null;
  step: number | null;
  /** The range a grid of this parameter starts with: inside min and max. */
  gridFrom: number | null;
  gridTo: number | null;
}

/** When a value is stamped, or when the code reads it: the later of two is the one that can look ahead. */
export type Instant = "bar open" | "bar close" | "end of day";

/** How a dataset of another bar than the target's is put on the target's bars. null: the code declares none. */
export type Alignment = "last known" | "as of" | "exact";

export interface SetupDataset {
  /** The dataset's name as the datasets draw it: "binance_ohlcv_1h" (official) or "kimnt93.dnse_ohlcv_1d" (community). */
  name: string;
  /** What it holds, for the Install link of a dataset that is not on this computer. */
  installed: boolean;
  /** The symbols the code names as constants. */
  symbols: string[];
  fields: string[];
  bar: string;
  /** When the dataset stamps a value. */
  stamped: Instant;
  /** The decision time: when the code reads the value. */
  readAt: Instant;
  alignment: Alignment | null;
  /** The bars of the target's series the dataset does not cover, when no alignment rule is declared. */
  droppedBars: number;
}

export type TargetKind = "spot" | "perp";

export interface SetupTarget {
  id: string;
  venue: string;
  kind: TargetKind;
  symbol: string;
  /** The symbol of the data when it is not the target's: shown with "fills at <price field>". */
  dataSymbol: string | null;
  /** The code says so: a data symbol that differs from the target's is refused unless it is declared. */
  declared: boolean;
  fillsAt: string | null;
  /** The run can be backtested; the target can trade live. */
  backtest: boolean;
  live: boolean;
  /** Funding is not modelled for this target (a futures venue the engine has no funding series for). */
  fundingNotModelled: boolean;
}

export interface SetupLeg {
  id: string;
  /** The target the leg trades. */
  target: string;
  side: "long" | "short";
  /** The profile the code names for this leg. */
  profile: string;
  weight: number;
  bar: string;
  /** The dataset of the leg's funding, when it has one. */
  funding: string | null;
  /** The leverage the code asks for, inside the profile's cap. */
  leverage: number;
}

export interface SetupProfile {
  /** Official ("taker") or community ("kimnt93.maker_rebate"). */
  name: string;
  feeBps: number;
  slippageBps: number;
  /** Highest leverage the profile allows. */
  leverageCap: number;
  /** null: the profile does not model funding, which is said so and never drawn as zero. */
  fundingBps: number | null;
  closeRule: string;
}

export interface SetupTime {
  /** The days the datasets hold. */
  dataStart: string;
  dataEnd: string;
  start: string;
  end: string;
  /** The bars the person may choose, the code's own first. */
  bars: string[];
  bar: string;
  /** The longest lookback, in bars: no signal exists before it. */
  warmupBars: number;
  /** The warmup comes from the code (the longest lookback) and cannot be edited. */
  warmupDerived: boolean;
  timezone: string;
}

export interface AlphaSetupSpec {
  name: string;
  /** One line: what the alpha does. */
  summary: string;
  params: SetupParam[];
  datasets: SetupDataset[];
  targets: SetupTarget[];
  time: SetupTime;
  /** Only when the code declares them; a single-leg alpha has none. */
  legs: SetupLeg[];
  /** Every profile the data allows, the ones the code starts with first. */
  profiles: SetupProfile[];
  chosenProfiles: string[];
  /** The symbols the matrix runs one by one (rows); one entry when the alpha runs a single symbol. */
  symbols: string[];
  /** The code gives each symbol its own values; otherwise the params are shared. */
  perSymbolParams: boolean;
  /** The code pools the results of several profiles into one number: refused. */
  pooledAcrossProfiles: boolean;
}

/** An alpha that declares nothing answers `declared: false`: the tab says what a declaration is. */
export type SetupAnswer = { declared: true; spec: AlphaSetupSpec } | { declared: false; spec: null };

// ------------------------------------------------------------------------------------------------ a run

export interface SetupRunRequest {
  alpha: string;
  /** One run with the values as they are, or the whole grid. */
  mode: "one" | "grid";
  values: Record<string, string>;
  grid: Record<string, { from: number; to: number }>;
  start: string;
  end: string;
  bar: string;
  profiles: string[];
  symbols: string[];
  trialsPerRun: number;
}

/** One cell of the matrix: a symbol under a profile. */
export type CellStatus =
  | { status: "queued" }
  | { status: "running"; done: number; total: number }
  | { status: "done"; sharpe: number; trials: number; best: string }
  | { status: "refused"; reason: string };

export interface SetupRunEvent {
  type: "cell" | "finished";
  /** `symbol|profile` */
  key?: string;
  cell?: CellStatus;
}

export interface AlphaSetupApi {
  /** `alphas setup`: the declaration of an alpha, or none. */
  show(name: string, signal?: AbortSignal): Promise<SetupAnswer>;
  /** Starts the run; its cells move through `subscribe`. */
  start(request: SetupRunRequest, signal?: AbortSignal): Promise<{ id: string }>;
  subscribe(id: string, onEvent: (event: SetupRunEvent) => void): () => void;
}
