import React from "react";
import { View, Text, StyleSheet } from "react-native";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { Card } from "../../components/Card";
import { Badge } from "../../components/Badge";
import { useConnection } from "../../connection/provider";
import { getEncryptionBadge } from "../../connection/address";

export function ConnectionCard() {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const { pairing, server, state } = useConnection();

  if (!pairing) {
    return null;
  }

  const badgeInfo = getEncryptionBadge(pairing.host, pairing.scheme, pairing.fp);

  return (
    <Card style={styles.card} testID="card-connection">
      <View style={styles.headerRow}>
        <View style={{ flex: 1 }}>
          <Text
            style={[
              typography.heading,
              { color: colors.text, fontWeight: "700" },
            ]}
          >
            {server?.name || pairing.serverName || t.home.pcServerFallback}
          </Text>
          <Text
            style={[
              typography.caption,
              { color: colors.textSecondary, marginTop: 2 },
            ]}
          >
            {pairing.host}:{pairing.port}
          </Text>
        </View>
        <Badge
          label={badgeInfo.badge}
          subtitle={badgeInfo.subtitle}
          color={badgeInfo.color}
        />
      </View>

      <View
        style={[
          styles.divider,
          { backgroundColor: colors.border, marginVertical: spacing.sm },
        ]}
      />

      <View style={styles.detailsRow}>
        <View style={styles.detailCol}>
          <Text style={[typography.caption, { color: colors.textSecondary }]}>
            {t.home.status}
          </Text>
          <Text
            style={[
              typography.body,
              {
                color: state === "connected" ? colors.success : colors.warning,
                fontWeight: "600",
                textTransform: "capitalize",
              },
            ]}
          >
            {state}
          </Text>
        </View>

        <View style={styles.detailCol}>
          <Text style={[typography.caption, { color: colors.textSecondary }]}>
            {t.home.serverVersion}
          </Text>
          <Text
            style={[
              typography.body,
              { color: colors.text, fontWeight: "600" },
            ]}
          >
            {server?.version || pairing.serverVersion || "0.1.0"}
          </Text>
        </View>

        <View style={styles.detailCol}>
          <Text style={[typography.caption, { color: colors.textSecondary }]}>
            {t.home.workspace}
          </Text>
          <Text
            style={[
              typography.body,
              { color: colors.text, fontWeight: "600" },
            ]}
          >
            {server?.home_label || pairing.homeLabel || "trading"}
          </Text>
        </View>
      </View>
    </Card>
  );
}

const styles = StyleSheet.create({
  card: {
    padding: 16,
  },
  headerRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "flex-start",
  },
  divider: {
    height: 1,
  },
  detailsRow: {
    flexDirection: "row",
    justifyContent: "space-between",
  },
  detailCol: {
    flex: 1,
  },
});
