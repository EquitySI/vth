/**
 * A severity's icon: three shapes (a circle with an i, a triangle with a mark, a circle with a
 * cross), so the severity is told by shape and by its word, never by colour alone. Drawn as SVG so
 * it does not depend on the fonts of the phone. Decorative: the row's name carries the word.
 */
import React from "react";
import Svg, { Path } from "react-native-svg";
import type { Severity } from "../../api/types";

const PATHS: Record<Severity, string> = {
  info: "M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1 15h-2v-6h2v6zm0-8h-2V7h2v2z",
  warning: "M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z",
  critical:
    "M12 2C6.47 2 2 6.47 2 12s4.47 10 10 10 10-4.47 10-10S17.53 2 12 2zm5 13.59L15.59 17 12 13.41 8.41 17 7 15.59 10.59 12 7 8.41 8.59 7 12 10.59 15.41 7 17 8.41 13.41 12 17 15.59z",
};

export function SeverityIcon({ severity, color, size = 14 }: { severity: Severity; color: string; size?: number }) {
  return (
    <Svg
      testID={`severity-icon-${severity}`}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
    >
      <Path fill={color} d={PATHS[severity]} />
    </Svg>
  );
}
