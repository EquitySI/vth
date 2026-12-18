import type { ReactNode } from "react";
import { useT } from "../../i18n";
import { Icon } from "./icons";
import css from "./tradingcells.module.css";

// The parts of a row of Orders and Positions. They are drawn in a `DataTable` cell and carry no figure of their own:
// a number is always the screen's own text.

/** Buy or Sell: the word and an arrow, tinted. */
export function SideChip({ side }: { side: "BUY" | "SELL" }) {
  const t = useT();
  return (
    <span className={css.chip} data-side={side}>
      <Icon name={side === "BUY" ? "arrowUp" : "arrowDown"} size={14} />
      <span>{t(side === "BUY" ? "Buy" : "Sell")}</span>
    </span>
  );
}

export interface TypeChipProps {
  /** "Market", "Limit", "ATO". */
  label: string;
  /** What the type is, said on hover. */
  title?: string | undefined;
  /** A type the app does not send yet. */
  example?: boolean | undefined;
}

export function TypeChip({ label, title, example }: TypeChipProps) {
  const t = useT();
  return (
    <span className={css.chip} data-type data-example={example || undefined} title={title}>
      <span>{label}</span>
      {example ? <span className={css.example}>{t("Example")}</span> : null}
    </span>
  );
}

export interface CellFillProps {
  /** The number as the screen writes it. */
  children: ReactNode;
  /** 0 to 1: how far the target has filled. */
  ratio: number;
}

/** A right-aligned number with a thin bar under it. The bar is drawn for the eye only. */
export function CellFill({ children, ratio }: CellFillProps) {
  const share = Math.max(0, Math.min(1, ratio));
  return (
    <span className={css.fill}>
      <span className={css.figure}>{children}</span>
      {share > 0 ? (
        <span className={css.track} aria-hidden="true">
          <span className={css.bar} data-whole={share >= 1 || undefined} style={{ width: `${share * 100}%` }} />
        </span>
      ) : null}
    </span>
  );
}

export interface CellToggleProps {
  /** The visible words: "binance:main" or "2 accounts". */
  children: ReactNode;
  expanded: boolean;
  onPress: () => void;
  /** The button's name; it starts with the visible words. */
  label: string;
  /** 0 only when the row has the focus. */
  tab?: 0 | -1 | undefined;
  /** A plain word beside a chevron, not a name. */
  plain?: boolean | undefined;
  /** Rows under it are indented. */
  indent?: boolean | undefined;
}

/** The button that opens and closes the rows under a row: a chevron and the words. */
export function CellToggle({ children, expanded, onPress, label, tab = -1, plain, indent }: CellToggleProps) {
  return (
    <button type="button" className={css.toggle} data-plain={plain || undefined} aria-expanded={expanded} aria-label={label} tabIndex={tab} onClick={onPress}>
      {indent ? <span className={css.indent} aria-hidden="true" /> : null}
      <Icon name={expanded ? "chevronDown" : "chevronRight"} size={14} />
      <span className={css.toggleText}>{children}</span>
    </button>
  );
}

/** A word that stands under the first column of a row of a group: it moves the account's name in. */
export function CellIndent({ children }: { children: ReactNode }) {
  return (
    <span className={css.indentLine}>
      <span className={css.indent} aria-hidden="true" />
      <span className={css.toggleText}>{children}</span>
    </span>
  );
}

/** The line under a table that says what an example value is. */
export function TableNote({ children }: { children: ReactNode }) {
  return <p className={css.note}>{children}</p>;
}
