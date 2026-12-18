import { useT } from "../../i18n";
import { NOTHING_PICKED, ScrubControl } from "./data";
import { indexAtShare, useScrub } from "./scrub";
import css from "./rowspark.module.css";
import { TONE_COLOR } from "./viewchartkit";
import { NO_VALUE, formatValue, summarize, type ViewFormatSpec, type ViewToneName } from "./viewformat";

// A small line at the end of a row (the equity of a run, the paper session): no axes, about 96 px wide. A pointer or the arrow
// keys read one value, written over the line; the name says the first, last, lowest and highest value in words, so the line
// is never the only carrier of its figures.

export interface RowSparkProps {
  /** What the line is: "Equity of r_67341871". */
  label: string;
  values: readonly number[];
  tone?: ViewToneName | undefined;
  format?: ViewFormatSpec | undefined;
  /** The value read before anyone points (the gallery): a share along the line. */
  defaultPoint?: number | undefined;
}

export function RowSpark({ label, values, tone = "accent", format, defaultPoint }: RowSparkProps) {
  const t = useT();
  const count = values.length;
  const { area, index, handlers, control } = useScrub(count, (share) => indexAtShare(share, count), defaultPoint);
  const sum = summarize(values);
  const low = sum.min ?? 0;
  const span = (sum.max ?? 0) - low || 1;
  const x = (at: number) => (count < 2 ? 50 : (at / (count - 1)) * 100);
  const y = (value: number) => 100 - (((value - low) / span) * 80 + 10);
  const d = values.map((value, at) => `${at === 0 ? "M" : "L"}${x(at).toFixed(2)} ${y(value).toFixed(2)}`).join(" ");
  const text = (value: number | null | undefined) => (value === null || value === undefined ? NO_VALUE : formatValue(value, format));
  const picked = index === null ? undefined : values[index];
  const color = TONE_COLOR[tone];
  const words = `${label}. ${t("{} values", String(count))}. ${t("First {}, last {}, min {}, max {}", text(values[0]), text(sum.last), text(sum.min), text(sum.max))}`;
  return (
    <div ref={area} className={css.spark}>
      <svg className={css.svg} viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label={words}>
        <path d={d} className={css.path} style={{ stroke: color }} />
      </svg>
      {count > 0 ? (
        <ScrubControl
          index={index}
          handlers={handlers}
          control={control}
          name={`${t("Values.")} ${label}`}
          count={count}
          valueText={picked === undefined ? t(NOTHING_PICKED) : `${index === null ? "" : index + 1}: ${text(picked)}`}
        />
      ) : null}
      {picked === undefined || index === null ? null : (
        <>
          <span className={css.marker} style={{ insetInlineStart: `${x(index)}%`, top: `${y(picked)}%`, background: color }} aria-hidden="true" />
          <span className={css.readout} data-side={index > count / 2 ? "end" : "start"} aria-hidden="true">
            {text(picked)}
          </span>
        </>
      )}
    </div>
  );
}
