import { Pressable, ScrollView, Text as NativeText, TextInput, View } from "react-native";
import type { ReactNode } from "react";
import { borderWidth, layout, radius, space, target } from "../tokens/tokens";
import { Button } from "./controls";
import { Icon, type IconName } from "./icons";
import { InkContext, SCRIM, shadow, size as scale, useColors, weight as weights } from "./theme";
import { Kbd } from "./text";
import { AppWindow, WindowPanel } from "./window";

export interface PaletteOption {
  id: string;
  label: string;
  /** A line after the label: what it is for, or where it is. */
  detail?: string | undefined;
  icon?: IconName | undefined;
  /** The kind of thing it is, in words: "Alpha", "Run". */
  kind?: string | undefined;
  /** The shortcut that does the same, one key per item: ["Ctrl", "J"]. */
  keys?: readonly string[] | undefined;
}

export interface PaletteGroup {
  id: string;
  label: string;
  options: readonly PaletteOption[];
  /** Said under the group when more than these match: "Showing 8 of 120. Keep typing to narrow." */
  more?: string | undefined;
}

export interface PaletteHint {
  keys: readonly string[];
  label: string;
}

export interface PaletteProps {
  /** The overlay's name for screen readers: "Command palette". */
  label: string;
  query: string;
  onQuery: (query: string) => void;
  placeholder?: string | undefined;
  groups: readonly PaletteGroup[];
  /** The id of the option the arrow keys are on; Enter runs it. */
  selected: string | null;
  onSelect: (id: string) => void;
  onRun: (id: string) => void;
  /** The arrow keys: 1 is down, -1 is up. The caller wraps at the ends. */
  onMove: (delta: 1 | -1) => void;
  onRunSelected: () => void;
  /** The Close button, a press outside and the back button. */
  onClose: () => void;
  /** What it says when nothing matches. */
  empty: ReactNode;
  /** A line between the box and the list: what is missing and why. */
  note?: ReactNode | undefined;
  /** The keys it understands, shown at the foot. */
  hints: readonly PaletteHint[];
}

/** A search box over a short list, over everything else. On the app the sheet opens over the screen; the return key
 * runs the option it is on, a press runs the one pressed, and the back button closes it. */
export function Palette({ label, query, onQuery, placeholder, groups, selected, onSelect, onRun, onRunSelected, onClose, empty, note, hints }: PaletteProps) {
  const colors = useColors();
  const count = groups.reduce((total, group) => total + group.options.length, 0);
  return (
    <AppWindow testID="palette" motion="fade" onRequestClose={onClose}>
      <View style={{ backgroundColor: SCRIM, flex: 1, paddingTop: space[8] }}>
        <Pressable accessible={false} focusable={false} testID="palette-outside" onPress={onClose} style={{ ...absolute }} />
        <WindowPanel
          accessibilityViewIsModal
          accessibilityLabel={label}
          style={{ alignSelf: "center", backgroundColor: colors.bg.raised, borderRadius: radius.lg, maxHeight: "90%", maxWidth: layout.sheet, overflow: "hidden", width: "100%", ...shadow.popover }}
        >
          <View style={{ alignItems: "center", borderBottomColor: colors.border.default, borderBottomWidth: borderWidth.thin, flexDirection: "row", gap: space[2], paddingHorizontal: space[3] }}>
            <InkContext.Provider value={colors.text.muted}>
              <Icon name="search" size={20} />
            </InkContext.Provider>
            <TextInput
              accessibilityLabel="Search commands, screens and objects"
              autoCapitalize="none"
              autoCorrect={false}
              autoFocus
              onChangeText={onQuery}
              onSubmitEditing={onRunSelected}
              placeholder={placeholder}
              placeholderTextColor={colors.text.muted}
              returnKeyType="go"
              value={query}
              style={{ color: colors.text.default, flex: 1, fontSize: scale.lg, minHeight: target.touch }}
            />
            <Button label="Close" iconOnly icon="close" variant="ghost" onPress={onClose} />
          </View>
          {note ? <View style={{ padding: space[3] }}>{typeof note === "string" ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{note}</NativeText> : note}</View> : null}
          {count === 0 ? (
            <View accessibilityLiveRegion="polite" style={{ padding: space[4] }}>
              {typeof empty === "string" ? <NativeText style={{ color: colors.text.muted, fontSize: scale.md }}>{empty}</NativeText> : empty}
            </View>
          ) : (
            <ScrollView accessibilityLabel="Results" keyboardShouldPersistTaps="handled" style={{ flexShrink: 1 }}>
              {groups
                .filter((group) => group.options.length > 0)
                .map((group) => (
                  <View key={group.id} accessibilityLabel={group.label} style={{ paddingVertical: space[1] }}>
                    <NativeText accessibilityRole="header" style={{ color: colors.text.muted, fontSize: scale.xs, fontWeight: weights.medium, paddingHorizontal: space[4], paddingVertical: space[1] }}>
                      {group.label}
                    </NativeText>
                    {group.options.map((option) => {
                      const on = option.id === selected;
                      return (
                        <Pressable
                          key={option.id}
                          role="option"
                          accessibilityLabel={option.label}
                          accessibilityState={{ selected: on }}
                          onPress={() => onRun(option.id)}
                          onLongPress={() => onSelect(option.id)}
                          style={{ alignItems: "center", backgroundColor: on ? colors.bg.hover : "transparent", flexDirection: "row", gap: space[3], minHeight: target.touch, paddingHorizontal: space[4], paddingVertical: space[2] }}
                        >
                          {option.icon ? (
                            <InkContext.Provider value={colors.text.muted}>
                              <Icon name={option.icon} size={18} />
                            </InkContext.Provider>
                          ) : null}
                          <View style={{ flex: 1, minWidth: 0 }}>
                            <NativeText style={{ color: colors.text.default, fontSize: scale.md }}>{option.label}</NativeText>
                            {option.detail ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{option.detail}</NativeText> : null}
                          </View>
                          {option.kind ? <NativeText style={{ color: colors.text.muted, fontSize: scale.xs }}>{option.kind}</NativeText> : null}
                          {option.keys ? <Kbd keys={[...option.keys]} /> : null}
                        </Pressable>
                      );
                    })}
                    {group.more ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm, paddingHorizontal: space[4] }}>{group.more}</NativeText> : null}
                  </View>
                ))}
            </ScrollView>
          )}
          <View style={{ borderTopColor: colors.border.default, borderTopWidth: borderWidth.thin, flexDirection: "row", flexWrap: "wrap", gap: space[3], padding: space[3] }}>
            {hints.map((hint) => (
              <View key={hint.label} style={{ alignItems: "center", flexDirection: "row", gap: space[1] }}>
                <Kbd keys={[...hint.keys]} />
                <NativeText style={{ color: colors.text.muted, fontSize: scale.xs }}>{hint.label}</NativeText>
              </View>
            ))}
          </View>
        </WindowPanel>
      </View>
    </AppWindow>
  );
}

const absolute = { bottom: 0, left: 0, position: "absolute", right: 0, top: 0 } as const;
