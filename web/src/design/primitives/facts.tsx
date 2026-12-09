import { useId, useState, type ReactNode } from "react";
import { useDevice } from "./device";
import css from "./facts.module.css";
import { Icon } from "./icons";

export interface Fact {
  label: string;
  value: string;
  /** A line under the value: how it was estimated, what it means. */
  note?: string | undefined;
  mono?: boolean | undefined;
}

/** Labels and values, one pair a line, for a narrow side panel. */
export function FactList({ items }: { items: readonly Fact[] }) {
  return (
    <dl className={css.facts}>
      {items.map((item) => (
        <div key={item.label} className={css.fact}>
          <dt className={css.term}>{item.label}</dt>
          <dd className={css.definition} data-mono={item.mono || undefined}>
            {item.value}
            {item.note ? <span className={css.note}>{item.note}</span> : null}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export interface FactSectionProps {
  title: string;
  children: ReactNode;
  defaultOpen?: boolean | undefined;
}

/** A part of a facts panel: a heading that opens and closes what is under it. */
export function FactSection({ title, children, defaultOpen = true }: FactSectionProps) {
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  const { platform } = useDevice();
  return (
    <div className={css.section}>
      <h2 className={css.heading}>
        <button
          type="button"
          className={css.toggle}
          data-touch={platform === "app" || undefined}
          aria-expanded={open}
          aria-controls={id}
          onClick={() => setOpen((value) => !value)}
        >
          <Icon name={open ? "chevronDown" : "chevronRight"} size={14} />
          <span>{title}</span>
        </button>
      </h2>
      <div id={id} className={css.body} hidden={!open}>
        {children}
      </div>
    </div>
  );
}

export interface PanesProps {
  main: ReactNode;
  /** Null: no side panel, the main part takes the width. */
  side: ReactNode;
  sideLabel: string;
  /** Beside the main part (the workspace), or under it (the app). */
  placement: "side" | "below";
  /** Under the main part: in two columns where the width holds them. */
  columns?: boolean | undefined;
}

/** A main part and a panel of facts: beside it where there is room, under it otherwise. */
export function Panes({ main, side, sideLabel, placement, columns = false }: PanesProps) {
  return (
    <div className={css.frame}>
      <div className={css.panes} data-placement={placement}>
        <div className={css.main}>{main}</div>
        {side ? (
          <section className={css.side} data-columns={columns || undefined} aria-label={sideLabel}>
            {side}
          </section>
        ) : null}
      </div>
    </div>
  );
}
