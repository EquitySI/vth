import { useState, type ReactNode } from "react";
import { useT } from "../i18n";
import css from "../../../design/primitives/viewchartkit.module.css";
import { LOCAL_ZONE } from "../../../design/primitives/pointer";
import type { ViewToneName } from "../../../design/primitives/viewformat";
import { pick } from "../tones";

// What the charts of a plugin's view (PLG-49) have in common: the look of the nth series (a colour from the fixed list, a dash and a
// shape, so no line is told apart by colour alone), the key that shows and hides a series from the keyboard, the sizes, the time axis.

export type ChartHeight = "sm" | "md" | "lg";
export const HEIGHTS: Record<ChartHeight, number> = { sm: 120, md: 200, lg: 320 };

/** The fixed list: a tone of the view, as the colour a mark takes. A series with no tone takes the nth of six. */
export const TONE_COLOR: Record<ViewToneName, string> = {
  default: "var(--color-text-default)",
  muted: "var(--color-text-muted)",
  accent: "var(--color-status-info-fill)",
  up: "var(--color-status-success-fill)",
  down: "var(--color-status-danger-fill)",
  warn: "var(--color-status-warning-fill)",
  info: "var(--color-status-info-fill)",
};

const CYCLE = ["s1", "s2", "s3", "s4", "s5", "s6"] as const;
const DASHES = [undefined, "6 4", "1.5 4", "9 4 1.5 4", "14 5", "3 3"] as const;
export const SHAPES = ["circle", "square", "triangle", "diamond", "cross", "ring", "bar", "dot"] as const;
export type ShapeName = (typeof SHAPES)[number];

export interface SeriesLook {
  color: string;
  dash: string | undefined;
  shape: ShapeName;
  /** 0, 1 or 2: a fill pattern for bars, so bars of one colour still differ. */
  pattern: 0 | 1 | 2;
}

export function seriesLook(index: number, tone?: ViewToneName | undefined): SeriesLook {
  const cycle = CYCLE[index % CYCLE.length] ?? "s1";
  return {
    color: tone === undefined ? `var(--color-chart-${cycle})` : pick(TONE_COLOR, tone, TONE_COLOR.default),
    dash: DASHES[Math.floor(index / CYCLE.length) % DASHES.length],
    shape: SHAPES[index % SHAPES.length] ?? "circle",
    pattern: (Math.floor(index / CYCLE.length) % 3) as 0 | 1 | 2,
  };
}

function Shape({ shape }: { shape: ShapeName }) {
  switch (shape) {
    case "square":
      return <rect x="4" y="2" width="6" height="6" />;
    case "triangle":
      return <path d="M7 1.5 L11 8.5 L3 8.5 Z" />;
    case "diamond":
      return <path d="M7 1 L11 5 L7 9 L3 5 Z" />;
    case "cross":
      return <path d="M6 1.5h2v2.5h2.5v2H8v2.5H6V6H3.5V4H6z" />;
    case "ring":
      return <circle cx="7" cy="5" r="2.6" fill="none" strokeWidth="1.6" style={{ stroke: "currentColor" }} />;
    case "bar":
      return <rect x="5.5" y="1.5" width="3" height="7" />;
    case "dot":
      return <circle cx="7" cy="5" r="1.4" />;
    default:
      return <circle cx="7" cy="5" r="3" />;
  }
}

/** A sample of a series: its line (colour and dash) with its shape on it. Decorative: the name is written beside it. */
export function SeriesMark({ look, line = true }: { look: SeriesLook; line?: boolean }) {
  return (
    <svg className={css.mark} viewBox="0 0 14 10" aria-hidden="true" focusable="false" style={{ color: look.color }}>
      {line ? <line x1="0" x2="14" y1="5" y2="5" strokeDasharray={look.dash} style={{ stroke: look.color }} className={css.markLine} /> : null}
      <g style={{ fill: look.color }}>
        <Shape shape={look.shape} />
      </g>
    </svg>
  );
}

export interface LegendItem {
  name: string;
  look: SeriesLook;
}

export interface LegendProps {
  items: readonly LegendItem[];
  hidden: ReadonlySet<number>;
  onToggle: (index: number) => void;
}

/** The key. Each name is a button that shows or hides its series: Tab, then Enter or Space. A hidden one is crossed out and its
 * state is read as "not pressed", so colour is not the signal. */
export function Legend({ items, hidden, onToggle }: LegendProps) {
  const t = useT();
  return (
    <ul className={css.legend} aria-label={t("Series. Press a name to show or hide it.")}>
      {items.map((item, index) => (
        <li key={`${index}:${item.name}`} className={css.legendItem}>
          <button type="button" className={css.legendButton} aria-pressed={!hidden.has(index)} data-hidden={hidden.has(index) || undefined} onClick={() => onToggle(index)}>
            <SeriesMark look={item.look} />
            <span className={css.legendName} translate="no">
              {item.name}
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Which series are hidden by the viewer (the host keeps it; it is not sent to the plugin). */
export function useHidden(): [ReadonlySet<number>, (index: number) => void] {
  const [hidden, setHidden] = useState<ReadonlySet<number>>(new Set());
  const toggle = (index: number) =>
    setHidden((was) => {
      const next = new Set(was);
      if (next.has(index)) {
        next.delete(index);
      } else {
        next.add(index);
      }
      return next;
    });
  return [hidden, toggle];
}

const two = (n: number) => String(n).padStart(2, "0");
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** A time on an axis: the clock when the axis spans a day or two, the day when it spans more. */
export function axisTime(ms: number, spanMs: number): string {
  const date = new Date(ms + LOCAL_ZONE.offsetMinutes * 60_000);
  if (spanMs > 2 * 86_400_000) {
    return `${date.getUTCDate()} ${MONTHS[date.getUTCMonth()] ?? ""}`;
  }
  const clock = `${two(date.getUTCHours())}:${two(date.getUTCMinutes())}`;
  return spanMs < 600_000 ? `${clock}:${two(date.getUTCSeconds())}` : clock;
}

/** The words of the figure of a header line: "Last 41.2 %", "Min 10 %". */
export function Stat({ label, children }: { label: string; children: ReactNode }) {
  return (
    <span className={css.stat}>
      <span className={css.statLabel}>{label}</span>
      <span className={css.statValue}>{children}</span>
    </span>
  );
}
