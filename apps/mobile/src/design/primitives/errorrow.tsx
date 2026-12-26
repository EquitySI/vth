import { Text as NativeText, View } from "react-native";
import { borderWidth, radius, space } from "../tokens/tokens";
import { Button } from "./controls";
import { Icon } from "./icons";
import { InkContext, size as scale, useColors, weight as weights } from "./theme";

export interface ErrorRowProps {
  /** The reason, in words. */
  reason: string;
  onRetry?: (() => void) | undefined;
  /** Offered when the harness is the cause. */
  onSwitch?: (() => void) | undefined;
}

/** A turn that failed, inline where it failed: the reason in words and what can be done about it. */
export function ErrorRow({ reason, onRetry, onSwitch }: ErrorRowProps) {
  const colors = useColors();
  return (
    <View
      accessibilityLabel="The reply failed"
      style={{ alignItems: "flex-start", backgroundColor: colors.status.dangerBg, borderColor: colors.status.dangerFill, borderRadius: radius.md, borderWidth: borderWidth.thin, flexDirection: "row", gap: space[2], paddingHorizontal: space[3], paddingVertical: space[2] }}
    >
      <View style={{ paddingTop: space[1] }}>
        <InkContext.Provider value={colors.status.danger}>
          <Icon name="alert" size={16} />
        </InkContext.Provider>
      </View>
      <View style={{ flex: 1, gap: space[1], minWidth: 0 }}>
        <NativeText style={{ color: colors.status.danger, fontSize: scale.md, fontWeight: weights.medium }}>The reply failed</NativeText>
        <NativeText selectable style={{ color: colors.text.default, fontSize: scale.md }}>{reason}</NativeText>
        {onRetry || onSwitch ? (
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[2] }}>
            {onRetry ? <Button size="sm" variant="secondary" icon="refresh" label="Retry" onPress={onRetry} /> : null}
            {onSwitch ? <Button size="sm" variant="ghost" label="Switch harness" onPress={onSwitch} /> : null}
          </View>
        ) : null}
      </View>
    </View>
  );
}
