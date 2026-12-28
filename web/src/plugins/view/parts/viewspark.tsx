import { useT } from "../i18n";
import { NOTHING_PICKED, ScrubControl } from "../../../design/primitives/data";
import { indexAtShare, useScrub } from "../../../design/primitives/scrub";
import css from "../../../design/primitives/viewspark.module.css";
import { pick } from "../tones";
import { TONE_COLOR } from "./viewchartkit";
import { decimate, formatValue, NO_VALUE, summarize, type ViewFormatSpec, type ViewToneName } from "../../../design/primitives/viewformat";

// Sparkline of a plugin's view (PLG-49): a line with no axes, its name and its last value. A null breaks the line. Up to 5000 values
// are sent and about 240 are drawn (the lowest and the highest of each bucket stay). A pointer or the arrow keys read one value,
// written in the place of the last one, and the low and the high are marked on the line.

export interface ViewSparkProps {
  /** What the line is: "CPU, last hour". Always drawn and read out. */
  label: string;
  values: readonly (number | null)[];
  tone?: ViewToneName | undefined;
  format?: ViewFormatSpec | undefined;
  /** The value read before anyone points (the gallery): a share along the line. */
  defaultPoint?: number | undefined;
}

const BUCKETS = 120;

export function ViewSpark({ label, values, tone = "accent", format, defaultPoint }: ViewSparkProps) {
  const t = useT();
  const count = values.length;
  const { area, index, handlers, control } = useScrub(count, (share) => indexAtShare(share, count), defaultPoint);
  const sum = summarize(values);
  const span = (sum.max ?? 0) - (sum.min ?? 0) || 1;
  const x = (at: number) => (count < 2 ? 50 : (at / (count - 1)) * 100);
  const y = (v: number) => 100 - (((v - (sum.min ?? 0)) / span) * 84 + 8);
  let d = "";
  let open = false;
  for (const point of decimate(values, BUCKETS)) {
    if (point.value === null) {
      open = false;
      continue;
    }
    d += `${open ? "L" : "M"}${x(point.index).toFixed(2)} ${y(point.value).toFixed(2)} `;
    open = true;
  }
  const picked = index === null ? undefined : (values[index] ?? null);
  const text = (n: number | null) => (n === null ? NO_VALUE : formatValue(n, format));
  const shown = index === null ? sum.last : picked;
  const summary = `${label}. ${t("{} values", String(sum.count))}. ${t("Last {}, min {}, max {}", text(sum.last), text(sum.min), text(sum.max))}`;
  const color = pick(TONE_COLOR, tone, TONE_COLOR.default);
  const lowAt = sum.min === null ? -1 : values.indexOf(sum.min);
  const highAt = sum.max === null ? -1 : values.indexOf(sum.max);
  return (
    <div className={css.spark}>
      <div className={css.line}>
        <span className={css.label} translate="no">
          {label}
        </span>
        <span className={css.value} data-picked={index === null ? undefined : ""}>
          {index === null ? text(sum.last) : `${index + 1}: ${text(shown ?? null)}`}
        </span>
      </div>
      <div ref={area} className={css.plot}>
        <svg className={css.svg} viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label={summary}>
          <path d={d.trim()} className={css.path} style={{ stroke: color }} />
        </svg>
        {count > 0 ? <ScrubControl index={index} handlers={handlers} control={control} name={`${t("Values.")} ${label}`} count={count} valueText={picked === undefined ? t(NOTHING_PICKED) : `${index === null ? "" : index + 1}: ${text(picked)}`} /> : null}
        {sum.count > 1 && lowAt >= 0 ? <span className={css.end} data-kind="low" style={{ insetInlineStart: `${x(lowAt)}%`, top: `${y(sum.min ?? 0)}%`, color }} aria-hidden="true" /> : null}
        {sum.count > 1 && highAt >= 0 ? <span className={css.end} data-kind="high" style={{ insetInlineStart: `${x(highAt)}%`, top: `${y(sum.max ?? 0)}%`, color }} aria-hidden="true" /> : null}
        {index === null || picked === null || picked === undefined ? null : (
          <>
            <span className={css.crosshair} style={{ insetInlineStart: `${x(index)}%` }} aria-hidden="true" />
            <span className={css.marker} style={{ insetInlineStart: `${x(index)}%`, top: `${y(picked)}%`, background: color }} aria-hidden="true" />
          </>
        )}
      </div>
      <span className={css.hidden} aria-live="polite">
        {index === null ? "" : `${label}: ${t("value {} of {}", String(index + 1), String(count))}, ${text(picked ?? null)}`}
      </span>
    </div>
  );
}
