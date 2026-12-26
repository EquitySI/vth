import { useEffect, useRef, useState, type ReactNode } from "react";
import { Pressable, ScrollView, Text as NativeText, TextInput, View } from "react-native";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { Icon } from "./icons";
import { SpinnerRing } from "./spinner";
import { InkContext, shadow, size as scale, useColors, weight as weights } from "./theme";

// The message box of a chat: what waits above it, the text, one row of tools with the round button, and the computer
// under it. The return key is a new line; the button sends.

export interface ComposerMention {
  id: string;
  name: string;
  /** The agent's picture. */
  lead: ReactNode;
}

export interface ComposerProps {
  value: string;
  onChange: (value: string) => void;
  /** Send, and Queue while something else goes first. */
  onSend: () => void;
  placeholder: string;
  disabled?: boolean | undefined;
  sendDisabled?: boolean | undefined;
  /** A reply to this device is being written: the round button is Stop, and Queue stands beside it once something is typed. */
  running?: boolean | undefined;
  onStop?: (() => void) | undefined;
  /** Something that this device cannot stop goes first: the round button is Queue. */
  waits?: boolean | undefined;
  /** The follow-ups that wait, above the box. */
  queue?: ReactNode | undefined;
  /** The agents that fit the `@` being typed; undefined while none is. */
  mentions?: readonly ComposerMention[] | undefined;
  onMention?: ((id: string) => void) | undefined;
  /** The start of the bottom row: the model. */
  tools?: ReactNode | undefined;
  /** A line over the bottom row: the length counter. */
  note?: ReactNode | undefined;
  /** The muted line under the box: the computer the chat is on. */
  footnote?: string | undefined;
}

/** How long the buttons rest after a press: a quick second tap reaches neither Stop, which stands where Send was, nor
 * Send, which stands where Stop was. */
const SEND_HOLD_MS = 800;

function Mentions({ agents, onPick }: { agents: readonly ComposerMention[]; onPick: (id: string) => void }) {
  const colors = useColors();
  return (
    <View style={{ ...shadow.popover, backgroundColor: colors.bg.raised, borderColor: colors.border.default, borderRadius: radius.lg, borderWidth: borderWidth.thin, padding: space[1] }}>
      {agents.length === 0 ? (
        <NativeText style={{ color: colors.text.muted, fontSize: scale.sm, padding: space[3] }}>No agent matches.</NativeText>
      ) : (
        <ScrollView accessibilityLabel="Agents" accessibilityRole="list" keyboardShouldPersistTaps="handled" style={{ maxHeight: target.touch * 4 }}>
          {agents.map((agent) => (
            <Pressable
              key={agent.id}
              accessibilityRole="button"
              accessibilityLabel={`Mention ${agent.name}`}
              onPress={() => onPick(agent.id)}
              style={({ pressed }) => ({ alignItems: "center", backgroundColor: pressed ? colors.bg.hover : "transparent", borderRadius: radius.md, flexDirection: "row", gap: space[2], minHeight: target.touch, paddingHorizontal: space[2] })}
            >
              {agent.lead}
              <NativeText translate="no" numberOfLines={1} style={{ color: colors.text.default, flexShrink: 1, fontSize: scale.md }}>
                {agent.name}
              </NativeText>
            </Pressable>
          ))}
        </ScrollView>
      )}
    </View>
  );
}

export function Composer(props: ComposerProps) {
  const colors = useColors();
  const [held, setHeld] = useState<"send" | "queue" | "stop" | null>(null);
  // The state is drawn a moment later: a second press in the same moment finds this.
  const holding = useRef(false);
  useEffect(() => {
    if (held === null) {
      return undefined;
    }
    const timer = setTimeout(() => {
      holding.current = false;
      setHeld(null);
    }, SEND_HOLD_MS);
    return () => clearTimeout(timer);
  }, [held]);
  const { value, onChange, onSend, placeholder, disabled = false, sendDisabled = false, running = false, onStop, waits = false, queue, mentions, onMention, tools, note, footnote } = props;
  const typed = !disabled && !sendDisabled && value.trim() !== "";
  const free = held === null;
  const stops = running && onStop !== undefined;
  const busy = held === "send" || (running && !stops);
  const name = busy ? "Sending" : stops ? "Stop" : waits ? "Queue" : "Send";
  const off = busy || !free || (!stops && !typed);
  const press = (what: "send" | "queue" | "stop", act: () => void) => () => {
    if (!holding.current) {
      holding.current = true;
      setHeld(what);
      act();
    }
  };
  const ink = off && !busy ? colors.text.muted : colors.text.onAction;
  const back = off && !busy ? colors.bg.hover : colors.action.primary;
  return (
    <View style={{ gap: space[2] }}>
      {queue}
      {mentions && onMention && !disabled ? <Mentions agents={mentions} onPick={onMention} /> : null}
      <View style={{ backgroundColor: disabled ? colors.bg.raised : colors.bg.surface, borderColor: colors.border.strong, borderRadius: radius.xl, borderWidth: borderWidth.thin, gap: space[1], padding: space[2] }}>
        <TextInput
          accessibilityLabel="Message"
          editable={!disabled}
          multiline
          onChangeText={onChange}
          placeholder={placeholder}
          placeholderTextColor={colors.text.muted}
          value={value}
          style={{ color: colors.text.default, fontSize: scale.md, maxHeight: scale.md * 1.5 * 8, minHeight: target.touch, paddingHorizontal: space[2], paddingVertical: space[2], textAlignVertical: "top" }}
        />
        {note ? <View style={{ paddingHorizontal: space[2] }}>{note}</View> : null}
        <View style={{ alignItems: "center", flexDirection: "row", gap: space[2], justifyContent: "space-between" }}>
          <View style={{ alignItems: "center", flex: 1, flexDirection: "row", gap: space[1], minWidth: 0 }}>{tools}</View>
          {stops && typed ? (
            <Pressable
              accessibilityRole="button"
              accessibilityState={{ disabled: !free }}
              disabled={!free}
              onPress={press("queue", onSend)}
              style={{ alignItems: "center", backgroundColor: free ? colors.action.primary : colors.bg.hover, borderRadius: radius.pill, flexDirection: "row", gap: space[1], height: target.touch, paddingHorizontal: space[3] }}
            >
              <InkContext.Provider value={free ? colors.text.onAction : colors.text.muted}>
                <Icon name="plus" size={14} />
              </InkContext.Provider>
              <NativeText style={{ color: free ? colors.text.onAction : colors.text.muted, fontSize: scale.sm, fontWeight: weights.medium }}>Queue</NativeText>
            </Pressable>
          ) : null}
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={name}
            accessibilityState={{ busy, disabled: off }}
            disabled={off}
            onPress={stops ? press("stop", onStop) : press("send", onSend)}
            style={{ alignItems: "center", backgroundColor: back, borderRadius: radius.pill, height: target.touch, justifyContent: "center", width: target.touch }}
          >
            {busy ? (
              <SpinnerRing size={16} color={colors.text.onAction} />
            ) : (
              <InkContext.Provider value={ink}>
                <Icon name={stops ? "stop" : waits ? "clock" : "arrowUp"} size={16} />
              </InkContext.Provider>
            )}
          </Pressable>
        </View>
      </View>
      {footnote ? (
        <View style={{ alignItems: "center", flexDirection: "row", gap: space[1], paddingHorizontal: space[3] }}>
          <InkContext.Provider value={colors.text.muted}>
            <Icon name="server" size={14} />
          </InkContext.Provider>
          <NativeText translate="no" numberOfLines={1} style={{ color: colors.text.muted, flexShrink: 1, fontSize: scale.sm }}>
            {footnote}
          </NativeText>
        </View>
      ) : null}
    </View>
  );
}
