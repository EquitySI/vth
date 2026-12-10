import { Text as NativeText, View } from "react-native";
import { borderWidth, radius } from "../tokens/tokens";
import { size as scale, useColors, weight as weights } from "./theme";

export interface MarkProps {
  /** One or two letters: a venue's or an account's initials. Never a logo. */
  text: string;
}

/** A neutral tile with initials: the mark of a venue or an account. Decorative: the name beside it says it. */
export function Mark({ text }: MarkProps) {
  const colors = useColors();
  return (
    <View
      accessible={false}
      importantForAccessibility="no-hide-descendants"
      style={{ alignItems: "center", backgroundColor: colors.bg.raised, borderColor: colors.border.default, borderRadius: radius.md, borderWidth: borderWidth.thin, height: 28, justifyContent: "center", width: 28 }}
    >
      <NativeText translate="no" style={{ color: colors.text.muted, fontSize: scale.xs, fontWeight: weights.bold }}>
        {text.slice(0, 2)}
      </NativeText>
    </View>
  );
}
