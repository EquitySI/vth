import { useDevice } from "./device";
import { HintButton } from "./hint";
import css from "./metricstrip.module.css";
import type { Tone } from "./text";

// The headline numbers of a result: label over value, no boxes of their own. Items that explain themselves (the
// metrics line of Spec 16 section 17.5) are each a button that tells its definition; on the PC they stay on one
// line that scrolls sideways, on the app they wrap into a grid, so no figure is cut off. Other figures wrap to
// three or two columns on a narrow container and on the app.

export interface Metric {
  label: string;
  /** One figure, or two that belong together ("fee rate / turnover"): written with a slash between them. */
  value: string | readonly string[];
  tone?: Tone | undefined;
  /** What the figure counts, under it. */
  note?: string | undefined;
  /** What the figure means: its explanation on hover, focus and tap. */
  hint?: string | undefined;
  /** Why there is no figure, told with the explanation. */
  reason?: string | undefined;
}

export interface MetricStripProps {
  /** What the numbers are of, for screen readers: "Result of r_67341871". */
  label: string;
  items: readonly Metric[];
  /** Further figures, quieter, on a line under the strip. */
  extra?: readonly { label: string; value: string }[] | undefined;
  /** Without a border of its own, for inside a card or a table of cards. */
  plain?: boolean | undefined;
  /** A metrics line that never drops an item: one line that scrolls sideways on the PC, a wrapping grid on the app.
   * The default when any item has a `hint`. */
  line?: boolean | undefined;
  /** Smaller figures, for a line inside a row of a list. */
  size?: "sm" | undefined;
  /** No explanations to press: a row that is itself one big checkbox. */
  quiet?: boolean | undefined;
}

const parts = (value: Metric["value"]) =>
  typeof value === "string"
    ? value
    : value.map((part, index) => (
        <span key={`${index}:${part}`} className={css.part}>
          {index > 0 ? "/ " : ""}
          {part}
        </span>
      ));

function Line({ items, size, quiet }: Pick<MetricStripProps, "items" | "size" | "quiet">) {
  const { platform } = useDevice();
  const explained = !quiet && items.some((item) => item.hint !== undefined);
  // A line that scrolls with nothing to focus in it takes the focus itself, so the keyboard can scroll it
  // (WCAG 2.1.1). The app's grid does not scroll.
  const scrollable = explained || platform === "app" ? {} : { tabIndex: 0 };
  return (
    <dl className={css.line} data-platform={platform} data-size={size} {...scrollable}>
      {items.map((item) => {
        const lines = [item.hint, item.reason].filter((text): text is string => text !== undefined);
        return (
          <div key={item.label} className={css.cell} data-pair={platform === "app" && typeof item.value !== "string" ? "" : undefined}>
            <dt className={css.label}>{item.label}</dt>
            <dd className={css.value} data-tone={item.tone}>
              {parts(item.value)}
            </dd>
            {item.note ? <dd className={css.note}>{item.note}</dd> : null}
            {/* The button lies over the whole item: a pointer or a tap anywhere on the figure asks about it. */}
            {!quiet && lines.length > 0 ? (
              <dd className={css.ask}>
                <HintButton label={`About ${item.label}`} lines={lines} className={css.over} />
              </dd>
            ) : null}
          </div>
        );
      })}
    </dl>
  );
}

export function MetricStrip({ label, items, extra, plain, line, size, quiet }: MetricStripProps) {
  const { platform } = useDevice();
  const oneLine = line ?? items.some((item) => item.hint !== undefined);
  return (
    <div className={css.wrap} role="group" aria-label={label}>
      <div className={css.box} data-plain={plain || undefined}>
        {oneLine ? (
          <Line items={items} size={size} quiet={quiet} />
        ) : (
          <dl className={css.strip} data-platform={platform} data-count={items.length}>
            {items.map((item) => (
              <div key={item.label} className={css.item}>
                <dt className={css.label}>{item.label}</dt>
                <dd className={css.value} data-tone={item.tone}>
                  {parts(item.value)}
                </dd>
                {item.note ? <dd className={css.note}>{item.note}</dd> : null}
              </div>
            ))}
          </dl>
        )}
        {extra && extra.length > 0 ? (
          <dl className={css.extra} data-platform={platform}>
            {extra.map((item) => (
              <div key={item.label} className={css.extraItem}>
                <dt>{item.label}</dt>
                <dd className={css.extraValue}>{item.value}</dd>
              </div>
            ))}
          </dl>
        ) : null}
      </div>
    </div>
  );
}
