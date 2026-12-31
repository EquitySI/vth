import { Children, createContext, useContext, useRef, useState, type ReactNode } from "react";
import { Pressable, ScrollView, type HostInstance, type ScrollViewInstance, Text as NativeText, View } from "react-native";
import { app, borderWidth, layout, radius, space, target } from "../tokens/tokens";
import { Button } from "./controls";
import { useDevice, useShellSlots, useViewportWidth, type ShellHost } from "./device";
import { Icon } from "./icons";
import { InCardContext } from "./grouped";
import { useT } from "../i18n";
import { KeyboardRoom } from "./keyboard";
import { Dot, type DotTone } from "./mobile";
import { Heading } from "./text";
import { InkContext, size as scale, useColors, useHugeText, weight as weights } from "./theme";
import { useRoom, useTitleFit } from "./titlefit";

export type Space = 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8;

/** The scroll of the open screen: a part of it asks to be brought into view (a settings section). */
const ScrollContext = createContext<((node: HostInstance | null) => void) | null>(null);

export function useScrollTo(): (node: HostInstance | null) => void {
  return useContext(ScrollContext) ?? (() => undefined);
}

/** Whether the screen is in the focused pane (or the only one). Only that one is the page's main. */
const PaneContext = createContext<{ focused: boolean }>({ focused: true });

export function PaneProvider({ focused, children }: { focused: boolean; children: ReactNode }) {
  return <PaneContext.Provider value={{ focused }}>{children}</PaneContext.Provider>;
}

export interface ScreenProps {
  title: string;
  /** A line under the title: the object's id, a count, the time of the data. */
  subtitle?: string | undefined;
  /** The way back, shown before the title. */
  back?: { label: string; onPress: () => void } | undefined;
  /** Shown after the title: a live status or the screen's actions. */
  aside?: ReactNode | undefined;
  /** The phone and tablet's large page title; the PC ignores this and the three below. */
  large?: boolean | undefined;
  /** Under a large title: the state of what the page is about, before the subtitle. */
  status?: { tone: DotTone; label: string; announce?: boolean | undefined } | undefined;
  /** Under a large title: the computer the app is on and whether it answers; pressed, it leads to the paired computers.
   * Every place of the app has it. */
  host?: boolean | undefined;
  /** What floats at the bottom of the screen: a FloatingBar. */
  dock?: ReactNode | undefined;
  children: ReactNode;
}

/** The computer the app is on, as a whole touch target whose text lines up with the title above it. */
export function HostLine() {
  const { host } = useShellSlots();
  return host ? <HostText host={host} /> : null;
}

function HostText({ host }: { host: ShellHost }) {
  const colors = useColors();
  const t = useT();
  const huge = useHugeText();
  const words = { color: colors.text.muted, fontSize: app.context } as const;
  const about = (
    <>
      {host.name === null ? null : (
        <NativeText translate="no" numberOfLines={huge ? 2 : 1} style={{ ...words, flexShrink: 1 }}>
          {host.name}
        </NativeText>
      )}
      {/* Connected is the usual state: its dot is enough to see, and its word is still read out. */}
      {host.tone === "success" ? null : <NativeText style={words}>{host.word}</NativeText>}
    </>
  );
  const line = (
    <>
      <Dot tone={host.tone} label={host.word} bare />
      {/* At a huge text the state is under the name: beside it, it would leave the name one letter. */}
      {huge && host.tone !== "success" ? <View style={{ flexShrink: 1, minWidth: 0 }}>{about}</View> : about}
      {host.onPress ? (
        <InkContext.Provider value={colors.text.muted}>
          <Icon name="chevronDown" size={16} />
        </InkContext.Provider>
      ) : null}
    </>
  );
  const name = [host.name, t(host.word)].filter(Boolean).join(", ");
  const row = { alignItems: "center", flexDirection: "row", gap: space[2] } as const;
  const frame = { alignSelf: "flex-start", flexDirection: "row", maxWidth: "100%" } as const;
  // The button is wider than its words by its padding, so the line around it holds the limit: on the button itself the limit
  // would take the padding from the name. That line stays a view of its own: the button reaches up over the title, and of two that
  // overlap Android reads the one more to the left first, which would be the button and not the title.
  return host.onPress ? (
    <View collapsable={false} style={frame}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={name}
        onPress={host.onPress}
        style={({ pressed }) => ({
          ...row,
          backgroundColor: pressed ? colors.app.fill : "transparent",
          borderRadius: radius.lg,
          flexShrink: 1,
          marginHorizontal: -space[3],
          marginVertical: -space[2],
          minHeight: target.touch,
          paddingHorizontal: space[3],
        })}
      >
        {line}
      </Pressable>
    </View>
  ) : (
    <View accessible accessibilityLabel={name} style={{ ...row, ...frame }}>
      {line}
    </View>
  );
}

/** One screen: its title, the way back, the content, scrolling under them; what floats stays at the bottom. */
export function Screen({ title, subtitle, back, aside, large, status, host, dock, children }: ScreenProps) {
  const { platform, classic } = useDevice();
  const colors = useColors();
  const slots = useShellSlots();
  const scroll = useRef<ScrollViewInstance>(null);
  const scrollTo = (node: HostInstance | null) => {
    const inner = scroll.current?.getInnerViewRef();
    if (node && inner) {
      node.measureLayout(inner, (_x: number, y: number) => scroll.current?.scrollTo({ y, animated: true }), () => undefined);
    }
  };
  const big = platform === "app" && !classic && Boolean(large);
  const huge = useHugeText();
  const [room, onHead] = useRoom(Math.min(useViewportWidth(), layout.content) - 2 * space[5]);
  const fit = useTitleFit(title, app.title, room);
  const beside = Boolean(aside) && fit.grown && !huge;
  const header = big ? (
    <View testID="page-head" onLayout={onHead} style={{ gap: space[3], minWidth: 0 }}>
      {back ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={back.label}
          onPress={back.onPress}
          style={{ alignItems: "center", alignSelf: "flex-start", backgroundColor: colors.app.fill, borderRadius: radius.pill, height: target.touch, justifyContent: "center", width: target.touch }}
        >
          <Icon name="chevronLeft" size={22} />
        </Pressable>
      ) : null}
      {/* At a huge text nothing fits beside the title: it goes under it. At a large one it does when the longest word of the title
          leaves it no room. Only the style changes, so nothing is built again. */}
      <View style={{ alignItems: huge ? "stretch" : "flex-start", flexDirection: huge ? "column" : "row", gap: space[4], justifyContent: "space-between", ...(beside ? { flexWrap: "wrap" } : {}) }}>
        <View style={{ flexShrink: 1, gap: space[1], minWidth: 0, ...(beside ? { flexBasis: fit.word, flexGrow: 1 } : {}) }}>
          <NativeText
            accessibilityRole="header"
            maxFontSizeMultiplier={fit.maxFontSizeMultiplier}
            style={{ color: colors.text.default, fontSize: fit.fontSize, fontWeight: weights.bold, lineHeight: Math.round(fit.fontSize * 1.2) }}
          >
            {title}
          </NativeText>
          {host && slots.host ? (
            <HostLine />
          ) : status ? (
            <Dot
              tone={status.tone}
              label={
                <>
                  <NativeText accessibilityLiveRegion={status.announce ? "polite" : undefined}>{status.label}</NativeText>
                  {subtitle ? (
                    <>
                      {" · "}
                      <NativeText>{subtitle}</NativeText>
                    </>
                  ) : null}
                </>
              }
            />
          ) : subtitle ? (
            <NativeText style={{ color: colors.text.muted, fontSize: app.context }}>{subtitle}</NativeText>
          ) : null}
        </View>
        {aside ? <View style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[2] }}>{aside}</View> : null}
      </View>
    </View>
  ) : (
    <View style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[2], minHeight: target.control }}>
      {back ? <Button label={back.label} icon="chevronLeft" variant="ghost" onPress={back.onPress} /> : null}
      <View style={{ alignItems: "baseline", columnGap: space[3], flex: 1, flexDirection: "row", flexWrap: "wrap", minWidth: 0 }}>
        <NativeText accessibilityRole="header" style={{ color: colors.text.default, fontSize: scale.lg, fontWeight: weights.bold, lineHeight: Math.round(scale.lg * 1.25) }}>
          {title}
        </NativeText>
        {subtitle ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{subtitle}</NativeText> : null}
      </View>
      {aside ? <View style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[2] }}>{aside}</View> : null}
    </View>
  );
  // What floats at the bottom holds a text field on a list, so the page gives up what an open keyboard covers. It is the same
  // element with and without a dock: another one would build the page again when a dock comes up while somebody types, and
  // the field would lose its focus.
  const Page = big ? KeyboardRoom : View;
  return (
    <Page accessibilityLabel={title} style={{ backgroundColor: colors.bg.canvas, flex: 1, minHeight: 0 }}>
      <ScrollView
        ref={scroll}
        contentContainerStyle={{
          flexGrow: 1,
          gap: big ? space[4] : space[3],
          maxWidth: layout.content,
          paddingBottom: space[5],
          paddingHorizontal: big ? space[5] : space[4],
          paddingTop: big ? space[4] : space[3],
          width: "100%",
        }}
        keyboardShouldPersistTaps="handled"
      >
        <ScrollContext.Provider value={scrollTo}>
          {header}
          {children}
        </ScrollContext.Provider>
      </ScrollView>
      {big && dock ? (
        <View pointerEvents="box-none" style={{ bottom: app.dockBottom, paddingBottom: space[4], paddingHorizontal: space[5], paddingTop: space[3] }}>
          {dock}
        </View>
      ) : null}
    </Page>
  );
}

export interface StackProps {
  gap?: Space | undefined;
  direction?: "column" | "row" | undefined;
  align?: "start" | "center" | "end" | "stretch" | "baseline" | undefined;
  justify?: "start" | "center" | "end" | "between" | undefined;
  wrap?: boolean | undefined;
  children: ReactNode;
}

const FLEX = {
  start: "flex-start",
  center: "center",
  end: "flex-end",
  stretch: "stretch",
  baseline: "baseline",
  between: "space-between",
} as const;

/** Flex layout, the same model as React Native: a column by default. */
export function Stack(props: StackProps) {
  const { gap = 3, direction = "column", align = "stretch", justify = "start", wrap = false, children } = props;
  return (
    <View
      style={{
        alignItems: FLEX[align] as "flex-start",
        flexDirection: direction,
        flexWrap: wrap ? "wrap" : "nowrap",
        gap: space[gap],
        justifyContent: FLEX[justify] as "flex-start",
        minWidth: 0,
      }}
    >
      {children}
    </View>
  );
}

/** A bar of choices that is wider than the page at a huge text: it moves sideways there. One that fits does not move and
 * stands as it does alone. */
export function SideScroll({ children }: { children: ReactNode }) {
  return (
    <ScrollView horizontal alwaysBounceHorizontal={false} showsHorizontalScrollIndicator={false} style={{ alignSelf: "stretch", flexGrow: 0, flexShrink: 0 }}>
      {children}
    </ScrollView>
  );
}

/** Takes the room that is left, so what follows it sits at the end of a row. */
export function Spacer() {
  return <View accessible={false} style={{ flex: 1 }} />;
}

export interface GridProps {
  /** The narrowest a column gets, in points; columns are added as the width allows. */
  min: number;
  gap?: Space | undefined;
  /** Of figures: a column is also never narrower than what it says. A long amount takes more of the line, or a line of its own,
   * and a clear space stays beside it. */
  fit?: boolean | undefined;
  children: ReactNode;
}

/** Equal columns as wide as the container allows: cards of a dashboard. */
export function Grid({ min, gap = 3, fit = false, children }: GridProps) {
  return (
    <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[gap], minWidth: 0, ...(fit ? { columnGap: Math.max(space[gap], space[4]) } : {}) }}>
      {Children.toArray(children).map((child, index) => (
        <View key={index} style={{ flexGrow: 1, flexShrink: 1, maxWidth: "100%", ...(fit ? { flexBasis: "auto", minWidth: min } : { flexBasis: min, minWidth: 0 }) }}>
          {child}
        </View>
      ))}
    </View>
  );
}

const RATIOS = { "2:1": [2, 1], "1:1": [1, 1], "3:2": [3, 2], "1:2": [1, 2] } as const;

/** Two columns where the container is wide enough (main, then side), one column below. */
export function Columns({
  main,
  side,
  ratio = "2:1",
}: {
  main: ReactNode;
  side: ReactNode;
  ratio?: "2:1" | "1:1" | "3:2" | "1:2" | undefined;
}) {
  const [width, setWidth] = useState(0);
  const wide = width >= 760;
  const [first, second] = RATIOS[ratio];
  return (
    <View onLayout={(event) => setWidth(event.nativeEvent.layout.width)} style={{ alignItems: wide ? "flex-start" : "stretch", flexDirection: wide ? "row" : "column", gap: space[3] }}>
      <View style={{ flex: wide ? first : undefined, gap: space[3], minWidth: 0 }}>{main}</View>
      <View style={{ flex: wide ? second : undefined, gap: space[3], minWidth: 0 }}>{side}</View>
    </View>
  );
}

export interface CardProps {
  children: ReactNode;
  /** A heading inside the card (level 2 under the screen title, 3 inside another card). */
  title?: string | undefined;
  headingLevel?: 2 | 3 | undefined;
  /** Controls at the end of the heading. */
  actions?: ReactNode | undefined;
  padding?: Space | undefined;
  tone?: "default" | "raised" | "danger" | "warning" | "success" | "info" | undefined;
  /** A card that fills the height of its row, so cards in a row end at the same line. */
  fill?: boolean | undefined;
}

export function Card({ children, title, headingLevel = 2, actions, padding = 4, tone = "default", fill = false }: CardProps) {
  const colors = useColors();
  const headed = Boolean(title || actions);
  // The app draws a card as a grouped section: its heading over it, the card around what it says.
  const device = useDevice();
  const grouped = device.platform === "app" && !device.classic;
  const tones = {
    default: { background: colors.bg.surface, border: colors.border.default },
    raised: { background: colors.bg.raised, border: colors.border.default },
    danger: { background: colors.status.dangerBg, border: colors.status.dangerFill },
    warning: { background: colors.status.warningBg, border: colors.status.warningFill },
    success: { background: colors.status.successBg, border: colors.status.successFill },
    info: { background: colors.status.infoBg, border: colors.status.infoFill },
  }[tone];
  const tinted = tone !== "default" && tone !== "raised";
  const head = headed ? (
    <View
      style={{
        alignItems: "center",
        flexDirection: "row",
        flexWrap: "wrap",
        gap: space[1],
        justifyContent: "space-between",
        minHeight: grouped ? target.touch : target.min,
        paddingBottom: grouped ? 0 : space[2],
        paddingHorizontal: grouped ? space[5] : space[padding],
        paddingTop: grouped ? 0 : space[2],
      }}
    >
      {title ? (
        grouped ? (
          <NativeText accessibilityRole="header" style={{ color: colors.text.muted, fontSize: app.section, fontWeight: weights.medium }}>
            {title}
          </NativeText>
        ) : (
          <Heading level={headingLevel}>{title}</Heading>
        )
      ) : (
        <View />
      )}
      {actions ? <View style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[2] }}>{actions}</View> : null}
    </View>
  ) : null;
  const body = (
    <View
      style={{
        backgroundColor: grouped ? (tinted ? tones.background : colors.bg.surface) : undefined,
        borderColor: grouped && tinted ? tones.border : undefined,
        borderRadius: grouped ? app.cardRadius : undefined,
        borderWidth: grouped && tinted ? borderWidth.thin : 0,
        flexShrink: 1,
        gap: space[3],
        minWidth: 0,
        paddingBottom: grouped ? space[4] : space[padding],
        paddingHorizontal: grouped ? space[5] : space[padding],
        paddingTop: grouped ? space[4] : headed ? space[2] : space[padding],
      }}
    >
      <InCardContext.Provider value={grouped}>{children}</InCardContext.Provider>
    </View>
  );
  return (
    <View
      style={{
        backgroundColor: grouped ? "transparent" : tones.background,
        borderColor: tones.border,
        borderRadius: radius.lg,
        borderWidth: grouped ? 0 : borderWidth.thin,
        flexGrow: fill ? 1 : 0,
        minWidth: 0,
      }}
    >
      {head}
      {body}
    </View>
  );
}

/** A row of controls: filters at the start, actions at the end; wraps on a narrow screen. */
export function Toolbar({ start, end, label }: { start?: ReactNode; end?: ReactNode; label: string }) {
  return (
    <View accessibilityRole="toolbar" accessibilityLabel={label} style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[2], justifyContent: "space-between" }}>
      <View style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[2] }}>{start}</View>
      <View style={{ alignItems: "center", flexDirection: "row", flexWrap: "wrap", gap: space[2] }}>{end}</View>
    </View>
  );
}

export function Divider() {
  const colors = useColors();
  return <View accessible={false} style={{ backgroundColor: colors.border.default, height: borderWidth.thin, width: "100%" }} />;
}

/** A page of the phone and tablet outside their shell (pairing): the app's page tone. */
export function AppPage({ children }: { children: ReactNode }) {
  const colors = useColors();
  const { classic } = useDevice();
  return classic ? <>{children}</> : <View style={{ backgroundColor: colors.app.page, flex: 1, width: "100%" }}>{children}</View>;
}

/** The window a screen is shown in, narrower than the screen when asked: never wider than the page. */
export function WindowFrame({ width, children }: { width?: number | undefined; children: ReactNode }) {
  return <View style={{ alignSelf: "center", flex: 1, maxWidth: "100%", width }}>{children}</View>;
}
