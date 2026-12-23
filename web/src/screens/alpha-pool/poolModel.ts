import type { PoolEvent, PoolSuggestion, PoolView } from "../../design/contract/alphas";

// What the Alpha pool keeps besides the data: how many suggestions are drawn, and the members that changed
// while the pool was open. The ticks themselves belong to the Library, which asks for the pool by name.

/** Suggestions drawn at first, and added by each "Show more". */
export const SUGGESTION_PAGE = 10;

/** The curves drawn beside the pool's own: the chart has six series colours, so it names five members. */
export const CHART_MEMBERS = 5;

/** Above this the grid scrolls inside itself, its names and numbers kept in view. */
export const GRID_ROWS = 12;

export interface PoolLocal {
  suggestionLimit: number;
}

export type PoolAction = { type: "moreSuggestions" } | { type: "resetSuggestions" };

export function initialPoolLocal(): PoolLocal {
  return { suggestionLimit: SUGGESTION_PAGE };
}

export function poolReducer(local: PoolLocal, action: PoolAction): PoolLocal {
  switch (action.type) {
    case "moreSuggestions":
      return { ...local, suggestionLimit: local.suggestionLimit + SUGGESTION_PAGE };
    case "resetSuggestions":
      return { ...local, suggestionLimit: SUGGESTION_PAGE };
  }
}

export interface PoolModel {
  view: PoolView;
  /** Members whose backtest changed while the pool was open. */
  fresh: Record<string, "updated">;
}

export function modelOf(view: PoolView): PoolModel {
  return { view, fresh: {} };
}

/** A member's run finished: the whole pool is the new one, and the member that changed is marked. */
export function applyPoolEvent(model: PoolModel, event: PoolEvent): PoolModel {
  return {
    view: event.view,
    fresh: { ...model.fresh, ...Object.fromEntries(event.changed.map((name) => [name, "updated" as const])) },
  };
}

/** The members in both reads whose backtest is another one: `alphas pool` names the run each member's return comes from. */
export function changedMembers(before: PoolView, after: PoolView): string[] {
  const runs = new Map(before.members.map((member) => [member.alpha, member.run]));
  return after.members.filter((member) => runs.has(member.alpha) && runs.get(member.alpha) !== member.run).map((member) => member.alpha);
}

/** The ticked alphas the pool left out: they have no backtest to take a return from. */
export function leftOut(requested: readonly string[], view: PoolView): string[] {
  return requested.filter((name) => !view.alphas.includes(name));
}

export function visibleSuggestions(view: PoolView, limit: number): { rows: PoolSuggestion[]; total: number } {
  return { rows: view.suggestions.slice(0, limit), total: view.suggestions.length };
}

/** The members drawn as their own curve. */
export function chartMembers(view: PoolView): string[] {
  return view.alphas.slice(0, CHART_MEMBERS);
}

export interface Pair {
  a: string;
  b: string;
  value: number;
}

/** The two members that move most alike, and the two that move most against each other, for the sentence under the grid. */
export function extremePairs(view: PoolView): { together: Pair | null; against: Pair | null } {
  let together: Pair | null = null;
  let against: Pair | null = null;
  view.alphas.forEach((a, row) => {
    view.alphas.forEach((b, column) => {
      const value = view.matrix[row]?.[column];
      if (column <= row || value === null || value === undefined) {
        return;
      }
      if (value > 0 && (together === null || value > together.value)) {
        together = { a, b, value };
      }
      if (value < 0 && (against === null || value < against.value)) {
        against = { a, b, value };
      }
    });
  });
  return { together, against };
}

export function hasGrid(view: PoolView): boolean {
  return view.alphas.length >= 2;
}
