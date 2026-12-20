import type { MethodCheck, MethodProblem } from "../../../api/strategies";
import type { CodeMark } from "../../../design/primitives";

// The code method of the Combine step: the template it started from, the source, the tab shown and what the last check
// said. A check is one request with one answer; nothing runs and nothing is saved (D-124).

export type CodeTab = "editor" | "params" | "sample";
export const CODE_TABS: readonly { id: CodeTab; label: string }[] = [
  { id: "editor", label: "Editor" },
  { id: "params", label: "Params" },
  { id: "sample", label: "Sample check" },
];

/** The problems shown at first, and the step of Show more. */
export const PROBLEM_PAGE = 10;

/** The words of the badges and of the line under them. */
export const CHECK_ONLY_BADGE = "Check only (D-124)";
export const NEVER_RUN = "Never run";
export const CHECK_ONLY = "You can check a method written as code here. It is read, never run, here or on the PC: it cannot be fitted, saved as a version or assigned.";

export interface CodeModel {
  /** The template the source started from; null before one is chosen. */
  template: string | null;
  source: string;
  tab: CodeTab;
  phase: "idle" | "checking" | "failed";
  /** The check has run for over 10 seconds. */
  slow: boolean;
  result: MethodCheck | null;
  /** The source the result was made from, so a later change is known. */
  checked: string | null;
  error: string | null;
  /** The line a problem pointed to. */
  chosenLine: number | null;
  pages: number;
}

export type CodeAction =
  | { type: "template"; id: string; source: string }
  | { type: "tab"; tab: CodeTab }
  | { type: "source"; source: string }
  | { type: "send" }
  | { type: "slow" }
  | { type: "checked"; source: string; result: MethodCheck }
  | { type: "failed"; message: string }
  | { type: "line"; line: number }
  | { type: "more" };

export const START: CodeModel = { template: null, source: "", tab: "editor", phase: "idle", slow: false, result: null, checked: null, error: null, chosenLine: null, pages: 1 };

export function codeReducer(model: CodeModel, action: CodeAction): CodeModel {
  switch (action.type) {
    case "template":
      return { ...START, template: action.id, source: action.source, tab: model.tab };
    case "tab":
      return { ...model, tab: action.tab };
    case "source":
      return { ...model, source: action.source, chosenLine: null };
    case "send":
      return model.phase === "checking" ? model : { ...model, phase: "checking", slow: false, error: null };
    case "slow":
      return model.phase === "checking" ? { ...model, slow: true } : model;
    case "checked":
      return { ...model, phase: "idle", slow: false, error: null, result: action.result, checked: action.source, chosenLine: null, pages: 1 };
    case "failed":
      return { ...model, phase: "failed", slow: false, error: action.message };
    case "line":
      return { ...model, chosenLine: action.line, tab: "editor" };
    case "more":
      return { ...model, pages: model.pages + 1 };
  }
}

export const isChecking = (model: CodeModel) => model.phase === "checking";

/** The result belongs to an older text. */
export const isStale = (model: CodeModel) => model.result !== null && model.checked !== model.source;

/** The hash holds only while the source is the one that passed. */
export const pinnedHash = (model: CodeModel): string | null => (model.result?.hash && model.checked === model.source ? model.result.hash : null);

/** Why Save is off: the hash first, then the check-only rule. */
export function saveReason(model: CodeModel): string {
  if (pinnedHash(model) === null) {
    return model.result?.hash && model.checked !== model.source
      ? "The source changed after the check, so its hash no longer holds. Check again."
      : "The source has no hash yet. A hash is pinned when a check passes.";
  }
  return "A code method is check only (D-124): it cannot be saved as a version.";
}

export const errorCount = (problems: readonly MethodProblem[]) => problems.filter((problem) => problem.severity === "error").length;
export const warningCount = (problems: readonly MethodProblem[]) => problems.filter((problem) => problem.severity === "warning").length;

/** The marks in the gutter of the code as checked. */
export const marksOf = (problems: readonly MethodProblem[]): CodeMark[] =>
  problems.map((problem) => ({ line: problem.line, severity: problem.severity, message: problem.message }));

/** The problems in the order of the file, the first `pages` pages of them. */
export function visibleProblems(problems: readonly MethodProblem[], pages: number): { rows: MethodProblem[]; total: number } {
  const ordered = [...problems].sort((a, b) => a.line - b.line || a.column - b.column);
  return { rows: ordered.slice(0, PROBLEM_PAGE * pages), total: ordered.length };
}

/** A default as the Params tab shows it; a parameter with none is refused by the check. */
export const defaultText = (value: unknown): string => (value === null || value === undefined || value === "" ? "" : typeof value === "string" ? value : JSON.stringify(value));
