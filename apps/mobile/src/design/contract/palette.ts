import type { LiveAccount } from "./overview";

// The data of the Command palette (Spec 16 section 18.31, S-34, PC only). Its source is the cached lists of
// the Alpha library, Runs, Datasets and Bots, the shell's accounts (18.1) and the fixed actions: it sends no command
// of its own while typing, and a list that is not cached yet is left out, not loaded. So the palette has no loading,
// slow or error state; only the one command it can run (halt) is a call.

export type PaletteKind = "screen" | "alpha" | "run" | "dataset" | "bot" | "action";

export type PaletteAction = "new_alpha" | "pair_phone" | "toggle_theme" | "show_jobs" | "toggle_sidebar" | "toggle_dock" | "halt_account";

export type PaletteGroupId = "go" | "run" | "account" | "help";

/** The question a command asks before it runs: the sheet of Spec 16 section 18.19. */
export interface PaletteConfirm {
  title: string;
  /** What it does. */
  body: string;
  /** The button that runs it: "Halt binance:main". */
  button: string;
}

export interface PaletteItem {
  /** Stable: "alpha:mom_demo", "action:show_jobs"; the recent list keeps it. */
  id: string;
  kind: PaletteKind;
  /** Go to, Run, Account, Help. */
  group: PaletteGroupId;
  label: string;
  detail: string | null;
  /** Opens this address in the main view. */
  address: string | null;
  action: PaletteAction | null;
  /** The shortcut that does the same, one key per item: ["Ctrl", "J"]. */
  keys: string[] | null;
  /** The account a `halt_account` item names. */
  account: string | null;
  /** Asked before the action runs. */
  confirm: PaletteConfirm | null;
}

export interface PaletteApi {
  /** The cached lists and the fixed actions. Nothing is loaded for the palette: a list not cached yet is missing.
   * The `halt_account` items are built from the shell's accounts. */
  entries: () => PaletteItem[];
  /** `connectors halt KEY`: the one command the palette sends, after its confirmation. */
  haltAccount: (key: string, signal?: AbortSignal) => Promise<LiveAccount>;
}
