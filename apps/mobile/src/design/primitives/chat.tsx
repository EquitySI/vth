import { useEffect, useRef, useState, type ReactNode } from "react";
import { Pressable, ScrollView, Text as NativeText, TextInput, View, type ScrollViewInstance } from "react-native";
import * as Clipboard from "expo-clipboard";
import { borderWidth, layout, radius, space, target } from "../tokens/tokens";
import { Icon } from "./icons";
import { KeyboardRoom } from "./keyboard";
import { isAppAddress } from "./richparse";
import { openInApp } from "./richtext";
import { SpinnerRing } from "./spinner";
import { InkContext, size as scale, useColors, weight as weights } from "./theme";
import { AsText } from "./words";

// The pieces of a bot conversation: the Chat page and the Bot Dock are built from the same transcript, composer and
// context chips.

/** Keeps the end of a transcript in view whenever `follow` changes: a new message, a longer reply, another chat. */
function useFollow(follow: string | undefined) {
  const box = useRef<ScrollViewInstance>(null);
  useEffect(() => {
    if (follow !== undefined) {
      box.current?.scrollToEnd({ animated: false });
    }
  }, [follow]);
  return box;
}

export interface ChatLayoutProps {
  /** The page's heading: who the conversation is with. */
  title: string;
  /** The session dropdown. */
  picker?: ReactNode | undefined;
  /** Under the title, where there is no dropdown to show it: the chat's own title. */
  subtitle?: string | undefined;
  /** What runs the chat; a narrow header leaves it to the composer's dropdown. */
  meta?: string | undefined;
  /** Home, Scheduled: on a narrow header they take a line of their own. */
  badges?: ReactNode | undefined;
  actions?: ReactNode | undefined;
  /** Stays under the header while the transcript scrolls. */
  banner?: ReactNode | undefined;
  children: ReactNode;
  /** The content is a transcript: the log a screen reader follows. */
  log?: boolean | undefined;
  footer?: ReactNode | undefined;
  follow?: string | undefined;
  /** A phone's way back to the list of chats. */
  back?: { label: string; onPress: () => void } | undefined;
}

/** The Chat page: a one-line header, one centred column that scrolls, and the composer held at the bottom. It takes
 * the height it is given, so the page itself never scrolls. */
export function ChatLayout({ title, subtitle, picker, meta, badges, actions, banner, children, log = false, footer, follow, back }: ChatLayoutProps) {
  const colors = useColors();
  const transcript = useFollow(follow);
  return (
    <KeyboardRoom style={{ backgroundColor: colors.bg.surface, flex: 1, minHeight: 0 }}>
      <View style={{ alignItems: "center", borderBottomColor: colors.border.default, borderBottomWidth: borderWidth.thin, flexDirection: "row", flexWrap: "wrap", gap: space[2], paddingHorizontal: space[3], paddingVertical: space[2] }}>
        {back ? (
          <Pressable accessibilityRole="button" accessibilityLabel={back.label} onPress={back.onPress} style={{ alignItems: "center", justifyContent: "center", minHeight: target.touch, minWidth: target.touch }}>
            <InkContext.Provider value={colors.text.default}>
              <Icon name="chevronLeft" size={22} />
            </InkContext.Provider>
          </Pressable>
        ) : null}
        <View style={{ flexShrink: 1, minWidth: 0 }}>
          <NativeText accessibilityRole="header" numberOfLines={1} style={{ color: colors.text.default, fontSize: scale.lg, fontWeight: weights.bold }}>
            {title}
          </NativeText>
          {subtitle ? <NativeText numberOfLines={1} style={{ color: colors.text.muted, fontSize: scale.sm }}>{subtitle}</NativeText> : null}
        </View>
        {picker ? <View style={{ flexShrink: 1, minWidth: 0 }}>{picker}</View> : null}
        {meta ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{meta}</NativeText> : null}
        {badges ? <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[1] }}>{badges}</View> : null}
        {actions ? <View style={{ flexDirection: "row", gap: space[2], marginLeft: "auto" }}>{actions}</View> : null}
      </View>
      {banner ? <View>{banner}</View> : null}
      <ScrollView ref={transcript} accessibilityLabel={log ? "Messages" : undefined} accessibilityRole={log ? "list" : undefined} style={{ flex: 1 }} contentContainerStyle={{ alignSelf: "center", gap: space[4], maxWidth: layout.content, padding: space[4], width: "100%" }}>
        {children}
      </ScrollView>
      {footer ? <View style={{ alignSelf: "center", maxWidth: layout.content, padding: space[3], width: "100%" }}>{footer}</View> : null}
    </KeyboardRoom>
  );
}

export interface DockFrameProps {
  /** The bot, the session dropdown and Close. */
  header: ReactNode;
  /** The transcript, or a message that stands in for it. */
  children: ReactNode;
  /** The composer. */
  footer: ReactNode;
  label: string;
  /** The transcript scrolls to its end whenever this changes. */
  follow?: string | undefined;
}

export function DockFrame({ header, children, footer, label, follow }: DockFrameProps) {
  const colors = useColors();
  const transcript = useFollow(follow);
  return (
    <KeyboardRoom accessibilityLabel={label} style={{ backgroundColor: colors.bg.surface, flex: 1, minHeight: 0 }}>
      <View style={{ alignItems: "center", borderBottomColor: colors.border.default, borderBottomWidth: borderWidth.thin, flexDirection: "row", gap: space[2], padding: space[2] }}>{header}</View>
      <ScrollView ref={transcript} accessibilityLabel="Messages" style={{ flex: 1 }} contentContainerStyle={{ gap: space[3], padding: space[3] }}>
        {children}
      </ScrollView>
      <View style={{ padding: space[2] }}>{footer}</View>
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

/** What the person wrote: a quiet bubble at the end side, with what was sent along above it. */
export function UserMessage({ label, above, children }: { label: string; above?: ReactNode | undefined; children: string }) {
  const colors = useColors();
  return (
    <View accessibilityLabel={label} style={{ alignItems: "flex-end", gap: space[1] }}>
      {above}
      <View style={{ backgroundColor: colors.bg.hover, borderRadius: radius.lg, maxWidth: "85%", paddingHorizontal: space[3], paddingVertical: space[2] }}>
        <NativeText translate="no" style={{ color: colors.text.default, fontSize: scale.md }}>{children}</NativeText>
      </View>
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

export interface ReplyMessageProps {
  /** Who answered and when, for a screen reader. */
  label: string;
  children: ReactNode;
  /** Under the reply; left out while it is being written. */
  time?: string | undefined;
  /** What Copy puts on the clipboard. */
  copy?: string | undefined;
}

/** What the bot wrote: full width, no bubble. */
export function ReplyMessage({ label, children, time, copy }: ReplyMessageProps) {
  const colors = useColors();
  return (
    <View accessibilityLabel={label} style={{ gap: space[1] }}>
      {children}
      {time || copy ? (
        <View style={{ alignItems: "center", flexDirection: "row", gap: space[2] }}>
          {copy ? <CopyButton text={copy} /> : null}
          {time ? <NativeText style={{ color: colors.text.muted, fontSize: scale.xs }}>{time}</NativeText> : null}
        </View>
      ) : null}
    </View>
  );
}

/** One muted line that opens to its details: what was sent with a message. */
export function Disclosure({ summary, children, defaultOpen }: { summary: string; children: ReactNode; defaultOpen?: boolean | undefined }) {
  const colors = useColors();
  const [open, setOpen] = useState(Boolean(defaultOpen));
  return (
    <View>
      <Pressable accessibilityRole="button" accessibilityState={{ expanded: open }} onPress={() => setOpen(!open)} style={{ alignItems: "center", flexDirection: "row", gap: space[1], minHeight: target.touch }}>
        <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{summary}</NativeText>
        <InkContext.Provider value={colors.text.muted}>
          <Icon name={open ? "chevronDown" : "chevronRight"} size={14} />
        </InkContext.Provider>
      </Pressable>
      {open ? (
        <View style={{ gap: space[1] }}>
          <AsText>{children}</AsText>
        </View>
      ) : null}
    </View>
  );
}

export interface ContextChipProps {
  /** The page's path and query string. */
  address: string;
  /** Read before the address: what the chip says about it. */
  prefix?: string | undefined;
  /** Go there through the app's router; without it the chip only shows it. */
  onOpen?: ((address: string) => void) | undefined;
  onRemove?: (() => void) | undefined;
}

/** A page as context: its address, which goes there when pressed, and in the composer a button that drops it. */
export function ContextChip({ address, prefix, onOpen, onRemove }: ContextChipProps) {
  const colors = useColors();
  const go = isAppAddress(address) ? openInApp(address, onOpen) : undefined;
  const body = (
    <View style={{ alignItems: "center", flexDirection: "row", gap: space[1], minHeight: target.touch, paddingLeft: space[2], paddingRight: onRemove ? 0 : space[2] }}>
      <InkContext.Provider value={colors.text.muted}>
        <Icon name="link" size={14} />
      </InkContext.Provider>
      <NativeText style={{ color: colors.text.default, fontSize: scale.sm }}>{prefix ? `${prefix} ${address}` : address}</NativeText>
    </View>
  );
  return (
    <View style={{ alignItems: "center", backgroundColor: colors.bg.hover, borderRadius: radius.pill, flexDirection: "row", flexShrink: 1 }}>
      {go ? (
        <Pressable accessibilityRole="link" accessibilityHint={address} onPress={go}>
          {body}
        </Pressable>
      ) : (
        body
      )}
      {onRemove ? (
        <Pressable accessibilityRole="button" accessibilityLabel={`Remove ${address}`} onPress={onRemove} style={{ alignItems: "center", justifyContent: "center", minHeight: target.touch, minWidth: target.touch }}>
          <InkContext.Provider value={colors.text.muted}>
            <Icon name="close" size={14} />
          </InkContext.Provider>
        </Pressable>
      ) : null}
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

export interface ComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  placeholder: string;
  disabled?: boolean | undefined;
  sendDisabled?: boolean | undefined;
  /** A reply is being written: with `onStop` the round button stops it, without it the button waits. */
  running?: boolean | undefined;
  onStop?: (() => void) | undefined;
  /** The context chips, above the text. */
  chips?: ReactNode | undefined;
  /** The start of the bottom row: the + menu and the harness and model dropdown. */
  tools?: ReactNode | undefined;
  /** A line over the bottom row: the length counter. */
  note?: ReactNode | undefined;
  /** The muted line under the box: the computer, the harness and the model. */
  footnote?: string | undefined;
}

/** How long the round button waits after Send before it is Stop: a quick second tap reaches neither. */
const SEND_HOLD_MS = 800;

/** One rounded box: the context, a text area that grows to about eight lines, and a row of tools with Send. The
 * return key is a new line; Send sends. */
export function Composer(props: ComposerProps) {
  const colors = useColors();
  const [held, setHeld] = useState(false);
  useEffect(() => {
    if (!held) {
      return undefined;
    }
    const timer = setTimeout(() => setHeld(false), SEND_HOLD_MS);
    return () => clearTimeout(timer);
  }, [held]);
  const { value, onChange, onSend, placeholder, disabled, sendDisabled, running, onStop, chips, tools, note, footnote } = props;
  const ready = !disabled && !sendDisabled && !running && !held && value.trim() !== "";
  const stop = Boolean(running && onStop) && !held;
  const waits = !stop && (Boolean(running) || held);
  const name = stop ? "Stop" : waits ? "Sending" : "Send";
  const off = stop ? false : !ready;
  const send = () => {
    setHeld(true);
    onSend();
  };
  return (
    <View style={{ gap: space[2] }}>
      <View style={{ backgroundColor: colors.bg.surface, borderColor: colors.border.strong, borderRadius: radius.lg, borderWidth: borderWidth.thin, gap: space[2], opacity: disabled ? 0.6 : 1, padding: space[3] }}>
        {chips ? <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[1] }}>{chips}</View> : null}
        <TextInput
          accessibilityLabel="Message"
          editable={!disabled}
          multiline
          onChangeText={onChange}
          placeholder={placeholder}
          placeholderTextColor={colors.text.muted}
          value={value}
          style={{ color: colors.text.default, fontSize: scale.md, maxHeight: scale.md * 1.5 * 8, minHeight: target.touch, padding: 0, textAlignVertical: "top" }}
        />
        {note ? <View>{note}</View> : null}
        <View style={{ alignItems: "center", flexDirection: "row", gap: space[2], justifyContent: "space-between" }}>
          <View style={{ alignItems: "center", flex: 1, flexDirection: "row", flexWrap: "wrap", gap: space[1] }}>{tools}</View>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={name}
            accessibilityState={{ busy: waits, disabled: off }}
            disabled={off}
            onPress={stop ? onStop : send}
            style={{ alignItems: "center", backgroundColor: colors.action.primary, borderRadius: radius.pill, height: target.touch, justifyContent: "center", opacity: off ? 0.4 : 1, width: target.touch }}
          >
            {waits ? (
              <SpinnerRing size={16} color={colors.text.onAction} />
            ) : (
              <InkContext.Provider value={colors.text.onAction}>
                <Icon name={stop ? "stop" : "arrowUp"} size={16} />
              </InkContext.Provider>
            )}
          </Pressable>
        </View>
      </View>
      {footnote ? (
        <View style={{ alignItems: "center", flexDirection: "row", gap: space[1] }}>
          <InkContext.Provider value={colors.text.muted}>
            <Icon name="server" size={14} />
          </InkContext.Provider>
          <NativeText style={{ color: colors.text.muted, flex: 1, fontSize: scale.xs }}>{footnote}</NativeText>
        </View>
      ) : null}
    </View>
  );
}
