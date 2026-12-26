import { useState, type ReactNode } from "react";
import { Pressable, Text as NativeText, View } from "react-native";
import type { ToolKind, ToolStatus } from "../contract/chatStream";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { CodeView } from "./codeview";
import { Button } from "./controls";
import { Icon, type IconName } from "./icons";
import { SpinnerRing } from "./spinner";
import { InkContext, TABULAR, size as scale, useColors, weight as weights } from "./theme";

// A tool call of a turn as a compact card: what it did in words ("Read a file"), and whether it runs, is done or failed
// (the word as well as the mark). A press opens what it said, 8 lines before "Show all". What it was asked with is a
// command or a path, so the phone never shows that and says where to read it. Calls in a row are folded in one line, "4
// tool calls", with the failed ones marked.

const KIND_ICON: Record<ToolKind, IconName> = { read: "file", search: "search", edit: "edit", run: "terminal", fetch: "globe", mcp: "plug" };
const STATUS_WORD: Record<ToolStatus, string> = { running: "Running", done: "Done", failed: "Failed" };
const VISIBLE_LINES = 8;

/** Under every opened call. */
export const FULL_ON_PC = "The full input and output are on the PC.";

export interface ToolCallProps {
  kind: ToolKind;
  /** What it did, in words. */
  title: string;
  status: ToolStatus;
  /** "1.9 s", where it is known. */
  duration?: string | undefined;
  /** What it said, without paths and commands; empty when nothing of it can be shown. */
  output: string;
  /** The reason in words when it failed. */
  error?: string | null | undefined;
  defaultOpen?: boolean | undefined;
}

export function ToolCall({ kind, title, status, duration, output, error, defaultOpen = false }: ToolCallProps) {
  const colors = useColors();
  const [open, setOpen] = useState(defaultOpen);
  const [all, setAll] = useState(false);
  const small = { color: colors.text.muted, fontSize: scale.xs } as const;
  const stateInk = { running: colors.text.muted, done: colors.status.success, failed: colors.status.danger }[status];
  const lines = output.split("\n").length;
  return (
    <View style={{ backgroundColor: colors.bg.surface, borderColor: status === "failed" ? colors.status.dangerFill : colors.border.default, borderRadius: radius.md, borderWidth: borderWidth.thin, minWidth: 0 }}>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ expanded: open, busy: status === "running" }}
        onPress={() => setOpen(!open)}
        style={{ alignItems: "center", flexDirection: "row", gap: space[2], minHeight: target.touch, paddingHorizontal: space[2] }}
      >
        <InkContext.Provider value={colors.text.muted}>
          <Icon name={KIND_ICON[kind]} size={14} />
        </InkContext.Provider>
        <NativeText numberOfLines={1} style={{ color: colors.text.default, flex: 1, fontSize: scale.sm }}>
          {title}
        </NativeText>
        <InkContext.Provider value={stateInk}>
          {status === "running" ? <SpinnerRing size={12} color={stateInk} /> : <Icon name={status === "done" ? "check" : "close"} size={14} />}
        </InkContext.Provider>
        <NativeText style={{ ...small, color: stateInk }}>{STATUS_WORD[status]}</NativeText>
        {duration ? <NativeText style={{ ...small, ...TABULAR }}>{duration}</NativeText> : null}
        <InkContext.Provider value={colors.text.muted}>
          <Icon name={open ? "chevronUp" : "chevronDown"} size={14} />
        </InkContext.Provider>
      </Pressable>
      {open ? (
        <View style={{ borderTopColor: colors.border.default, borderTopWidth: borderWidth.thin, gap: space[2], minWidth: 0, padding: space[2] }}>
          {error ? (
            <NativeText selectable style={{ color: colors.status.danger, fontSize: scale.sm }}>
              {error}
            </NativeText>
          ) : output !== "" ? (
            <View style={{ gap: space[1], minWidth: 0 }}>
              <NativeText style={{ ...small, fontWeight: weights.medium }}>Output</NativeText>
              <CodeView label="Output" code={output} plain visibleLines={all ? undefined : VISIBLE_LINES} />
              {lines > VISIBLE_LINES ? <Button variant="link" size="sm" label={all ? "Show less" : "Show all"} context="of the output" onPress={() => setAll(!all)} /> : null}
            </View>
          ) : status === "running" ? (
            <NativeText style={small}>No output yet</NativeText>
          ) : null}
          <NativeText style={small}>{FULL_ON_PC}</NativeText>
        </View>
      ) : null}
    </View>
  );
}

export interface ToolFoldProps {
  count: number;
  /** How many of them failed. */
  failed: number;
  /** Open from the start: while one of them runs. */
  defaultOpen?: boolean | undefined;
  children: ReactNode;
}

export function ToolFold({ count, failed, defaultOpen = false, children }: ToolFoldProps) {
  const colors = useColors();
  const [open, setOpen] = useState(defaultOpen);
  return (
    <View style={{ gap: space[1], minWidth: 0 }}>
      <InkContext.Provider value={colors.text.muted}>
        <Pressable
          accessibilityRole="button"
          accessibilityState={{ expanded: open }}
          onPress={() => setOpen(!open)}
          style={{ alignItems: "center", alignSelf: "flex-start", flexDirection: "row", gap: space[2], minHeight: target.touch, paddingHorizontal: space[1] }}
        >
          <Icon name="terminal" size={14} />
          <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{`${count} tool calls`}</NativeText>
          {failed > 0 ? (
            <View style={{ alignItems: "center", backgroundColor: colors.status.dangerBg, borderRadius: radius.pill, flexDirection: "row", gap: space[1], paddingHorizontal: space[2] }}>
              <InkContext.Provider value={colors.status.danger}>
                <Icon name="close" size={14} />
              </InkContext.Provider>
              <NativeText style={{ color: colors.status.danger, fontSize: scale.xs }}>{`${failed} failed`}</NativeText>
            </View>
          ) : null}
          <Icon name={open ? "chevronDown" : "chevronRight"} size={14} />
        </Pressable>
      </InkContext.Provider>
      {open ? <View style={{ gap: space[1], marginLeft: space[2], minWidth: 0 }}>{children}</View> : null}
    </View>
  );
}
