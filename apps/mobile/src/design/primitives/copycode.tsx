import { ScrollView, Text as NativeText, View } from "react-native";
import { borderWidth, radius, space } from "../tokens/tokens";
import { Button } from "./controls";
import { MONO, size as scale, useColors } from "./theme";

export interface CopyCodeProps {
  /** What the text is, read before it and in the copy button's name: "Install command". */
  label: string;
  /** The text, as it is copied: a command, a key, a block of JSON. */
  value: string;
  /** Put `value` on the clipboard. The route does it; a screen never touches the device. */
  onCopy: () => void;
  /** It was copied just now: the button says so and a screen reader hears it. */
  copied?: boolean | undefined;
  /** Break long lines inside the box instead of scrolling sideways: a key, a block of JSON. */
  wrap?: boolean | undefined;
}

/** A command, a key or a block of text in a box with its Copy button beside it. The box scrolls sideways
 * unless `wrap` breaks its lines. */
export function CopyCode({ label, value, onCopy, copied = false, wrap = false }: CopyCodeProps) {
  const colors = useColors();
  const text = (
    <NativeText selectable translate="no" style={{ color: colors.text.default, fontFamily: MONO, fontSize: scale.sm }}>
      {value}
    </NativeText>
  );
  return (
    <View style={{ gap: space[1], minWidth: 0 }}>
      <View style={{ alignItems: "center", flexDirection: "row", gap: space[2] }}>
        <View
          accessibilityLabel={label}
          style={{ backgroundColor: colors.bg.raised, borderColor: colors.border.default, borderRadius: radius.md, borderWidth: borderWidth.thin, flex: 1, minWidth: 0 }}
        >
          {wrap ? (
            <View style={{ paddingHorizontal: space[3], paddingVertical: space[2] }}>{text}</View>
          ) : (
            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ paddingHorizontal: space[3], paddingVertical: space[2] }}>
              {text}
            </ScrollView>
          )}
        </View>
        <Button variant="secondary" size="sm" icon={copied ? "check" : "copy"} label={copied ? "Copied" : "Copy"} context={label} onPress={onCopy} />
      </View>
      <View accessibilityLiveRegion="polite" accessibilityRole="alert" style={{ height: copied ? undefined : 0, overflow: "hidden" }}>
        <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{copied ? `${label} copied to the clipboard` : ""}</NativeText>
      </View>
    </View>
  );
}
