import type { ReactNode } from "react";
import { Text as NativeText, View } from "react-native";
import { radius, space } from "../tokens/tokens";
import { Icon, type IconName } from "./icons";
import { SpinnerRing } from "./spinner";
import { InkContext, useColors } from "./theme";

// The round mark at the start of a row of the app. For a chat it says what the chat is doing: a turning ring while it works, a
// pause while it waits for the person, a warning after an error, a check when it ended. Each has a shape of its own, so the
// colour is never the only sign, and its word for a screen reader. The bell at the end of a row is drawn only for what waits.

export type MarkTone = "info" | "warning" | "danger" | "muted";
export type WorkMarkState = "working" | "waiting" | "failed" | "done";

const LOOK: Record<Exclude<WorkMarkState, "working">, { icon: IconName; tone: MarkTone }> = {
  waiting: { icon: "pause", tone: "warning" },
  failed: { icon: "alert", tone: "danger" },
  done: { icon: "check", tone: "muted" },
};

/** Drawn nowhere, still read. */
function Word({ children }: { children: string | undefined }) {
  return children ? (
    <View style={{ height: 1, overflow: "hidden", position: "absolute", width: 1 }}>
      <NativeText>{children}</NativeText>
    </View>
  ) : null;
}

function Disc({ tone, size, label, children }: { tone: MarkTone; size: number; label: string | undefined; children: (ink: string) => ReactNode }) {
  const colors = useColors();
  const ink = tone === "muted" ? colors.text.muted : colors.status[tone];
  const back = tone === "muted" ? colors.app.fill : colors.status[`${tone}Bg`];
  return (
    <View style={{ alignItems: "center", backgroundColor: back, borderRadius: radius.pill, height: size, justifyContent: "center", width: size }}>
      <InkContext.Provider value={ink}>{children(ink)}</InkContext.Provider>
      <Word>{label}</Word>
    </View>
  );
}

/** An icon in a tinted circle and its word for a screen reader; no word where the row's text says it. */
export function RowMark({ icon, tone, label }: { icon: IconName; tone: MarkTone; label?: string | undefined }) {
  return (
    <Disc tone={tone} size={space[7]} label={label}>
      {() => <Icon name={icon} size={16} />}
    </Disc>
  );
}

export function WorkMark({ state, label }: { state: WorkMarkState; label: string }) {
  if (state !== "working") {
    return <RowMark {...LOOK[state]} label={label} />;
  }
  return (
    <Disc tone="info" size={space[7]} label={label}>
      {(ink) => <SpinnerRing size={16} color={ink} />}
    </Disc>
  );
}

/** It needs the person: a bell in the warning colour. `label` says so where nothing else in the row does. */
export function NeedsBell({ label }: { label?: string | undefined }) {
  return (
    <Disc tone="warning" size={space[6]} label={label}>
      {() => <Icon name="bell" size={14} />}
    </Disc>
  );
}
