import type { ErrorView } from "../../design/contract/common";
import type { ConnectorField } from "../../design/contract/connectors";
import type { SignInStep } from "../../api/connectors";

// What the sign-in dialog holds: the step the venue asks for, the values typed for it, whether the answer is on its way.
// The values live here until the request returns and are cleared then (a secret is never kept longer).

export type SignInPhase = "reading" | "asking" | "sending" | "done";

export interface SignInUi {
  phase: SignInPhase;
  step: SignInStep | null;
  values: Record<string, string>;
  /** Under the fields: the checks made before sending, then what `connectors auth` refused. */
  problems: { field: string; message: string }[];
  refusal: string | null;
}

export const initialSignIn: SignInUi = { phase: "reading", step: null, values: {}, problems: [], refusal: null };

export type SignInAction =
  | { type: "step"; step: SignInStep }
  | { type: "value"; name: string; value: string }
  | { type: "invalid"; problems: SignInUi["problems"] }
  | { type: "sending" }
  | { type: "refused"; error: ErrorView }
  | { type: "done" };

export function signInReducer(ui: SignInUi, action: SignInAction): SignInUi {
  switch (action.type) {
    case "step":
      return { phase: "asking", step: action.step, values: chosen(action.step, {}), problems: [], refusal: null };
    case "value":
      return ui.phase === "asking"
        ? { ...ui, values: { ...ui.values, [action.name]: action.value }, problems: ui.problems.filter((problem) => problem.field !== action.name), refusal: null }
        : ui;
    case "invalid":
      return { ...ui, problems: action.problems, refusal: null };
    case "sending":
      return ui.phase === "asking" ? { ...ui, phase: "sending", problems: [], refusal: null } : ui;
    case "refused":
      // A refused one-time code or secret is typed again; what was chosen from a list stays chosen.
      return { ...ui, phase: ui.step ? "asking" : "reading", values: ui.step ? chosen(ui.step, ui.values) : {}, problems: action.error.problems, refusal: action.error.message };
    case "done":
      return { ...ui, phase: "done", values: {}, problems: [], refusal: null };
  }
}

/** What stays of the values when a step is asked (again): the choice of each list, its default when none was made. */
function chosen(step: SignInStep, values: Record<string, string>): Record<string, string> {
  const lists = step.fields.filter((field) => field.kind === "select" && !field.secret);
  return Object.fromEntries(lists.map((field) => [field.name, values[field.name] ?? field.default ?? ""] as const).filter(([, value]) => value !== ""));
}

/** The checks made before anything is sent: a required value is there and a pattern is matched (the service checks again). */
export function checkStep(step: SignInStep, values: Record<string, string>): { field: string; message: string }[] {
  const problems: { field: string; message: string }[] = [];
  for (const field of step.fields) {
    const value = (values[field.name] ?? "").trim();
    if (value === "") {
      if (field.required) {
        problems.push({ field: field.name, message: `${field.label} is required.` });
      }
    } else if (field.pattern !== null && !matches(field, value)) {
      problems.push({ field: field.name, message: field.help ? `${field.label} is not valid. ${field.help}` : `${field.label} is not valid.` });
    }
  }
  return problems;
}

function matches(field: ConnectorField, value: string): boolean {
  try {
    return new RegExp(field.pattern ?? "").test(value);
  } catch {
    // A pattern the browser cannot read is left to the service.
    return true;
  }
}
