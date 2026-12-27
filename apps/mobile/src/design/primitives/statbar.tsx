import { Pressable, Text as NativeText, View } from "react-native";
import { useT } from "../i18n";
import { app, space } from "../tokens/tokens";
import { useDevice } from "./device";
import { FigureBar } from "./loading";
import { TABULAR, figureSize, size as scale, useColors, weight as weights } from "./theme";

export interface BarStat {
  label: string;
  value: string;
  /** The number is on its way: a placeholder stands in its place. */
  loading?: boolean | undefined;
  /** What else the number says, quieter: "5 with runs". */
  note?: string | undefined;
  /** A number past a limit; its note or its sign says so too. */
  tone?: "danger" | undefined;
  /** The count opens something: the whole item is one button, and its name says its own text and then `openLabel`. */
  onPress?: (() => void) | undefined;
  openLabel?: string | undefined;
}

export function StatBar({ label, items, tiles }: { label: string; items: readonly BarStat[]; tiles?: boolean | undefined }) {
  const colors = useColors();
  const t = useT();
  const { widthClass } = useDevice();
  const columns = tiles ? (widthClass === "phone" ? 2 : 4) : Math.min(items.length, widthClass === "phone" ? 2 : 4);
  return (
    <View accessibilityRole="list" accessibilityLabel={label} style={{ flexDirection: "row", flexWrap: "wrap", gap: space[2] }}>
      {items.map((item) => {
        const content = (
          <>
            <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{item.label}</NativeText>
            {item.loading ? (
              <FigureBar />
            ) : (
              <NativeText style={{ color: item.tone === "danger" ? colors.status.danger : colors.text.default, fontSize: figureSize(item.value, app.rowTitle + 4), fontWeight: weights.bold, ...TABULAR }}>{item.value}</NativeText>
            )}
            {item.note ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{item.note}</NativeText> : null}
          </>
        );
        const frame = { backgroundColor: colors.app.card, borderRadius: app.cardRadius, gap: 2, padding: space[4] } as const;
        return (
          // As wide as its column, and as its words when they need more: a long amount takes a line of its own.
          <View key={item.label} style={{ flexBasis: "auto", flexGrow: 1, flexShrink: 1, maxWidth: "100%", minWidth: `${100 / columns - 3}%` }}>
            {item.onPress ? (
              <Pressable
                accessibilityRole="button"
                // What a tap does is said in the name alone: a text that is hidden on the page would still take its place there.
                accessibilityLabel={item.openLabel ? [item.label, item.loading ? null : item.value, item.note, item.openLabel].flatMap((words) => (words ? [t(words)] : [])).join(", ") : undefined}
                onPress={item.onPress}
                style={frame}
              >
                {content}
              </Pressable>
            ) : (
              <View style={frame}>{content}</View>
            )}
          </View>
        );
      })}
    </View>
  );
}
