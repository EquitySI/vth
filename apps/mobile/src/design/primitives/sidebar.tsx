import type { ReactNode } from "react";
import { Pressable, ScrollView, Text as NativeText, TextInput, View } from "react-native";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { BotAvatar } from "./chat";
import { Icon, type IconName } from "./icons";
import { NavLink, type NavTarget } from "./navlink";
import { InkContext, size as scale, toneColor, useColors, weight as weights } from "./theme";
import type { Tone } from "./text";

// The workspace's left sidebar: the product's name, the sections that open into their views (the bots with
// their chats and schedules among them), and the system menu at the bottom. On the app it is a panel that lies
// over the screen: a press beside it, or its Hide button, closes it, and its width is the one it is given.

export interface SidebarProps {
  productName: string;
  width: number;
  min: number;
  max: number;
  /** How far an arrow key moves the edge. */
  step: number;
  onWidth: (width: number) => void;
  onHide: () => void;
  /** It lies over the page (a narrow window): a press beside it closes it. */
  over?: boolean | undefined;
  /** The entries and sections, in a list that scrolls. */
  children: ReactNode;
  /** Entries that stay in sight under that list. */
  pinned?: ReactNode;
  foot: ReactNode;
}

export function Sidebar(props: SidebarProps) {
  const colors = useColors();
  const { width, min, max, over, onHide } = props;
  return (
    <View style={{ flexDirection: "row", flex: over ? undefined : 1, ...(over ? { bottom: 0, left: 0, position: "absolute", top: 0, zIndex: 10 } : {}) }}>
      <View accessibilityLabel="Sidebar" style={{ backgroundColor: colors.bg.canvas, borderRightColor: colors.border.default, borderRightWidth: borderWidth.thin, maxWidth: max, minWidth: min, width }}>
        <View style={{ alignItems: "center", flexDirection: "row", gap: space[2], minHeight: target.touch, paddingHorizontal: space[3] }}>
          <View accessible={false} style={{ alignItems: "center", backgroundColor: colors.action.primary, borderRadius: radius.md, height: 24, justifyContent: "center", width: 24 }}>
            <InkContext.Provider value={colors.text.onAction}>
              <Icon name="chart" size={14} />
            </InkContext.Provider>
          </View>
          <NativeText style={{ color: colors.text.default, flex: 1, fontSize: scale.md, fontWeight: weights.bold }}>{props.productName}</NativeText>
          <Pressable accessibilityRole="button" accessibilityLabel="Hide sidebar" onPress={onHide} style={{ alignItems: "center", justifyContent: "center", minHeight: target.touch, minWidth: target.touch }}>
            <InkContext.Provider value={colors.text.muted}>
              <Icon name="panelLeft" size={16} />
            </InkContext.Provider>
          </Pressable>
        </View>
        <View accessibilityLabel="Main navigation" style={{ flex: 1, minHeight: 0 }}>
          <ScrollView style={{ flexShrink: 1 }} contentContainerStyle={{ padding: space[2] }}>
            <View accessibilityRole="list">{props.children}</View>
          </ScrollView>
          {props.pinned ? <View accessibilityRole="list" style={{ padding: space[2] }}>{props.pinned}</View> : null}
        </View>
        <View style={{ borderTopColor: colors.border.default, borderTopWidth: borderWidth.thin, padding: space[2] }}>{props.foot}</View>
      </View>
      {over ? <Pressable accessibilityRole="button" accessibilityLabel="Close sidebar" onPress={onHide} style={{ flex: 1, minWidth: space[8] }} /> : null}
    </View>
  );
}

export interface SidebarLinkProps extends NavTarget {
  label: string;
  /** Entries of the top level have one; the views of a section have none. */
  icon?: IconName | undefined;
  current: false | "page" | "true";
  /** A count after the label; `hint` says what it counts. */
  count?: { label: string; hint: string; tone: Tone } | undefined;
}

function Entry({ children, current, minHeight = target.touch, indent = 0 }: { children: ReactNode; current: boolean; minHeight?: number; indent?: number }) {
  const colors = useColors();
  return (
    <View style={{ alignItems: "center", backgroundColor: current ? colors.bg.hover : "transparent", borderRadius: radius.md, flexDirection: "row", gap: space[2], minHeight, paddingLeft: space[3] + indent, paddingRight: space[3] }}>
      {children}
    </View>
  );
}

/** One entry: Home or Schedules, or a view under a section. */
export function SidebarLink(props: SidebarLinkProps) {
  const colors = useColors();
  return (
    <NavLink href={props.href} onPress={props.onPress} current={props.current} label={props.count ? `${props.label} ${props.count.label} ${props.count.hint}` : props.label}>
      <Entry current={Boolean(props.current)} indent={props.icon ? 0 : space[5]}>
        {props.icon ? (
          <InkContext.Provider value={colors.text.default}>
            <Icon name={props.icon} size={16} />
          </InkContext.Provider>
        ) : null}
        <NativeText style={{ color: colors.text.default, flex: 1, fontSize: scale.md, fontWeight: props.current ? weights.bold : weights.regular }}>{props.label}</NativeText>
        {props.count ? (
          <NativeText style={{ color: toneColor(colors, props.count.tone), fontSize: scale.sm, fontWeight: weights.medium }}>{props.count.label}</NativeText>
        ) : null}
      </Entry>
    </NavLink>
  );
}

export interface SidebarSectionProps {
  title: string;
  icon: IconName;
  open: boolean;
  onToggle: () => void;
  /** A search of the section's rows; `text` is null while its field is closed. */
  search?: { text: string | null; label: string; onSearch: (text: string | null) => void } | undefined;
  add?: (NavTarget & { label: string }) | undefined;
  /** Rows of the list: `SidebarLink`, `SidebarTree`. */
  children: ReactNode;
}

/** An entry of the top level that opens and closes over its views. */
export function SidebarSection(props: SidebarSectionProps) {
  const colors = useColors();
  const { search } = props;
  const searching = search !== undefined && search.text !== null;
  return (
    <View accessibilityLabel={props.title}>
      <View style={{ alignItems: "center", flexDirection: "row" }}>
        <Pressable accessibilityRole="button" accessibilityState={{ expanded: props.open }} accessibilityLabel={props.title} onPress={props.onToggle} style={{ alignItems: "center", flex: 1, flexDirection: "row", gap: space[2], minHeight: target.touch, paddingHorizontal: space[3] }}>
          <InkContext.Provider value={colors.text.default}>
            <Icon name={props.icon} size={16} />
          </InkContext.Provider>
          <NativeText style={{ color: colors.text.default, flex: 1, fontSize: scale.md }}>{props.title}</NativeText>
          <Icon name={props.open ? "chevronDown" : "chevronRight"} size={14} />
        </Pressable>
        {search ? (
          <Pressable accessibilityRole="button" accessibilityLabel={search.label} accessibilityState={{ selected: searching }} onPress={() => search.onSearch(searching ? null : "")} style={{ alignItems: "center", justifyContent: "center", minHeight: target.touch, minWidth: target.touch }}>
            <InkContext.Provider value={colors.text.muted}>
              <Icon name="search" size={14} />
            </InkContext.Provider>
          </Pressable>
        ) : null}
        {props.add ? (
          <NavLink href={props.add.href} onPress={props.add.onPress} label={props.add.label} title={props.add.label}>
            <View style={{ alignItems: "center", justifyContent: "center", minHeight: target.touch, minWidth: target.touch }}>
              <InkContext.Provider value={colors.text.muted}>
                <Icon name="plus" size={14} />
              </InkContext.Provider>
            </View>
          </NavLink>
        ) : null}
      </View>
      {searching ? (
        <TextInput
          accessibilityLabel={search.label}
          autoFocus
          onChangeText={(text) => search.onSearch(text)}
          placeholder={search.label}
          placeholderTextColor={colors.text.muted}
          value={search.text ?? ""}
          style={{ backgroundColor: colors.bg.surface, borderColor: colors.border.default, borderRadius: radius.md, borderWidth: borderWidth.thin, color: colors.text.default, fontSize: scale.md, marginHorizontal: space[3], minHeight: target.touch, paddingHorizontal: space[3] }}
        />
      ) : null}
      {props.open ? <View accessibilityRole="list">{props.children}</View> : null}
    </View>
  );
}

/** A loading skeleton or a failure, where rows would be. */
export function SidebarBlock({ children }: { children: ReactNode }) {
  return <View style={{ paddingHorizontal: space[3], paddingVertical: space[2] }}>{children}</View>;
}

export function SidebarTree({ children }: { children: ReactNode }) {
  return <View accessibilityRole="list" style={{ paddingLeft: space[3] }}>{children}</View>;
}

export interface SidebarBotProps extends NavTarget {
  name: string;
  /** When it last spoke, "Off", or "Replying" while it is busy. */
  meta: string;
  /** This window streams a turn of it: a dot on its avatar, and `meta` says so in words. */
  busy: boolean;
  current: boolean;
  open: boolean;
  onToggle: () => void;
  /** Its chats and schedules, drawn while it is open. */
  children: ReactNode;
}

export function SidebarBot(props: SidebarBotProps) {
  const colors = useColors();
  return (
    <View>
      <View style={{ alignItems: "center", backgroundColor: props.current ? colors.bg.hover : "transparent", borderRadius: radius.md, flexDirection: "row" }}>
        <View style={{ flex: 1 }}>
          <NavLink href={props.href} onPress={props.onPress} current={props.current} label={`${props.name}, ${props.meta}`}>
            <View style={{ alignItems: "center", flexDirection: "row", gap: space[2], minHeight: target.touch, paddingHorizontal: space[3] }}>
              <BotAvatar name={props.name} busy={props.busy} />
              <NativeText numberOfLines={1} style={{ color: colors.text.default, flex: 1, fontSize: scale.md, fontWeight: weights.medium }}>{props.name}</NativeText>
              <NativeText style={{ color: props.busy ? colors.status.info : colors.text.muted, fontSize: scale.xs }}>{props.meta}</NativeText>
            </View>
          </NavLink>
        </View>
        <Pressable accessibilityRole="button" accessibilityState={{ expanded: props.open }} accessibilityLabel={`${props.open ? "Collapse" : "Expand"} ${props.name}`} onPress={props.onToggle} style={{ alignItems: "center", justifyContent: "center", minHeight: target.touch, minWidth: target.touch }}>
          <InkContext.Provider value={colors.text.muted}>
            <Icon name={props.open ? "chevronDown" : "chevronRight"} size={14} />
          </InkContext.Provider>
        </Pressable>
      </View>
      {props.open ? <View accessibilityRole="list" style={{ paddingLeft: space[4] }}>{props.children}</View> : null}
    </View>
  );
}

export interface SidebarLeafProps extends NavTarget {
  icon: IconName;
  /** What the icon says: read before the title. */
  kind: string;
  title: string;
  /** How long ago, when it runs next, or a word such as Paused. */
  meta: string;
  current: boolean;
}

/** A chat or a schedule under a bot. */
export function SidebarLeaf(props: SidebarLeafProps) {
  const colors = useColors();
  return (
    <NavLink href={props.href} onPress={props.onPress} current={props.current} label={`${props.kind}: ${props.title}, ${props.meta}`}>
      <Entry current={props.current}>
        <InkContext.Provider value={colors.text.muted}>
          <Icon name={props.icon} size={14} />
        </InkContext.Provider>
        <NativeText numberOfLines={1} style={{ color: colors.text.default, flex: 1, fontSize: scale.sm }}>{props.title}</NativeText>
        <NativeText style={{ color: colors.text.muted, fontSize: scale.xs }}>{props.meta}</NativeText>
      </Entry>
    </NavLink>
  );
}

/** "3 more", under a list that is cut. */
export function SidebarMore({ label, onPress }: { label: string; onPress: () => void }) {
  const colors = useColors();
  return (
    <Pressable accessibilityRole="button" onPress={onPress} style={{ justifyContent: "center", minHeight: target.touch, paddingHorizontal: space[3] }}>
      <NativeText style={{ color: colors.text.link, fontSize: scale.sm }}>{label}</NativeText>
    </Pressable>
  );
}

/** A muted line where a list has nothing. */
export function SidebarNote({ children }: { children: ReactNode }) {
  const colors = useColors();
  return <View style={{ paddingHorizontal: space[3], paddingVertical: space[2] }}>{typeof children === "string" ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{children}</NativeText> : children}</View>;
}

