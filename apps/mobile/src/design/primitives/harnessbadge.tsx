import { Text as NativeText, View } from "react-native";
import { PROVIDER_INITIALS, providerOf } from "../contract/providers";
import { borderWidth, radius } from "../tokens/tokens";
import { mixColors, size as scale, useColors, weight } from "./theme";

/** The mark of a harness: its initials on a tint of its own hue. The marks are our own, not any maker's logo. It stands beside
 * the harness's name, so a screen reader passes over it. */
export function HarnessBadge({ harness }: { harness: string }) {
  const colors = useColors();
  const id = providerOf(harness);
  const hue = id ? colors.harness[id] : null;
  return (
    <View
      accessible={false}
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
      style={{
        alignItems: "center",
        backgroundColor: hue ? mixColors(hue, colors.app.card, 20) : colors.bg.raised,
        borderColor: hue ? mixColors(hue, colors.app.card, 60) : colors.border.strong,
        borderRadius: radius.md,
        borderWidth: borderWidth.thin,
        height: 24,
        justifyContent: "center",
        width: 24,
      }}
    >
      <NativeText translate="no" allowFontScaling={false} style={{ color: colors.text.default, fontSize: scale.xs, fontWeight: weight.bold }}>
        {id ? PROVIDER_INITIALS[id] : harness.slice(0, 2).toUpperCase()}
      </NativeText>
    </View>
  );
}
