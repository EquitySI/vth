import React, { useMemo, useState } from "react";
import {
  View,
  Text,
  StyleSheet,
  PanResponder,
  type GestureResponderEvent,
  LayoutChangeEvent,
} from "react-native";
import Svg, { Path, Line, Circle } from "react-native-svg";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import {
  buildAreaPath,
  buildLinePath,
  computeXScale,
  computeYScale,
  findNearestIndex,
  reducePoints,
} from "./chart";
import { formatMoney, formatPercent, formatTime } from "./format";

export interface LineChartProps {
  datetime: string[];
  equity?: (number | null)[];
  drawdown?: (number | null)[];
  compareSeries?: {
    id1: string;
    data1: (number | null)[];
    id2: string;
    data2: (number | null)[];
  };
  height?: number;
  testID?: string;
}

export function LineChart({
  datetime,
  equity = [],
  drawdown = [],
  compareSeries,
  height = 240,
  testID = "line-chart",
}: LineChartProps) {
  const { colors, spacing, typography } = useTheme();
  const { t } = useI18n();
  const [containerWidth, setContainerWidth] = useState<number>(320);
  const [scrubIndex, setScrubIndex] = useState<number | null>(null);

  const onLayout = (e: LayoutChangeEvent) => {
    const w = e.nativeEvent.layout.width;
    if (w > 0 && Math.abs(w - containerWidth) > 1) {
      setContainerWidth(w);
    }
  };

  // Reduce points to at most twice chart width in pixels
  const reduced = useMemo(() => {
    if (!datetime || datetime.length === 0) return [];
    const maxPoints = Math.max(10, Math.floor(containerWidth * 2));
    const raw = datetime.map((dt, idx) => ({
      idx,
      datetime: dt,
      equity: equity[idx] ?? null,
      drawdown: drawdown[idx] ?? null,
      val1: compareSeries ? compareSeries.data1[idx] ?? null : null,
      val2: compareSeries ? compareSeries.data2[idx] ?? null : null,
    }));

    return reducePoints(raw, maxPoints, (p) =>
      compareSeries ? p.val1 ?? p.val2 : p.equity
    );
  }, [datetime, equity, drawdown, compareSeries, containerWidth]);

  // Accessibility label computation
  const accessibilityLabel = useMemo(() => {
    if (!datetime || datetime.length === 0) return t.runs.emptyEquityChart;
    const firstDate = formatTime(datetime[0]);
    const lastDate = formatTime(datetime[datetime.length - 1]);

    if (compareSeries) {
      return `Compare equity from ${firstDate} to ${lastDate}`;
    }

    const validEquities = equity.filter(
      (v): v is number => v !== null && v !== undefined && !isNaN(Number(v))
    );
    const startVal = validEquities.length > 0 ? formatMoney(validEquities[0]) : "-";
    const endVal =
      validEquities.length > 0
        ? formatMoney(validEquities[validEquities.length - 1])
        : "-";

    const validDds = drawdown.filter(
      (v): v is number => v !== null && v !== undefined && !isNaN(Number(v))
    );
    const lowestDd = validDds.length > 0 ? formatPercent(Math.min(...validDds)) : "-";

    return `Equity from ${firstDate} to ${lastDate}, start ${startVal}, end ${endVal}, lowest drawdown ${lowestDd}`;
  }, [datetime, equity, drawdown, compareSeries, t]);

  const timestamps = useMemo(
    () => reduced.map((r) => r.datetime),
    [reduced]
  );

  const { scale: scaleX } = useMemo(
    () => computeXScale(timestamps, containerWidth),
    [timestamps, containerWidth]
  );

  // Layout heights
  const isCompare = Boolean(compareSeries);
  const equityHeight = isCompare ? height - 30 : Math.round(height * 0.65);
  const ddHeight = isCompare ? 0 : height - equityHeight - 10;

  // Single run equity scale
  const { scale: scaleEquity } = useMemo(() => {
    const vals = isCompare
      ? [
          ...(compareSeries?.data1.filter((v): v is number => v !== null) || []),
          ...(compareSeries?.data2.filter((v): v is number => v !== null) || []),
        ]
      : reduced.map((r) => r.equity);
    return computeYScale(vals, equityHeight);
  }, [isCompare, compareSeries, reduced, equityHeight]);

  // Drawdown scale
  const { scale: scaleDrawdown } = useMemo(() => {
    if (isCompare) return { scale: () => 0, min: 0, max: 0 };
    const vals = reduced.map((r) => r.drawdown);
    // Drawdown ranges from lowest (e.g. -0.40) up to 0
    return computeYScale(vals.length > 0 ? [...vals, 0] : [0], ddHeight);
  }, [isCompare, reduced, ddHeight]);

  // Equity path(s)
  const equityPath = useMemo(() => {
    if (isCompare) return "";
    const pts = reduced.map((r) => ({
      x: scaleX(r.datetime),
      y: r.equity !== null ? scaleEquity(r.equity) : null,
    }));
    return buildLinePath(pts);
  }, [isCompare, reduced, scaleX, scaleEquity]);

  const comparePath1 = useMemo(() => {
    if (!isCompare) return "";
    const pts = reduced.map((r) => ({
      x: scaleX(r.datetime),
      y: r.val1 !== null ? scaleEquity(r.val1) : null,
    }));
    return buildLinePath(pts);
  }, [isCompare, reduced, scaleX, scaleEquity]);

  const comparePath2 = useMemo(() => {
    if (!isCompare) return "";
    const pts = reduced.map((r) => ({
      x: scaleX(r.datetime),
      y: r.val2 !== null ? scaleEquity(r.val2) : null,
    }));
    return buildLinePath(pts);
  }, [isCompare, reduced, scaleX, scaleEquity]);

  // Drawdown area path
  const ddPath = useMemo(() => {
    if (isCompare || ddHeight <= 0) return "";
    const zeroY = scaleDrawdown(0);
    const pts = reduced.map((r) => ({
      x: scaleX(r.datetime),
      y: r.drawdown !== null ? scaleDrawdown(r.drawdown) : null,
    }));
    return buildAreaPath(pts, zeroY);
  }, [isCompare, ddHeight, reduced, scaleX, scaleDrawdown]);

  // PanResponder for touch scrub
  const panResponder = useMemo(
    () =>
      PanResponder.create({
        onStartShouldSetPanResponder: () => true,
        onMoveShouldSetPanResponder: () => true,
        onPanResponderGrant: (evt: GestureResponderEvent) => {
          const x = evt.nativeEvent.locationX;
          const idx = findNearestIndex(x, timestamps, containerWidth);
          if (idx >= 0 && idx < reduced.length) {
            setScrubIndex(idx);
          }
        },
        onPanResponderMove: (evt: GestureResponderEvent) => {
          const x = evt.nativeEvent.locationX;
          const idx = findNearestIndex(x, timestamps, containerWidth);
          if (idx >= 0 && idx < reduced.length) {
            setScrubIndex(idx);
          }
        },
        onPanResponderRelease: () => {
          setScrubIndex(null);
        },
        onPanResponderTerminate: () => {
          setScrubIndex(null);
        },
      }),
    [timestamps, containerWidth, reduced.length]
  );

  const activePoint = scrubIndex !== null ? reduced[scrubIndex] : null;
  const scrubX = activePoint ? scaleX(activePoint.datetime) : null;

  return (
    <View
      style={[styles.container, { height }]}
      onLayout={onLayout}
      testID={testID}
      accessibilityRole="image"
      accessibilityLabel={accessibilityLabel}
      {...panResponder.panHandlers}
    >
      {/* Tooltip on Scrub */}
      {activePoint && (
        <View
          style={[
            styles.tooltip,
            {
              backgroundColor: colors.surfaceSubtle,
              borderColor: colors.border,
            },
          ]}
          testID="chart-tooltip"
        >
          <Text style={[typography.caption, { color: colors.textSecondary }]}>
            {formatTime(activePoint.datetime)}
          </Text>
          {isCompare ? (
            <View style={styles.tooltipRow}>
              <Text
                style={[
                  typography.caption,
                  { color: colors.primary, fontWeight: "600", marginRight: spacing.sm },
                ]}
              >
                {compareSeries?.id1}: {formatMoney(activePoint.val1)}
              </Text>
              <Text
                style={[
                  typography.caption,
                  { color: colors.warning, fontWeight: "600" },
                ]}
              >
                {compareSeries?.id2}: {formatMoney(activePoint.val2)}
              </Text>
            </View>
          ) : (
            <View style={styles.tooltipRow}>
              <Text
                style={[
                  typography.caption,
                  { color: colors.text, fontWeight: "600", marginRight: spacing.sm },
                ]}
              >
                Eq: {formatMoney(activePoint.equity)}
              </Text>
              {activePoint.drawdown !== null && (
                <Text
                  style={[
                    typography.caption,
                    { color: colors.danger, fontWeight: "600" },
                  ]}
                >
                  DD: {formatPercent(activePoint.drawdown)}
                </Text>
              )}
            </View>
          )}
        </View>
      )}

      {/* SVG Canvas */}
      <Svg width={containerWidth} height={height}>
        {/* Compare series 1 & 2 */}
        {isCompare ? (
          <>
            {comparePath1 ? (
              <Path
                d={comparePath1}
                stroke={colors.primary}
                strokeWidth={2}
                fill="none"
              />
            ) : null}
            {comparePath2 ? (
              <Path
                d={comparePath2}
                stroke={colors.warning}
                strokeWidth={2}
                fill="none"
              />
            ) : null}
          </>
        ) : (
          <>
            {/* Single Equity Curve */}
            {equityPath ? (
              <Path
                d={equityPath}
                stroke={colors.primary}
                strokeWidth={2}
                fill="none"
              />
            ) : null}

            {/* Drawdown Area (below equity) */}
            {ddPath ? (
              <Path
                d={ddPath}
                fill={colors.dangerBg}
                stroke={colors.danger}
                strokeWidth={1}
                transform={`translate(0, ${equityHeight + 10})`}
              />
            ) : null}
          </>
        )}

        {/* Scrub vertical guide line */}
        {scrubX !== null && (
          <>
            <Line
              x1={scrubX}
              y1={0}
              x2={scrubX}
              y2={height}
              stroke={colors.textSecondary}
              strokeWidth={1}
              strokeDasharray="4,4"
            />
            {activePoint && !isCompare && activePoint.equity !== null && (
              <Circle
                cx={scrubX}
                cy={scaleEquity(activePoint.equity)}
                r={4}
                fill={colors.primary}
              />
            )}
          </>
        )}
      </Svg>

      {/* Compare Legend */}
      {isCompare && compareSeries && (
        <View style={styles.legend}>
          <View style={styles.legendItem}>
            <View
              style={[styles.legendDot, { backgroundColor: colors.primary }]}
            />
            <Text
              style={[
                typography.caption,
                { color: colors.text, fontWeight: "600" },
              ]}
            >
              {compareSeries.id1}
            </Text>
          </View>
          <View style={styles.legendItem}>
            <View
              style={[styles.legendDot, { backgroundColor: colors.warning }]}
            />
            <Text
              style={[
                typography.caption,
                { color: colors.text, fontWeight: "600" },
              ]}
            >
              {compareSeries.id2}
            </Text>
          </View>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    width: "100%",
    position: "relative",
    marginVertical: 8,
  },
  tooltip: {
    position: "absolute",
    top: 4,
    left: 8,
    right: 8,
    zIndex: 10,
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 6,
    borderWidth: 1,
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  tooltipRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  legend: {
    position: "absolute",
    bottom: 2,
    right: 8,
    flexDirection: "row",
    alignItems: "center",
  },
  legendItem: {
    flexDirection: "row",
    alignItems: "center",
    marginLeft: 12,
  },
  legendDot: {
    width: 8,
    height: 8,
    borderRadius: 4,
    marginRight: 4,
  },
});
