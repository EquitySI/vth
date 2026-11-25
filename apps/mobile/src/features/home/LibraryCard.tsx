import React from "react";
import { View, Text, TouchableOpacity, StyleSheet } from "react-native";
import { useRouter } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { Card } from "../../components/Card";

export function LibraryCard() {
  const router = useRouter();
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { t } = useI18n();

  return (
    <Card style={styles.card} testID="card-library">
      <Text
        style={[
          styles.heading,
          typography.heading,
          { color: colors.text, fontWeight: "700", marginBottom: spacing.sm },
        ]}
      >
        {t.home.libraryTitle}
      </Text>

      {/* Row 1: Alphas */}
      <TouchableOpacity
        style={[
          styles.row,
          {
            minHeight: minTouchTarget,
            borderBottomColor: colors.border,
            borderBottomWidth: 1,
            paddingVertical: spacing.sm,
          },
        ]}
        onPress={() => router.push("/alphas" as any)}
        activeOpacity={0.7}
        accessibilityRole="button"
        accessibilityLabel={t.home.alphasA11y}
        testID="row-alphas"
      >
        <View style={{ flex: 1 }}>
          <Text
            style={[
              typography.body,
              { color: colors.text, fontWeight: "600" },
            ]}
          >
            {t.home.alphas}
          </Text>
          <Text
            style={[
              typography.caption,
              { color: colors.textSecondary, marginTop: 2 },
            ]}
          >
            {t.home.alphasSubtitle}
          </Text>
        </View>
        <Text style={[styles.arrow, { color: colors.textSecondary }]}>›</Text>
      </TouchableOpacity>

      {/* Row 2: Datasets */}
      <TouchableOpacity
        style={[
          styles.row,
          {
            minHeight: minTouchTarget,
            paddingVertical: spacing.sm,
          },
        ]}
        onPress={() => router.push("/datasets" as any)}
        activeOpacity={0.7}
        accessibilityRole="button"
        accessibilityLabel={t.home.datasetsA11y}
        testID="row-datasets"
      >
        <View style={{ flex: 1 }}>
          <Text
            style={[
              typography.body,
              { color: colors.text, fontWeight: "600" },
            ]}
          >
            {t.home.datasets}
          </Text>
          <Text
            style={[
              typography.caption,
              { color: colors.textSecondary, marginTop: 2 },
            ]}
          >
            {t.home.datasetsSubtitle}
          </Text>
        </View>
        <Text style={[styles.arrow, { color: colors.textSecondary }]}>›</Text>
      </TouchableOpacity>
    </Card>
  );
}

const styles = StyleSheet.create({
  card: {
    padding: 16,
  },
  heading: {
    textAlign: "left",
  },
  row: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  arrow: {
    fontSize: 20,
    fontWeight: "600",
    marginLeft: 8,
  },
});
