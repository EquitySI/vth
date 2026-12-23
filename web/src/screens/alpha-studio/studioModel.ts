import type { Problem, ValidateResult } from "../../design/contract/alphas";
import type { ErrorView } from "../../design/contract/common";
import type { CodeMark } from "../../design/primitives";

// What the Code tab of the alpha page keeps: the file as it was read, what Lint and Validate said about it, the lines of
// the backtest Run started, and what the person set (the open check, how many problems are drawn, the chosen line).
// Every change is a pure function or an action of one reducer.

/** The checks under the code. The metrics of a run are the Results tab's. */
export type CheckTab = "problems" | "validate" | "output";

export const CHECK_TABS: readonly CheckTab[] = ["problems", "validate", "output"];

/** The check an address names (?panel=validate); undefined lets the file decide. */
export function panelOf(query: URLSearchParams): CheckTab | undefined {
  return CHECK_TABS.find((tab) => tab === query.get("panel"));
}

/** Problems drawn at first, and added by each "Show more": 120 warnings do not make a 120-row list. */
export const PROBLEM_PAGE = 50;

export function errorCount(problems: readonly Problem[]): number {
  return problems.filter((problem) => problem.severity === "error").length;
}

export function warningCount(problems: readonly Problem[]): number {
  return problems.filter((problem) => problem.severity === "warning").length;
}

/** The problems in the order of the file, the first `pages` pages of them. */
export function visibleProblems(problems: readonly Problem[], pages: number): { rows: Problem[]; total: number } {
  const ordered = [...problems].sort((a, b) => a.line - b.line || a.column - b.column);
  return { rows: ordered.slice(0, pages * PROBLEM_PAGE), total: ordered.length };
}

/** The marks in the gutter: all of them, so a line past the first page still shows its mark. */
export function marksOf(problems: readonly Problem[]): CodeMark[] {
  return problems.map((problem) => ({ line: problem.line, severity: problem.severity, message: problem.message }));
}

/** Why Run is off, in words, or null when it can start. A lint error blocks it (Spec 16 section 18.7). */
export function runBlock(problems: readonly Problem[]): string | null {
  const errors = errorCount(problems);
  return errors === 0 ? null : `Fix ${errors === 1 ? "the error" : `the ${errors} errors`} under Problems first.`;
}

/** The lines of a backtest with one more: an empty line and a repeat of the last one add nothing. */
export function withLine(output: readonly string[], line: string): string[] {
  return line === "" || output[output.length - 1] === line ? [...output] : [...output, line];
}

export type CodeCall = "lint" | "validate";

export interface CodeLocal {
  problems: Problem[];
  /** The answer of Validate for the file that is shown; null until it was asked. */
  validate: ValidateResult | null;
  /** The check the person opened; null lets the file decide: Problems when Lint found any, else Output. */
  check: CheckTab | null;
  problemPages: number;
  /** The line a problem pointed to, drawn as chosen in the code. */
  chosenLine: number | null;
  busy: Record<CodeCall, boolean>;
  failed: { what: CodeCall; error: ErrorView } | null;
}

export type CodeAction =
  | { type: "read" }
  | { type: "check"; check: CheckTab }
  | { type: "moreProblems" }
  | { type: "chooseLine"; line: number }
  | { type: "started"; what: CodeCall }
  | { type: "linted"; problems: Problem[]; asked: boolean }
  | { type: "validated"; result: ValidateResult }
  | { type: "failed"; what: CodeCall; error: ErrorView }
  | { type: "clearFailed" };

export function initialCodeLocal(check: CheckTab | null = null): CodeLocal {
  return { problems: [], validate: null, check, problemPages: 1, chosenLine: null, busy: { lint: false, validate: false }, failed: null };
}

export function codeReducer(local: CodeLocal, action: CodeAction): CodeLocal {
  switch (action.type) {
    case "read":
      // Another version of the file: what was said about the old one is gone; the open check stays.
      return { ...initialCodeLocal(local.check) };
    case "check":
      return { ...local, check: action.check };
    case "moreProblems":
      return { ...local, problemPages: local.problemPages + 1 };
    case "chooseLine":
      return { ...local, chosenLine: action.line };
    case "started":
      return { ...local, busy: { ...local.busy, [action.what]: true }, failed: null, ...(action.what === "validate" ? { check: "validate" as const } : {}) };
    case "linted":
      return { ...local, problems: action.problems, busy: { ...local.busy, lint: false }, ...(action.asked ? { check: "problems" as const } : {}) };
    case "validated":
      return { ...local, validate: action.result, busy: { ...local.busy, validate: false } };
    case "failed":
      return { ...local, busy: { ...local.busy, [action.what]: false }, failed: { what: action.what, error: action.error } };
    case "clearFailed":
      return { ...local, failed: null };
  }
}

export function checkOf(local: CodeLocal): CheckTab {
  return local.check ?? (local.problems.length > 0 ? "problems" : "output");
}
