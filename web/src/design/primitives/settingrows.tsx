import { useEffect, useRef, type ReactNode } from "react";
import css from "./settingrows.module.css";

// A settings page as tight rows: a list of sections that jumps, the sections, and rows with the label at the
// start and the control at the end (stacked on a narrow container).

/** The sections of a page. A press scrolls to the section of the same page (main or pane) and tells the screen. */
export function SectionLinks({
  label,
  items,
  current,
  onPick,
}: {
  label: string;
  items: readonly { id: string; label: string }[];
  current: string | null;
  onPick: (id: string) => void;
}) {
  return (
    <nav className={css.links} aria-label={label}>
      {items.map((item) => (
        <button
          key={item.id}
          type="button"
          className={css.link}
          aria-current={item.id === current ? "location" : undefined}
          onClick={(event) => {
            const page = event.currentTarget.closest("main, [data-platform]");
            page?.querySelector(`[data-section="${item.id}"]`)?.scrollIntoView?.({ block: "start" });
            onPick(item.id);
          }}
        >
          {item.label}
        </button>
      ))}
    </nav>
  );
}

/** One section under its heading. `current` (the address names it) scrolls to it when the page opens. */
export function SettingSection({
  id,
  title,
  note,
  current = false,
  children,
}: {
  id: string;
  title: string;
  /** A short line beside the heading. */
  note?: string | undefined;
  current?: boolean | undefined;
  children: ReactNode;
}) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    if (current) {
      ref.current?.scrollIntoView?.({ block: "start" });
    }
  }, [current]);
  return (
    <section ref={ref} className={css.section} data-section={id}>
      <div className={css.head}>
        <h2 className={css.title}>{title}</h2>
        {note ? <span className={css.note}>{note}</span> : null}
      </div>
      {children}
    </section>
  );
}

export function SettingList({ children }: { children: ReactNode }) {
  return <div className={css.list}>{children}</div>;
}

export function SettingRow({ label, hint, children }: { label: string; hint?: string | undefined; children: ReactNode }) {
  return (
    <div className={css.row}>
      <div className={css.rowLabel}>
        <span className={css.name}>{label}</span>
        {hint ? <span className={css.hint}>{hint}</span> : null}
      </div>
      <div className={css.control}>{children}</div>
    </div>
  );
}

/** For a field whose name the row or the column already shows: its own label stays for a screen reader and
 * is not drawn. */
export function BareField({ children, fixed = false }: { children: ReactNode; fixed?: boolean | undefined }) {
  // `fixed`: one width whatever is chosen, so a long value is cut and does not widen its column.
  return (
    <div className={css.bare} data-fixed={fixed || undefined}>
      {children}
    </div>
  );
}
