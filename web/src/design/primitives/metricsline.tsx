import { HintButton } from "./hint";
import css from "./metricsline.module.css";
import type { Metric } from "./metricstrip";

// The five figures of a result on one line, in one order (Return, Sharpe, MDD, Fee rate / Turnover, Win rate), for a
// card of the app and for any place that shows a result outside a table. In a table the same five are columns with
// the same widths in every list. On a narrow card the line breaks after a whole figure, into two short lines; it is
// never a grid of labels over values.

export interface MetricsLineProps {
  /** What the figures are of: "Result of r_67341871". */
  label: string;
  items: readonly Metric[];
}

const parts = (value: Metric["value"]) => (typeof value === "string" ? value : value.join(" / "));

export function MetricsLine({ label, items }: MetricsLineProps) {
  return (
    <div role="group" aria-label={label}>
      <dl className={css.line}>
        {items.map((item) => {
          const lines = [item.hint, item.reason].filter((text): text is string => text !== undefined);
          return (
            <div key={item.label} className={css.item}>
              <dt className={css.label}>{item.label}</dt>
              <dd className={css.value} data-tone={item.tone}>
                {parts(item.value)}
              </dd>
              {/* The button lies over the whole figure: a pointer, a focus or a tap anywhere on it asks what it means. */}
              {lines.length > 0 ? (
                <dd className={css.askCell}>
                  <HintButton label={`About ${item.label}`} lines={lines} className={css.ask} />
                </dd>
              ) : null}
            </div>
          );
        })}
      </dl>
    </div>
  );
}
