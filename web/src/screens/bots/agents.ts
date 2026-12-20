import type { AgentStatus, AvatarArt } from "../../design/contract/agents";
import type { DepartmentRow } from "../../design/contract/bots";
import type { IconName, StatusTone } from "../../design/primitives";
import type { AgentItem, AgentsData } from "./agentsData";

// The state of the Agents list that is not data (UX11-34, design agents): the search, the filters, the sort, the grouping,
// the picks and the open questions; and the New agent form's. Pure, so a test checks it.

export const STATUS_WORD: Record<AgentStatus, string> = { idle: "Idle", replying: "Replying", off: "Off", paused: "Paused" };
export const STATUS_TONE: Record<AgentStatus, StatusTone> = { idle: "success", replying: "info", off: "muted", paused: "warning" };
export const STATUS_ICON: Record<AgentStatus, IconName> = { idle: "check", replying: "sparkles", off: "stop", paused: "pause" };
export const STATUS_ORDER: AgentStatus[] = ["replying", "idle", "paused", "off"];

export type AgentSortKey = "name" | "status" | "harness" | "last" | "sessions";

export interface RenewUi {
  id: string;
  phase: "confirm" | "renewing" | "failed";
  message: string | null;
}

export interface AgentsUi {
  query: string;
  /** null: the manual order (the chief of staff, then each department's members). */
  sort: { key: AgentSortKey | null; asc: boolean };
  status: AgentStatus[];
  /** The harness names kept (`claude`, `codex`); empty keeps all. */
  harness: string[];
  hideOff: boolean;
  hidePaused: boolean;
  /** Group by department: one table per department. */
  group: boolean;
  selected: string[];
  /** "Show more" after this many rows. */
  limit: number;
  /** The agent whose New session choices are open. */
  sessionFor: string | null;
  /** "Hire from templates": the template page above the table. */
  team: boolean;
  renew: RenewUi | null;
}

export const PAGE = 50;

export const initialAgentsUi: AgentsUi = {
  query: "",
  sort: { key: null, asc: true },
  status: [],
  harness: [],
  hideOff: false,
  hidePaused: false,
  group: false,
  selected: [],
  limit: PAGE,
  sessionFor: null,
  team: false,
  renew: null,
};

export type AgentsAction =
  | { type: "query"; value: string }
  | { type: "sort"; key: AgentSortKey | null }
  | { type: "status"; values: AgentStatus[] }
  | { type: "harness"; values: string[] }
  | { type: "hideOff"; on: boolean }
  | { type: "hidePaused"; on: boolean }
  | { type: "group"; on: boolean }
  | { type: "toggle"; id: string }
  | { type: "toggleAll"; ids: string[]; on: boolean }
  | { type: "clearSelection" }
  | { type: "more" }
  | { type: "clearFilters" }
  | { type: "sessionFor"; id: string | null }
  | { type: "team"; on: boolean }
  | { type: "askRenew"; id: string }
  | { type: "renewing" }
  | { type: "renewFailed"; message: string }
  | { type: "closeRenew" };

export function agentsReducer(ui: AgentsUi, action: AgentsAction): AgentsUi {
  switch (action.type) {
    case "query":
      return { ...ui, query: action.value, limit: PAGE };
    case "sort":
      return { ...ui, sort: ui.sort.key === action.key && action.key !== null ? { key: action.key, asc: !ui.sort.asc } : { key: action.key, asc: action.key !== "last" && action.key !== "sessions" } };
    case "status":
      return { ...ui, status: action.values, limit: PAGE };
    case "harness":
      return { ...ui, harness: action.values, limit: PAGE };
    case "hideOff":
      return { ...ui, hideOff: action.on };
    case "hidePaused":
      return { ...ui, hidePaused: action.on };
    case "group":
      return { ...ui, group: action.on };
    case "toggle":
      return { ...ui, selected: ui.selected.includes(action.id) ? ui.selected.filter((id) => id !== action.id) : [...ui.selected, action.id] };
    case "toggleAll":
      return { ...ui, selected: action.on ? [...new Set([...ui.selected, ...action.ids])] : ui.selected.filter((id) => !action.ids.includes(id)) };
    case "clearSelection":
      return { ...ui, selected: [] };
    case "more":
      return { ...ui, limit: ui.limit + PAGE };
    case "clearFilters":
      return { ...ui, query: "", status: [], harness: [], hideOff: false, hidePaused: false, limit: PAGE };
    case "sessionFor":
      return { ...ui, sessionFor: action.id };
    case "team":
      return { ...ui, team: action.on };
    case "askRenew":
      return { ...ui, sessionFor: null, renew: { id: action.id, phase: "confirm", message: null } };
    case "renewing":
      return ui.renew ? { ...ui, renew: { ...ui.renew, phase: "renewing", message: null } } : ui;
    case "renewFailed":
      return ui.renew ? { ...ui, renew: { ...ui.renew, phase: "failed", message: action.message } } : ui;
    case "closeRenew":
      return { ...ui, renew: null };
  }
}

/** Whether anything narrows the list. */
export const isFiltered = (ui: AgentsUi): boolean => ui.query.trim() !== "" || ui.status.length > 0 || ui.harness.length > 0 || ui.hideOff || ui.hidePaused;

function matches(agent: AgentItem, query: string): boolean {
  const needle = query.trim().toLowerCase();
  return needle === "" || [agent.name, agent.id, agent.role, agent.description].some((text) => text.toLowerCase().includes(needle));
}

const newest = (agent: AgentItem): string => agent.latest_session?.updated_at ?? "";

const COMPARE: Record<AgentSortKey, (a: AgentItem, b: AgentItem) => number> = {
  name: (a, b) => a.name.localeCompare(b.name),
  status: (a, b) => STATUS_ORDER.indexOf(a.status) - STATUS_ORDER.indexOf(b.status),
  harness: (a, b) => (a.harness.name ?? "~").localeCompare(b.harness.name ?? "~") || (a.model_name ?? "").localeCompare(b.model_name ?? ""),
  last: (a, b) => newest(a).localeCompare(newest(b)),
  sessions: (a, b) => a.sessions - b.sessions,
};

export interface AgentsPage {
  /** The rows after the filters and the sort, cut to the limit. */
  rows: AgentItem[];
  /** The agents that match, before the cut. */
  matched: number;
  /** The agents the workspace has. */
  total: number;
}

/** The agents after the search, the filters and the sort. The chief of staff stays first in the manual order. */
export function pageOf(view: AgentsData, ui: AgentsUi): AgentsPage {
  const kept = view.items.filter(
    (agent) =>
      matches(agent, ui.query) &&
      (ui.status.length === 0 || ui.status.includes(agent.status)) &&
      (ui.harness.length === 0 || (agent.harness.name !== null && ui.harness.includes(agent.harness.name))) &&
      !(ui.hideOff && agent.status === "off") &&
      !(ui.hidePaused && agent.status === "paused"),
  );
  const key = ui.sort.key;
  const sorted = key === null ? kept : [...kept].sort((a, b) => (ui.sort.asc ? 1 : -1) * COMPARE[key](a, b) || a.name.localeCompare(b.name));
  return { rows: sorted.slice(0, ui.limit), matched: sorted.length, total: view.items.length };
}

export interface AgentGroup {
  id: string;
  title: string;
  head: string | null;
  rows: AgentItem[];
}

/** The rows in one table per department: the chief of staff first, then each department, then the rest. */
export function groupsOf(rows: readonly AgentItem[], departments: readonly DepartmentRow[]): AgentGroup[] {
  const groups: AgentGroup[] = [];
  const chief = rows.filter((agent) => agent.kind === "father");
  if (chief.length > 0) {
    groups.push({ id: "chief", title: "Chief of staff", head: null, rows: chief });
  }
  const names = new Map(rows.map((agent) => [agent.id, agent.name]));
  for (const department of departments) {
    const own = rows.filter((agent) => agent.kind === "bot" && agent.department === department.id);
    if (own.length > 0) {
      groups.push({ id: department.id, title: department.name, head: department.head ? (names.get(department.head) ?? null) : null, rows: own });
    }
  }
  const known = new Set(departments.map((department) => department.id));
  const rest = rows.filter((agent) => agent.kind === "bot" && (agent.department === null || !known.has(agent.department)));
  if (rest.length > 0) {
    groups.push({ id: "none", title: "No department", head: null, rows: rest });
  }
  return groups;
}

/** The agents the owner has made or hired: the chief of staff is always there and does not count. */
export const teamSize = (view: AgentsData): number => view.items.filter((agent) => agent.kind === "bot").length;

// ---- New agent ---------------------------------------------------------------------------------------------------

export type CreatePhase = "ready" | "creating" | "failed";

/** A picture the person chose for the new agent: a PNG cropped in the browser, as a data address. */
export type PictureSrc = string | null;

export interface CreateForm {
  /** "template": the first step, a short list with search; "form": the simple form. */
  step: "template" | "form";
  source: "template" | "blank";
  /** The template picked, or null for a blank agent. */
  template: string | null;
  name: string;
  description: string;
  /** The harness name; null: the chat default. */
  harness: string | null;
  art: AvatarArt;
  picture: PictureSrc;
  query: string;
  /** Whether Create was tried: the words of a problem show only then. */
  tried: boolean;
  phase: CreatePhase;
  refusal: string | null;
}

export const blankArt = (name: string): AvatarArt => ({ style: 0, seed: name, tint: null, custom: null, picture: null });

export function emptyCreate(step: CreateForm["step"] = "template"): CreateForm {
  return { step, source: "template", template: null, name: "", description: "", harness: null, art: blankArt(""), picture: null, query: "", tried: false, phase: "ready", refusal: null };
}

export type CreateAction =
  | { type: "query"; value: string }
  | { type: "source"; value: "template" | "blank" }
  | { type: "blank" }
  | { type: "template"; id: string; name: string; description: string; harness: string | null; art: AvatarArt }
  | { type: "back" }
  | { type: "name"; value: string }
  | { type: "description"; value: string }
  | { type: "harness"; value: string | null }
  | { type: "art"; art: AvatarArt; picture: PictureSrc }
  | { type: "try" }
  | { type: "creating" }
  | { type: "failed"; message: string };

export function createReducer(form: CreateForm, action: CreateAction): CreateForm {
  switch (action.type) {
    case "query":
      return { ...form, query: action.value };
    case "source":
      return { ...form, source: action.value };
    case "blank":
      return { ...emptyCreate("form"), source: "blank" };
    case "template":
      return { ...emptyCreate("form"), source: "template", template: action.id, name: action.name, description: action.description, harness: action.harness, art: action.art };
    case "back":
      return { ...form, step: "template", phase: "ready", refusal: null, tried: false };
    case "name": {
      // The mark follows the name until the person picked a picture.
      const follows = form.art.seed === form.name;
      return { ...form, name: action.value, art: follows ? { ...form.art, seed: action.value } : form.art, refusal: null, phase: "ready" };
    }
    case "description":
      return { ...form, description: action.value };
    case "harness":
      return { ...form, harness: action.value };
    case "art":
      return { ...form, art: action.art, picture: action.picture };
    case "try":
      return { ...form, tried: true };
    case "creating":
      return { ...form, phase: "creating", refusal: null };
    case "failed":
      return { ...form, phase: "failed", refusal: action.message };
  }
}

/** The longest name `bots create` takes (Spec 31 section 2.2). */
export const NAME_MAX = 64;

/** What is wrong with the name, in words, or null. The id is made from the name and never shown. */
export function nameProblem(name: string, taken: readonly string[]): string | null {
  const text = name.trim();
  if (text === "") {
    return "Give it a name.";
  }
  if (taken.some((other) => other.trim().toLowerCase() === text.toLowerCase())) {
    return "An agent with this name already exists. Pick another name.";
  }
  if (text.length > NAME_MAX) {
    return `Keep the name to ${NAME_MAX} characters.`;
  }
  return null;
}
