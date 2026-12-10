import type { TemplateOption } from "../../design/contract/alphas";
import type { ErrorView } from "../../design/contract/common";
import type { MarketSymbols, Universe } from "../../design/contract/universe";
import type { ChoiceGroup } from "../../design/primitives";
import { EMPTY_UNIVERSE, resolveUniverse } from "../universe-shared/resolve";

// What New alpha keeps: the name typed, the template picked, and whether the file is being made. The
// checks on the name are the CLI's (`alphas new`: a lower-case identifier, not taken) run before it is asked.

/** The name of an alpha: a lower-case identifier (Spec 13, `alphas new`). */
export const NAME_PATTERN = /^[a-z][a-z0-9_]*$/;
export const NAME_LIMIT = 64;

/** The word in a template's code that stands for the name; the preview fills it in as the name is typed. */
/** The placeholder of a template, written with escapes so the portable check does not read it as an HTML tag. */
export const NAME_TOKEN = "\u003cname\u003e";

export interface NewAlphaLocal {
  name: string;
  /** The template picked; empty until the person picks one, which is the first of the list. */
  template: string;
  /** The data the alpha will read. */
  universe: Universe;
  creating: boolean;
  /** The refusal of the last Create alpha. */
  error: ErrorView | null;
}

export type NewAlphaAction =
  | { type: "name"; value: string }
  | { type: "template"; value: string }
  | { type: "universe"; value: Universe }
  | { type: "creating" }
  | { type: "failed"; error: ErrorView };

export function initialNewAlphaLocal(start: Partial<NewAlphaLocal> = {}): NewAlphaLocal {
  return { name: "", template: "", universe: EMPTY_UNIVERSE, creating: false, error: null, ...start };
}

export function newAlphaReducer(local: NewAlphaLocal, action: NewAlphaAction): NewAlphaLocal {
  switch (action.type) {
    case "name":
      return { ...local, name: action.value, error: null };
    case "template":
      return { ...local, template: action.value, error: null };
    case "universe":
      return { ...local, universe: action.value, error: null };
    case "creating":
      return { ...local, creating: true, error: null };
    case "failed":
      return { ...local, creating: false, error: action.error };
  }
}

/** What is wrong with the name, in words, or null: an empty name is not wrong yet, only not enough. */
export function nameError(name: string, taken: readonly string[]): string | null {
  if (name === "") {
    return null;
  }
  if (!NAME_PATTERN.test(name)) {
    return /^[0-9]/.test(name)
      ? "Start with a letter."
      : /[A-Z]/.test(name)
        ? "Use lower-case letters only."
        : "Use lower-case letters, digits and underscores only, and start with a letter.";
  }
  if (name.length > NAME_LIMIT) {
    return `Use at most ${NAME_LIMIT} characters.`;
  }
  return taken.includes(name) ? `An alpha named ${name} exists already. Pick another name.` : null;
}

export const symbolCount = (universe: Universe, markets: readonly MarketSymbols[]): number => resolveUniverse(universe, markets).chosen.length;

/** A name that is free and at least one symbol of data. */
export function canCreate(local: NewAlphaLocal, taken: readonly string[], markets: readonly MarketSymbols[]): boolean {
  return local.name !== "" && nameError(local.name, taken) === null && !local.creating && symbolCount(local.universe, markets) > 0;
}

/** The template that is picked: the one chosen, else the first. */
export function pickedTemplate(templates: readonly TemplateOption[], local: Pick<NewAlphaLocal, "template">): TemplateOption | null {
  return templates.find((template) => template.id === local.template) ?? templates[0] ?? null;
}

/** The name the preview is asked for: the one typed once it is a free name, else a stand-in, so the file is shown as it will be. */
export const PREVIEW_NAME = "new_alpha";

export function previewName(name: string, taken: readonly string[]): string {
  return name !== "" && nameError(name, taken) === null ? name : PREVIEW_NAME;
}

/** The templates an alpha over a universe takes (`alphas new --template`, Spec 27 section 15.7: `blank`, `trend`, `mean_reversion`
 * or `cross_sectional`), in the order they are offered; the file each writes is read with `alphas new --show`. */
export const TEMPLATES: readonly TemplateOption[] = [
  { id: "blank", label: "Blank", detail: "A flat position until you write the rule", group: "Start from", code: "" },
  { id: "trend", label: "Trend", detail: "Follow the EMA trend of each symbol, long or short", group: "Start from", code: "" },
  { id: "mean_reversion", label: "Mean reversion", detail: "Fade the stretch of each symbol from its recent mean", group: "Start from", code: "" },
  { id: "cross_sectional", label: "Cross-section", detail: "Long the strongest, short the weakest of every symbol", group: "Start from", code: "" },
];

/** The templates in their groups, in the order they come. */
export function groupsOf(templates: readonly TemplateOption[]): ChoiceGroup[] {
  const groups: ChoiceGroup[] = [];
  for (const template of templates) {
    const option = { value: template.id, label: template.label, detail: template.detail };
    const known = groups.find((group) => group.label === template.group);
    if (known) {
      known.options.push(option);
    } else {
      groups.push({ label: template.group, options: [option] });
    }
  }
  return groups;
}
