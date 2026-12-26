import type { ReactNode } from "react";
import { Text as NativeText, View } from "react-native";
import { borderWidth, space } from "../tokens/tokens";
import { size as scale, useColors } from "./theme";

export interface QuoteProps {
  /** The words, as a text. */
  children: ReactNode;
  /** Whose words they are: read after the quote. */
  by?: string | undefined;
}

/** Words that are someone else's, set apart so a person judges them as they were written. */
export function Quote({ children, by }: QuoteProps) {
  const colors = useColors();
  return (
    <View style={{ borderLeftColor: colors.border.strong, borderLeftWidth: borderWidth.focus, gap: space[1], minWidth: 0, paddingLeft: space[3] }}>
      {children}
      {by ? <NativeText style={{ color: colors.text.muted, fontSize: scale.xs }}>{by}</NativeText> : null}
    </View>
  );
}
