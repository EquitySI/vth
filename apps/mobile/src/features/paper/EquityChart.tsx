import React from "react";
import { View, Text, StyleSheet } from "react-native";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import type { PaperTable } from "../../api/types";
import { formatMoney, formatPercent } from "../runs/format";

export interface EquityChartProps {
  table: PaperTable | null;
  height?: number;
}

export function EquityChart({ table, height = 140 }: EquityChartProps) {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();

  const equities = (table?.columns?.equity as number[]) || [];
  const drawdowns = (table?.columns?.drawdown as number[]) || [];

  if (equities.length === 0) {
    return (
      <View
        style={[styles.emptyContainer, { height, borderColor: colors.border }]}
        testID="equity-chart-empty"
      >
        <Text style={[typography.caption, { color: colors.textSecondary }]}>
          {t.paper.noEquityHistory}
        </Text>
      </View>
    );
  }

  const latestEquity = equities[equities.length - 1];
  const latestDrawdown = drawdowns[drawdowns.length - 1];

  let minVal = Math.min(...equities);
  let maxVal = Math.max(...equities);
  if (minVal === maxVal) {
    minVal = minVal * 0.99;
    maxVal = maxVal * 1.01;
  }
  const range = maxVal - minVal || 1;

  // Downsample to at most 40 bars for crisp display
  const maxBars = 40;
  const step = Math.max(1, Math.floor(equities.length / maxBars));
  const sampledIndices: number[] = [];
  for (let i = 0; i < equities.length; i += step) {
    sampledIndices.push(i);
  }
  if (sampledIndices[sampledIndices.length - 1] !== equities.length - 1) {
    sampledIndices.push(equities.length - 1);
  }

  const chartHeight = Math.max(height - 60, 50);

  return (
    <View style={styles.container} testID="equity-chart">
      <View style={styles.headerRow}>
        <View>
          <Text style={[typography.caption, { color: colors.textSecondary }]}>
            {t.paper.equityCurve}
          </Text>
          <Text
            style={[
              typography.heading,
              { color: colors.text, fontWeight: "700" },
            ]}
          >
            {formatMoney(latestEquity)}
          </Text>
        </View>
        {latestDrawdown !== undefined && (
          <View style={{ alignItems: "flex-end" }}>
            <Text style={[typography.caption, { color: colors.textSecondary }]}>
              {t.paper.currentDrawdown}
            </Text>
            <Text
              style={[
                typography.body,
                {
                  color: latestDrawdown < 0 ? colors.danger : colors.text,
                  fontWeight: "600",
                },
              ]}
            >
              {formatPercent(latestDrawdown, true)}
            </Text>
          </View>
        )}
      </View>

      <View
        style={[
          styles.chartArea,
          {
            height: chartHeight,
            borderColor: colors.border,
            backgroundColor: colors.surface,
          },
        ]}
      >
        <View style={styles.barsContainer}>
          {sampledIndices.map((origIdx, barIdx) => {
            const val = equities[origIdx];
            const normalizedHeight = Math.max(
              4,
              ((val - minVal) / range) * (chartHeight - 10)
            );

            return (
              <View
                key={`bar-${origIdx}-${barIdx}`}
                style={styles.barColumn}
              >
                <View
                  style={[
                    styles.bar,
                    {
                      height: normalizedHeight,
                      backgroundColor: colors.primary,
                    },
                  ]}
                />
              </View>
            );
          })}
        </View>
      </View>

      <View style={[styles.rangeLabels, { marginTop: spacing.xs }]}>
        <Text style={[typography.caption, { color: colors.textSecondary }]}>
          Min: {formatMoney(minVal)}
        </Text>
        <Text style={[typography.caption, { color: colors.textSecondary }]}>
          Max: {formatMoney(maxVal)}
        </Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    marginVertical: 4,
  },
  headerRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: 8,
  },
  emptyContainer: {
    justifyContent: "center",
    alignItems: "center",
    borderWidth: 1,
    borderStyle: "dashed",
    borderRadius: 8,
    marginVertical: 8,
  },
  chartArea: {
    borderWidth: 1,
    borderRadius: 8,
    paddingHorizontal: 4,
    paddingBottom: 2,
    justifyContent: "flex-end",
  },
  barsContainer: {
    flexDirection: "row",
    alignItems: "flex-end",
    justifyContent: "space-between",
    height: "100%",
    width: "100%",
  },
  barColumn: {
    flex: 1,
    height: "100%",
    justifyContent: "flex-end",
    alignItems: "center",
    paddingHorizontal: 1,
  },
  bar: {
    width: "100%",
    maxWidth: 6,
    borderRadius: 2,
    opacity: 0.85,
  },
  rangeLabels: {
    flexDirection: "row",
    justifyContent: "space-between",
  },
});
