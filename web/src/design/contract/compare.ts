import type { Run, SeriesPoint } from "./runs";

// The data of Compare runs (Spec 16 section 18.10, S-10). Field names and types are the schema's
// (`vt.runs.compare.v1`, argv `runs compare ID ID ... --max-points 600`; the phone sends 400, Spec 30
// section 6.10.5). Metrics are numbers as the CLI sends them; one that cannot be computed is null, never 0.

export interface CompareRun {
  id: string;
  alpha: string;
  // The metrics line (Spec 16 section 17.5) reads its seven keys from here.
  metrics: Record<string, number | null>;
  // GAP: the spec's entry has only id, alpha and metrics. Two runs on different data are hardly
  // comparable, so the table names each run's dataset and profile (both are in `runs show`).
  dataset: string;
  profile: string;
}

/** One run's equity, rebased so that its first value is 1. */
export interface CompareCurve {
  id: string;
  points: SeriesPoint[];
}

export interface CompareView {
  /** 2 to 6 runs (the phone: 3), in the order the person asked for them. */
  runs: CompareRun[];
  curves: CompareCurve[];
  // GAP: `runs compare` fails as a whole with NOT_FOUND when one id does not exist. The design compares
  // the runs that do exist and names the others, so the server (or the client, by asking again without
  // the id the error names) hands back the ids it could not find here.
  missing: string[];
}

/** A run the Add run dialog offers: a finished backtest (`runs list --state succeeded --kind backtest`). */
export type CompareCandidate = Pick<Run, "id" | "alpha" | "created" | "dataset" | "profile" | "metrics">;

export interface CompareApi {
  /** The runs and their rebased curves; `maxPoints` is 600 on the PC and the tablet, 400 on the phone. */
  compare(ids: string[], maxPoints: number, signal?: AbortSignal): Promise<CompareView>;
  /** The finished runs Add run offers, newest first. */
  candidates(signal?: AbortSignal): Promise<CompareCandidate[]>;
}
