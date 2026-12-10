import { Pressable, TextInput, View } from "react-native";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { Icon } from "./icons";
import { InkContext, size as scale, useColors } from "./theme";

export interface ToolbarSearchProps {
  /** The field's name; nothing draws it. */
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string | undefined;
}

/** A search box of one line for a toolbar: an icon, the text and a button that clears it. */
export function ToolbarSearch({ label, value, onChange, placeholder }: ToolbarSearchProps) {
  const colors = useColors();
  return (
    <View
      style={{ alignItems: "center", backgroundColor: colors.bg.surface, borderColor: colors.border.strong, borderRadius: radius.md, borderWidth: borderWidth.thin, flexDirection: "row", gap: space[2], minHeight: target.touch, minWidth: 0, paddingLeft: space[3] }}
    >
      <InkContext.Provider value={colors.text.muted}>
        <Icon name="search" size={14} />
      </InkContext.Provider>
      <TextInput
        role="searchbox"
        accessibilityLabel={label}
        placeholder={placeholder}
        placeholderTextColor={colors.text.muted}
        inputMode="search"
        autoCorrect={false}
        autoCapitalize="none"
        spellCheck={false}
        translate="no"
        value={value}
        onChangeText={onChange}
        style={{ color: colors.text.default, flex: 1, fontSize: scale.md, minHeight: target.touch, minWidth: 0, padding: 0 }}
      />
      {value === "" ? null : (
        <Pressable accessibilityRole="button" accessibilityLabel={`Clear ${label.toLowerCase()}`} onPress={() => onChange("")} style={{ alignItems: "center", justifyContent: "center", minHeight: target.touch, minWidth: target.touch }}>
          <Icon name="close" size={14} />
        </Pressable>
      )}
    </View>
  );
}
