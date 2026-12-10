/**
 * The unread badge of Spec 30 section 14.9, for the bell and the Home tab: hidden at 0, the number
 * up to 99 and `99+` above, in the colour of the worst unread severity (the theme's danger colour
 * for `critical`, warning for `warning`, the muted colour for `info`). A badge is never the only
 * sign: the bell's name for a screen reader says the count and the worst severity in words.
 */
import { useConnection } from "../../connection/provider";
import { useI18n } from "../../i18n";
import type { Severity } from "../../api/types";
import { useTheme } from "../../theme/ThemeProvider";
import type { colors as tokens } from "../../theme/tokens";
import { useAlertCounts } from "./AlertCountsProvider";

export const BADGE_MAX = 99;

export function badgeText(unread: number): string | undefined {
  if (!(unread > 0)) {
    return undefined;
  }
  return unread > BADGE_MAX ? `${BADGE_MAX}+` : String(unread);
}

export interface BadgeColors {
  background: string;
  foreground: string;
}

type Palette = typeof tokens.light;

/** The foreground keeps the text readable on the background in both themes. */
export function badgeColors(worst: Severity | null, palette: Palette, isDark: boolean): BadgeColors {
  const dark = isDark ? palette.background : palette.text;
  const light = isDark ? palette.background : palette.primaryText;
  if (worst === "critical") {
    return { background: palette.danger, foreground: light };
  }
  if (worst === "warning") {
    return { background: palette.warning, foreground: dark };
  }
  return { background: palette.textSecondary, foreground: light };
}

export interface AlertBadge extends BadgeColors {
  /** `undefined` while there is nothing unread (or nothing known yet). */
  text: string | undefined;
  /** The last count, shown quiet: the last poll failed or the PC cannot be reached. */
  dimmed: boolean;
  /** The bell's name for a screen reader. */
  label: string;
}

const UNREACHABLE = new Set(["reconnecting", "unreachable", "offline"]);

function useSafeConnection() {
  try {
    return useConnection();
  } catch {
    return null;
  }
}

/** Null when the PC runs a vth without alerts: no bell and no badge. */
export function useAlertBadge(): AlertBadge | null {
  const { counts, state } = useAlertCounts();
  const connection = useSafeConnection();
  const { colors, isDark } = useTheme();
  const { t } = useI18n();
  if (state === "forbidden") {
    return null;
  }
  const unread = counts?.unread ?? 0;
  const worst = counts?.worst ?? null;
  const words: Record<Severity, string> = {
    info: t.alerts.severityInfo,
    warning: t.alerts.severityWarning,
    critical: t.alerts.severityCritical,
  };
  return {
    ...badgeColors(worst, colors, isDark),
    text: badgeText(unread),
    dimmed: state === "error" || UNREACHABLE.has(connection?.state ?? ""),
    label: unread > 0 ? t.alerts.bellCount(unread, words[worst ?? "info"]) : t.alerts.bellNone,
  };
}
