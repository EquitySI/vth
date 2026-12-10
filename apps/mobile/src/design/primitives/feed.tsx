import type { ReactNode } from "react";
import { Pressable, Text as NativeText, View } from "react-native";
import { app, borderWidth, radius, space } from "../tokens/tokens";
import { Icon, type IconName } from "./icons";
import { InkContext, size as scale, useColors, weight as weights } from "./theme";

export interface FeedItem {
  id: string;
  /** Not read yet: a dot before the item and bold text; "Unread" is read out first. */
  unread?: boolean | undefined;
  /** An item that needs the person now: tinted, and its badges say why (never colour alone). */
  tone?: "default" | "danger" | undefined;
  /** Just arrived: tinted with the accent; its badges say New. */
  highlight?: boolean | undefined;
  icon: IconName;
  /** Who or what it is about; a key is set in mono by the screen. */
  title: ReactNode;
  /** Badges after the title: severity, New. */
  badges?: ReactNode;
  /** What happened, verbatim. */
  text: ReactNode;
  /** The line under the text (wide: beside it): when, and what a tap does. */
  meta?: ReactNode;
  /** A tap on the item: the body is one button whose name is the item's own text, then `hint`. */
  onPress?: (() => void) | undefined;
  /** Read after the item's text, never drawn (what the button does). */
  hint?: string | undefined;
  /** The item is the one whose detail is open beside the list (a tablet). */
  selected?: boolean | undefined;
  /** A message under the item: a failure with its Try again. */
  notice?: ReactNode;
}

export interface FeedListProps {
  /** The list's name for screen readers. */
  label: string;
  items: readonly FeedItem[];
  /** The last list of a connection that is down: drawn quiet, in muted text, never by opacity. */
  dimmed?: boolean | undefined;
}

function Words({ children, style }: { children: ReactNode; style: object }) {
  return typeof children === "string" || typeof children === "number" ? <NativeText style={style}>{children}</NativeText> : <>{children}</>;
}

export function FeedList({ label, items, dimmed = false }: FeedListProps) {
  const colors = useColors();
  return (
    <View accessibilityRole="list" accessibilityLabel={label} style={{ gap: space[2], minWidth: 0 }}>
      {items.map((item) => {
        const tint = item.tone === "danger" ? colors.status.dangerBg : item.highlight ? colors.status.infoBg : item.selected ? colors.app.fill : colors.app.card;
        const ink = dimmed ? colors.text.muted : colors.text.default;
        const content = (
          <>
            <View style={{ alignItems: "center", justifyContent: "center", width: 12 }}>
              {item.unread ? (
                <>
                  <View accessible={false} style={{ backgroundColor: colors.status.infoFill, borderRadius: radius.pill, height: app.dot, width: app.dot }} />
                  <NativeText style={{ height: 0, opacity: 0 }}>Unread. </NativeText>
                </>
              ) : null}
            </View>
            <InkContext.Provider value={dimmed ? colors.text.muted : colors.text.default}>
              <Icon name={item.icon} size={16} />
            </InkContext.Provider>
            <View style={{ flex: 1, gap: 2, minWidth: 0 }}>
              <View style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[2] }}>
                <Words style={{ color: ink, fontSize: scale.md, fontWeight: item.unread ? weights.bold : weights.medium }}>{item.title}</Words>
                {item.badges}
              </View>
              <Words style={{ color: dimmed ? colors.text.muted : colors.text.default, fontSize: scale.md }}>{item.text}</Words>
              {item.meta ? <Words style={{ color: colors.text.muted, fontSize: scale.sm }}>{item.meta}</Words> : null}
              {item.onPress && item.hint ? <NativeText style={{ height: 0, opacity: 0 }}>{`. ${item.hint}`}</NativeText> : null}
            </View>
          </>
        );
        const frame = { alignItems: "flex-start", flexDirection: "row", gap: space[3], padding: space[4] } as const;
        return (
          <View key={item.id}>
            <View style={{ backgroundColor: tint, borderColor: item.tone === "danger" ? colors.status.dangerFill : "transparent", borderRadius: app.cardRadius, borderWidth: borderWidth.thin }}>
              {item.onPress ? (
                <Pressable accessibilityRole="button" accessibilityState={{ selected: item.selected ?? false }} aria-current={item.selected ? "true" : undefined} onPress={item.onPress} style={frame}>
                  {content}
                </Pressable>
              ) : (
                <View style={frame}>{content}</View>
              )}
            </View>
            {item.notice ? <View style={{ paddingHorizontal: space[4], paddingTop: space[2] }}>{item.notice}</View> : null}
          </View>
        );
      })}
    </View>
  );
}

export interface TimeAgoProps {
  /** The moment, as the server sends it. */
  iso: string;
  /** What is drawn: "2026-12-06 09:54" or "6 min ago". */
  text: string;
  /** The same moment in the other form, shown on a long press and read out after the text: "(6 min ago)". */
  exact: string;
}

/** A time that keeps its other form: read out after the text, so nothing depends on a long press. */
export function TimeAgo({ iso, text, exact }: TimeAgoProps) {
  const colors = useColors();
  return (
    <NativeText accessibilityLabel={`${text} (${exact})`} accessibilityHint={iso} style={{ color: colors.text.muted, fontSize: scale.sm, fontVariant: ["tabular-nums"] }}>
      {text}
    </NativeText>
  );
}
