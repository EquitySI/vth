import { HALT_WORDS } from "../../components/halt/HaltSheetView";
import type { ErrorView } from "../../design/contract/common";
import type { LiveAccount } from "../../design/contract/overview";
import type { PaletteGroupId, PaletteItem, PaletteKind } from "../../design/contract/palette";
import { canHalt } from "../overview/home";

// What the Command palette holds and how it reads: the text typed, the option the arrow keys are on, and the
// question of a command that asks before it runs. The lists are the ones the pages cached (Spec 16 section 18.31):
// searching them sends nothing. Everything here is pure, so filtering, moving and running are tested without a screen.

export type Phase = "idle" | "sending" | "failed";

export interface PaletteUi {
  query: string;
  /** The option the arrow keys are on: an entry id. When it is not shown, the first option is. */
  selected: string | null;
  /** The command whose question is open. */
  confirming: string | null;
  phase: Phase;
  error: ErrorView | null;
}

export const initialPalette: PaletteUi = { query: "", selected: null, confirming: null, phase: "idle", error: null };

export type PaletteStep =
  | { type: "query"; value: string }
  | { type: "select"; id: string }
  | { type: "move"; delta: 1 | -1; ids: readonly string[] }
  | { type: "ask"; id: string }
  | { type: "back" }
  | { type: "send" }
  | { type: "failed"; error: ErrorView };

export function paletteReducer(ui: PaletteUi, step: PaletteStep): PaletteUi {
  switch (step.type) {
    case "query":
      // A new search starts at its first result.
      return { ...ui, query: step.value, selected: null };
    case "select":
      return { ...ui, selected: step.id };
    case "move": {
      if (step.ids.length === 0) {
        return ui;
      }
      return { ...ui, selected: movedFrom(ui.selected, step.delta, step.ids) };
    }
    case "ask":
      return { ...ui, confirming: step.id, phase: "idle", error: null };
    case "back":
      // Back from the question to the list; a command that is on its way cannot be taken back.
      return ui.phase === "sending" ? ui : { ...ui, confirming: null, phase: "idle", error: null };
    case "send":
      return ui.confirming && ui.phase !== "sending" ? { ...ui, phase: "sending", error: null } : ui;
    case "failed":
      return ui.phase === "sending" ? { ...ui, phase: "failed", error: step.error } : ui;
  }
}

/** The option the arrow key lands on, from `current`: down from the last goes to the first, up from the first to the last. */
export function movedFrom(current: string | null, delta: 1 | -1, ids: readonly string[]): string {
  const first = ids[0] as string;
  const last = ids[ids.length - 1] as string;
  const at = current === null ? -1 : ids.indexOf(current);
  if (at === -1) {
    // Nothing is on yet (or what was on is no longer shown): the first option is on, so down moves to the second.
    return delta === 1 ? (ids[1] ?? first) : last;
  }
  const next = at + delta;
  if (next < 0) {
    return last;
  }
  return ids[next] ?? first;
}

export const GROUP_WORDS: Record<PaletteGroupId | "recent", string> = {
  recent: "Recent",
  go: "Go to",
  run: "Run",
  account: "Account",
  help: "Help",
};

/** One `halt_account` item for each account of the shell that is not halted (`can_halt`, Spec 16 section 13.1). */
export function haltItems(accounts: readonly LiveAccount[]): PaletteItem[] {
  return accounts.filter(canHalt).map((account) => ({
    id: `action:halt_account:${account.key}`,
    kind: "action",
    group: "account",
    label: `Halt ${account.key}`,
    detail: account.environment === "LIVE" ? "Stop new orders: live, real money" : "Stop new orders: sandbox, test money",
    address: null,
    action: "halt_account",
    keys: null,
    account: account.key,
    confirm: { title: `Halt ${account.key}?`, body: HALT_WORDS.stops, button: `Halt ${account.key}` },
  }));
}

const GROUP_ORDER: readonly PaletteGroupId[] = ["go", "run", "account", "help"];

export const KIND_WORDS: Record<PaletteKind, string> = {
  screen: "Screen",
  alpha: "Alpha",
  run: "Run",
  dataset: "Dataset",
  bot: "Agent",
  action: "Command",
};

/** Objects say what they are; a screen and a command are told by their group. */
export function kindWord(kind: PaletteKind): string | null {
  return kind === "alpha" || kind === "run" || kind === "dataset" || kind === "bot" ? KIND_WORDS[kind] : null;
}

/** How many of a group are drawn: few before anything is typed, more while the person narrows it down. */
export const RECENT_SHOWN = 4;
export const GROUP_SHOWN_EMPTY = 2;
export const GROUP_SHOWN_TYPING = 6;

export interface ShownGroup {
  id: PaletteGroupId | "recent";
  label: string;
  entries: PaletteItem[];
  /** Said under the group when more than these match. */
  more: string | null;
}

const WORD_BREAK = /[\s_:\-./]+/;

/** How well an entry matches every word typed, lower is better; null when one word is nowhere in it. */
export function scoreOf(entry: PaletteItem, words: readonly string[]): number | null {
  const label = entry.label.toLowerCase();
  const rest = `${entry.detail ?? ""} ${KIND_WORDS[entry.kind]} ${entry.account ?? ""}`.toLowerCase();
  let total = 0;
  for (const word of words) {
    if (label.startsWith(word)) {
      total += 0;
    } else if (label.split(WORD_BREAK).some((part) => part.startsWith(word))) {
      total += 1;
    } else if (label.includes(word)) {
      total += 2;
    } else if (rest.includes(word)) {
      total += 4;
    } else {
      return null;
    }
  }
  return total;
}

function ranked(entries: readonly PaletteItem[], words: readonly string[]): PaletteItem[] {
  if (words.length === 0) {
    return [...entries];
  }
  const scored = entries.flatMap((entry, index) => {
    const score = scoreOf(entry, words);
    return score === null ? [] : [{ entry, score, index }];
  });
  return scored.sort((a, b) => a.score - b.score || a.index - b.index).map((item) => item.entry);
}

const moreWords = (shown: number, total: number) => `Showing ${shown} of ${total}. Keep typing to narrow it down.`;

/** What the list shows for `query`: before anything is typed, the recent items and a few of each group; after, what
 * matches, best first, in its group. An item that is recent is shown once, under Recent. */
export function resultsOf(entries: readonly PaletteItem[], recent: readonly string[], query: string): ShownGroup[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const typing = words.length > 0;
  const groups: ShownGroup[] = [];
  const byId = new Map(entries.map((entry) => [entry.id, entry]));
  const used = new Set<string>();
  if (!typing) {
    const items = recent.flatMap((id) => {
      const found = byId.get(id);
      return found ? [found] : [];
    });
    const shown = items.slice(0, RECENT_SHOWN);
    if (shown.length > 0) {
      shown.forEach((entry) => used.add(entry.id));
      groups.push({ id: "recent", label: GROUP_WORDS.recent, entries: shown, more: null });
    }
  }
  const cap = typing ? GROUP_SHOWN_TYPING : GROUP_SHOWN_EMPTY;
  for (const id of GROUP_ORDER) {
    const found = ranked(
      entries.filter((entry) => entry.group === id && !used.has(entry.id)),
      words,
    );
    if (found.length > 0) {
      groups.push({
        id,
        label: GROUP_WORDS[id],
        entries: found.slice(0, cap),
        more: found.length > cap ? moreWords(cap, found.length) : null,
      });
    }
  }
  return groups;
}

/** The ids of every option shown, top to bottom: where the arrow keys go. */
export function idsOf(groups: readonly ShownGroup[]): string[] {
  return groups.flatMap((group) => group.entries.map((entry) => entry.id));
}

/** The option that is on: the one the keys moved to, or the first when none is shown. */
export function selectedOf(ui: PaletteUi, groups: readonly ShownGroup[]): string | null {
  const ids = idsOf(groups);
  return ui.selected !== null && ids.includes(ui.selected) ? ui.selected : (ids[0] ?? null);
}

export function entryOf(entries: readonly PaletteItem[], id: string | null): PaletteItem | null {
  return id === null ? null : (entries.find((entry) => entry.id === id) ?? null);
}

/** What running an entry does: ask first, open an address, or do an action. */
export type Run =
  | { kind: "ask" }
  | { kind: "open"; address: string }
  | { kind: "action"; action: NonNullable<PaletteItem["action"]> }
  | { kind: "none" };

export function runOf(entry: PaletteItem): Run {
  if (entry.confirm) {
    return { kind: "ask" };
  }
  if (entry.address !== null) {
    return { kind: "open", address: entry.address };
  }
  if (entry.action !== null) {
    return { kind: "action", action: entry.action };
  }
  return { kind: "none" };
}
