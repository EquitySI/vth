import type { SetupParamRow } from "../../../api/alphas";
import { TRIAL_CAP } from "../../../api/research";
import type { OptimizeOptions } from "../../../design/contract/optimize";
import { initialDraft, type FormDraft, type FormModel, type ParamDraft } from "../../optimize/form";
import { fmt } from "../setup/setupModel";

// The Optimize tab of one alpha: the form of an optimization filled from what the alpha's code declares. A parameter the
// code gives a grid is searched over that grid by its step; one with bounds only waits at its default with its bounds
// ready as the range; one the code gives no bounds stays fixed, its range empty: nothing is invented.

const numeric = (param: SetupParamRow) => param.kind === "int" || param.kind === "float";

/** The row of one parameter, from its declaration. */
export function paramFromSpec(draft: ParamDraft, declared: SetupParamRow | undefined): ParamDraft {
  if (!declared || !numeric(declared) || declared.min === null || declared.max === null) {
    return { ...draft, mode: "fixed", from: "", to: "", step: "" };
  }
  const step = declared.step ?? (declared.kind === "int" ? 1 : null);
  const gridded = declared.grid_from !== null && declared.grid_to !== null && step !== null;
  return {
    ...draft,
    mode: gridded ? "range" : "fixed",
    from: fmt(declared.grid_from ?? declared.min),
    to: fmt(declared.grid_to ?? declared.max),
    step: step === null ? "" : fmt(step),
  };
}

/** The form of the alpha's optimization: the period of its data, the first profile its setup takes, and its parameters as
 * the code declares them. */
export function draftFromSpec(options: OptimizeOptions, name: string, params: readonly SetupParamRow[], profile: string | null): FormDraft {
  const base = initialDraft(options, name);
  const byName = new Map(params.map((param) => [param.name, param]));
  return {
    ...base,
    profile: profile !== null && options.profiles.includes(profile) ? profile : base.profile,
    params: base.params.map((draft) => paramFromSpec(draft, byName.get(draft.name))),
  };
}

/** What the declaration says of one parameter: its type, its default and the bounds it may move in. */
export function declaredText(declared: SetupParamRow | undefined): string {
  if (!declared) {
    return "";
  }
  const bounds = declared.min !== null && declared.max !== null ? `, ${fmt(declared.min)} to ${fmt(declared.max)}${declared.step !== null ? ` step ${fmt(declared.step)}` : ""}` : ", no bounds";
  return `${declared.kind}, default ${String(declared.default)}${bounds}`;
}

export interface TabLocal {
  /** The settings and Start are open. */
  studioOpen: boolean;
  /** The grid makes more trials than the cap: the question is open with this many. */
  capAsk: number | null;
}

export type TabAction = { type: "toggleStudio" } | { type: "askCap"; trials: number } | { type: "closeCap" };

export function tabReducer(local: TabLocal, action: TabAction): TabLocal {
  switch (action.type) {
    case "toggleStudio":
      return { ...local, studioOpen: !local.studioOpen };
    case "askCap":
      return { ...local, capAsk: action.trials };
    case "closeCap":
      return { ...local, capAsk: null };
  }
}

/** Start asks first when the grid makes more trials than the cap. */
export function needsCapAnswer(model: FormModel): number | null {
  return model.preview.kind === "ok" && model.preview.combinations > TRIAL_CAP ? model.preview.combinations : null;
}
