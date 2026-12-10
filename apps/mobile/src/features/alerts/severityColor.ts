import type { Severity } from "../../api/types";
import { useTheme } from "../../theme/ThemeProvider";

/** The theme colour of a severity's word: danger for critical, warning for warning, muted for info. */
export function useSeverityColor(): (severity: Severity) => string {
  const { colors } = useTheme();
  return (severity) =>
    severity === "critical" ? colors.danger : severity === "warning" ? colors.warning : colors.textSecondary;
}
