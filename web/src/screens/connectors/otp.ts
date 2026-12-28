import type { AuthStep } from "../../api/connectors";
import type { ErrorView } from "../../design/contract/common";

// The code a venue asks for (a challenge step of its auth plan): what the person typed, the way it was sent, and what the
// venue said about the last try. Shared by the Add connection dialog and the Connect dialog of an account. Pure, so it is
// tested without a screen. A code is never kept anywhere but here, and only while the dialog is open.

export interface ChallengeWay {
  value: string;
  label: string;
}

/** A challenge as the venue declares it (`connectors auth` answers with the step). */
export interface Challenge {
  id: string;
  /** The field the code goes in ("otp", "passcode"). */
  codeField: string;
  /** The field that chooses how the code is sent ("otp_type"); null when the venue has one way. */
  wayField: string | null;
  way: string;
  ways: ChallengeWay[];
  digits: number;
  /** When the code ends; null when the venue gives no time. */
  expires_at: string | null;
  /** The venue sends a code when asked with no code (the code field is optional): Resend works at any time. Otherwise a
   * new code can be asked only once this one ended. */
  sendable: boolean;
  description: string;
  hint: string | null;
}

/** The venue's way words are its own data; the two DNSE ones read better as words. */
const WAY_WORD: Record<string, string> = { email_otp: "Email", smart_otp: "Smart OTP", sms_otp: "SMS" };

/** A way of sending a code in words; one the page does not know is shown as the venue names it. */
export const wayWord = (value: string): string => WAY_WORD[value] ?? value;

export function challengeOf(step: AuthStep): Challenge {
  const code = step.fields.find((field) => field.kind === "otp") ?? step.fields.find((field) => field.secret) ?? step.fields[0];
  const way = step.fields.find((field) => field.kind === "select" && field.name !== code?.name);
  const digits = Number(/\{(\d+)\}/.exec(code?.pattern ?? "")?.[1] ?? "6");
  const options = way?.options ?? [];
  return {
    id: step.id,
    codeField: code?.name ?? "otp",
    wayField: way?.name ?? null,
    way: way?.default ?? options[0] ?? "",
    ways: options.map((value) => ({ value, label: wayWord(value) })),
    digits: Number.isFinite(digits) && digits > 0 ? digits : 6,
    expires_at: step.expires_at ?? null,
    sendable: code !== undefined && !code.required,
    description: step.description,
    hint: step.hint ?? null,
  };
}

/** The values one `connectors auth --fields-file -` sends for a code: the code and the way it came by. */
export function codeInputs(challenge: Challenge, code: string, way: string): Record<string, string> {
  return { ...(challenge.wayField ? { [challenge.wayField]: way } : {}), [challenge.codeField]: code };
}

export interface CodeEntry {
  challenge: Challenge;
  /** The way the next Resend uses. */
  way: string;
  code: string;
  /** The venue refused the code: its words. */
  wrong: string | null;
  /** The venue said the code ended, before the clock did. */
  ended: boolean;
  busy: "verify" | "resend" | null;
  /** A new code was sent: said until the next action. */
  resent: boolean;
  /** A code is on its way or in the venue's app. False for a venue that sends one only when asked, until it was. */
  sent: boolean;
}

export type CodeAction =
  | { type: "way"; way: string }
  | { type: "code"; value: string }
  | { type: "verifying" }
  | { type: "resending" }
  | { type: "sent"; challenge: Challenge }
  | { type: "refused"; error: ErrorView };

export function startCode(challenge: Challenge): CodeEntry {
  return { challenge, way: challenge.way, code: "", wrong: null, ended: false, busy: null, resent: false, sent: !challenge.sendable };
}

/** The error codes of `connectors auth` for a code that ended. */
export const isExpired = (error: Pick<ErrorView, "code">): boolean => error.code === "CONNECTOR_CHALLENGE_EXPIRED" || error.code === "OTP_EXPIRED";

export function codeReducer(entry: CodeEntry, action: CodeAction): CodeEntry {
  switch (action.type) {
    case "way":
      return entry.busy ? entry : { ...entry, way: action.way };
    case "code":
      // Only digits, as many as the venue says; a new code takes the complaint about the old one away.
      return entry.busy ? entry : { ...entry, code: action.value.replace(/\D/g, "").slice(0, entry.challenge.digits), wrong: null, resent: false };
    case "verifying":
      return { ...entry, busy: "verify", wrong: null, resent: false };
    case "resending":
      return { ...entry, busy: "resend", wrong: null, resent: false };
    case "sent":
      return { ...startCode(action.challenge), way: entry.way, resent: true, sent: true };
    case "refused":
      return isExpired(action.error) ? { ...entry, busy: null, ended: true, wrong: null, code: "" } : { ...entry, busy: null, wrong: action.error.message, code: "" };
  }
}

/** Seconds left of the code; 0 once it ended, by the clock or by what the venue said; null when the venue gives no time. */
export function secondsLeft(entry: CodeEntry, now: Date): number | null {
  if (entry.ended) {
    return 0;
  }
  const ends = entry.challenge.expires_at;
  return ends === null ? null : Math.max(0, Math.ceil((Date.parse(ends) - now.getTime()) / 1000));
}

export const hasEnded = (entry: CodeEntry, now: Date): boolean => secondsLeft(entry, now) === 0;

/** Whether Verify can be pressed: every digit typed, the code alive, nothing on its way. */
export function canVerify(entry: CodeEntry, now: Date): boolean {
  return entry.busy === null && entry.code.length === entry.challenge.digits && !hasEnded(entry, now);
}

/** Whether Resend can be pressed: the venue sends a code on request, or this one ended. */
export function canResend(entry: CodeEntry, now: Date): boolean {
  return entry.busy === null && (entry.challenge.sendable || hasEnded(entry, now));
}

export function wayLabel(challenge: Challenge, way: string): string {
  return challenge.ways.find((item) => item.value === way)?.label ?? way;
}
