/** The `vth` commands of the profiles area: one function per command the UI uses. */
import type { ProfileFields, ProfileKind, ProfileProblem, ProfileRow, ProfilesApi, ProfileValidation } from "../design/contract/profiles";
import type { Schemas } from "./client";
import { run } from "./cli";
import { viewed } from "./settings";

type Obj = Record<string, unknown>;

export * from "./profiles-types";

// -- profiles ---------------------------------------------------------------------------------

export const profilesList = async () => (await run<{ items: Schemas["ProfileRow"][] }>(["profiles", "list"])).items;

export const validateProfile = (yaml: string) =>
  run<{ valid: boolean; problems: string[]; profile: Obj | null }>(["profiles", "validate", "-"], yaml);

// -- the screen's calls (`design/contract/profiles.ts`) ----------------------------------------------------------

const KINDS: readonly ProfileKind[] = ["spot", "stock", "future"];

const asText = (value: unknown, fallback: string): string => (typeof value === "string" ? value : fallback);
const asNumber = (value: unknown, fallback: number): number => (typeof value === "number" && Number.isFinite(value) ? value : fallback);

/** A problem line of `profiles list` or `validate` is `<field>: <message>`; a line with no such field is the
 * profile's own (a file that is not YAML, say). */
export function problemOf(line: unknown): ProfileProblem {
  const text = typeof line === "string" ? line : JSON.stringify(line);
  const cut = text.indexOf(": ");
  const field = cut > 0 ? text.slice(0, cut) : "";
  return /^[A-Za-z_][A-Za-z0-9_.[\]]*$/.test(field) ? { field, message: text.slice(cut + 2) } : { field: "profile", message: text };
}

/** The rules of a profile that loads; a field the answer lacks reads as the neutral value, never as a rule. */
export function fieldsOf(profile: Obj): ProfileFields {
  const tick = profile.tick_size;
  return {
    market_id: asText(profile.market_id, ""),
    description: typeof profile.description === "string" ? profile.description : null,
    currency: asText(profile.currency, ""),
    timezone: asText(profile.timezone, "UTC"),
    allow_short: profile.allow_short === true,
    max_leverage: asNumber(profile.max_leverage, 1),
    lot_size: asNumber(profile.lot_size, 0),
    min_qty: asNumber(profile.min_qty, 0),
    min_notional: asNumber(profile.min_notional, 0),
    tick_size: typeof tick === "number" && Number.isFinite(tick) ? tick : null,
    taker_fee_bps: asNumber(profile.taker_fee_bps, 0),
    maker_fee_bps: asNumber(profile.maker_fee_bps, asNumber(profile.taker_fee_bps, 0)),
  };
}

/** Where a profile file comes from (`services/dataset_tier.py`): built in or the person's own is official, a file a
 * plugin installed is community, with the plugin's owner and name. An older server sends none: official. */
export interface ProfileSource {
  tier: "official" | "community";
  owner: string | null;
  plugin: string | null;
}

/** A row of `profiles list` as the screen reads it: a row with no `kind` is `spot` (Spec 16 section 18.16), and a
 * `settlement_days` that is not a number is null, shown as "-", never 0. */
export function rowOf(row: Schemas["ProfileRow"] & Obj): ProfileRow & ProfileSource {
  const kind = KINDS.find((candidate) => candidate === row.kind) ?? "spot";
  const days = row.settlement_days;
  return {
    id: row.id,
    builtin: row.builtin,
    file: row.file,
    valid: row.valid,
    problems: (row.problems ?? []).map(problemOf),
    profile: row.profile ? fieldsOf(row.profile) : null,
    kind,
    profile_hash: asText(row.profile_hash, ""),
    settlement_days: kind === "stock" && typeof days === "number" ? days : null,
    tier: row.tier === "community" ? "community" : "official",
    owner: typeof row.owner === "string" && row.owner !== "" ? row.owner : null,
    plugin: typeof row.plugin === "string" && row.plugin !== "" ? row.plugin : null,
  };
}

/** The answer of `profiles validate -` as the dialog reads it. */
export function validationOf(answer: { valid: boolean; problems: unknown[]; profile: Obj | null }): ProfileValidation {
  return {
    valid: answer.valid === true,
    problems: (answer.problems ?? []).map(problemOf),
    profile: answer.profile ? fieldsOf(answer.profile) : null,
  };
}

/** The calls of the Profiles screen: the same two commands as before (`profiles list`, and `profiles validate -` with
 * the YAML on stdin). A command cannot be cancelled, so the screen's abort signal only stops it using the answer. */
export const profilesApi: ProfilesApi = {
  list: () => viewed(async () => ({ items: (await run<{ items: (Schemas["ProfileRow"] & Obj)[] }>(["profiles", "list"])).items.map(rowOf) }), "profiles list"),
  validate: (yaml) => viewed(async () => validationOf(await validateProfile(yaml)), "profiles validate"),
};
