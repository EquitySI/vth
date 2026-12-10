import type { ErrorView } from "../../design/contract/common";
import type { BotListItem, BotTemplate, BotsView, DepartmentRow, HarnessOption, NewBotInput } from "../../design/contract/bots";

// The state of the Bots page that is not data: the search, how many rows are shown, the New bot dialog,
// and the groups the rows are drawn in. Pure, so the gallery builds a state with it and a test checks it.

/** The rows shown first, and added by each "Show more" (Spec 16 section 17.4). */
export const PAGE = 50;

export interface BotGroup {
  id: string;
  title: string;
  /** The department's head, or null. */
  head: string | null;
  items: BotListItem[];
}

const NO_DEPARTMENT = "none";

/** The chief of staff first, then each department with its head first, then the bots without a department. */
export function groupBots(view: BotsView): BotGroup[] {
  const chief = view.items.filter((bot) => bot.kind === "father");
  const groups: BotGroup[] = chief.length > 0 ? [{ id: "chief", title: "Chief of staff", head: null, items: chief }] : [];
  const byHead = (a: BotListItem, b: BotListItem) => Number(b.is_head) - Number(a.is_head);
  const nameOf = new Map(view.items.map((bot) => [bot.id, bot.name]));
  for (const department of view.departments) {
    const items = view.items.filter((bot) => bot.kind === "bot" && bot.department === department.id).sort(byHead);
    if (items.length > 0) {
      groups.push({ id: department.id, title: department.name, head: department.head ? (nameOf.get(department.head) ?? null) : null, items });
    }
  }
  const known = new Set(view.departments.map((department) => department.id));
  const rest = view.items.filter((bot) => bot.kind === "bot" && (bot.department === null || !known.has(bot.department)));
  if (rest.length > 0) {
    groups.push({ id: NO_DEPARTMENT, title: "No department", head: null, items: rest });
  }
  return groups;
}

export function matches(bot: BotListItem, query: string): boolean {
  const needle = query.trim().toLowerCase();
  return needle === "" || [bot.name, bot.id, bot.description].some((text) => text.toLowerCase().includes(needle));
}

export interface BotsPage {
  groups: BotGroup[];
  /** Bots that match the search. */
  matched: number;
  /** Bots drawn. */
  shown: number;
  total: number;
}

/** The groups after the search, cut to the first `limit` rows in display order. */
export function pageOf(view: BotsView, query: string, limit: number): BotsPage {
  const all = groupBots(view).map((group) => ({ ...group, items: group.items.filter((bot) => matches(bot, query)) }));
  const matched = all.reduce((sum, group) => sum + group.items.length, 0);
  let room = limit;
  const groups: BotGroup[] = [];
  for (const group of all) {
    if (room <= 0) {
      break;
    }
    const items = group.items.slice(0, room);
    room -= items.length;
    if (items.length > 0) {
      groups.push({ ...group, items });
    }
  }
  return { groups, matched, shown: Math.min(matched, limit), total: view.items.length };
}

/** The id of a new bot, made from its name (Spec 31 section 2.2: 2 to 32 characters of a-z, 0-9 and hyphens), numbered
 * while taken. `father` is the chief of staff's. A name with no Latin letter or digit becomes `bot`. The form never
 * asks for it. */
export function botIdOf(name: string, taken: readonly string[]): string {
  const slug = name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 28)
    .replace(/-+$/g, "");
  const base = slug.length >= 2 ? slug : "bot";
  let id = base;
  for (let at = 2; id === "father" || taken.includes(id); at += 1) {
    id = `${base}-${at}`;
  }
  return id;
}

export interface NewBotForm {
  /** null while the templates load. */
  templates: BotTemplate[] | null;
  harnesses: HarnessOption[];
  departments: DepartmentRow[];
  /** What the bot starts as: the first template until another is picked. */
  template: string | null;
  name: string;
  department: string | null;
  harness: string | null;
  /** The rest of the choices are shown. */
  more: boolean;
  /** What the command refused, by field. */
  problems: { field: string; message: string }[];
  refusal: string | null;
  sending: boolean;
}

export interface BotsUi {
  query: string;
  limit: number;
  form: NewBotForm | null;
}

export const initialBotsUi: BotsUi = { query: "", limit: PAGE, form: null };

export function emptyForm(departments: DepartmentRow[]): NewBotForm {
  return {
    templates: null,
    harnesses: [],
    departments,
    template: null,
    name: "",
    department: null,
    harness: null,
    more: false,
    problems: [],
    refusal: null,
    sending: false,
  };
}

export type BotsAction =
  | { type: "query"; value: string }
  | { type: "more" }
  | { type: "openNew"; departments: DepartmentRow[] }
  | { type: "templates"; templates: BotTemplate[]; harnesses: HarnessOption[] }
  | { type: "pick"; template: string }
  | { type: "more-choices" }
  | { type: "name"; value: string }
  | { type: "department"; value: string }
  | { type: "harness"; value: string }
  | { type: "sending" }
  | { type: "refused"; error: ErrorView }
  | { type: "closeNew" };

function edit(ui: BotsUi, change: Partial<NewBotForm>): BotsUi {
  return ui.form ? { ...ui, form: { ...ui.form, ...change, problems: [], refusal: null } } : ui;
}

export function botsReducer(ui: BotsUi, action: BotsAction): BotsUi {
  switch (action.type) {
    case "query":
      return { ...ui, query: action.value, limit: PAGE };
    case "more":
      return { ...ui, limit: ui.limit + PAGE };
    case "openNew":
      return { ...ui, form: emptyForm(action.departments) };
    case "templates":
      return ui.form ? { ...ui, form: { ...ui.form, templates: action.templates, harnesses: action.harnesses, template: ui.form.template ?? action.templates[0]?.id ?? null } } : ui;
    case "pick":
      return edit(ui, { template: action.template });
    case "more-choices":
      return ui.form ? { ...ui, form: { ...ui.form, more: !ui.form.more } } : ui;
    case "name":
      return edit(ui, { name: action.value });
    case "department":
      return edit(ui, { department: action.value === "" ? null : action.value });
    case "harness":
      return edit(ui, { harness: action.value === "" ? null : action.value });
    case "sending":
      return ui.form ? { ...ui, form: { ...ui.form, sending: true, problems: [], refusal: null } } : ui;
    case "refused":
      return ui.form
        ? { ...ui, form: { ...ui.form, sending: false, problems: action.error.problems, refusal: action.error.message } }
        : ui;
    case "closeNew":
      return { ...ui, form: null };
  }
}

/** What Create sends: only what was filled in (Spec 39 section 8.2), with the id made here from the name, or the
 * template's name when none was typed. */
export function inputOf(form: NewBotForm, taken: readonly string[]): { input: NewBotInput } | { problems: { field: string; message: string }[] } {
  const template = form.templates?.find((entry) => entry.id === form.template);
  if (!template) {
    return { problems: [{ field: "template", message: "Pick what it does." }] };
  }
  const name = form.name.trim();
  return { input: { template: template.id, id: botIdOf(name || template.name, taken), name, department: form.department, harness: form.harness } };
}

/** A conversation that was added to a bot while the page was open. */
export interface BotChange {
  id: string;
  name: string;
  title: string;
  at: string;
}
