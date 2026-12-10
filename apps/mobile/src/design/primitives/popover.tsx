import type { ReactNode } from "react";
import { Pressable, Text as NativeText, View } from "react-native";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { useT } from "../i18n";
import { Icon, type IconName } from "./icons";
import { PopupSheet } from "./menu";
import { InkContext, size as scale, toneColor, useColors, weight as weights } from "./theme";

// A popup that holds a short list with its own actions, opened from a button of the top bar. It has the
// look of the menus (menu.tsx); on the app it is a sheet from the bottom edge.

export interface PopoverProps {
  /** The button's accessible name; it starts with the words it shows. */
  label: string;
  icon: IconName;
  /** The words beside the icon; a narrow bar keeps the icon and the value. */
  text: string;
  value?: string | undefined;
  tone?: "danger" | undefined;
  /** The popup's heading and name. */
  title: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  children: ReactNode;
}

export function Popover(props: PopoverProps) {
  const colors = useColors();
  const { open, onOpenChange } = props;
  const ink = props.tone === "danger" ? colors.status.danger : colors.text.default;
  return (
    <>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={props.label}
        accessibilityState={{ expanded: open }}
        onPress={() => onOpenChange(!open)}
        style={({ pressed }) => ({
          alignItems: "center",
          backgroundColor: pressed ? colors.bg.hover : "transparent",
          borderColor: props.tone === "danger" ? colors.status.danger : colors.border.strong,
          borderRadius: radius.md,
          borderWidth: borderWidth.thin,
          flexDirection: "row",
          gap: space[2],
          minHeight: target.touch,
          paddingHorizontal: space[3],
        })}
      >
        <InkContext.Provider value={ink}>
          <Icon name={props.icon} size={14} />
        </InkContext.Provider>
        <NativeText style={{ color: ink, fontSize: scale.md, fontWeight: weights.medium }}>{props.text}</NativeText>
        {props.value ? <NativeText style={{ color: colors.text.muted, fontSize: scale.md }}>{props.value}</NativeText> : null}
      </Pressable>
      {open ? (
        <PopupSheet title={props.title} onClose={() => onOpenChange(false)}>
          {props.children}
        </PopupSheet>
      ) : null}
    </>
  );
}

export interface PopoverRowProps {
  title: string;
  /** A word for the state, with its tone. */
  state: { word: string; tone: "info" | "success" | "danger" | "muted" };
  /** A second line: how far, since when, or why it failed. */
  detail: string;
  /** 0 to 1 while it runs. */
  progress?: number | undefined;
  fresh?: boolean | undefined;
  action?: { label: string; context: string; onPress: () => void } | undefined;
}

export function PopoverList({ label, children }: { label: string; children: ReactNode }) {
  return (
    <View accessibilityLabel={label} accessibilityRole="list" style={{ gap: space[1] }}>
      {children}
    </View>
  );
}

export function PopoverRow(props: PopoverRowProps) {
  const t = useT();
  const colors = useColors();
  const progress = props.progress === undefined ? undefined : Math.max(0, Math.min(1, props.progress));
  return (
    <View style={{ alignItems: "center", backgroundColor: props.fresh ? colors.bg.hover : "transparent", borderRadius: radius.md, flexDirection: "row", gap: space[3], minHeight: target.touch, padding: space[2] }}>
      <View style={{ flex: 1, gap: 2, minWidth: 0 }}>
        <NativeText style={{ color: colors.text.default, fontSize: scale.md, fontWeight: weights.medium }}>{props.title}</NativeText>
        <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>
          <NativeText style={{ color: toneColor(colors, props.state.tone === "muted" ? undefined : props.state.tone) }}>
            {props.fresh ? `${t("New")} · ${t(props.state.word)}` : props.state.word}
          </NativeText>
          {` · ${props.detail}`}
        </NativeText>
        {progress === undefined ? null : (
          <View accessibilityLabel={`${props.title} progress`} accessibilityRole="progressbar" accessibilityValue={{ min: 0, max: 100, now: Math.round(progress * 100) }} style={{ backgroundColor: colors.bg.hover, borderRadius: radius.pill, height: 4, overflow: "hidden" }}>
            <View style={{ backgroundColor: colors.status.infoFill, height: 4, width: `${progress * 100}%` }} />
          </View>
        )}
      </View>
      {props.action ? (
        <Pressable accessibilityRole="button" accessibilityLabel={`${props.action.label} ${props.action.context}`} onPress={props.action.onPress} style={{ justifyContent: "center", minHeight: target.touch, minWidth: target.touch, paddingHorizontal: space[2] }}>
          <NativeText style={{ color: colors.text.link, fontSize: scale.md, fontWeight: weights.medium }}>{props.action.label}</NativeText>
        </Pressable>
      ) : null}
    </View>
  );
}

export function PopoverNote({ children }: { children: ReactNode }) {
  const colors = useColors();
  return <View style={{ borderTopColor: colors.border.default, borderTopWidth: borderWidth.thin, padding: space[2] }}>{children}</View>;
}
