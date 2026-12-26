import { useEffect, useState, type ReactNode } from "react";
import { Pressable, ScrollView, Text as NativeText, View } from "react-native";
import * as Clipboard from "expo-clipboard";
import { borderWidth, layout, radius, space, target } from "../tokens/tokens";
import { Icon } from "./icons";
import { KeyboardRoom } from "./keyboard";
import { isAppAddress, openInApp } from "./richparse";
import { InkContext, size as scale, useColors, weight as weights } from "./theme";
import { AsText } from "./words";

// The pieces of a conversation beside its rows (message, toolcall, transcript...) and its message box (composer).

export interface ChatLayoutProps {
  /** The page's heading: who the conversation is with. */
  title: string;
  /** Before the title: the agent's picture. */
  lead?: ReactNode | undefined;
  /** Under the title: the chat's own title, which switches the chat. */
  subtitle?: ReactNode | undefined;
  /** Scheduled, Agent off: they take a line of their own. */
  badges?: ReactNode | undefined;
  actions?: ReactNode | undefined;
  /** Stays under the header while the transcript scrolls. */
  banner?: ReactNode | undefined;
  children: ReactNode;
  /** The children scroll by themselves (a `Transcript`): no scroller is drawn around them. */
  bare?: boolean | undefined;
  footer?: ReactNode | undefined;
  /** A phone's way back to the list of chats. */
  back?: { label: string; onPress: () => void } | undefined;
}

/** The page of an open chat: its header, one centred column that scrolls, and the message box held at the bottom, above an
 * open keyboard. It takes the height it is given, so the page itself never scrolls. */
export function ChatLayout({ title, lead, subtitle, badges, actions, banner, children, bare = false, footer, back }: ChatLayoutProps) {
  const colors = useColors();
  return (
    <KeyboardRoom style={{ backgroundColor: colors.bg.canvas, flex: 1, minHeight: 0 }}>
      <View style={{ borderBottomColor: colors.border.default, borderBottomWidth: borderWidth.thin, gap: space[1], paddingHorizontal: space[3], paddingVertical: space[1] }}>
        <View style={{ alignItems: "center", flexDirection: "row", gap: space[2] }}>
          {back ? (
            <Pressable accessibilityRole="button" accessibilityLabel={back.label} onPress={back.onPress} style={{ alignItems: "center", justifyContent: "center", minHeight: target.touch, minWidth: target.touch }}>
              <InkContext.Provider value={colors.text.default}>
                <Icon name="chevronLeft" size={22} />
              </InkContext.Provider>
            </Pressable>
          ) : null}
          {lead}
          <View style={{ flex: 1, justifyContent: "center", minHeight: target.touch, minWidth: 0 }}>
            <NativeText accessibilityRole="header" numberOfLines={1} style={{ color: colors.text.default, fontSize: scale.lg, fontWeight: weights.bold }}>
              {title}
            </NativeText>
            {subtitle}
          </View>
          {actions ? <View style={{ flexDirection: "row", gap: space[1] }}>{actions}</View> : null}
        </View>
        {badges ? <View style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[2] }}>{badges}</View> : null}
      </View>
      {banner ? <View style={{ alignSelf: "center", maxWidth: layout.chat, paddingHorizontal: space[4], paddingTop: space[3], width: "100%" }}>{banner}</View> : null}
      {bare ? (
        children
      ) : (
        <ScrollView style={{ flex: 1 }} contentContainerStyle={{ alignSelf: "center", gap: space[4], maxWidth: layout.chat, padding: space[4], width: "100%" }}>
          {children}
        </ScrollView>
      )}
      {footer ? <View style={{ alignSelf: "center", gap: space[2], maxWidth: layout.chat, padding: space[3], width: "100%" }}>{footer}</View> : null}
    </KeyboardRoom>
  );
}

export function BotAvatar({ name, busy = false }: { name: string; busy?: boolean | undefined }) {
  const colors = useColors();
  return (
    <View accessible={false} importantForAccessibility="no-hide-descendants" style={{ alignItems: "center", backgroundColor: colors.bg.hover, borderRadius: radius.pill, height: 24, justifyContent: "center", width: 24 }}>
      <NativeText style={{ color: colors.text.default, fontSize: scale.xs, fontWeight: weights.bold }}>{name.slice(0, 1).toUpperCase()}</NativeText>
      {busy ? <View style={{ backgroundColor: colors.status.infoFill, borderColor: colors.bg.canvas, borderRadius: radius.pill, borderWidth: borderWidth.thin, bottom: -1, height: 8, position: "absolute", right: -1, width: 8 }} /> : null}
    </View>
  );
}

export function DaySeparator({ label }: { label: string }) {
  const colors = useColors();
  return (
    <View accessibilityLabel={label} style={{ alignItems: "center", flexDirection: "row", gap: space[3] }}>
      <View style={{ backgroundColor: colors.border.default, flex: 1, height: borderWidth.thin }} />
      <NativeText style={{ color: colors.text.muted, fontSize: scale.xs }}>{label}</NativeText>
      <View style={{ backgroundColor: colors.border.default, flex: 1, height: borderWidth.thin }} />
    </View>
  );
}

export function CopyButton({ text, label = "Copy reply" }: { text: string; label?: string | undefined }) {
  const colors = useColors();
  const [done, setDone] = useState<"copied" | "failed" | null>(null);
  useEffect(() => {
    if (done === null) {
      return undefined;
    }
    const timer = setTimeout(() => setDone(null), 2_000);
    return () => clearTimeout(timer);
  }, [done]);
  const copy = () => {
    Clipboard.setStringAsync(text).then(
      () => setDone("copied"),
      () => setDone("failed"),
    );
  };
  return (
    <View style={{ alignItems: "center", flexDirection: "row", gap: space[1] }}>
      <Pressable accessibilityRole="button" accessibilityLabel={label} onPress={copy} style={{ alignItems: "center", justifyContent: "center", minHeight: target.touch, minWidth: target.touch }}>
        <InkContext.Provider value={colors.text.muted}>
          <Icon name={done === "copied" ? "check" : "copy"} size={14} />
        </InkContext.Provider>
      </Pressable>
      <NativeText accessibilityLiveRegion="polite" style={{ color: colors.text.muted, fontSize: scale.xs }}>
        {done === "copied" ? "Copied" : done === "failed" ? "Could not copy" : ""}
      </NativeText>
    </View>
  );
}

/** The slim bar above the composer while a reply is written. `elapsed` counts beside the words and is not read out
 * every second. */
export function ReplyBar({ children, action, elapsed }: { children: string; action?: ReactNode | undefined; elapsed?: string | undefined }) {
  const colors = useColors();
  return (
    <View style={{ alignItems: "center", flexDirection: "row", gap: space[2], paddingHorizontal: space[3] }}>
      <View accessible={false} style={{ backgroundColor: colors.status.infoFill, borderRadius: radius.pill, height: 8, width: 8 }} />
      <NativeText accessibilityLiveRegion="polite" accessibilityRole="text" style={{ color: colors.text.default, flex: 1, fontSize: scale.sm }}>
        {children}
      </NativeText>
      {elapsed ? <NativeText accessibilityElementsHidden importantForAccessibility="no" style={{ color: colors.text.muted, fontSize: scale.sm }}>{elapsed}</NativeText> : null}
      {action}
    </View>
  );
}
