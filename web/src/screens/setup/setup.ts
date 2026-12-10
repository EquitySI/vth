import type { SetupView } from "../../design/contract/setup";

// What the Setup screen does with its data (Spec 16 section 18.29), as pure functions: what the form starts
// with, what is wrong with a path, which of the three situations the program is in, and the form's reducer.

export type Verdict = "none" | "answers" | "silent";

/** `cli` null is the empty state; a `cli` with no `version` is the error state; both answer is ready. */
export function verdictOf(view: SetupView): Verdict {
  if (view.cli === null) {
    return "none";
  }
  return view.version === null ? "silent" : "answers";
}

export function isEmptySetup(view: SetupView): boolean {
  return view.cli === null;
}

function hasControlCharacter(text: string): boolean {
  return [...text].some((char) => {
    const code = char.codePointAt(0) ?? 32;
    return code < 32 || (code >= 127 && code < 160);
  });
}

/** What is wrong with the program path, in words that say what to do; null when nothing is. */
export function programProblem(cli: string): string | null {
  const text = cli.trim();
  if (text === "") {
    return "Type the path of the vth program. Run which vth in a terminal to find it.";
  }
  if (hasControlCharacter(text)) {
    return "Remove the control characters from the path.";
  }
  return null;
}

export function homeProblem(home: string): string | null {
  const text = home.trim();
  if (text === "") {
    return "Type the home folder, or keep the one the app suggests.";
  }
  if (hasControlCharacter(text)) {
    return "Remove the control characters from the path.";
  }
  return null;
}

// ---- the form ----

export interface SetupForm {
  cli: string;
  home: string;
  /** A save and check runs: the fields are locked. */
  busy: boolean;
  /** The save failed: what the desktop app said. The values stay as they were typed. */
  problem: string | null;
  /** A problem under each field is shown only after a first try to save. */
  tried: boolean;
}

export type SetupAction =
  | { type: "loaded"; view: SetupView }
  | { type: "cli"; value: string }
  | { type: "home"; value: string }
  | { type: "invalid" }
  | { type: "saving" }
  | { type: "saved"; view: SetupView }
  | { type: "failed"; message: string };

export function formOf(view: SetupView | null): SetupForm {
  return { cli: view?.cli ?? "", home: view?.home ?? "", busy: false, problem: null, tried: false };
}

export function canSave(form: SetupForm): boolean {
  return !form.busy && programProblem(form.cli) === null && homeProblem(form.home) === null;
}

export function setupForm(form: SetupForm, action: SetupAction): SetupForm {
  switch (action.type) {
    case "loaded":
      return formOf(action.view);
    case "cli":
      return { ...form, cli: action.value, problem: null };
    case "home":
      return { ...form, home: action.value, problem: null };
    case "invalid":
      return { ...form, tried: true };
    case "saving":
      return { ...form, busy: true, problem: null, tried: true };
    case "saved":
      return { ...formOf(action.view), tried: false };
    case "failed":
      return { ...form, busy: false, problem: action.message };
  }
}

/** The steps of a save and check, for the progress list. */
export const CHECK_STEPS = [
  { id: "save", label: "Save the program and the home folder" },
  { id: "run", label: "Run the program with the version command" },
  { id: "read", label: "Read its answer" },
] as const;
