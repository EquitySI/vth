import type { ReactNode } from "react";
import { Pressable, Text as NativeText, View } from "react-native";
import type { AgentItem } from "../contract/chatStream";
import { borderWidth, lineHeight, radius, space, target } from "../tokens/tokens";
import { BotAvatar } from "./chat";
import { Icon, type IconName } from "./icons";
import { openInApp } from "./richparse";
import { InkContext, size as scale, useColors, weight as weights } from "./theme";

// A message that one agent sent to another (or received from one), drawn as a card with a rail so it is never taken
// for the person's words: both avatars and names, the message, where it stands (sent, read, replied, failed) and a link
// to the other agent's chat.

export type AgentMessageStatus = AgentItem["state"];

const STATE_ICON: Record<AgentMessageStatus, IconName> = { sent: "arrowRight", read: "check", replied: "message", failed: "alert" };
const STATE_WORD: Record<AgentMessageStatus, string> = { sent: "Sent", read: "Read", replied: "Replied", failed: "Failed" };

export interface AgentMessageProps {
  from: string;
  to: string;
  /** The two agents' own pictures at 24 pt; the first letter of the name when left out. */
  fromAvatar?: ReactNode | undefined;
  toAvatar?: ReactNode | undefined;
  /** Received by this chat's agent, not sent by it. */
  incoming: boolean;
  text: string;
  status: AgentMessageStatus;
  /** The address of the other agent's chat. */
  address: string;
  onOpen?: ((address: string) => void) | undefined;
}

export function AgentMessage({ from, to, fromAvatar, toAvatar, incoming, text, status, address, onOpen }: AgentMessageProps) {
  const colors = useColors();
  const ends = { replied: { back: colors.status.successBg, ink: colors.status.success }, failed: { back: colors.status.dangerBg, ink: colors.status.danger } };
  const mark = status === "replied" || status === "failed" ? ends[status] : null;
  const ink = mark?.ink ?? colors.text.muted;
  const name = (words: string) => (
    <NativeText translate="no" numberOfLines={1} style={{ color: colors.text.default, flexShrink: 1, fontSize: scale.sm, fontWeight: weights.medium }}>
      {words}
    </NativeText>
  );
  const go = openInApp(address, onOpen);
  return (
    <View
      accessibilityLabel={`${from} to ${to}, ${STATE_WORD[status].toLowerCase()}`}
      style={{
        backgroundColor: colors.bg.surface,
        borderColor: colors.border.default,
        borderLeftColor: incoming ? colors.status.successFill : colors.status.infoFill,
        borderLeftWidth: space[1],
        borderRadius: radius.md,
        borderWidth: borderWidth.thin,
        gap: space[2],
        minWidth: 0,
        paddingHorizontal: space[3],
        paddingTop: space[2],
      }}
    >
      <View style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[2] }}>
        <View style={{ alignItems: "center", flexDirection: "row", flexShrink: 1, gap: space[1], minWidth: 0 }}>
          {fromAvatar ?? <BotAvatar name={from} />}
          {name(from)}
          <InkContext.Provider value={colors.text.muted}>
            <Icon name="arrowRight" size={14} />
          </InkContext.Provider>
          {toAvatar ?? <BotAvatar name={to} />}
          {name(to)}
        </View>
        <View
          style={{ alignItems: "center", backgroundColor: mark?.back, borderColor: mark ? "transparent" : colors.border.default, borderRadius: radius.pill, borderWidth: borderWidth.thin, flexDirection: "row", gap: space[1], marginLeft: "auto", paddingHorizontal: space[2] }}
        >
          <InkContext.Provider value={ink}>
            <Icon name={STATE_ICON[status]} size={14} />
          </InkContext.Provider>
          <NativeText style={{ color: ink, fontSize: scale.xs }}>{STATE_WORD[status]}</NativeText>
        </View>
      </View>
      <NativeText translate="no" selectable style={{ color: colors.text.default, fontSize: scale.md, lineHeight: Math.round(scale.md * lineHeight.normal) }}>
        {text}
      </NativeText>
      <Pressable accessibilityRole="link" onPress={go} style={{ alignItems: "center", alignSelf: "flex-start", flexDirection: "row", gap: space[1], minHeight: target.touch }}>
        <NativeText style={{ color: colors.text.link, fontSize: scale.sm }}>{`Open ${incoming ? from : to}'s chat`}</NativeText>
        <InkContext.Provider value={colors.text.link}>
          <Icon name="arrowRight" size={14} />
        </InkContext.Provider>
      </Pressable>
    </View>
  );
}
