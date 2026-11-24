/**
 * Error presentation for the connector screens (Spec 30 section 6.8).
 *
 * A scope refusal keeps its exact `FORBIDDEN_COMMAND` code and the fix line, never a spinner;
 * a command error keeps the CLI message and problems verbatim.
 */
import { CommandError } from "../../api/errors";
import { scopeRefusal } from "./api";

export interface ErrorView {
  message: string;
  problems: string[];
}

export function errorView(error: unknown): ErrorView {
  const refusal = scopeRefusal(error);
  if (refusal) {
    return { message: refusal.code, problems: [refusal.message, refusal.fix] };
  }
  if (error instanceof CommandError) {
    return {
      message: error.message,
      problems: [`Code: ${error.code}`, ...error.problems],
    };
  }
  return {
    message: error instanceof Error ? error.message : "Request failed",
    problems: [],
  };
}

/** One line for a card that still has data, e.g. a failed orders refresh. */
export function errorLine(error: unknown): string {
  const refusal = scopeRefusal(error);
  if (refusal) {
    return `${refusal.code}: ${refusal.message} ${refusal.fix}`;
  }
  if (error instanceof CommandError) {
    return `${error.code}: ${error.message}`;
  }
  return error instanceof Error ? error.message : "Request failed";
}
