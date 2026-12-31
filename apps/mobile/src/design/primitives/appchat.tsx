import type { ReactNode } from "react";
import { Pressable, ScrollView, Text as NativeText, View } from "react-native";
import type { AvatarArt } from "../contract/agents";
import { unmarked, useT } from "../i18n";
import { app, layout, radius, space, target } from "../tokens/tokens";
import { Avatar } from "./avatar";
import { useViewportWidth } from "./device";
import { Icon } from "./icons";
import { KeyboardRoom } from "./keyboard";
import { HostLine } from "./layout";
import { InkContext, size as scale, useColors, weight } from "./theme";
import { useRoom, useTitleFit } from "./titlefit";

// The pieces of a chat on the phone and the tablet: its page, the one button that says which model answers, and the calm
// start of a new chat.

export interface ChatPageProps {
  title: string;
  /** The way back to the list; left out where the list is beside it. */
  back?: { label: string; onPress: () => void } | undefined;
  /** What stands in the middle, or scrolls when it is taller than its room. */
  children: ReactNode;
  /** The message box, held above an open keyboard. */
  footer?: ReactNode | undefined;
}

/** The page of a chat: its title with the computer it runs on under it, the room for what is said, and the message box. */
export function ChatPage({ title, back, children, footer }: ChatPageProps) {
  const colors = useColors();
  const [head, onHead] = useRoom(useViewportWidth());
  const fit = useTitleFit(title, app.sheetTitle, head - 2 * space[4] - (back ? target.touch + space[3] : 0));
  return (
    <KeyboardRoom style={{ backgroundColor: colors.bg.canvas, flex: 1, minHeight: 0 }}>
      <View onLayout={onHead} style={{ alignItems: "center", flexDirection: "row", gap: space[3], paddingHorizontal: space[4], paddingVertical: space[2] }}>
        {back ? (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={back.label}
            onPress={back.onPress}
            style={{ alignItems: "center", backgroundColor: colors.app.fill, borderRadius: radius.pill, height: target.touch, justifyContent: "center", width: target.touch }}
          >
            <Icon name="chevronLeft" size={22} />
          </Pressable>
        ) : null}
        <View style={{ flexShrink: 1, minHeight: target.touch, justifyContent: "center", minWidth: 0 }}>
          <NativeText accessibilityRole="header" maxFontSizeMultiplier={fit.maxFontSizeMultiplier} style={{ color: colors.text.default, fontSize: fit.fontSize, fontWeight: weight.bold }}>
            {title}
          </NativeText>
          <HostLine />
        </View>
      </View>
      <ScrollView
        style={{ flex: 1 }}
        contentContainerStyle={{ alignSelf: "center", flexGrow: 1, gap: space[4], maxWidth: layout.chat, padding: space[4], width: "100%" }}
        keyboardShouldPersistTaps="handled"
      >
        {children}
      </ScrollView>
      {footer ? <View style={{ alignSelf: "center", gap: space[3], maxWidth: layout.chat, padding: space[3], width: "100%" }}>{footer}</View> : null}
    </KeyboardRoom>
  );
}

export interface ModelButtonProps {
  /** The model's own name. */
  model: string;
  /** The words of its reasoning level; null where it has none. */
  level: string | null;
  onPress: () => void;
  disabled?: boolean | undefined;
}

/** The model and its reasoning level, in one button of the message box: it opens the model sheet. */
export function ModelButton({ model, level, onPress, disabled = false }: ModelButtonProps) {
  const colors = useColors();
  const t = useT();
  const spoken = [t(model), level === null ? null : t(level)].filter(Boolean).join(", ");
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${spoken}. ${t("Model and permissions")}`}
      accessibilityState={{ disabled }}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => ({
        alignItems: "center",
        backgroundColor: pressed ? colors.app.fill : "transparent",
        borderRadius: radius.pill,
        flexDirection: "row",
        flexShrink: 1,
        gap: space[2],
        minHeight: target.touch,
        minWidth: target.touch,
        paddingHorizontal: space[2],
      })}
    >
      <NativeText numberOfLines={1} style={{ color: colors.text.default, flexShrink: 1, fontSize: scale.md, fontWeight: weight.medium }}>
        {model}
      </NativeText>
      {/* The name of the model is what matters: the level gives way first. */}
      {level === null ? null : (
        <NativeText numberOfLines={1} style={{ color: colors.text.muted, flexShrink: 9, fontSize: scale.md }}>
          {level}
        </NativeText>
      )}
      <InkContext.Provider value={colors.text.muted}>
        <Icon name="chevronDown" size={14} />
      </InkContext.Provider>
    </Pressable>
  );
}

export interface ChatStartProps {
  /** Who answers: the agent, or "Plain chat". */
  name: string;
  art?: AvatarArt | null | undefined;
  /** "How can I help?" */
  greeting: string;
  /** Opens the list of agents. */
  onAgent: () => void;
  agentLabel: string;
  suggestions: readonly string[];
  onSuggestion: (text: string) => void;
  disabled?: boolean | undefined;
}

/** The empty middle of a new chat: who answers, one line, and a few things to ask. */
export function ChatStart({ name, art, greeting, onAgent, agentLabel, suggestions, onSuggestion, disabled = false }: ChatStartProps) {
  const colors = useColors();
  const t = useT();
  const [room, onRoom] = useRoom(Math.min(useViewportWidth() - 2 * space[4], layout.sheet));
  const fit = useTitleFit(greeting, app.title, room);
  return (
    <View testID="chat-start" onLayout={onRoom} style={{ alignItems: "center", alignSelf: "center", flexGrow: 1, gap: space[3], justifyContent: "center", maxWidth: layout.sheet, paddingVertical: space[5], width: "100%" }}>
      <Avatar name={unmarked(name)} size={72} art={art} />
      <NativeText
        accessibilityRole="header"
        maxFontSizeMultiplier={fit.maxFontSizeMultiplier}
        style={{ color: colors.text.default, fontSize: fit.fontSize, fontWeight: weight.bold, lineHeight: Math.round(fit.fontSize * 1.2), marginTop: space[3], textAlign: "center" }}
      >
        {greeting}
      </NativeText>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${t(name)}. ${t(agentLabel)}`}
        accessibilityState={{ disabled }}
        disabled={disabled}
        onPress={onAgent}
        style={({ pressed }) => ({
          alignItems: "center",
          backgroundColor: pressed ? colors.app.line : colors.app.fill,
          borderRadius: radius.pill,
          flexDirection: "row",
          gap: space[2],
          maxWidth: "100%",
          minHeight: target.touch,
          paddingHorizontal: space[4],
        })}
      >
        <NativeText numberOfLines={1} style={{ color: colors.text.default, flexShrink: 1, fontSize: app.rowTitle, fontWeight: weight.medium }}>
          {name}
        </NativeText>
        <Icon name="chevronDown" size={16} />
      </Pressable>
      {suggestions.length > 0 ? (
        <View accessibilityRole="list" accessibilityLabel="Suggestions" style={{ gap: space[1], marginTop: space[5], width: "100%" }}>
          {suggestions.map((text) => (
            <Pressable
              key={text}
              accessibilityRole="button"
              accessibilityState={{ disabled }}
              disabled={disabled}
              onPress={() => onSuggestion(text)}
              style={({ pressed }) => ({
                alignItems: "center",
                backgroundColor: pressed ? colors.app.fill : "transparent",
                borderRadius: radius.lg,
                justifyContent: "center",
                minHeight: target.touch,
                paddingHorizontal: space[4],
                paddingVertical: space[2],
              })}
            >
              <NativeText style={{ color: colors.text.muted, fontSize: app.rowTitle, textAlign: "center" }}>{text}</NativeText>
            </Pressable>
          ))}
        </View>
      ) : null}
    </View>
  );
}
