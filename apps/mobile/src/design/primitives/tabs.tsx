import type { ReactNode } from "react";
import { Pressable, ScrollView, Text as NativeText, View } from "react-native";
import { borderWidth, space, target } from "../tokens/tokens";
import { size as scale, useColors, weight as weights } from "./theme";

// Tabs inside a screen (Spec 16 section 17): one tablist that holds the tabs and nothing else, and the panel
// of the selected tab.

export interface TabOption {
  id: string;
  label: string;
  /** A number beside the label: how many items the tab holds. */
  count?: number | undefined;
}

export interface TabsProps {
  /** The tablist's name, read by screen readers. */
  label: string;
  tabs: readonly TabOption[];
  active: string;
  onSelect: (id: string) => void;
  /** The panel of the active tab. */
  children: ReactNode;
}

export function Tabs({ label, tabs, active, onSelect, children }: TabsProps) {
  const colors = useColors();
  return (
    <View style={{ gap: space[3], minWidth: 0 }}>
      <ScrollView
        horizontal
        showsHorizontalScrollIndicator={false}
        accessibilityRole="tablist"
        accessibilityLabel={label}
        style={{ borderBottomColor: colors.border.default, borderBottomWidth: borderWidth.thin, flexGrow: 0 }}
      >
        {tabs.map((tab) => {
          const on = tab.id === active;
          return (
            <Pressable
              key={tab.id}
              accessibilityRole="tab"
              accessibilityState={{ selected: on }}
              onPress={() => onSelect(tab.id)}
              style={{ borderBottomColor: on ? colors.border.focus : "transparent", borderBottomWidth: borderWidth.focus, justifyContent: "center", minHeight: target.touch, paddingHorizontal: space[4] }}
            >
              <NativeText style={{ color: on ? colors.text.default : colors.text.muted, fontSize: scale.md, fontWeight: weights.medium }}>
                {tab.label}
                {tab.count !== undefined ? " " : null}
                {tab.count !== undefined ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{tab.count}</NativeText> : null}
              </NativeText>
            </Pressable>
          );
        })}
      </ScrollView>
      <View accessibilityRole="none" style={{ minWidth: 0 }}>
        {children}
      </View>
    </View>
  );
}
