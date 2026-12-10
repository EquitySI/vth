import type { ReactNode } from "react";
import { Pressable, Text as NativeText, View } from "react-native";
import { app, borderWidth, layout, radius, space, target } from "../tokens/tokens";
import { DeviceProvider, ShellSlotsProvider, useViewportWidth, widthClassOf, type ShellSlots, type WidthClass } from "./device";
import { Icon, type IconName } from "./icons";
import { NavLink } from "./navlink";
import { InkContext, size as scale, useColors, weight as weights } from "./theme";
import type { ViewLink } from "./workspace";

// The app (tablet and phone, Spec 16 section 15): below 700 pt a bottom tab bar, from 700 a side rail
// with list and detail, from 1 100 a chat panel on the right. The width decides, not the device.

export interface Destination {
  id: string;
  label: string;
  icon: IconName;
  /** A count on the destination ("3", "99+"): something in it waits for the person. */
  badge?: string | undefined;
  /** What the count counts, read after it ("unread alerts, worst critical"): a badge is never a number alone. */
  badgeLabel?: string | undefined;
  /** The colour of the count: the worst severity it stands for. Danger unless said otherwise. */
  badgeTone?: BadgeTone | undefined;
}

export type BadgeTone = "info" | "warning" | "danger" | "muted";

export interface AppShellProps {
  destinations: Destination[];
  /** The destination the open view belongs to; null for a page of the system menu. */
  active: string | null;
  onNavigate: (id: string) => void;
  /** The system menu's button: first on a phone's bar, at the bottom of a tablet's rail. */
  menu: ReactNode;
  /** The views of the open destination, as a row at the top. */
  views?: { label: string; links: ViewLink[] } | undefined;
  /** The screen draws the views under its own large title, so the shell has no row for them. */
  viewsUnderTitle?: boolean | undefined;
  /** The paired PC, for the line under a large title. */
  host?: ShellSlots["host"] | undefined;
  /** The connection banner of Spec 30 section 6.6, at the top. */
  banner?: ReactNode | undefined;
  /** The chat side panel, shown from 1 100 pt when it is open. */
  chatPanel?: ReactNode | undefined;
  /** The bell of the alerts at the bottom of the side rail, above the menu (tablet); a phone has it in its Home
   * header instead. */
  bell?: ReactNode | undefined;
  children: ReactNode;
}

export function AppShell({ destinations, active, onNavigate, menu, views, viewsUnderTitle = false, host, banner, chatPanel, bell, children }: AppShellProps) {
  const colors = useColors();
  const width = useViewportWidth();
  const widthClass: WidthClass = widthClassOf(width);
  const phone = widthClass === "phone";
  const tone = (value: BadgeTone | undefined) =>
    ({ info: colors.status.infoFill, warning: colors.status.warningFill, danger: colors.status.dangerFill, muted: colors.text.muted })[value ?? "danger"];
  const items = destinations.map((destination) => {
    const on = destination.id === active;
    return (
      <Pressable
        key={destination.id}
        accessibilityRole="button"
        accessibilityState={{ selected: on }}
        aria-current={on ? "page" : undefined}
        onPress={() => onNavigate(destination.id)}
        style={{ alignItems: "center", flex: phone ? 1 : undefined, gap: 2, justifyContent: "center", minHeight: target.touch, minWidth: target.touch, paddingVertical: space[2] }}
      >
        <InkContext.Provider value={on ? colors.status.info : colors.text.muted}>
          <Icon name={destination.icon} size={24} />
        </InkContext.Provider>
        <NativeText numberOfLines={1} style={{ color: on ? colors.status.info : colors.text.muted, fontSize: app.tabLabel, fontWeight: weights.medium }}>
          {destination.label}
        </NativeText>
        {destination.badge ? (
          <View style={{ backgroundColor: tone(destination.badgeTone), borderRadius: radius.pill, minWidth: 18, paddingHorizontal: space[1], position: "absolute", right: phone ? "22%" : space[2], top: space[1] }}>
            <NativeText style={{ color: colors.text.onAction, fontSize: app.tabLabel, fontWeight: weights.bold, textAlign: "center" }}>{destination.badge}</NativeText>
            {destination.badgeLabel ? <NativeText style={{ height: 0, opacity: 0 }}>{` ${destination.badgeLabel}`}</NativeText> : null}
          </View>
        ) : null}
      </Pressable>
    );
  });
  const row = views ? (
    <View accessibilityRole="menu" accessibilityLabel={views.label} style={{ flexDirection: "row", flexWrap: "wrap", gap: space[2], paddingHorizontal: space[5], paddingVertical: space[2] }}>
      {views.links.map((link) => (
        <NavLink key={link.id} href={link.href} onPress={link.onPress} current={link.current}>
          <View style={{ alignItems: "center", backgroundColor: link.current ? colors.app.fill : "transparent", borderRadius: radius.pill, flexDirection: "row", gap: space[2], minHeight: target.touch, paddingHorizontal: space[4] }}>
            <NativeText style={{ color: link.current ? colors.text.default : colors.text.muted, fontSize: scale.md, fontWeight: weights.medium }}>{link.label}</NativeText>
            {link.count ? (
              <NativeText style={{ color: link.count.tone === "danger" ? colors.status.danger : colors.text.muted, fontSize: scale.sm }}>
                {link.count.label}
                <NativeText style={{ height: 0, opacity: 0 }}>{` ${link.count.hint}`}</NativeText>
              </NativeText>
            ) : null}
          </View>
        </NavLink>
      ))}
    </View>
  ) : null;
  return (
    <DeviceProvider value={{ platform: "app", widthClass }}>
      <View style={{ backgroundColor: colors.app.page, flex: 1, flexDirection: "row" }}>
        {phone ? null : (
          <View accessibilityLabel="Main navigation" style={{ borderRightColor: colors.app.line, borderRightWidth: borderWidth.thin, justifyContent: "space-between", paddingVertical: space[3], width: layout.appRail }}>
            <View style={{ gap: space[2] }}>{items}</View>
            <View style={{ alignItems: "center", gap: space[2] }}>
              {bell}
              {menu}
            </View>
          </View>
        )}
        <View style={{ flex: 1, minWidth: 0 }}>
          {banner}
          {row && !viewsUnderTitle ? row : null}
          <View style={{ flex: 1, minHeight: 0 }}>
            <ShellSlotsProvider value={{ views: viewsUnderTitle ? row : undefined, host }}>{children}</ShellSlotsProvider>
          </View>
          {phone ? (
            <View
              accessibilityLabel="Main navigation"
              style={{ backgroundColor: colors.app.card, borderTopColor: colors.app.line, borderTopWidth: borderWidth.thin, flexDirection: "row", height: layout.tabBar, justifyContent: "space-around" }}
            >
              <View style={{ alignItems: "center", flex: 1, justifyContent: "center" }}>{menu}</View>
              {items}
            </View>
          ) : null}
        </View>
        {widthClass === "tabletWide" && chatPanel ? (
          <View accessibilityLabel="Chat" style={{ borderLeftColor: colors.app.line, borderLeftWidth: borderWidth.thin, width: layout.dockDefault }}>
            {chatPanel}
          </View>
        ) : null}
      </View>
    </DeviceProvider>
  );
}

export interface ListDetailProps {
  list: ReactNode;
  /** The selected item's detail. On a phone the detail replaces the list; on a tablet it sits beside it. */
  detail?: ReactNode | undefined;
  /** A line that stands in for the detail when nothing is selected (tablet only). */
  placeholder?: ReactNode | undefined;
  widthClass: WidthClass;
}

export function ListDetail({ list, detail, placeholder, widthClass }: ListDetailProps) {
  const colors = useColors();
  if (widthClass === "phone") {
    return <>{detail ?? list}</>;
  }
  return (
    <View style={{ flex: 1, flexDirection: "row", minHeight: 0 }}>
      <View style={{ borderRightColor: colors.app.line, borderRightWidth: borderWidth.thin, flexBasis: layout.appList, flexGrow: 1, flexShrink: 1, maxWidth: "50%", minWidth: 0 }}>{list}</View>
      <View style={{ flexBasis: 0, flexGrow: 2, minWidth: 0 }}>{detail ?? placeholder}</View>
    </View>
  );
}
