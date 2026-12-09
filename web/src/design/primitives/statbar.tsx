import { useDevice } from "./device";
import { FigureBar } from "./loading";
import css from "./statbar.module.css";

// A slim line of counts: label and number side by side, each one opening what it counts. One line on the PC,
// two columns on the app. With `tiles`, the app draws each count as its label over its number: two by two on a
// phone, one row on a tablet (four to a row when there are more than four).

export interface BarStat {
  label: string;
  value: string;
  /** The number is on its way: a placeholder stands in its place. */
  loading?: boolean | undefined;
  /** What else the number says, quieter: "5 with runs". */
  note?: string | undefined;
  /** A number past a limit; its note or its sign says so too. */
  tone?: "danger" | undefined;
  /** The count opens something: the whole item is one button, its name its own text and then `openLabel`. */
  onPress?: (() => void) | undefined;
  openLabel?: string | undefined;
}

export function StatBar({ label, items, tiles }: { label: string; items: readonly BarStat[]; tiles?: boolean | undefined }) {
  const { platform, widthClass } = useDevice();
  return (
    <ul className={css.bar} aria-label={label} data-platform={platform} data-tiles={tiles && platform === "app" ? widthClass : undefined} data-many={items.length > 4 || undefined}>
      {items.map((item) => {
        const content = (
          <>
            <span className={css.label}>{item.label}</span>
            <span className={css.value} data-tone={item.tone}>
              {item.loading ? <FigureBar /> : item.value}
            </span>
            {item.note ? <span className={css.note}>{item.note}</span> : null}
          </>
        );
        return (
          <li key={item.label} className={css.item}>
            {item.onPress ? (
              <button type="button" className={css.stat} onClick={item.onPress}>
                {content}
                {item.openLabel ? <span className={css.hint}>{`. ${item.openLabel}`}</span> : null}
              </button>
            ) : (
              <span className={css.stat}>{content}</span>
            )}
          </li>
        );
      })}
    </ul>
  );
}
