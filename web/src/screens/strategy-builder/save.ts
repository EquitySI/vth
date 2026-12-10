import type { ErrorView } from "../../design/contract/common";

// The Save dialog of the results step: a new name or one of the strategies that exist, and a note.

export const NEW_STRATEGY = "";

export interface SaveModel {
  open: boolean;
  /** An existing strategy's name; NEW_STRATEGY for a new one. */
  target: string;
  name: string;
  note: string;
  saving: boolean;
  /** Of the last try: under the field they name, and summed up at the top. */
  problems: { field: string; message: string }[];
  /** A refusal that names no field. */
  error: ErrorView | null;
}

export const CLOSED: SaveModel = { open: false, target: NEW_STRATEGY, name: "", note: "", saving: false, problems: [], error: null };

export type SaveAction =
  | { type: "open" }
  | { type: "close" }
  | { type: "target"; target: string }
  | { type: "name"; name: string }
  | { type: "note"; note: string }
  | { type: "send" }
  | { type: "invalid"; problems: SaveModel["problems"] }
  | { type: "refused"; error: ErrorView };

export function saveReducer(state: SaveModel, action: SaveAction): SaveModel {
  switch (action.type) {
    case "open":
      return { ...state, open: true, problems: [], error: null };
    case "close":
      return state.saving ? state : { ...state, open: false };
    case "target":
      return { ...state, target: action.target, problems: [], error: null };
    case "name":
      return { ...state, name: action.name, problems: state.problems.filter((problem) => problem.field !== "name") };
    case "note":
      return { ...state, note: action.note };
    case "send":
      return { ...state, saving: true, problems: [], error: null };
    case "invalid":
      return { ...state, saving: false, problems: action.problems };
    case "refused":
      return { ...state, saving: false, problems: action.error.problems, error: action.error.problems.length > 0 ? null : action.error };
  }
}

/** The name rule of Spec 40 section 1, the same as an alpha's. */
export const NAME_RULE = "2 to 64 characters of a-z, 0-9 and _, starting with a letter.";
export const NAME_PATTERN = /^[a-z][a-z0-9_]{1,63}$/;

export const nameOf = (state: SaveModel) => (state.target === NEW_STRATEGY ? state.name.trim() : state.target);

export function nameProblems(state: SaveModel): SaveModel["problems"] {
  return NAME_PATTERN.test(nameOf(state)) ? [] : [{ field: "name", message: `name: ${NAME_RULE}` }];
}
