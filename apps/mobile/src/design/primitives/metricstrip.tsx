import { Text as NativeText, View } from "react-native";
import { app, borderWidth, space } from "../tokens/tokens";
import { HintButton } from "./hint";
import { TABULAR, size as scale, toneColor, useColors, weight as weights } from "./theme";
import type { Tone } from "./text";

export interface Metric {
  label: string;
  /** One figure, or two that belong together ("fee rate / turnover"): written with a slash between them. */
  value: string | readonly string[];
  tone?: Tone | undefined;
  /** What the figure counts, under it. */
  note?: string | undefined;
  /** What the figure means: its explanation on a long press and a press. */
  hint?: string | undefined;
  /** Why there is no figure, told with the explanation. */
  reason?: string | undefined;
}

export interface MetricStripProps {
  /** What the numbers are of, for screen readers: "Result of r_67341871". */
  label: string;
  items: readonly Metric[];
  /** Further figures, quieter, on a line under the strip. */
  extra?: readonly { label: string; value: string }[] | undefined;
  /** Without a border of its own, for inside a card or a table of cards. */
  plain?: boolean | undefined;
  /** A metrics line that never drops an item: a wrapping grid on the app. The default when any item has a `hint`. */
  line?: boolean | undefined;
  /** Smaller figures, for a line inside a row of a list. */
  size?: "sm" | undefined;
  /** No explanations to press: a row that is itself one big checkbox. */
  quiet?: boolean | undefined;
}

const joined = (value: Metric["value"]): string => (typeof value === "string" ? value : value.join(" / "));

function Cell({ item, size, quiet }: { item: Metric; size: MetricStripProps["size"]; quiet: boolean | undefined }) {
  const colors = useColors();
  const lines = [item.hint, item.reason].filter((text): text is string => text !== undefined);
  const body = (
    <View style={{ gap: 2, minWidth: 0 }}>
      <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{item.label}</NativeText>
      <NativeText style={{ color: toneColor(colors, item.tone), fontSize: size === "sm" ? scale.md : app.rowTitle, fontWeight: weights.bold, ...TABULAR }}>{joined(item.value)}</NativeText>
      {item.note ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{item.note}</NativeText> : null}
    </View>
  );
  return (
    <View style={{ flexBasis: "40%", flexGrow: 1, minWidth: 0 }}>
      {!quiet && lines.length > 0 ? (
        <HintButton label={`About ${item.label}`} lines={lines}>
          {body}
        </HintButton>
      ) : (
        body
      )}
    </View>
  );
}

export function MetricStrip({ label, items, extra, plain, size, quiet }: MetricStripProps) {
  const colors = useColors();
  return (
    <View
      accessibilityLabel={label}
      style={{ backgroundColor: plain ? "transparent" : colors.app.card, borderRadius: app.cardRadius, gap: space[3], padding: plain ? 0 : space[4] }}
    >
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[4] }}>
        {items.map((item) => (
          <Cell key={item.label} item={item} size={size} quiet={quiet} />
        ))}
      </View>
      {extra && extra.length > 0 ? (
        <View style={{ borderTopColor: colors.app.line, borderTopWidth: borderWidth.thin, flexDirection: "row", flexWrap: "wrap", gap: space[3], paddingTop: space[3] }}>
          {extra.map((item) => (
            <NativeText key={item.label} style={{ color: colors.text.muted, fontSize: scale.sm }}>
              {`${item.label} `}
              <NativeText style={{ color: colors.text.default, ...TABULAR }}>{item.value}</NativeText>
            </NativeText>
          ))}
        </View>
      ) : null}
    </View>
  );
}
