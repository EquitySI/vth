import type {
  Environment,
  FitCandidate,
  FitCorrelation,
  FitWarning,
  GateName,
  Outcome,
  Period,
  Severity,
  StrategyRow,
  WeightMethod,
} from "../../design/contract/strategies";
import type { Tone } from "../../design/primitives";
import { formatCount, plural } from "../shared/format";

// The words of the strategy screens (Spec 16 sections 18.36 to 18.39), in one place. A state, a severity or an
// outcome is always a word; the tone only repeats it.

const METHOD: Record<WeightMethod, string> = { equal: "equal weight", inverse_vol: "inverse volatility", risk_parity: "risk parity" };

/** "risk parity". `capital` gives it as a choice of a list: "Risk parity". */
export function methodName(method: WeightMethod, capital = false): string {
  const name = METHOD[method];
  return capital ? `${name.charAt(0).toUpperCase()}${name.slice(1)}` : name;
}

export const versionName = (strategy: string, version: number) => `${strategy}@${version}`;

export function parseVersion(ref: string): { strategy: string; version: number } | null {
  const found = /^([^@]+)@(\d+)$/.exec(ref);
  return found ? { strategy: found[1] ?? "", version: Number(found[2]) } : null;
}

export const membersText = (count: number) => plural(count, "member");

/** "@3: 5 members, risk parity, binance_spot_1d 1d, binance_spot" */
export function versionLine(newest: Pick<StrategyRow["newest"], "version" | "members" | "method" | "dataset" | "interval" | "profile">): string {
  return `@${newest.version}: ${membersText(newest.members)}, ${methodName(newest.method)}, ${newest.dataset} ${newest.interval}, ${newest.profile}`;
}

export const environmentWord = (environment: Environment) => (environment === "LIVE" ? "Live" : "Sandbox");

/** "binance:main, Live, @2" */
export const accountRunsText = (row: { account: string; environment: Environment; version: number }) =>
  `${row.account}, ${environmentWord(row.environment)}, @${row.version}`;

export const severityWord = (severity: Severity) => (severity === "warning" ? "Warning" : "Note");
export const severityTone = (severity: Severity): Tone => (severity === "warning" ? "warning" : "info");

/** "1 warning, 2 notes"; "No warnings". */
export function warningSummary(warnings: readonly FitWarning[]): string {
  const warned = warnings.filter((warning) => warning.severity === "warning").length;
  const noted = warnings.length - warned;
  return [warned > 0 ? plural(warned, "warning") : "", noted > 0 ? plural(noted, "note") : ""].filter(Boolean).join(", ") || "No warnings";
}

/** Warnings before notes, each group in the order the fit gave. */
export const bySeverity = (warnings: readonly FitWarning[]): FitWarning[] =>
  [...warnings].sort((a, b) => Number(a.severity === "info") - Number(b.severity === "info"));

export const OUTCOME_WORD: Record<Outcome, string> = {
  member: "Member",
  duplicate: "Duplicate",
  unknown: "Unknown",
  zero_volatility: "No movement",
  below_floor: "Below the floor",
};

export const outcomeTone = (outcome: Outcome): Tone => (outcome === "member" ? "success" : outcome === "unknown" ? "warning" : "muted");

/** The recent correlation of a pair of the matrix; null when unknown or not in it. */
export function correlationOfPair(correlation: FitCorrelation, a: string, b: string, which: "recent" | "full" = "recent"): number | null {
  return correlation[which][correlation.alphas.indexOf(a)]?.[correlation.alphas.indexOf(b)] ?? null;
}

/** "Member", "Duplicate of trend_atr (0.81)", "Unknown: 100 of 120 days", "No movement", "Below the floor". */
export function outcomeText(
  candidate: Pick<FitCandidate, "alpha" | "next" | "duplicate_of" | "days">,
  context: { correlation: FitCorrelation; minDays: number },
): string {
  if (candidate.next === "duplicate" && candidate.duplicate_of) {
    const value = correlationOfPair(context.correlation, candidate.alpha, candidate.duplicate_of);
    return `Duplicate of ${candidate.duplicate_of}${value === null ? "" : ` (${value.toFixed(2)})`}`;
  }
  if (candidate.next === "unknown") {
    return `Unknown: ${formatCount(candidate.days)} of ${formatCount(context.minDays)} days`;
  }
  return OUTCOME_WORD[candidate.next];
}

const GATE: Record<GateName, string> = {
  reproducible: "Reproducible",
  results_shown: "Results shown",
  paper_stage: "Paper stage",
  sandbox_stage: "Sandbox stage",
  shadow_stage: "Shadow stage",
  holdout_looked_at: "Holdout looked at",
  trade_diff: "Trade diff",
  limits: "Limits",
  no_open_orders: "No open orders",
};

export const gateName = (gate: GateName) => GATE[gate];
export const gateWord = (ok: boolean) => (ok ? "Passed" : "Not passed");

/** The smallest cap the kept members allow: "5 members: a cap of 0.20 or more". */
export function capHint(members: number): string {
  if (members <= 1) {
    return `${membersText(members)}: no cap applies`;
  }
  return `${membersText(members)}: a cap of ${(Math.ceil(100 / members) / 100).toFixed(2)} or more`;
}

/** The note under every setting of the Combine step (Spec 40 section 12). */
export const defaultNote = (value: string | number) => `${value} (default, not validated)`;

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "30 Nov 2026" */
export function dayText(date: string): string {
  const [year = "", month = "1", day = "1"] = date.slice(0, 10).split("-");
  return `${Number(day)} ${MONTHS[Number(month) - 1] ?? ""} ${year}`;
}

/** "4 Oct 2021 to 31 May 2026, 1,701 days" */
export const periodText = (period: Period) => `${dayText(period.start)} to ${dayText(period.end)}, ${plural(period.days, "day")}`;

/** The viewer's zone as the clock of their machine has it: "ICT" and 420 minutes east of UTC. */
export function viewerZone(at: Date): { name: string; minutes: number } {
  const name = new Intl.DateTimeFormat("en-US", { timeZoneName: "short" }).formatToParts(at).find((part) => part.type === "timeZoneName")?.value ?? "UTC";
  return { name, minutes: -at.getTimezoneOffset() };
}

/** A time of day the viewer's way and in UTC: "08 Dec 2026 07:00 ICT / 00:00 UTC" (Spec 16 section 18.39). */
export function barTimeText(iso: string, zone: { name: string; minutes: number } = viewerZone(new Date(iso))): string {
  const utc = new Date(iso);
  const local = new Date(utc.getTime() + zone.minutes * 60_000);
  const two = (n: number) => String(n).padStart(2, "0");
  const clock = (date: Date) => `${two(date.getUTCHours())}:${two(date.getUTCMinutes())}`;
  const date = (d: Date) => `${two(d.getUTCDate())} ${MONTHS[d.getUTCMonth()] ?? ""} ${d.getUTCFullYear()}`;
  const utcDate = date(utc) === date(local) ? "" : `${date(utc)} `;
  return `${date(local)} ${clock(local)} ${zone.name} / ${utcDate}${clock(utc)} UTC`;
}

/** The fixed label of a Returns view: what it is not. It stays on every screen that shows one. */
export const RETURNS_LABEL = "No profile and no combined weights. Research only. Cannot run on an account.";

/** What a warning's code means, for the two a reader meets first. */
export const WARNING_MEANING: Record<string, string> = {
  oos_before_design: "Results dated inside the design period: they test the selection, not the members.",
  holdout_seen: "The holdout overlaps one looked at before: it is no longer clean.",
};
