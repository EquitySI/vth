import { useState } from "react";
import css from "./coveragebar.module.css";
import { useDevice } from "./device";
import { useTapAway } from "./scrub";

export interface CoverageBarProps {
  /** What the bar says in words, for screen readers: "Covers 2026-01-01 to 2026-12-05". */
  label: string;
  /** Where the covered span starts and ends inside the whole span, 0 to 1. */
  from: number;
  to: number;
}

/** A bar over a time span with the part that has data filled: the coverage of a series inside the store.
 * The dates are always written beside it, so the bar is a picture of words, never the only carrier. Pointing
 * at it, tapping it or focusing it shows the words over it. */
export function CoverageBar({ label, from, to }: CoverageBarProps) {
  const { platform } = useDevice();
  const [shown, setShown] = useState(false);
  const area = useTapAway(shown, () => setShown(false));
  const start = Math.max(0, Math.min(1, from));
  const end = Math.max(start, Math.min(1, to));
  return (
    <div ref={area} className={css.wrap}>
      <button
        type="button"
        className={css.hit}
        data-touch={platform === "app" || undefined}
        aria-label={label}
        onClick={() => setShown(true)}
        onFocus={() => setShown(true)}
        onBlur={() => setShown(false)}
        onPointerEnter={(event) => {
          if (event.pointerType === "mouse") {
            setShown(true);
          }
        }}
        onPointerLeave={(event) => {
          if (event.pointerType === "mouse") {
            setShown(false);
          }
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape" && shown) {
            event.stopPropagation();
            setShown(false);
          }
        }}
      >
        <span className={css.track} role="img" aria-label={label}>
          <span className={css.span} style={{ insetInlineStart: `${start * 100}%`, width: `${(end - start) * 100}%` }} />
        </span>
      </button>
      {shown ? (
        <span className={css.tip} aria-hidden="true">
          {label}
        </span>
      ) : null}
    </div>
  );
}
