import type { ReactNode } from "react";
import { Pressable, Text as NativeText, View } from "react-native";
import { useTheme } from "../../theme/ThemeProvider";
import type { AccentId, AgentViewId, TextSizeId, ThemePref } from "../contract/appPrefs";
import { useT } from "../i18n";
import { accents, app, appTextScale, borderWidth, radius, space, target, themes, type ColorTheme } from "../tokens/tokens";
import { Icon, type IconName } from "./icons";
import { InkContext, size as scale, useColors, weight as weights } from "./theme";

// The pieces of the app's Settings (phone and tablet): the mark of a group's row, choices as tiles with a drawing of what each
// one does, and the box a preview is in. The drawings are for the eye only: every tile has its name.

/** The mark at the start of a group's row. */
export function RowIcon({ name }: { name: IconName }) {
  const colors = useColors();
  return (
    <View style={{ alignItems: "center", backgroundColor: colors.app.fill, borderRadius: radius.lg, height: space[7], justifyContent: "center", width: space[7] }}>
      <InkContext.Provider value={colors.text.default}>
        <Icon name={name} size={20} />
      </InkContext.Provider>
    </View>
  );
}

export interface TileOption<T extends string> {
  value: T;
  label: string;
  /** One muted line under the name. */
  note?: string | undefined;
  art: ReactNode;
}

export interface TileChoiceProps<T extends string> {
  /** The question; the section's heading says it on the page already, so it is read and not drawn. */
  label: string;
  value: T;
  options: readonly TileOption<T>[];
  onChange: (value: T) => void;
  /** The least width of a tile, so a name is not cut: "sm" for a swatch, "lg" for a drawing with a note. */
  size?: "sm" | "md" | "lg" | undefined;
}

/** The least width of a tile in letters: it grows with the text, so the largest text gets fewer tiles in a line and no cut
 * name. */
const TILE_LETTERS = { sm: 6, md: 6.5, lg: 9.5 } as const;

/** One of a few, each a tile. The chosen one has a ring and a check mark. */
export function TileChoice<T extends string>({ label, value, options, onChange, size = "md" }: TileChoiceProps<T>) {
  const colors = useColors();
  const { textSize } = useTheme();
  const t = useT();
  const least = TILE_LETTERS[size] * app.rowTitle * appTextScale[textSize];
  return (
    <View accessibilityRole="radiogroup" accessibilityLabel={label} style={{ flexDirection: "row", flexWrap: "wrap", gap: space[3] }}>
      {options.map((option) => {
        const chosen = option.value === value;
        return (
          <Pressable
            key={option.value}
            accessibilityRole="radio"
            // The drawing has nothing to say, not even its letters.
            accessibilityLabel={[option.label, option.note].flatMap((text) => (text ? [t(text)] : [])).join(", ")}
            accessibilityState={{ checked: chosen }}
            aria-checked={chosen}
            onPress={() => onChange(option.value)}
            style={{
              backgroundColor: colors.app.card,
              borderColor: chosen ? colors.text.link : colors.app.line,
              borderRadius: radius.xl,
              borderWidth: chosen ? borderWidth.focus : borderWidth.thin,
              flexBasis: least,
              flexGrow: 1,
              gap: space[3],
              minHeight: target.touch,
              // The ring is thicker than the line: the content stays where it is.
              padding: space[4] - (chosen ? borderWidth.focus : borderWidth.thin),
            }}
          >
            <View style={{ alignItems: "center", height: size === "sm" ? space[7] : space[8], justifyContent: "center" }}>{option.art}</View>
            <View style={{ gap: space.half }}>
              <NativeText style={{ color: colors.text.default, fontSize: scale.md, fontWeight: weights.medium, textAlign: "center" }}>{option.label}</NativeText>
              {option.note ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm, textAlign: "center" }}>{option.note}</NativeText> : null}
            </View>
            {chosen ? (
              <View style={{ position: "absolute", right: space[2], top: space[2] }}>
                <InkContext.Provider value={colors.text.link}>
                  <Icon name="check" size={16} />
                </InkContext.Provider>
              </View>
            ) : null}
          </Pressable>
        );
      })}
    </View>
  );
}

/** Where a choice is shown at work. Nothing in it can be pressed. */
export function PreviewBox({ label, children }: { label: string; children: ReactNode }) {
  const colors = useColors();
  return (
    <View style={{ backgroundColor: colors.app.page, borderColor: colors.app.line, borderRadius: app.cardRadius, borderWidth: borderWidth.thin, gap: space[3], padding: space[4] }}>
      <NativeText style={{ color: colors.text.muted, fontSize: scale.sm, fontWeight: weights.medium }}>{label}</NativeText>
      <View pointerEvents="none" style={{ gap: space[3] }}>
        {children}
      </View>
    </View>
  );
}

function PageArt({ colors, mark }: { colors: ColorTheme; mark: string }) {
  const line = { backgroundColor: colors.text.muted, borderRadius: radius.pill, height: space.half } as const;
  return (
    <View style={{ backgroundColor: colors.app.page, flex: 1, gap: space[1], overflow: "hidden", padding: space[1] }}>
      <View style={{ backgroundColor: colors.text.default, borderRadius: radius.pill, height: space[1], width: "50%" }} />
      <View style={{ backgroundColor: colors.app.card, borderRadius: radius.sm, gap: space.half, padding: space[1] }}>
        <View style={line} />
        <View style={[line, { width: "60%" }]} />
        <View style={{ backgroundColor: mark, borderRadius: radius.pill, height: space[1], width: "40%" }} />
      </View>
    </View>
  );
}

/** A small page in the colours of a theme; "auto" is half of each. */
export function ThemeArt({ theme }: { theme: ThemePref }) {
  const colors = useColors();
  const { accent } = useTheme();
  return (
    <View style={{ borderColor: colors.app.line, borderRadius: radius.md, borderWidth: borderWidth.thin, flexDirection: "row", height: "100%", overflow: "hidden", width: space[8] }}>
      {(theme === "auto" ? (["light", "dark"] as const) : [theme]).map((part) => (
        <PageArt key={part} colors={themes[part]} mark={accents[accent][part].text} />
      ))}
    </View>
  );
}

/** The colour of an accent (`accents` in tokens.ts). */
export function AccentArt({ accent }: { accent: AccentId }) {
  const { isDark } = useTheme();
  return <View style={{ backgroundColor: accents[accent][isDark ? "dark" : "light"].fill, borderRadius: radius.pill, height: space[6], width: space[6] }} />;
}

/** A letter pair in the size it stands for, whatever size the app's text has now. */
export function TextSizeArt({ size }: { size: TextSizeId }) {
  const colors = useColors();
  const { textSize } = useTheme();
  return (
    <NativeText
      translate="no"
      importantForAccessibility="no"
      accessibilityElementsHidden
      maxFontSizeMultiplier={1}
      style={{ color: colors.text.default, fontSize: (scale.xxl * appTextScale[size]) / appTextScale[textSize], fontWeight: weights.medium }}
    >
      Aa
    </NativeText>
  );
}

function RowLine() {
  const colors = useColors();
  return <View style={{ backgroundColor: colors.text.muted, borderRadius: radius.pill, flex: 1, maxHeight: space.half, minHeight: space.half }} />;
}

const rowsStyle = { height: "100%", justifyContent: "space-evenly", width: "80%" } as const;

/** Rows as close as this density puts them. */
export function DensityArt({ rows }: { rows: number }) {
  return (
    <View style={rowsStyle}>
      {Array.from({ length: rows }, (_, at) => (
        <View key={at} style={{ flexDirection: "row" }}>
          <RowLine />
        </View>
      ))}
    </View>
  );
}

/** What opening an agent shows: its chats as a list, or its settings as fields, each a line and then its switch. */
export function AgentViewArt({ view }: { view: AgentViewId }) {
  const colors = useColors();
  const chats = view === "chats";
  return (
    <View style={rowsStyle}>
      {[0, 1, 2].map((at) => (
        <View key={at} style={{ alignItems: "center", flexDirection: chats ? "row" : "row-reverse", gap: space[2] }}>
          <View style={{ backgroundColor: colors.text.link, borderRadius: radius.pill, height: space[3], width: chats ? space[3] : space[5] }} />
          <RowLine />
        </View>
      ))}
    </View>
  );
}

export interface FeedSketchCard {
  id: string;
  label: string;
  icon: IconName;
}

/** The Feed as a column of cards, in the order they come. */
export function FeedSketch({ cards, empty }: { cards: readonly FeedSketchCard[]; empty: string }) {
  const colors = useColors();
  const t = useT();
  if (cards.length === 0) {
    return <NativeText style={{ color: colors.text.muted, fontSize: scale.md }}>{empty}</NativeText>;
  }
  return (
    <View accessible accessibilityLabel={cards.map((card) => t(card.label)).join(", ")} testID="feed-sketch" style={{ gap: space[2] }}>
      {cards.map((card) => (
        <View key={card.id} style={{ alignItems: "center", backgroundColor: colors.app.card, borderRadius: radius.lg, flexDirection: "row", gap: space[3], paddingHorizontal: space[4], paddingVertical: space[3] }}>
          <InkContext.Provider value={colors.text.muted}>
            <Icon name={card.icon} size={16} />
          </InkContext.Provider>
          <NativeText style={{ color: colors.text.default, flexShrink: 1, fontSize: scale.sm }}>{card.label}</NativeText>
        </View>
      ))}
    </View>
  );
}
