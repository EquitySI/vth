import Svg, { Line } from "react-native-svg";
import { DASH_ARRAY, seriesColor, type LineDash, type SeriesColor } from "./data";
import { useColors } from "./theme";

export interface LineSwatchProps {
  color: SeriesColor;
  dash?: LineDash | undefined;
}

/** A short sample of a chart line, in its colour and its dash pattern: the key of a chart. Decorative: the
 * name of the line is written beside it, so a line is never told apart by colour alone. */
export function LineSwatch({ color, dash = "solid" }: LineSwatchProps) {
  const colors = useColors();
  return (
    <Svg width={36} height={10} viewBox="0 0 36 10" accessible={false} importantForAccessibility="no-hide-descendants">
      <Line x1={2} x2={34} y1={5} y2={5} stroke={seriesColor(colors, color)} strokeWidth={2} strokeLinecap="round" strokeDasharray={DASH_ARRAY[dash]} />
    </Svg>
  );
}

/** The patterns in the order a chart hands them out: the first run is solid, the second dashed. */
export const LINE_DASHES: readonly LineDash[] = ["solid", "dash", "dot", "dashdot", "long", "fine"];
