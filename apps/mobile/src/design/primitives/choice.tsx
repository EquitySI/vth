import { Pressable, Text as NativeText, View } from "react-native";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { Icon } from "./icons";
import { InkContext, size as scale, useColors, weight as weights } from "./theme";

export interface ChoiceOption {
  value: string;
  label: string;
  /** A line under the label; a disabled option says here why it is off and what to do. */
  detail?: string | undefined;
  disabled?: boolean | undefined;
}

export interface ChoiceGroup {
  label: string;
  /** What the group means, under its label. */
  hint?: string | undefined;
  options: ChoiceOption[];
}

export interface ChoiceGroupsProps {
  /** The question all groups answer; read out with the first group. */
  label: string;
  groups: ChoiceGroup[];
  value: string;
  onChange: (value: string) => void;
  error?: string | undefined;
}

/** One choice out of several named groups, all visible: radio buttons under group headings. An option can be
 * off and say why. */
export function ChoiceGroups({ label, groups, value, onChange, error }: ChoiceGroupsProps) {
  const colors = useColors();
  return (
    <View accessibilityRole="radiogroup" accessibilityLabel={label} style={{ gap: space[2] }}>
      <NativeText style={{ color: colors.text.muted, fontSize: scale.sm, fontWeight: weights.medium }}>{label}</NativeText>
      {groups.map((group) => (
        <View key={group.label} accessibilityLabel={group.label} style={{ gap: space[1] }}>
          <NativeText style={{ color: colors.text.default, fontSize: scale.md, fontWeight: weights.bold }}>{group.label}</NativeText>
          {group.hint ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{group.hint}</NativeText> : null}
          {group.options.map((option) => {
            const on = option.value === value;
            return (
              <Pressable
                key={option.value}
                accessibilityRole="radio"
                accessibilityState={{ checked: on, disabled: option.disabled ?? false }}
                accessibilityHint={option.detail}
                disabled={option.disabled}
                onPress={() => onChange(option.value)}
                style={{
                  alignItems: "flex-start",
                  backgroundColor: on ? colors.bg.highlight : "transparent",
                  borderColor: on ? colors.border.focus : colors.border.default,
                  borderRadius: radius.md,
                  borderWidth: borderWidth.thin,
                  flexDirection: "row",
                  gap: space[3],
                  minHeight: target.touch,
                  opacity: option.disabled ? 0.65 : 1,
                  padding: space[3],
                }}
              >
                <View style={{ alignItems: "center", borderColor: colors.border.strong, borderRadius: radius.pill, borderWidth: borderWidth.thin, height: 18, justifyContent: "center", marginTop: 1, width: 18 }}>
                  {on ? <View style={{ backgroundColor: colors.border.focus, borderRadius: radius.pill, height: 10, width: 10 }} /> : null}
                </View>
                <View style={{ flex: 1, gap: 2, minWidth: 0 }}>
                  <NativeText style={{ color: colors.text.default, fontSize: scale.md }}>{option.label}</NativeText>
                  {option.detail ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{option.detail}</NativeText> : null}
                </View>
              </Pressable>
            );
          })}
        </View>
      ))}
      {error ? (
        <View accessibilityLiveRegion="polite" style={{ alignItems: "flex-start", flexDirection: "row", gap: space[1] }}>
          <InkContext.Provider value={colors.status.danger}>
            <Icon name="alert" size={14} />
          </InkContext.Provider>
          <NativeText style={{ color: colors.status.danger, flexShrink: 1, fontSize: scale.sm }}>{error}</NativeText>
        </View>
      ) : null}
    </View>
  );
}
