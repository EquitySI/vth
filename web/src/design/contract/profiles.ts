// The data of Profiles (Spec 16 section 18.16, S-16, PC only) and the rules a profile holds (Spec 07
// sections 2 to 6 and 10). Field names and types are the schemas': `vt.profiles.list.v1` and
// `vt.profiles.validate.v1`. Fees are in basis points, sizes and prices as numbers, as `vth profiles list`
// sends them (these are rules, not money, so they are not Decimal strings).

/** A problem of a profile file, by field: `lot_size: must be > 0, got 0` (Spec 07 section 3). */
export interface ProfileProblem {
  field: string;
  message: string;
}

/** What is traded (planned, Spec 07 section 10.2). A row with no kind reads as `spot`. */
export type ProfileKind = "spot" | "stock" | "future";

/** The rules of one market profile once its file loaded. */
export interface ProfileFields {
  market_id: string;
  description: string | null;
  currency: string;
  timezone: string;
  allow_short: boolean;
  max_leverage: number;
  lot_size: number;
  min_qty: number;
  min_notional: number;
  tick_size: number | null;
  taker_fee_bps: number;
  maker_fee_bps: number;
}

/** `vt.profiles.list.v1` item. */
export interface ProfileRow {
  /** The file name without its extension; `market_id` of a profile that loads. */
  id: string;
  builtin: boolean;
  file: string;
  valid: boolean;
  /** Empty when the profile is valid. The spec types it `unknown[]`; the design reads `(field, message)` pairs
   * as Spec 07 section 3 says the CLI prints them. */
  problems: ProfileProblem[];
  /** Null when the file does not load. */
  profile: ProfileFields | null;
  kind: ProfileKind;
  /** The first 16 hex characters of the SHA-256 of the merged profile (Spec 07 section 10.1). */
  // GAP: no spec says what a file that does not load carries here; the design assumes an empty string.
  profile_hash: string;
  /** T+n, 0 to 5, for `stock` only; null for `spot` and `future`. */
  settlement_days: number | null;
}

export interface ProfilesContent {
  items: ProfileRow[];
}

/** A backtest's own `slippage_bps` when it names none (Spec 10 section 3). Slippage is not a profile field. */
export const BACKTEST_SLIPPAGE_BPS = 5;

/** `vt.profiles.validate.v1`: the answer for the YAML text sent on stdin, every problem at once (Spec 07 section 3,
 * Spec 16 section 7.4). The design sends a file path; the web sends the text (`profiles validate -`) as it does today,
 * so the answer names no path. */
export interface ProfileValidation {
  valid: boolean;
  problems: ProfileProblem[];
  /** The rules the file defines, when it is valid. */
  profile: ProfileFields | null;
}

export interface ProfilesApi {
  list(signal?: AbortSignal): Promise<ProfilesContent>;
  /** `profiles validate -` with the YAML text on stdin: lists its problems; changes nothing. */
  validate(yaml: string, signal?: AbortSignal): Promise<ProfileValidation>;
}
