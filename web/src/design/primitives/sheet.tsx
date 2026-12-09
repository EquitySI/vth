import type { ReactNode } from "react";
import css from "./sheet.module.css";

// A list and the sheet of what is picked in it: SplitPanel puts the sheet beside the list where there is room
// and under it where there is not, Sheet is the bordered panel with its head, and Facts writes rules as compact
// groups of one line each.

export interface SplitPanelProps {
  main: ReactNode;
  side: ReactNode;
  /** A wider side, for things set side by side. */
  wide?: boolean | undefined;
}

export function SplitPanel({ main, side, wide = false }: SplitPanelProps) {
  return (
    <div className={css.wrap}>
      <div className={css.split} data-wide={wide || undefined}>
        <div className={css.column}>{main}</div>
        <div className={css.column}>{side}</div>
      </div>
    </div>
  );
}

export interface SheetProps {
  /** The sheet's name for screen readers: "Rules of binance_spot". */
  label: string;
  /** Its heading; left out where the screen's own title already says it. */
  title?: string | undefined;
  /** Badges and one-line facts beside and under the heading. */
  badges?: ReactNode | undefined;
  summary?: ReactNode | undefined;
  actions?: ReactNode | undefined;
  children: ReactNode;
}

export function Sheet({ label, title, badges, summary, actions, children }: SheetProps) {
  return (
    <section className={css.sheet} aria-label={label}>
      <div className={css.head}>
        {title || badges ? (
          <div className={css.titleLine}>
            {title ? (
              <h2 className={css.title} dir="auto">
                {title}
              </h2>
            ) : null}
            {badges}
          </div>
        ) : null}
        {summary}
        {actions ? <div className={css.actions}>{actions}</div> : null}
      </div>
      {children}
    </section>
  );
}

export interface FactRow {
  label: string;
  value: ReactNode;
  /** A file name, an id. */
  mono?: boolean | undefined;
  /** The figure the group is read for. */
  strong?: boolean | undefined;
}

export interface FactGroup {
  title: string;
  rows: FactRow[];
  /** Under the rows: a note, a button. */
  after?: ReactNode | undefined;
}

export function Facts({ groups, headingLevel = 3 }: { groups: FactGroup[]; headingLevel?: 2 | 3 | undefined }) {
  const Heading = headingLevel === 2 ? "h2" : "h3";
  return (
    <div className={css.facts}>
      {groups.map((group) => (
        <div key={group.title} className={css.group}>
          <Heading className={css.groupTitle}>{group.title}</Heading>
          {group.rows.length > 0 ? (
            <dl className={css.rows}>
              {group.rows.map((row) => (
                <div key={row.label} className={css.row}>
                  <dt className={css.term}>{row.label}</dt>
                  <dd className={css.value} data-mono={row.mono || undefined} data-strong={row.strong || undefined} dir="auto">
                    {row.value}
                  </dd>
                </div>
              ))}
            </dl>
          ) : null}
          {group.after}
        </div>
      ))}
    </div>
  );
}
