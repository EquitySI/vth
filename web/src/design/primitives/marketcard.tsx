import type { ReactNode } from "react";
import css from "./marketcard.module.css";

// The marketplace's card (UX-06): one level, no card inside a card. A compact tile, the id and the owner, one line of what
// it is, how it stands here, and one button. A press anywhere else on the card opens its detail: the title is the link and
// stretches over the card (the way a whole row is a link), and the button sits above it, so a press on the button never
// opens the detail. The card says its state in words (a status and a strip), never by colour alone.

export interface MarketCardProps {
  /** The compact icon tile (`Cover size="tile"`). */
  tile: ReactNode;
  title: string;
  /** The id, mono, with the owner muted. */
  id: ReactNode;
  /** The owner badge and the kind chip. */
  badges: ReactNode;
  summary: string;
  /** What it adds besides itself: "Adds a board to Live". */
  adds?: ReactNode;
  /** How it stands here: Installed 1.2.0, Update available, Not installed. */
  status: ReactNode;
  /** The one button (and the version menu beside it). */
  action: ReactNode;
  /** A change that runs or ended, in the card's own words and a bar: replaces the status. */
  strip?: ReactNode;
  /** The address of the detail, so the title is a real link; `onOpen` follows a press. */
  href?: string | undefined;
  onOpen: () => void;
  /** The entry changed since the last read (realtime): a quiet mark. */
  fresh?: boolean | undefined;
}

export function MarketCard({ tile, title, id, badges, summary, adds, status, action, strip, href, onOpen, fresh }: MarketCardProps) {
  return (
    <article className={css.card} data-fresh={fresh || undefined}>
      <div className={css.head}>
        {tile}
        <div className={css.names}>
          <h3 className={css.title}>
            <a
              className={css.open}
              href={href ?? "#"}
              onClick={(event) => {
                if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) {
                  return;
                }
                event.preventDefault();
                onOpen();
              }}
            >
              <span className={css.name} dir="auto">
                {title}
              </span>
            </a>
          </h3>
          <span className={css.id}>{id}</span>
        </div>
      </div>
      <div className={css.badges}>{badges}</div>
      <p className={css.summary} dir="auto">
        {summary}
      </p>
      {adds ? <div className={css.adds}>{adds}</div> : null}
      <div className={css.foot}>
        <div className={css.status}>{strip ?? status}</div>
        <div className={css.action}>{action}</div>
      </div>
    </article>
  );
}

export interface MarketGridProps {
  label: string;
  children: ReactNode;
}

/** The cards in columns: three at 1440, two at 1024, one when narrow. */
export function MarketGrid({ label, children }: MarketGridProps) {
  return (
    <ul className={css.grid} aria-label={label}>
      {children}
    </ul>
  );
}

/** One cell of the grid. */
export function MarketCell({ children }: { children: ReactNode }) {
  return <li className={css.cell}>{children}</li>;
}
