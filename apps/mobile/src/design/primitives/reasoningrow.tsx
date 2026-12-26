import { useState } from "react";
import { Pressable, Text as NativeText, View } from "react-native";
import { borderWidth, lineHeight, space, target } from "../tokens/tokens";
import { Button } from "./controls";
import { Icon } from "./icons";
import { SpinnerRing } from "./spinner";
import { InkContext, size as scale, useColors, weight as weights } from "./theme";

// The thoughts of a turn: a row that reads "Thinking" with a spinner and the last line while they stream, and "Thought"
// (with the seconds, where they are known) when they are done, closed. Open, it shows the muted text, 12 lines at most
// before "Show all".

const VISIBLE_LINES = 12;

export interface ReasoningRowProps {
  streaming: boolean;
  /** Seconds the thinking took; null when nobody counted them. */
  seconds: number | null;
  text: string;
  /** Drawn open from the start. */
  defaultOpen?: boolean | undefined;
}

function lastLine(text: string): string {
  const lines = text.split("\n").filter((line) => line.trim() !== "");
  return lines[lines.length - 1] ?? "";
}

export function ReasoningRow({ streaming, seconds, text, defaultOpen = false }: ReasoningRowProps) {
  const colors = useColors();
  const [open, setOpen] = useState(defaultOpen);
  const [all, setAll] = useState(false);
  // Only a drawn text can tell how many lines it takes.
  const [full, setFull] = useState(false);
  const title = streaming ? "Thinking" : seconds === null ? "Thought" : `Thought for ${seconds} s`;
  return (
    <InkContext.Provider value={colors.text.muted}>
      <View style={{ minWidth: 0 }}>
        <Pressable
          accessibilityRole="button"
          accessibilityState={{ expanded: open, busy: streaming }}
          onPress={() => setOpen(!open)}
          style={{ alignItems: "center", alignSelf: "flex-start", flexDirection: "row", gap: space[2], maxWidth: "100%", minHeight: target.touch, paddingHorizontal: space[1] }}
        >
          {streaming ? <SpinnerRing size={14} color={colors.text.muted} /> : <Icon name="sparkles" size={14} />}
          <NativeText style={{ color: colors.text.muted, fontSize: scale.sm, fontWeight: weights.medium }}>{title}</NativeText>
          {streaming && !open ? (
            <NativeText translate="no" numberOfLines={1} style={{ color: colors.text.muted, flexShrink: 1, fontSize: scale.sm }}>
              {lastLine(text)}
            </NativeText>
          ) : null}
          <Icon name={open ? "chevronDown" : "chevronRight"} size={14} />
        </Pressable>
        {open ? (
          <View style={{ borderLeftColor: colors.border.default, borderLeftWidth: borderWidth.focus, gap: space[1], marginLeft: space[2], minWidth: 0, paddingLeft: space[3] }}>
            <NativeText
              translate="no"
              selectable
              numberOfLines={all ? undefined : VISIBLE_LINES}
              onTextLayout={(event) => setFull(event.nativeEvent.lines.length >= VISIBLE_LINES)}
              style={{ color: colors.text.muted, fontSize: scale.sm, lineHeight: Math.round(scale.sm * lineHeight.normal) }}
            >
              {text}
            </NativeText>
            {full || all ? <Button variant="link" size="sm" label={all ? "Show less" : "Show all"} context="of the thoughts" onPress={() => setAll(!all)} /> : null}
          </View>
        ) : null}
      </View>
    </InkContext.Provider>
  );
}
