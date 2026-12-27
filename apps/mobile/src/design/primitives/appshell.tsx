import { useContext, useState, type ReactNode } from "react";
import { PixelRatio, Pressable, ScrollView, Text as NativeText, View, type ViewProps } from "react-native";
import { TextScaleContext } from "../../theme/ThemeProvider";
import { app, appTabLabelMax, borderWidth, layout, radius, space, target } from "../tokens/tokens";
import { DeviceProvider, ShellSlotsProvider, useViewportWidth, widthClassOf, type ShellHost, type WidthClass } from "./device";
import { Icon, type IconName } from "./icons";
import { InsideEdges, useInsetsLeft } from "./safetop";
import { InkContext, useColors, weight as weights } from "./theme";

// The app (tablet and phone): its places in the person's own order. Below 700 pt a bottom tab bar with the first few and
// More; from 700 a side rail with all of them, the ones the bar has no room for under a line, and Arrange at its foot. The
// width decides which, not the device. The shell keeps the page clear of the sides and the home indicator (the top is
// SafeTop's), so nothing inside it has to.

export interface Destination {
  id: string;
  label: string;
  icon: IconName;
}

export interface AppShellProps {
  /** In the bar of a phone, and first in a tablet's rail. */
  destinations: readonly Destination[];
  /** Under More on a phone, below the line of a tablet's rail. */
  more?: readonly Destination[] | undefined;
  /** The destination the open view belongs to; null for a page of none. */
  active: string | null;
  onNavigate: (id: string) => void;
  /** Opens every place in one list, where they are put in order. */
  onMore?: (() => void) | undefined;
  /** The computer the app is on, for the line under a large title. */
  host?: ShellHost | undefined;
  /** The connection banner, at the top. */
  banner?: ReactNode | undefined;
  /** A sheet of the shell's own, over the screen. */
  sheet?: ReactNode | undefined;
  children: ReactNode;
}

/** How large the label of a place may get: five of them share the narrowest phone, so it grows to `appTabLabelMax` and no
 * further, by the person's text size and the device's together. */
export function tabLabelSize(textScale: number, fontScale: number): { fontSize: number; maxFontSizeMultiplier: number } {
  const fontSize = Math.min(app.tabLabel, appTabLabelMax / textScale);
  // The person's size is put on as whole points (design/i18n/host.ts).
  return { fontSize, maxFontSizeMultiplier: Math.min(Math.max(fontScale, 1), appTabLabelMax / Math.round(fontSize * textScale)) };
}

interface NavButtonProps {
  icon: IconName;
  label: string;
  /** The open place, or More when the open place is under it. */
  active: boolean;
  /** In the bar the buttons share the width; in the rail they stand one under the other. */
  phone: boolean;
  onPress: () => void;
}

function NavButton({ icon, label, active, phone, onPress }: NavButtonProps) {
  const colors = useColors();
  const size = tabLabelSize(useContext(TextScaleContext), PixelRatio.getFontScale());
  // The open place: the strong text colour and a bold name, not a colour alone.
  const ink = active ? colors.text.default : colors.text.muted;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ selected: active }}
      aria-current={active ? "page" : undefined}
      onPress={onPress}
      style={({ pressed }) => ({
        alignItems: "center",
        backgroundColor: pressed ? colors.app.fill : active && !phone ? colors.bg.highlight : "transparent",
        borderRadius: radius.md,
        flex: phone ? 1 : undefined,
        gap: 2,
        justifyContent: "center",
        minHeight: layout.tabBar,
        minWidth: target.touch,
        paddingVertical: space[1],
      })}
    >
      <InkContext.Provider value={ink}>
        <Icon name={icon} size={app.tabIcon} />
      </InkContext.Provider>
      {/* A long name takes a second line before it would be cut off. */}
      <NativeText
        numberOfLines={2}
        adjustsFontSizeToFit
        minimumFontScale={0.8}
        maxFontSizeMultiplier={size.maxFontSizeMultiplier}
        style={{ color: ink, fontSize: size.fontSize, fontWeight: active ? weights.bold : weights.medium, textAlign: "center" }}
      >
        {label}
      </NativeText>
    </Pressable>
  );
}

export function AppShell({ destinations, more = [], active, onNavigate, onMore, host, banner, sheet, children }: AppShellProps) {
  const colors = useColors();
  const edges = useInsetsLeft();
  const widthClass: WidthClass = widthClassOf(useViewportWidth());
  const phone = widthClass === "phone";
  const item = (destination: Destination) => (
    <NavButton
      key={destination.id}
      icon={destination.icon}
      label={destination.label}
      active={destination.id === active}
      phone={phone}
      onPress={() => onNavigate(destination.id)}
    />
  );
  return (
    <DeviceProvider value={{ platform: "app", widthClass }}>
      <View style={{ backgroundColor: colors.app.page, flex: 1, flexDirection: "row" }}>
        {phone ? null : (
          <View
            accessibilityLabel="Main navigation"
            style={{
              backgroundColor: colors.bg.sidebar,
              borderRightColor: colors.border.default,
              borderRightWidth: borderWidth.thin,
              paddingBottom: space[3] + edges.bottom,
              paddingHorizontal: space[1],
              paddingLeft: space[1] + edges.left,
              paddingTop: space[3],
              width: layout.appRail + edges.left,
            }}
          >
            {/* Every place, and a scroll where a phone lies on its side and has no height for them. */}
            <ScrollView style={{ flexShrink: 1 }} contentContainerStyle={{ gap: space[1] }} showsVerticalScrollIndicator={false}>
              {destinations.map(item)}
              {more.length > 0 ? (
                <View testID="rail-more" style={{ borderTopColor: colors.border.default, borderTopWidth: borderWidth.thin, gap: space[1], marginTop: space[2], paddingTop: space[3] }}>
                  {more.map(item)}
                </View>
              ) : null}
            </ScrollView>
            {onMore ? (
              <View style={{ borderTopColor: colors.border.default, borderTopWidth: borderWidth.thin, marginTop: "auto", paddingTop: space[1] }}>
                <NavButton icon="sliders" label="Arrange" active={false} phone={false} onPress={onMore} />
              </View>
            ) : null}
          </View>
        )}
        <View
          testID="shell-page"
          style={{ flex: 1, minWidth: 0, paddingBottom: phone ? 0 : edges.bottom, paddingLeft: phone ? edges.left : 0, paddingRight: edges.right }}
        >
          <InsideEdges>
            {banner}
            <View style={{ flex: 1, minHeight: 0 }}>
              <ShellSlotsProvider value={{ host }}>{children}</ShellSlotsProvider>
            </View>
          </InsideEdges>
          {phone ? (
            <View
              accessibilityLabel="Main navigation"
              style={{
                backgroundColor: colors.app.card,
                borderTopColor: colors.app.line,
                borderTopWidth: borderWidth.thin,
                flexDirection: "row",
                paddingBottom: edges.bottom,
              }}
            >
              {destinations.map(item)}
              {onMore ? <NavButton icon="more" label="More" active={more.some((destination) => destination.id === active)} phone onPress={onMore} /> : null}
            </View>
          ) : null}
        </View>
        {sheet}
      </View>
    </DeviceProvider>
  );
}

export interface ListDetailProps {
  list: ReactNode;
  /** The selected item's detail. On a phone the detail replaces the list; on a tablet it sits beside it. */
  detail?: ReactNode | undefined;
  /** What stands beside the list before anything is selected, such as the first page; a phone shows the list alone. */
  first?: ReactNode | undefined;
  /** A line that stands in for the detail when nothing is selected (tablet only). */
  placeholder?: ReactNode | undefined;
  /** The name of the detail beside the list, for a screen reader. */
  detailLabel?: string | undefined;
  widthClass: WidthClass;
}

/** The list keeps a phone's width where there is room: two fifths alone would cut a card's figures. */
export function listWidth(room: number): number {
  return Math.max(Math.min(layout.appList, room / 2), room * 0.4);
}

/** Behind the pane in front: not seen, not read out and not pressed. It keeps its size, unlike with `display: "none"`, because
 * a sheet that was opened from it takes its own size from there. */
const BEHIND = {
  accessibilityElementsHidden: true,
  importantForAccessibility: "no-hide-descendants",
  pointerEvents: "none",
  style: { bottom: 0, left: 0, opacity: 0, position: "absolute", right: 0, top: 0 },
} as const satisfies ViewProps;

const IN_FRONT = { style: { flex: 1, minWidth: 0 } } as const satisfies ViewProps;

/** Turning the device changes the width and nothing else: both panes stand at the same place of the same tree in every width, so
 * what is typed, a sheet that is open and a request on its way stay. What stood side by side and has no room beside the one in
 * front stays behind it until something is opened or closed. */
export function ListDetail({ list, detail, first, placeholder, detailLabel, widthClass }: ListDetailProps) {
  const colors = useColors();
  const room = useViewportWidth() - layout.appRail;
  const beside = widthClass !== "phone";
  const front = detail ? "detail" : "list";
  const [was, setWas] = useState({ front, both: beside });
  const both = beside || (was.both && was.front === front);
  if (was.front !== front || was.both !== both) {
    setWas({ front, both });
  }
  const second = detail ?? first;
  // A pane is always a view of its own: one that the system may leave out would take what is in it off the screen for a moment.
  return (
    <View style={{ flex: 1, flexDirection: "row", minHeight: 0 }}>
      {front === "list" || both ? (
        <View
          key="list"
          collapsable={false}
          {...(beside
            ? { testID: "list-pane", style: { borderRightColor: colors.border.default, borderRightWidth: borderWidth.thin, minWidth: 0, width: listWidth(room) } }
            : front === "list"
              ? IN_FRONT
              : BEHIND)}
        >
          {list}
        </View>
      ) : null}
      {beside || front === "detail" || (both && second) ? (
        <View
          key="detail"
          collapsable={false}
          testID={beside ? "detail-pane" : undefined}
          accessibilityLabel={beside && second ? detailLabel : undefined}
          {...(beside || front === "detail" ? IN_FRONT : BEHIND)}
        >
          {second ?? placeholder}
        </View>
      ) : null}
    </View>
  );
}
