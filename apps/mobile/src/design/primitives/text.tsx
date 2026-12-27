import type { ReactNode } from "react";
import { ScrollView, Text as NativeText, View, type TextStyle } from "react-native";
import { borderWidth, lineHeight, radius, space } from "../tokens/tokens";
import { MONO, TABULAR, size as scale, toneColor, useColors, useInk, weight as weights } from "./theme";

export type Tone = "default" | "muted" | "faint" | "success" | "warning" | "danger" | "info";
export type TextSize = "xs" | "sm" | "md" | "lg" | "xl" | "xxl";

export interface TextProps {
  children: ReactNode;
  /** `number` uses tabular figures, and is never cut: one that has no room wraps; `mono` is for ids, addresses and code. */
  variant?: "body" | "small" | "number" | "mono" | undefined;
  tone?: Tone | undefined;
  size?: TextSize | undefined;
  weight?: "regular" | "medium" | "bold" | undefined;
  /** Cut the text after this many lines. */
  lines?: number | undefined;
  /** Read the text out when it changes, politely: a count or a status that updates live. */
  announce?: boolean | undefined;
  align?: "start" | "end" | "center" | undefined;
  /** Keep the text on one line (a short id or a kind); it never wraps. */
  nowrap?: boolean | undefined;
  /** One line no wider than a table column, the rest behind an ellipsis: a long message in a dense row. The
   * whole text is still read out, and shows on a long press. */
  truncate?: boolean | undefined;
}

const ALIGN = { start: "left", end: "right", center: "center" } as const;

/** All text is inside Text or Heading, as React Native requires. The type follows the system's dynamic type. */
export function Text(props: TextProps) {
  const { children, variant = "body", tone = "default", size, weight, lines, align, nowrap, truncate, announce } = props;
  const colors = useColors();
  const ink = useInk();
  const sized = size === "xl" || size === "xxl";
  const style: TextStyle = {
    color: tone === "default" ? ink : toneColor(colors, tone),
    fontSize: size ? scale[size] : variant === "small" || variant === "mono" ? scale.sm : scale.md,
    ...(sized ? { lineHeight: Math.round(scale[size] * lineHeight.tight * 1.1) } : {}),
    ...(variant === "number" ? TABULAR : {}),
    ...(variant === "mono" ? { fontFamily: MONO } : {}),
    ...(weight ? { fontWeight: weights[weight] } : {}),
    ...(align ? { textAlign: ALIGN[align] } : {}),
  };
  const oneLine = nowrap || truncate;
  return (
    <NativeText
      style={style}
      numberOfLines={truncate ? 1 : lines ?? (oneLine ? 1 : undefined)}
      ellipsizeMode="tail"
      accessibilityLiveRegion={announce ? "polite" : undefined}
      accessibilityRole={announce ? "alert" : undefined}
      accessibilityLabel={truncate && typeof children === "string" ? children : undefined}
      maxFontSizeMultiplier={oneLine || variant === "number" ? 1.6 : undefined}
    >
      {children}
    </NativeText>
  );
}

/** A section title. The screen title (level 1) belongs to Screen. */
export function Heading({
  children,
  level = 2,
  size,
  align,
}: {
  children: ReactNode;
  level?: 2 | 3 | undefined;
  size?: TextSize | undefined;
  align?: "start" | "end" | "center" | undefined;
}) {
  const colors = useColors();
  return (
    <NativeText
      accessibilityRole="header"
      style={{
        color: colors.text.default,
        fontSize: scale[size ?? "md"],
        fontWeight: level === 2 ? weights.bold : weights.medium,
        lineHeight: Math.round(scale[size ?? "md"] * lineHeight.tight * 1.15),
        ...(align ? { textAlign: ALIGN[align] } : {}),
      }}
    >
      {children}
    </NativeText>
  );
}

/** A block of code, a command or a path: monospaced, scrolls sideways inside itself. */
export function Code({ children, label }: { children: string; label: string }) {
  const colors = useColors();
  return (
    <View
      accessible
      accessibilityLabel={label}
      style={{
        backgroundColor: colors.bg.raised,
        borderColor: colors.border.default,
        borderRadius: radius.md,
        borderWidth: borderWidth.thin,
      }}
    >
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ paddingHorizontal: space[3], paddingVertical: space[2] }}>
        <NativeText selectable translate="no" style={{ color: colors.text.default, fontFamily: MONO, fontSize: scale.sm, lineHeight: scale.sm * lineHeight.normal }}>
          {children}
        </NativeText>
      </ScrollView>
    </View>
  );
}

/** A keyboard shortcut, one key per item. */
export function Kbd({ keys }: { keys: string[] }) {
  const colors = useColors();
  return (
    <View style={{ flexDirection: "row", gap: space[1] }}>
      {keys.map((key) => (
        <View
          key={key}
          style={{
            backgroundColor: colors.bg.raised,
            borderColor: colors.border.default,
            borderRadius: radius.sm,
            borderWidth: borderWidth.thin,
            paddingHorizontal: space[1],
          }}
        >
          <NativeText style={{ color: colors.text.muted, fontFamily: MONO, fontSize: scale.xs }}>{key}</NativeText>
        </View>
      ))}
    </View>
  );
}
