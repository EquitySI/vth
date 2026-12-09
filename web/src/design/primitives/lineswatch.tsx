import { DASH_ARRAY, colorVar, type LineDash, type SeriesColor } from "./data";
import css from "./lineswatch.module.css";

export interface LineSwatchProps {
  color: SeriesColor;
  dash?: LineDash | undefined;
}

/** A short sample of a chart line, in its colour and its dash pattern: the key of a chart. Decorative: the
 * name of the line is written beside it, so a line is never told apart by colour alone. */
export function LineSwatch({ color, dash = "solid" }: LineSwatchProps) {
  return (
    <svg className={css.swatch} viewBox="0 0 36 10" aria-hidden="true" focusable="false">
      <line
        x1="2"
        x2="34"
        y1="5"
        y2="5"
        className={css.line}
        style={{ stroke: colorVar[color], strokeDasharray: DASH_ARRAY[dash] }}
      />
    </svg>
  );
}

/** The patterns in the order a chart hands them out: the first run is solid, the second dashed. */
export const LINE_DASHES: readonly LineDash[] = ["solid", "dash", "dot", "dashdot", "long", "fine"];
