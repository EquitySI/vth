import { Pressable, ScrollView, Text as NativeText, View } from "react-native";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { Icon } from "./icons";
import { InkContext, size as scale, useColors, weight as weights } from "./theme";

export interface StepLineItem {
  id: string;
  label: string;
  /** "6 ticked", "Run again", "Needs a fit". */
  note: string;
  state: "done" | "todo" | "stale" | "locked" | "skipped";
}

export interface StepLineProps {
  /** The list's name for screen readers: "Steps of the builder". */
  label: string;
  steps: readonly StepLineItem[];
  current: string;
  onPick: (id: string) => void;
}

/** The steps of a flow in a row, each with its state and a note; a step that is locked or skipped is not a target. */
export function StepLine({ label, steps, current, onPick }: StepLineProps) {
  const colors = useColors();
  return (
    <ScrollView horizontal showsHorizontalScrollIndicator={false} accessibilityLabel={label} contentContainerStyle={{ gap: space[2] }}>
      {steps.map((step, at) => {
        const on = step.id === current;
        const off = step.state === "locked" || step.state === "skipped";
        const ink = step.state === "done" ? colors.status.success : step.state === "stale" ? colors.status.warning : colors.text.muted;
        return (
          <Pressable
            key={step.id}
            accessibilityRole="button"
            accessibilityState={{ disabled: off, selected: on }}
            aria-current={on ? "step" : undefined}
            disabled={off}
            onPress={() => onPick(step.id)}
            style={{ alignItems: "center", backgroundColor: on ? colors.bg.highlight : colors.app.card, borderColor: on ? colors.border.focus : colors.app.line, borderRadius: radius.pill, borderWidth: borderWidth.thin, flexDirection: "row", gap: space[2], minHeight: target.touch, opacity: off ? 0.6 : 1, paddingHorizontal: space[3] }}
          >
            <View accessible={false} style={{ alignItems: "center", borderColor: ink, borderRadius: radius.pill, borderWidth: borderWidth.thin, height: 22, justifyContent: "center", width: 22 }}>
              {step.state === "done" ? (
                <InkContext.Provider value={ink}>
                  <Icon name="check" size={14} />
                </InkContext.Provider>
              ) : step.state === "stale" ? (
                <InkContext.Provider value={ink}>
                  <Icon name="alert" size={14} />
                </InkContext.Provider>
              ) : (
                <NativeText style={{ color: ink, fontSize: scale.xs, fontWeight: weights.bold }}>{at + 1}</NativeText>
              )}
            </View>
            <NativeText style={{ color: colors.text.default, fontSize: scale.sm }}>
              <NativeText style={{ fontWeight: weights.medium }}>{step.label}</NativeText> <NativeText style={{ color: colors.text.muted }}>{step.note}</NativeText>
            </NativeText>
          </Pressable>
        );
      })}
    </ScrollView>
  );
}
