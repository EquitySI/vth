import type { PaletteAction, PaletteItem } from "../../design/contract/palette";
import { Palette, Text, type IconName, type PaletteGroup } from "../../design/primitives";
import { describeAddress } from "../workspace/addresses";
import { idsOf, kindWord, resultsOf, selectedOf, type PaletteUi } from "./palette";

// S-34: the Command palette (Spec 16 section 18.31), an overlay over every view on the PC. Type to filter the
// screens, the commands and what the pages cached; the arrow keys move, Enter runs, Escape closes. A command that
// halts an account asks first with the sheet of 18.19, the same as the top bar and Home (the container draws it). It
// sends no command while typing.

export interface CommandPaletteViewProps {
  entries: readonly PaletteItem[];
  /** The ids used last, newest first. */
  recent: readonly string[];
  ui: PaletteUi;
  onQuery: (value: string) => void;
  onSelect: (id: string) => void;
  onMove: (delta: 1 | -1, ids: readonly string[]) => void;
  /** Runs the entry with this id. */
  onRun: (id: string) => void;
  /** Closes the overlay. */
  onClose: () => void;
}

const ACTION_ICON: Record<PaletteAction, IconName> = {
  new_alpha: "plus",
  pair_phone: "phone",
  toggle_theme: "sun",
  show_jobs: "terminal",
  toggle_sidebar: "panelLeft",
  toggle_dock: "message",
  halt_account: "halt",
};

const KIND_ICON: Partial<Record<PaletteItem["kind"], IconName>> = {
  alpha: "flask",
  run: "chart",
  dataset: "database",
  bot: "bot",
};

function iconOf(entry: PaletteItem): IconName {
  if (entry.action !== null && entry.address === null) {
    return ACTION_ICON[entry.action];
  }
  const kind = KIND_ICON[entry.kind];
  if (kind) {
    return kind;
  }
  return entry.address === null ? "terminal" : describeAddress(entry.address).icon;
}

const HINTS = [
  { keys: ["↑", "↓"], label: "Move" },
  { keys: ["Enter"], label: "Run" },
  { keys: ["Esc"], label: "Close" },
];

export function CommandPaletteView(props: CommandPaletteViewProps) {
  const { entries, recent, ui } = props;
  const groups = resultsOf(entries, recent, ui.query);
  const ids = idsOf(groups);
  const selected = selectedOf(ui, groups);
  const shown: PaletteGroup[] = groups.map((group) => ({
    id: group.id,
    label: group.label,
    more: group.more ?? undefined,
    options: group.entries.map((entry) => ({
      id: entry.id,
      label: entry.label,
      detail: entry.detail ?? undefined,
      icon: iconOf(entry),
      kind: kindWord(entry.kind) ?? undefined,
      keys: entry.keys ?? undefined,
    })),
  }));
  const hasObjects = entries.some((entry) => kindWord(entry.kind) !== null);
  const query = ui.query.trim();
  return (
    <Palette
      label="Command palette"
      query={ui.query}
      onQuery={props.onQuery}
      placeholder="Search screens, commands, alphas, runs, datasets and agents"
      groups={shown}
      selected={selected}
      onSelect={props.onSelect}
      onRun={props.onRun}
      onMove={(delta) => props.onMove(delta, ids)}
      onRunSelected={() => (selected === null ? undefined : props.onRun(selected))}
      onClose={props.onClose}
      empty={
        <>
          <Text weight="medium">{`No result for "${query}"`}</Text>
          <Text size="sm" tone="muted">
            Try part of a name. The palette searches the screens, the commands, and the alphas, runs, datasets and agents you opened before.
          </Text>
        </>
      }
      note={
        hasObjects || query !== ""
          ? undefined
          : "Alphas, runs, datasets and agents show up here after you open their pages. Nothing is cached yet."
      }
      hints={HINTS}
    />
  );
}
