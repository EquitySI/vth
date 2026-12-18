import { useId, useRef, type KeyboardEvent, type ReactNode } from "react";
import css from "./shotviewer.module.css";

// The pictures of a catalog entry (PLG-29): one main picture, 16:9, and under it a strip of small ones. The first is
// the cover, then the screenshots (2 to 6). A press or the arrow keys switch the main picture, Home and End go to
// the first and the last, and the caption under the picture is the alt text of the one shown. The pictures are
// drawn by the caller (`main` and `thumb`): this primitive owns the strip, the keys and the caption.

export interface ShotItem {
  id: string;
  /** What the picture shows, in words (10 to 140 characters): the caption and the strip button's name. */
  alt: string;
  /** The strip button's short name: `Cover`, `Screenshot 2`. */
  name: string;
}

export interface ShotViewerProps {
  /** The group's name for screen readers: `Pictures of kimnt93/dnse-data`. */
  label: string;
  items: readonly ShotItem[];
  /** The index shown in the main picture. */
  active: number;
  onSelect: (index: number) => void;
  /** The active picture at the main size. */
  main: ReactNode;
  /** One picture of the strip, at the thumbnail size. */
  thumb: (item: ShotItem, index: number) => ReactNode;
}

export function ShotViewer({ label, items, active, onSelect, main, thumb }: ShotViewerProps) {
  const prefix = useId();
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  const move = (to: number) => {
    const index = Math.min(items.length - 1, Math.max(0, to));
    onSelect(index);
    buttons.current[index]?.focus();
  };
  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const keys: Record<string, number> = { ArrowRight: index + 1, ArrowDown: index + 1, ArrowLeft: index - 1, ArrowUp: index - 1, Home: 0, End: items.length - 1 };
    const to = keys[event.key];
    if (to !== undefined) {
      event.preventDefault();
      move(to);
    }
  };
  const shown = items[active] ?? items[0];
  return (
    <figure className={css.viewer} aria-label={label}>
      <div id={`${prefix}-main`} role="tabpanel" aria-labelledby={`${prefix}-${shown?.id ?? ""}`} className={css.main}>
        {main}
      </div>
      <figcaption className={css.caption} aria-live="polite">
        <span className={css.count}>{`${active + 1} / ${items.length}`}</span>
        <span>{shown?.alt ?? ""}</span>
      </figcaption>
      {items.length > 1 ? (
        <div role="tablist" aria-label={`${label}: choose a picture`} aria-orientation="horizontal" className={css.strip}>
          {items.map((item, index) => (
            <button
              key={item.id}
              ref={(element) => {
                buttons.current[index] = element;
              }}
              id={`${prefix}-${item.id}`}
              type="button"
              role="tab"
              aria-selected={index === active}
              aria-controls={`${prefix}-main`}
              aria-label={item.name}
              title={item.alt}
              tabIndex={index === active ? 0 : -1}
              className={css.thumb}
              onClick={() => onSelect(index)}
              onKeyDown={(event) => onKeyDown(event, index)}
            >
              {thumb(item, index)}
            </button>
          ))}
        </div>
      ) : null}
    </figure>
  );
}
