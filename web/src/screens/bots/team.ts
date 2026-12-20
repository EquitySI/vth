import type { AgentTemplate } from "../../design/contract/agentTemplates";

// The state of the template page and the Hire dialog (UX11-34, design agent-templates and agent-hire) that is not data. Pure.

export type HirePhase = "confirm" | "hiring" | "partial" | "done" | "failed";

export interface HireUi {
  phase: HirePhase;
  /** The templates being hired, in order. */
  ids: string[];
  /** How many have been tried. */
  done: number;
  /** The ones that could not be made (the `partial` and `failed` phases). */
  failed: string[];
  /** How many were made. */
  hired: number;
  /** The wait on one of them is long. */
  slow: boolean;
  /** What the PC said when the last one was refused, word for word. */
  message: string | null;
}

export interface TeamUi {
  query: string;
  /** "Pick one": the cards are picked and "Hire n" hires them. */
  pick: boolean;
  picked: string[];
  hire: HireUi | null;
}

export const initialTeamUi: TeamUi = { query: "", pick: false, picked: [], hire: null };

export type TeamAction =
  | { type: "query"; value: string }
  | { type: "pick"; on: boolean }
  | { type: "toggle"; id: string }
  | { type: "confirm"; ids: string[] }
  | { type: "hiring"; done: number; total: number }
  | { type: "slow" }
  | { type: "result"; hired: number; failed: string[]; total: number; message?: string | null | undefined }
  | { type: "close" };

export function teamReducer(ui: TeamUi, action: TeamAction): TeamUi {
  switch (action.type) {
    case "query":
      return { ...ui, query: action.value };
    case "pick":
      return { ...ui, pick: action.on, picked: action.on ? ui.picked : [] };
    case "toggle":
      return { ...ui, picked: ui.picked.includes(action.id) ? ui.picked.filter((id) => id !== action.id) : [...ui.picked, action.id] };
    case "confirm":
      return { ...ui, hire: { phase: "confirm", ids: action.ids, done: 0, failed: [], hired: 0, slow: false, message: null } };
    case "hiring":
      return ui.hire ? { ...ui, hire: { ...ui.hire, phase: "hiring", done: action.done, slow: false } } : ui;
    case "slow":
      return ui.hire ? { ...ui, hire: { ...ui.hire, slow: true } } : ui;
    case "result":
      return ui.hire
        ? {
            ...ui,
            hire: {
              ...ui.hire,
              phase: action.failed.length === 0 ? "done" : action.hired === 0 ? "failed" : "partial",
              done: action.total,
              failed: action.failed,
              hired: action.hired,
              slow: false,
              message: action.message ?? null,
            },
          }
        : ui;
    case "close":
      return { ...ui, hire: null };
  }
}

/** The roles that can be hired. */
export const hireable = (items: readonly AgentTemplate[]): AgentTemplate[] => items.filter((entry) => entry.available);

/** The departments of the hireable roles, in order of first appearance. */
export function departmentsOf(items: readonly AgentTemplate[]): string[] {
  return [...new Set(hireable(items).map((entry) => entry.department))];
}

/** The roles that match a search, with how many the catalog holds. */
export function filterTemplates<T extends { items: readonly AgentTemplate[]; total: number }>(view: T, query: string): T {
  const words = query.trim().toLowerCase();
  return words === "" ? view : { ...view, items: view.items.filter((entry) => [entry.name, entry.job, entry.department].some((text) => text.toLowerCase().includes(words))) };
}
