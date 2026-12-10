import { Text as NativeText, View } from "react-native";
import { space } from "../tokens/tokens";
import { Icon, type IconName } from "./icons";
import { SpinnerRing } from "./spinner";
import { InkContext, size as scale, useColors, weight as weights } from "./theme";

export type StepState = "waiting" | "running" | "done" | "failed" | "skipped";

export interface StepItem {
  id: string;
  label: string;
  state: StepState;
  /** What went wrong, for a failed step: its code and message, shown under the label. */
  error?: string | undefined;
}

export interface StepsProps {
  /** The list's name for screen readers. */
  label: string;
  steps: readonly StepItem[];
  /** Fewer lines per step: for a long list. */
  dense?: boolean | undefined;
}

const WORD: Record<StepState, string> = {
  waiting: "Waiting",
  running: "Running",
  done: "Done",
  failed: "Failed",
  skipped: "Skipped",
};

const ICON: Record<Exclude<StepState, "running">, IconName> = {
  waiting: "circle",
  done: "check",
  failed: "alert",
  skipped: "skip",
};

/** A checklist of steps with a state each: the state is always written (Waiting, Running, Done, Failed,
 * Skipped) as well as drawn, so it never rests on colour alone. */
export function Steps({ label, steps, dense = false }: StepsProps) {
  const colors = useColors();
  return (
    <View accessibilityRole="list" accessibilityLabel={label} style={{ gap: dense ? space[1] : space[2] }}>
      {steps.map((step, at) => {
        const ink = step.state === "done" ? colors.status.success : step.state === "failed" ? colors.status.danger : step.state === "running" ? colors.status.info : colors.text.muted;
        return (
          <View key={step.id} accessibilityState={{ busy: step.state === "running" }} style={{ alignItems: "flex-start", flexDirection: "row", gap: space[2] }}>
            <View accessible={false} style={{ alignItems: "center", height: 20, justifyContent: "center", width: 20 }}>
              {step.state === "running" ? (
                <SpinnerRing size={16} color={ink} />
              ) : (
                <InkContext.Provider value={ink}>
                  <Icon name={ICON[step.state]} size={16} />
                </InkContext.Provider>
              )}
            </View>
            <NativeText accessible={false} style={{ color: colors.text.muted, fontSize: scale.sm, minWidth: 14 }}>
              {at + 1}
            </NativeText>
            <View style={{ flex: 1, minWidth: 0 }}>
              <NativeText style={{ color: step.state === "skipped" ? colors.text.muted : colors.text.default, fontSize: scale.md }}>{step.label}</NativeText>
              {step.error ? <NativeText style={{ color: colors.status.danger, fontSize: scale.sm }}>{step.error}</NativeText> : null}
            </View>
            <NativeText style={{ color: ink, fontSize: scale.sm, fontWeight: weights.medium }}>{WORD[step.state]}</NativeText>
          </View>
        );
      })}
    </View>
  );
}
