import { useEffect, useState, type ReactNode } from "react";
import { Pressable, Text as NativeText, TextInput, View } from "react-native";
import * as Clipboard from "expo-clipboard";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { DeviceProvider } from "./device";
import { Icon, type IconName } from "./icons";
import { PaneProvider } from "./layout";
import { NavLink, type NavTarget } from "./navlink";
import { InkContext, size as scale, toneColor, useColors, weight as weights } from "./theme";
import type { Tone } from "./text";

// The workspace of the PC's window: the sidebar, a top bar of one line, one view under it and the Bot Dock beside
// the view. The pieces keep the names and the props they have there; on the app they stack and wrap.

export interface WorkspaceProps {
  /** Drawn while the sidebar shows. */
  sidebar?: ReactNode;
  topBar: ReactNode;
  /** Under the top bar: what is wrong with the connection. */
  banner?: ReactNode;
  /** Names the view: a new one starts at its top. */
  viewKey: string;
  children: ReactNode;
  /** The toast stack, drawn over the end of the view. */
  toasts?: ReactNode;
  /** Drawn while the Bot Dock is open: beside the view, or over it in a narrow window. */
  dock?: ReactNode;
}

export function Workspace({ sidebar, topBar, banner, viewKey, children, toasts, dock }: WorkspaceProps) {
  const colors = useColors();
  return (
    <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
      <View style={{ backgroundColor: colors.bg.canvas, flex: 1, flexDirection: "row" }}>
        {sidebar}
        <View style={{ flex: 1, minWidth: 0 }}>
          {topBar}
          {banner ? <View>{banner}</View> : null}
          <View style={{ flex: 1, flexDirection: "row", minHeight: 0 }}>
            <View key={viewKey} style={{ flex: 1, minWidth: 0 }}>
              {children}
            </View>
            {toasts}
            {dock ? (
              <View accessibilityLabel="Bot Dock" style={{ borderLeftColor: colors.border.default, borderLeftWidth: borderWidth.thin, maxWidth: "50%", minWidth: 280 }}>
                {dock}
              </View>
            ) : null}
          </View>
        </View>
      </View>
    </DeviceProvider>
  );
}

export interface ViewLink extends NavTarget {
  id: string;
  label: string;
  current: false | "page" | "true";
  /** A count after the label; `hint` says what it counts. */
  count?: { label: string; hint: string; tone: Tone } | undefined;
}

export interface TopBarProps {
  /** Shows the sidebar when it is hidden; leave out while it shows. */
  onShowSidebar?: (() => void) | undefined;
  /** The state and the actions at the end of the bar. */
  children: ReactNode;
}

function BarButton({ icon, label, pressed, onPress, children }: { icon: IconName; label: string; pressed?: boolean | undefined; onPress: () => void; children?: ReactNode }) {
  const colors = useColors();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={pressed === undefined ? {} : { selected: pressed }}
      onPress={onPress}
      style={{ alignItems: "center", backgroundColor: pressed ? colors.bg.hover : "transparent", borderRadius: radius.md, justifyContent: "center", minHeight: target.touch, minWidth: target.touch }}
    >
      <InkContext.Provider value={colors.text.default}>
        <Icon name={icon} size={16} />
      </InkContext.Provider>
      {children}
    </Pressable>
  );
}

/** One line: the way back to a hidden sidebar and, at the end, the state of the PC. Where you are is the
 * sidebar's mark and the screen's title. */
export function TopBar({ onShowSidebar, children }: TopBarProps) {
  const colors = useColors();
  return (
    <View style={{ alignItems: "center", borderBottomColor: colors.border.default, borderBottomWidth: borderWidth.thin, flexDirection: "row", gap: space[2], minHeight: target.touch, paddingHorizontal: space[2] }}>
      {onShowSidebar ? <BarButton icon="panelLeft" label="Show sidebar" onPress={onShowSidebar} /> : null}
      <View style={{ alignItems: "center", flex: 1, flexDirection: "row", flexWrap: "wrap", gap: space[2], justifyContent: "flex-end" }}>{children}</View>
    </View>
  );
}

export interface BarLinkProps extends NavTarget {
  icon: IconName;
  /** The words beside the icon. */
  text: string;
  /** What a narrow bar shows of them; part of the words, so the name still holds what is seen. */
  short: string;
  tone?: Tone | undefined;
  title?: string | undefined;
}

/** A state of the top bar that opens where it is explained: "Paper running". */
export function BarLink({ icon, text, short, tone, title, href, onPress }: BarLinkProps) {
  const colors = useColors();
  const ink = toneColor(colors, tone);
  return (
    <NavLink href={href} onPress={onPress} label={title ?? text} title={title ?? text}>
      <View style={{ alignItems: "center", flexDirection: "row", gap: space[1], minHeight: target.touch, paddingHorizontal: space[2] }}>
        <InkContext.Provider value={ink}>
          <Icon name={icon} size={14} />
        </InkContext.Provider>
        <NativeText accessibilityElementsHidden importantForAccessibility="no" style={{ color: ink, fontSize: scale.sm }}>{short}</NativeText>
      </View>
    </NavLink>
  );
}

/** Something that is wrong, in words; it is read out when it appears. */
export function BarNote({ icon, text, tone, title }: { icon: IconName; text: string; tone: Tone; title?: string | undefined }) {
  const colors = useColors();
  const ink = toneColor(colors, tone);
  return (
    <View accessibilityLiveRegion="polite" accessibilityHint={title} style={{ alignItems: "center", flexDirection: "row", gap: space[1] }}>
      <InkContext.Provider value={ink}>
        <Icon name={icon} size={14} />
      </InkContext.Provider>
      <NativeText style={{ color: ink, fontSize: scale.sm }}>{text}</NativeText>
    </View>
  );
}

export interface BarToggleProps {
  icon: IconName;
  label: string;
  pressed: boolean;
  /** A dot on it: something goes on behind. The label says what. */
  busy?: boolean | undefined;
  onPress: () => void;
}

/** An icon button of the top bar that opens and closes a panel. */
export function BarToggle({ icon, label, pressed, busy, onPress }: BarToggleProps) {
  const colors = useColors();
  return (
    <BarButton icon={icon} label={label} pressed={pressed} onPress={onPress}>
      {busy ? <View accessible={false} style={{ backgroundColor: colors.status.infoFill, borderRadius: radius.pill, height: 8, position: "absolute", right: 8, top: 8, width: 8 }} /> : null}
    </BarButton>
  );
}

export interface BarCopyProps {
  /** The button's name: "Copy address". */
  label: string;
  /** What goes to the clipboard. */
  value: string;
  /** Drawn already answered. */
  defaultAnswer?: "copied" | "failed" | undefined;
}

/** An icon button of the top bar that copies the view's address and says what happened, in words. When the
 * clipboard refuses, the address is there to select. Give it `key={value}`, so another view starts unanswered. */
export function BarCopy({ label, value, defaultAnswer }: BarCopyProps) {
  const colors = useColors();
  const [answer, setAnswer] = useState<"copied" | "failed" | null>(defaultAnswer ?? null);
  useEffect(() => {
    if (answer !== "copied" || answer === defaultAnswer) {
      return undefined;
    }
    const timer = setTimeout(() => setAnswer(null), 2_500);
    return () => clearTimeout(timer);
  }, [answer, defaultAnswer]);
  const copy = () => {
    Clipboard.setStringAsync(value).then(
      () => setAnswer("copied"),
      () => setAnswer("failed"),
    );
  };
  return (
    <View style={{ alignItems: "center", flexDirection: "row", gap: space[1] }}>
      <BarButton icon={answer === "copied" ? "check" : "link"} label={label} onPress={copy} />
      {answer ? (
        <View accessibilityLiveRegion="polite" style={{ flexShrink: 1 }}>
          <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{answer === "copied" ? "Address copied" : "Could not copy. Select the address:"}</NativeText>
          {answer === "failed" ? (
            <TextInput accessibilityLabel="Address of this view" editable={false} selectTextOnFocus value={value} style={{ color: colors.text.default, fontSize: scale.sm, minHeight: target.touch }} />
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

/** The accounts that trade and their Halt button, kept together. */
export function BarGroup({ label, children }: { label: string; children: ReactNode }) {
  return (
    <View accessibilityLabel={label} style={{ alignItems: "center", flexDirection: "row", gap: space[1] }}>
      {children}
    </View>
  );
}

export function BarGroupText({ children }: { children: ReactNode }) {
  const colors = useColors();
  return <NativeText style={{ color: colors.text.default, fontSize: scale.sm, fontWeight: weights.medium }}>{children}</NativeText>;
}

/** Two parts of one view: one under the other on the app. The screen of `main` holds the page's heading. */
export function SideBySide({ first, second, main = "first" }: { first: ReactNode; second?: ReactNode; main?: "first" | "second" }) {
  return (
    <View style={{ gap: space[4], minWidth: 0 }}>
      <View style={{ minWidth: 0 }}>
        <PaneProvider focused={!second || main === "first"}>{first}</PaneProvider>
      </View>
      {second ? (
        <View style={{ minWidth: 0 }}>
          <PaneProvider focused={main === "second"}>{second}</PaneProvider>
        </View>
      ) : null}
    </View>
  );
}
