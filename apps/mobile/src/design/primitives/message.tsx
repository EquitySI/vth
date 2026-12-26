import { useEffect, useState, type ReactNode } from "react";
import { Animated, Text as NativeText, View } from "react-native";
import { borderWidth, lineHeight, radius, space } from "../tokens/tokens";
import { CopyButton } from "./chat";
import { Button } from "./controls";
import { Icon } from "./icons";
import { InkContext, size as scale, useColors, useReduceMotion } from "./theme";

// The rows that carry words: what the person wrote (a bubble at the end side; a follow-up that waits for the agent is
// dashed and says "Queued"), what the agent answered (plain text without a bubble, a caret while it streams, and under
// it Copy, the time and what wrote it), and a line of the app between them.

export interface UserBubbleProps {
  /** For a screen reader: "You, 07:56". */
  label: string;
  children: string;
  /** Written while the agent was working: it waits its turn. */
  queued?: boolean | undefined;
  /** What was sent along, above the bubble. */
  above?: ReactNode | undefined;
}

export function UserBubble({ label, children, queued = false, above }: UserBubbleProps) {
  const colors = useColors();
  return (
    <View accessibilityLabel={label} style={{ alignItems: "flex-end", gap: space[1], minWidth: 0 }}>
      {above}
      <View
        style={{
          backgroundColor: queued ? "transparent" : colors.bg.raised,
          borderColor: queued ? colors.border.strong : colors.border.default,
          borderRadius: radius.xl,
          borderStyle: queued ? "dashed" : "solid",
          borderWidth: borderWidth.thin,
          maxWidth: "85%",
          paddingHorizontal: space[4],
          paddingVertical: space[2],
        }}
      >
        <NativeText translate="no" selectable style={{ color: queued ? colors.text.muted : colors.text.default, fontSize: scale.md, lineHeight: Math.round(scale.md * lineHeight.normal) }}>
          {children}
        </NativeText>
      </View>
      {queued ? (
        <View style={{ alignItems: "center", flexDirection: "row", gap: space[1] }}>
          <InkContext.Provider value={colors.text.muted}>
            <Icon name="clock" size={14} />
          </InkContext.Provider>
          <NativeText style={{ color: colors.text.muted, fontSize: scale.xs }}>Queued</NativeText>
        </View>
      ) : null}
    </View>
  );
}

/** The caret at the end of a text that is being written; it stands still when the system asks for less motion. */
function Caret() {
  const colors = useColors();
  const reduce = useReduceMotion();
  const [shown] = useState(() => new Animated.Value(1));
  useEffect(() => {
    if (reduce) {
      shown.setValue(1);
      return undefined;
    }
    const step = (toValue: number) => Animated.timing(shown, { toValue, duration: 0, delay: 500, useNativeDriver: true });
    const loop = Animated.loop(Animated.sequence([step(0), step(1)]));
    loop.start();
    return () => loop.stop();
  }, [reduce, shown]);
  return <Animated.View testID="caret" accessible={false} style={{ backgroundColor: colors.text.muted, height: scale.md, opacity: shown, width: space[1] }} />;
}

export interface OutputMessageProps {
  /** For a screen reader: "Chief of staff, 07:56". */
  label: string;
  /** The text, drawn by `RichText`. */
  children: ReactNode;
  /** What Copy puts on the clipboard: all of the reply. None while it streams. */
  copy?: string | undefined;
  /** The line under it: "07:56 · claude · sonnet". */
  meta?: string | undefined;
  streaming?: boolean | undefined;
}

export function OutputMessage({ label, children, copy, meta, streaming = false }: OutputMessageProps) {
  const colors = useColors();
  return (
    <View accessibilityLabel={label} style={{ gap: space[1], minWidth: 0 }}>
      {children}
      {streaming ? <Caret /> : null}
      {!streaming && (copy || meta) ? (
        <View style={{ alignItems: "center", flexDirection: "row", gap: space[2] }}>
          {copy ? <CopyButton text={copy} /> : null}
          {meta ? <NativeText style={{ color: colors.text.muted, flexShrink: 1, fontSize: scale.xs }}>{meta}</NativeText> : null}
        </View>
      ) : null}
    </View>
  );
}

export interface NoticeLineProps {
  /** What happened, in words: "Stopped by you". */
  children: string;
  action?: { label: string; onPress: () => void } | undefined;
}

/** A line between the messages: something the app or the PC did, not words of the person or the agent. */
export function NoticeLine({ children, action }: NoticeLineProps) {
  const colors = useColors();
  return (
    <View style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[2], justifyContent: "center" }}>
      <NativeText style={{ color: colors.text.muted, flexShrink: 1, fontSize: scale.sm, textAlign: "center" }}>{children}</NativeText>
      {action ? <Button variant="link" size="sm" label={action.label} onPress={action.onPress} /> : null}
    </View>
  );
}
