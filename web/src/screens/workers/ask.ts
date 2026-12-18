import type { Worker } from "../../design/contract/workers";

// The two questions about one worker, on the list and on its page: give it another name, or revoke it. Pure, so the
// rules are tested: a name of 1 to 40 characters that no other machine has, and a revoke that waits for the worker's
// name typed out.

export const NAME_MAX = 40;

export type WorkerAsk =
  | { kind: "rename"; id: string; name: string; problem: string | null }
  | { kind: "revoke"; id: string; typed: string; problem: string | null }
  | null;

export type AskAction =
  | { type: "rename"; worker: Worker }
  | { type: "revoke"; worker: Worker }
  | { type: "name"; text: string }
  | { type: "typed"; text: string }
  | { type: "refused"; problem: string }
  | { type: "close" };

export function askReducer(ask: WorkerAsk, action: AskAction): WorkerAsk {
  switch (action.type) {
    case "rename":
      return { kind: "rename", id: action.worker.id, name: action.worker.name, problem: null };
    case "revoke":
      return { kind: "revoke", id: action.worker.id, typed: "", problem: null };
    case "name":
      return ask?.kind === "rename" ? { ...ask, name: action.text, problem: null } : ask;
    case "typed":
      return ask?.kind === "revoke" ? { ...ask, typed: action.text, problem: null } : ask;
    case "refused":
      return ask ? { ...ask, problem: action.problem } : ask;
    case "close":
      return null;
  }
}

/** Why a name cannot be saved, or null. `taken` are the names of the other machines (the main included). */
export function nameProblem(name: string, taken: readonly string[]): string | null {
  const trimmed = name.trim();
  if (trimmed === "") {
    return "Write a name.";
  }
  if (trimmed.length > NAME_MAX) {
    return `At most ${NAME_MAX} characters.`;
  }
  if (!/^[A-Za-z0-9._-]+$/.test(trimmed)) {
    return "Letters, digits, dot, dash and underscore only: the name is used in commands.";
  }
  if (taken.includes(trimmed)) {
    return `Another machine is called ${trimmed}.`;
  }
  return null;
}

/** Revoke is pressed only once the worker's name is typed exactly. */
export function revokeArmed(ask: WorkerAsk, worker: Worker | undefined): boolean {
  return ask?.kind === "revoke" && worker !== undefined && ask.typed.trim() === worker.name;
}

/** The cascade warning in words. */
export function revokeWarning(worker: Worker, running: number): string {
  const jobs = running > 0 ? `Jobs running on ${worker.name} (${running}) become unverifiable, then lost.` : `No job runs on ${worker.name} now.`;
  return `Revoking ends the connection now. ${jobs} Nothing on the main is deleted. To use this computer again it must be paired again with a new code.`;
}
