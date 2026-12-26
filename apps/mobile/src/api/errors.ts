import type { Envelope } from "./transport";

export type RemoteErrorKind =
  | "UNAUTHORIZED"
  | "FORBIDDEN_COMMAND"
  | "PAIR_CODE_INVALID"
  | "PAIR_RATE_LIMITED"
  | "TOO_MANY_CALLS"
  | "NOT_FOUND"
  | "CALL_NOT_FOUND"
  | "INVALID_REQUEST"
  | "SERVER"
  | "BAD_RESPONSE"
  | "TIMEOUT"
  | "NETWORK"
  | "ABORTED"
  | "CERTIFICATE";

/** Shown when the PC's certificate is not the one saved at pairing (Spec 30 section 5.9.4). */
export const CERTIFICATE_MESSAGE =
  "The PC presented a different certificate. If its addresses changed or its certificate was renewed, pair again.";

/** A request with the token of a pairing that the PC ended, or that was forgotten on this device. */
export const UNPAIRED_MESSAGE = "This device was unpaired on the computer. Pair it again.";

export class RemoteError extends Error {
  constructor(
    public kind: RemoteErrorKind,
    message: string,
    public status = 0,
    public details: Record<string, string> = {},
    public retryAfterS = 0
  ) {
    super(message);
    this.name = "RemoteError";
  }
}

/** A command that ran and failed (`ok: false` envelope). `code` is the CLI error code. */
export class CommandError extends Error {
  constructor(
    public code: string,
    message: string,
    public problems: string[] = []
  ) {
    super(message);
    this.name = "CommandError";
  }
}

export function unwrap<T>(envelope: Envelope<T>): T {
  if (envelope.ok && envelope.data !== undefined) {
    return envelope.data;
  }
  const code = envelope.error?.code || "COMMAND_ERROR";
  const msg = envelope.error?.message || "Command failed";
  const problems = envelope.error?.details?.problems || [];
  throw new CommandError(code, msg, problems);
}
