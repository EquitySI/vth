import React, { useState } from "react";
import { ScrollView, StyleSheet, Text, View } from "react-native";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { ConnectionCard } from "./ConnectionCard";
import { PaperSummaryCard } from "../paper/PaperSummaryCard";
import { LatestRunsCard } from "../runs/LatestRunsCard";
import { LibraryCard } from "./LibraryCard";
import { useConnection } from "../../connection/provider";
import { Button } from "../../components/Button";
import { Bell } from "../alerts/Bell";
import {
  buildTutorialUrl,
  openTutorial,
} from "../settings/tutorialLink";

export function HomeScreen() {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const { pairing } = useConnection();
  const [tutorialFailed, setTutorialFailed] = useState(false);
  const tutorialUrl = buildTutorialUrl(pairing);

  const handleOpenDocs = async () => {
    const result = await openTutorial(pairing);
    setTutorialFailed(result === "failed");
  };

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <ScrollView
        contentContainerStyle={[styles.content, { padding: spacing.md }]}
        testID="home-screen-scroll"
      >
        <View style={styles.docsRow}>
          <Bell />
          <Button
            title={t.home.docsButton}
            variant="outline"
            onPress={handleOpenDocs}
            disabled={!tutorialUrl}
            accessibilityLabel={t.settings.openTutorialA11y}
            testID="home-docs-button"
          />
        </View>
        {!tutorialUrl || tutorialFailed ? (
          <Text
            style={[
              typography.caption,
              { color: colors.textSecondary, marginBottom: spacing.sm },
            ]}
            testID="home-docs-hint"
          >
            {tutorialUrl ? t.settings.docsHintFailed : t.settings.docsHintUnpaired}
          </Text>
        ) : null}
        <ConnectionCard />
        <PaperSummaryCard />
        <LatestRunsCard />
        <LibraryCard />
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  content: {
    flexGrow: 1,
  },
  docsRow: {
    flexDirection: "row",
    justifyContent: "flex-end",
    alignItems: "center",
    marginBottom: 8,
  },
});
