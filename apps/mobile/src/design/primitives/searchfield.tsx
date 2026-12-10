import { TextInput, View } from "react-native";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { Icon } from "./icons";
import { InkContext, size as scale, useColors } from "./theme";

export interface SearchFieldProps {
  /** The field's name: read by screen readers, and shown as the placeholder. */
  label: string;
  value: string;
  onChange: (value: string) => void;
}

/** A search box that fits a toolbar line: no label above it. */
export function SearchField({ label, value, onChange }: SearchFieldProps) {
  const colors = useColors();
  return (
    <View
      style={{ alignItems: "center", backgroundColor: colors.bg.surface, borderColor: colors.border.strong, borderRadius: radius.md, borderWidth: borderWidth.thin, flex: 1, flexDirection: "row", gap: space[2], minHeight: target.touch, minWidth: 0, paddingHorizontal: space[3] }}
    >
      <InkContext.Provider value={colors.text.muted}>
        <Icon name="search" size={14} />
      </InkContext.Provider>
      <TextInput
        role="searchbox"
        accessibilityLabel={label}
        placeholder={label}
        placeholderTextColor={colors.text.muted}
        inputMode="search"
        autoCorrect={false}
        autoCapitalize="none"
        translate="no"
        value={value}
        onChangeText={onChange}
        style={{ color: colors.text.default, flex: 1, fontSize: scale.md, minHeight: target.touch, minWidth: 0, padding: 0 }}
      />
    </View>
  );
}
