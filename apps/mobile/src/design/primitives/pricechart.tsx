import { Text as NativeText, View } from "react-native";
import Svg, { G, Line, Rect } from "react-native-svg";
import { borderWidth, radius, space } from "../tokens/tokens";
import { useT } from "../i18n";
import { NOTHING_PICKED, ScrubControl } from "./data";
import { pointerTime } from "./pointer";
import { useScrub } from "./scrub";
import { shadow, size as scale, TABULAR, useColors } from "./theme";

// Price bars with their volume under them: one candle for a bar or for a bucket of bars. A candle that closed at
// or above its open is hollow, one that closed below is filled, so the two differ by more than their colour.
// A held finger or the screen reader's adjust action reads one candle.

export interface PriceBar {
  /** The bar's time, or the first time of its bucket, in ms since the epoch. */
  t: number;
  /** The last time of the bucket. */
  last?: number | undefined;
  /** How many bars the bucket holds. */
  bars?: number | undefined;
  /** Null where there is no bar. */
  open: number | null;
  high: number | null;
  low: number | null;
  close: number | null;
  volume: number | null;
  /** Why there is no bar, when that is known. */
  reason?: string | undefined;
}

export interface PriceChartProps {
  /** What the chart says in words, for screen readers. */
  label: string;
  /** What is drawn, in a few words ("BTCUSDT bars"): names the control that reads its values. */
  name: string;
  bars: readonly PriceBar[];
  /** A price with its unit, for the label. */
  priceFormat: (value: number) => string;
  /** A volume with its unit, for the label. */
  volumeFormat: (value: number) => string;
  /** A short number for the value axes. */
  axisFormat: (value: number) => string;
  xFormat: (t: number) => string;
  height?: number | undefined;
  volumeHeight?: number | undefined;
  /** The candle read before anyone points, as a share along the axis: 0 first, 1 last. */
  defaultPoint?: number | undefined;
}

const FIELDS = [
  ["Open", "open"],
  ["High", "high"],
  ["Low", "low"],
  ["Close", "close"],
  ["Volume", "volume"],
] as const;

export function PriceChart(props: PriceChartProps) {
  const { label, bars, axisFormat, xFormat, height = 260, volumeHeight = 70 } = props;
  const t = useT();
  const colors = useColors();
  const count = bars.length;
  const at = (share: number) => Math.min(count - 1, Math.max(0, Math.floor(share * count)));
  const scrub = useScrub(count, at, props.defaultPoint);
  const { index, width } = scrub;

  if (count === 0) {
    return (
      <View accessibilityRole="image" accessibilityLabel={label} style={{ alignItems: "center", height, justifyContent: "center" }}>
        <NativeText style={{ color: colors.text.muted, fontSize: scale.md }}>No bars to draw</NativeText>
      </View>
    );
  }

  const lows = bars.flatMap((bar) => (bar.low === null ? [] : [bar.low]));
  const highs = bars.flatMap((bar) => (bar.high === null ? [] : [bar.high]));
  const floor = lows.length > 0 ? Math.min(...lows) : 0;
  const ceiling = highs.length > 0 ? Math.max(...highs) : 1;
  const pad = (ceiling - floor || Math.abs(floor) * 0.01 || 1) * 0.06;
  const v0 = floor - pad;
  const v1 = ceiling + pad;
  const most = Math.max(1, ...bars.map((bar) => bar.volume ?? 0));
  const y = (v: number) => height - ((v - v0) / (v1 - v0)) * height;
  const slot = width / count;
  const x = (i: number) => (i + 0.5) * slot;
  const priceTicks = [0, 0.25, 0.5, 0.75, 1].map((share) => v0 + (v1 - v0) * share);
  const xTicks = [0, Math.floor((count - 1) / 2), count - 1].map((i) => bars[i]?.t ?? 0);

  const picked = index === null ? undefined : bars[index];
  const head = picked ? pointerTime(picked.t, picked.last, picked.bars) : [];
  const readings = picked
    ? FIELDS.map(([field, key]) => {
        const value = picked[key];
        const text = value === null ? "-" : key === "volume" ? props.volumeFormat(value) : props.priceFormat(value);
        return { field, text };
      })
    : [];
  const reason = picked && picked.close === null ? (picked.reason ?? "no bar") : null;
  const crosshair = index === null ? 0 : x(index);

  return (
    <View style={{ gap: space[1], minWidth: 0 }}>
      <View style={{ flexDirection: "row", gap: space[1] }}>
        <View accessible={false} importantForAccessibility="no-hide-descendants" style={{ width: 44 }}>
          <View style={{ height }}>
            {priceTicks.map((v) => (
              <NativeText key={v} numberOfLines={1} style={{ color: colors.text.muted, fontSize: scale.xs, position: "absolute", right: 0, top: Math.min(height - 14, Math.max(0, y(v) - 7)), ...TABULAR }}>
                {axisFormat(v)}
              </NativeText>
            ))}
          </View>
          <View style={{ height: volumeHeight }}>
            <NativeText numberOfLines={1} style={{ color: colors.text.muted, fontSize: scale.xs, position: "absolute", right: 0, top: volumeHeight * 0.1, ...TABULAR }}>
              {axisFormat(most)}
            </NativeText>
          </View>
        </View>
        <View style={{ flex: 1 }}>
          <View accessibilityRole="image" accessibilityLabel={label}>
            {width > 0 ? (
              <>
                <Svg width={width} height={height}>
                  {priceTicks.map((v) => (
                    <Line key={v} x1={0} x2={width} y1={y(v)} y2={y(v)} stroke={colors.chart.grid} strokeWidth={1} />
                  ))}
                  {bars.map((bar, i) => {
                    if (bar.open === null || bar.close === null || bar.high === null || bar.low === null) {
                      return null;
                    }
                    const up = bar.close >= bar.open;
                    const stroke = up ? colors.status.successFill : colors.status.dangerFill;
                    const top = y(Math.max(bar.open, bar.close));
                    const body = Math.max(1, y(Math.min(bar.open, bar.close)) - top);
                    return (
                      <G key={bar.t}>
                        <Line x1={x(i)} x2={x(i)} y1={y(bar.high)} y2={top} stroke={stroke} strokeWidth={1} />
                        <Line x1={x(i)} x2={x(i)} y1={top + body} y2={y(bar.low)} stroke={stroke} strokeWidth={1} />
                        <Rect x={x(i) - slot * 0.35} y={top} width={slot * 0.7} height={body} stroke={stroke} strokeWidth={1} fill={up ? colors.bg.surface : colors.status.dangerFill} />
                      </G>
                    );
                  })}
                  {picked ? <Line x1={crosshair} x2={crosshair} y1={0} y2={height} stroke={colors.border.strong} strokeWidth={1} /> : null}
                </Svg>
                <Svg width={width} height={volumeHeight}>
                  <Line x1={0} x2={width} y1={volumeHeight - 0.5} y2={volumeHeight - 0.5} stroke={colors.chart.grid} strokeWidth={1} />
                  {bars.map((bar, i) =>
                    bar.volume === null ? null : (
                      <Rect key={bar.t} x={x(i) - slot * 0.35} y={volumeHeight - (bar.volume / most) * volumeHeight * 0.9} width={slot * 0.7} height={(bar.volume / most) * volumeHeight * 0.9} fill={colors.border.strong} />
                    ),
                  )}
                </Svg>
              </>
            ) : (
              <View style={{ height: height + volumeHeight }} {...scrub.handlers} />
            )}
          </View>
          <View style={{ bottom: 0, left: 0, position: "absolute", right: 0, top: 0 }}>
            <ScrubControl index={index} handlers={scrub.handlers} step={scrub.step} count={count} name={`Values of ${props.name}`} valueText={picked ? head.join(", ") : NOTHING_PICKED} />
          </View>
          {picked ? (
            <View
              pointerEvents="none"
              accessibilityLiveRegion="polite"
              style={{
                backgroundColor: colors.bg.raised,
                borderColor: colors.border.default,
                borderRadius: radius.md,
                borderWidth: borderWidth.thin,
                gap: 2,
                left: crosshair < width / 2 ? undefined : space[1],
                padding: space[2],
                position: "absolute",
                right: crosshair < width / 2 ? space[1] : undefined,
                top: space[1],
                ...shadow.popover,
              }}
            >
              {head.map((line) => (
                <NativeText key={line} style={{ color: colors.text.muted, fontSize: scale.xs }}>
                  {line}
                </NativeText>
              ))}
              {readings.map((reading) => (
                <View key={reading.field} style={{ flexDirection: "row", gap: space[3], justifyContent: "space-between" }}>
                  <NativeText style={{ color: colors.text.muted, fontSize: scale.xs }}>{reading.field}</NativeText>
                  <NativeText style={{ color: colors.text.default, fontSize: scale.xs, ...TABULAR }}>{reading.text}</NativeText>
                </View>
              ))}
              {reason ? <NativeText style={{ color: colors.text.muted, fontSize: scale.xs }}>{reason}</NativeText> : null}
            </View>
          ) : null}
          <NativeText accessibilityLiveRegion="polite" style={{ height: 0, opacity: 0 }}>
            {picked ? `${head.join(", ")}. ${readings.map((reading) => `${t(reading.field)} ${reading.text}`).join("; ")}${reason ? `. ${t(reason)}` : ""}` : ""}
          </NativeText>
        </View>
      </View>
      <View accessible={false} importantForAccessibility="no-hide-descendants" style={{ flexDirection: "row", justifyContent: "space-between", paddingLeft: 44 + space[1] }}>
        {xTicks.map((tick, i) => (
          <NativeText key={`${i}:${tick}`} style={{ color: colors.text.muted, fontSize: scale.xs }}>
            {xFormat(tick)}
          </NativeText>
        ))}
      </View>
      <NativeText style={{ color: colors.text.muted, fontSize: scale.xs }}>Hollow candle: closed at or above its open. Filled: closed below it. Bars under it: volume.</NativeText>
    </View>
  );
}
