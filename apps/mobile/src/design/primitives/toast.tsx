import { Text as NativeText, View } from "react-native";
import { app, borderWidth, space } from "../tokens/tokens";
import { Button } from "./controls";
import { Icon, type IconName } from "./icons";
import { InkContext, shadow, size as scale, useColors, weight as weights } from "./theme";

export interface ToastItem {
  id: string;
  tone: "info" | "warning" | "danger";
  icon: IconName;
  /** The severity word and what it is about: "Critical: binance:main halted". */
  title: string;
  /** One line of what happened. */
  text: string;
  actionLabel: string;
  onAction: () => void;
  onDismiss: () => void;
}

export interface ToastStackProps {
  label: string;
  toasts: readonly ToastItem[];
  /** The line under the toasts when more arrived than fit: "and 2 more". */
  more?: string | undefined;
}

export function ToastStack({ label, toasts, more }: ToastStackProps) {
  const colors = useColors();
  if (toasts.length === 0) {
    return null;
  }
  const look = {
    info: [colors.status.infoBg, colors.status.infoFill, colors.status.info],
    warning: [colors.status.warningBg, colors.status.warningFill, colors.status.warning],
    danger: [colors.status.dangerBg, colors.status.dangerFill, colors.status.danger],
  } as const;
  return (
    <View accessibilityLabel={label} accessibilityLiveRegion="polite" style={{ gap: space[2] }}>
      {toasts.map((toast) => (
        <View
          key={toast.id}
          style={{ alignItems: "flex-start", backgroundColor: look[toast.tone][0], borderColor: look[toast.tone][1], borderRadius: app.cardRadius, borderWidth: borderWidth.thin, flexDirection: "row", gap: space[3], padding: space[4], ...shadow.popover }}
        >
          <InkContext.Provider value={look[toast.tone][2]}>
            <Icon name={toast.icon} size={20} />
          </InkContext.Provider>
          <View style={{ flex: 1, gap: 2, minWidth: 0 }}>
            <NativeText style={{ color: colors.text.default, fontSize: scale.md, fontWeight: weights.bold }}>{toast.title}</NativeText>
            <NativeText style={{ color: colors.text.default, fontSize: scale.md }}>{toast.text}</NativeText>
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[2], marginTop: space[1] }}>
              <Button size="sm" variant="secondary" label={toast.actionLabel} context={toast.title} onPress={toast.onAction} />
              <Button size="sm" variant="ghost" icon="close" iconOnly label="Dismiss" context={toast.title} onPress={toast.onDismiss} />
            </View>
          </View>
        </View>
      ))}
      {more ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm, textAlign: "center" }}>{more}</NativeText> : null}
    </View>
  );
}
