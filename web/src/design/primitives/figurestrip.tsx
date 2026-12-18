import { useDevice } from "./device";
import css from "./figurestrip.module.css";
import { FigureBar } from "./loading";
import type { BarStat } from "./statbar";

// The status strip of a summary page: four or five figures side by side, each a label over its number with a line of words
// under it. Every figure can open the view that has the rest (the whole cell is one button). On the PC the cells share the
// width; on a phone they are tiles two by two (an odd last one takes the whole row), on a tablet they share the row as far as
// they fit. The cells are 44 px high on the app.

export function FigureStrip({ label, items }: { label: string; items: readonly BarStat[] }) {
  const { platform, widthClass } = useDevice();
  return (
    <ul className={css.strip} aria-label={label} data-platform={platform} data-width={platform === "app" ? widthClass : undefined}>
      {items.map((item) => {
        const content = (
          <>
            <span className={css.label}>{item.label}</span>
            <span className={css.value} data-tone={item.tone}>
              {item.loading ? <FigureBar /> : item.value}
            </span>
            {item.note && !item.loading ? (
              <span className={css.note}>{item.note}</span>
            ) : null}
          </>
        );
        return (
          <li key={item.label} className={css.item}>
            {item.onPress ? (
              <button type="button" className={css.cell} onClick={item.onPress}>
                {content}
                {item.openLabel ? <span className={css.hint}>{`. ${item.openLabel}`}</span> : null}
              </button>
            ) : (
              <span className={css.cell}>{content}</span>
            )}
          </li>
        );
      })}
    </ul>
  );
}
