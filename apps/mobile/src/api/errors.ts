import type { ErrorView } from "../design/contract/common";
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

/** A request, or the first word of an answer, took too long. A page that changes something says that it is not confirmed. */
export const TIMEOUT_MESSAGE = "The PC did not answer in time.";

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

const RETRYABLE = new Set(["NETWORK", "TIMEOUT", "SERVER", "TOO_MANY_CALLS"]);

/** The error of a call as the screen shows it: the CLI's message and problems verbatim, and the command's path. An agent
 * that is set up at the computer alone (the chief of staff, a department head) has a code of its own. */
export function errorViewOf(error: unknown, args: readonly string[]): ErrorView {
  const command = args.filter((part) => !part.startsWith("-")).slice(0, 2).join(" ") || null;
  if (error instanceof CommandError) {
    return {
      code: error.code,
      message: error.message,
      problems: error.problems.map((message) => ({ field: "", message })),
      retryable: false,
      command,
    };
  }
  if (error instanceof RemoteError && error.kind === "FORBIDDEN_COMMAND" && error.details.reason === "agent") {
    return { code: "FORBIDDEN_AGENT", message: "Set this on the computer.", problems: [], retryable: false, command };
  }
  if (error instanceof RangeError) {
    return { code: "USAGE", message: "A name, a text or a model cannot start with a hyphen.", problems: [], retryable: false, command };
  }
  if (error instanceof RemoteError) {
    return { code: error.kind, message: error.message, problems: [], retryable: RETRYABLE.has(error.kind), command };
  }
  return { code: "NETWORK", message: "Cannot reach the PC.", problems: [], retryable: true, command };
}
