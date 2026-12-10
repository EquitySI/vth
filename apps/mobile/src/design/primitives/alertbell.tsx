import { Pressable, Text as NativeText, View } from "react-native";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { Icon, type IconName } from "./icons";
import { InkContext, size as scale, useColors, weight as weights } from "./theme";

export type AlertSeverityName = "info" | "warning" | "critical";

export interface AlertBellProps {
  /** Unread alerts. The badge is hidden at 0. */
  unread: number;
  /** The highest severity among the unread alerts; null with none. It colours the badge. */
  worst: AlertSeverityName | null;
  onPress: () => void;
  /** The connection is down: the count is the last one the app saw, so the badge is drawn quiet and named so. */
  dimmed?: boolean | undefined;
  /** The count sits beside the icon instead of over its corner: a bar, where another control comes next. */
  inline?: boolean | undefined;
  /** The round button of the phone's large title. */
  round?: boolean | undefined;
}

const SEVERITY_ICON: Record<AlertSeverityName, IconName> = { info: "info", warning: "alert", critical: "halt" };

/** The count as a badge shows it: 99+ above ninety-nine. */
export function badgeCount(unread: number): string {
  return unread > 99 ? "99+" : String(Math.max(0, Math.trunc(unread)));
}

/** What a screen reader says: "Alerts, 5 unread, worst critical". */
export function bellName(unread: number, worst: AlertSeverityName | null, dimmed: boolean): string {
  if (unread <= 0) {
    return dimmed ? "Alerts, none unread, last count" : "Alerts, none unread";
  }
  const parts = [`Alerts, ${badgeCount(unread)} unread`];
  if (worst) {
    parts.push(`worst ${worst}`);
  }
  if (dimmed) {
    parts.push("last count");
  }
  return parts.join(", ");
}

export function AlertBell({ unread, worst, onPress, dimmed = false, inline = false, round = false }: AlertBellProps) {
  const colors = useColors();
  const shown = unread > 0;
  const name = bellName(unread, worst, dimmed);
  const tone = dimmed ? colors.text.muted : { critical: colors.status.dangerFill, warning: colors.status.warningFill, info: colors.status.infoFill }[worst ?? "info"];
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={name}
      onPress={onPress}
      style={{ alignItems: "center", backgroundColor: round ? colors.app.fill : "transparent", borderRadius: radius.pill, flexDirection: "row", gap: space[1], justifyContent: "center", minHeight: target.touch, minWidth: target.touch }}
    >
      <Icon name="bell" size={inline ? 16 : 22} />
      {shown ? (
        <View
          accessible={false}
          style={{
            alignItems: "center",
            backgroundColor: dimmed ? "transparent" : tone,
            borderColor: dimmed ? colors.text.muted : "transparent",
            borderRadius: radius.pill,
            borderWidth: borderWidth.thin,
            flexDirection: "row",
            gap: 2,
            minWidth: 18,
            paddingHorizontal: space[1],
            position: inline ? "relative" : "absolute",
            right: inline ? undefined : 2,
            top: inline ? undefined : 2,
          }}
        >
          {worst ? (
            <InkContext.Provider value={dimmed ? colors.text.muted : colors.text.onAction}>
              <Icon name={SEVERITY_ICON[worst]} size={14} />
            </InkContext.Provider>
          ) : null}
          <NativeText style={{ color: dimmed ? colors.text.muted : colors.text.onAction, fontSize: scale.xs, fontWeight: weights.bold }}>{badgeCount(unread)}</NativeText>
        </View>
      ) : null}
    </Pressable>
  );
}
