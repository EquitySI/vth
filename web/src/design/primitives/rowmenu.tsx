import { Menu, type MenuGroup } from "./menu";
import css from "./rowmenu.module.css";

// The "..." at the end of a row: Open, the verbs of the row, Copy id. It shows when the row is pointed at or has the
// focus (and while it is open), and the keyboard reaches it from the row: Tab from a row goes to its menu.

export interface RowMenuProps {
  /** "Actions of run r_5a0b9c12". */
  label: string;
  groups: MenuGroup[];
  /** A promise it returns, or the reads the pick starts, show a spinner on the row's menu button until the answer arrives. */
  onPick: (id: string) => unknown;
  /** The action of an item is on its way (forced: the gallery). */
  busy?: boolean | undefined;
  /** 0 when the row has the focus; -1 leaves the menu out of the tab order of the other rows. */
  tab?: 0 | -1 | undefined;
  defaultOpen?: boolean | undefined;
}

export function RowMenu({ label, groups, onPick, busy, tab = 0, defaultOpen }: RowMenuProps) {
  return (
    <span className={css.wrap}>
      <Menu label={label} groups={groups} onPick={onPick} busy={busy} icon="more" iconOnly look="ghost" align="end" tab={tab} defaultOpen={defaultOpen} />
    </span>
  );
}
