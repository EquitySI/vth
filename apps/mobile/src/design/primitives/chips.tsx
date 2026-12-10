import { Pressable, Text as NativeText, View } from "react-native";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { Button } from "./controls";
import { Icon } from "./icons";
import { size as scale, useColors } from "./theme";

export interface Chip {
  id: string;
  /** What the filter holds, in words: "close is above 40,000". */
  label: string;
}

export interface FilterChipsProps {
  /** The group's name. */
  label: string;
  chips: readonly Chip[];
  onRemove: (id: string) => void;
  onClear: () => void;
}

/** The filters that are on: each one a chip that takes itself off, and one button that takes all off. */
export function FilterChips({ label, chips, onRemove, onClear }: FilterChipsProps) {
  const colors = useColors();
  return (
    <View accessibilityLabel={label} style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[2] }}>
      {chips.map((chip) => (
        <Pressable
          key={chip.id}
          accessibilityRole="button"
          accessibilityLabel={`${chip.label}, remove filter`}
          onPress={() => onRemove(chip.id)}
          style={{ alignItems: "center", backgroundColor: colors.bg.raised, borderColor: colors.border.default, borderRadius: radius.pill, borderWidth: borderWidth.thin, flexDirection: "row", gap: space[2], minHeight: target.touch, paddingHorizontal: space[3] }}
        >
          <NativeText style={{ color: colors.text.default, fontSize: scale.sm }}>{chip.label}</NativeText>
          <Icon name="close" size={14} />
        </Pressable>
      ))}
      <Button variant="link" label="Clear" onPress={onClear} />
    </View>
  );
}
