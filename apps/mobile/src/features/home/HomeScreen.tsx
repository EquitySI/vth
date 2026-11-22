import React from "react";
import { ScrollView, StyleSheet, View } from "react-native";
import { useTheme } from "../../theme/ThemeProvider";
import { ConnectionCard } from "./ConnectionCard";
import { PaperSummaryCard } from "../paper/PaperSummaryCard";
import { LatestRunsCard } from "../runs/LatestRunsCard";
import { LibraryCard } from "./LibraryCard";

export function HomeScreen() {
  const { colors, spacing } = useTheme();

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <ScrollView
        contentContainerStyle={[styles.content, { padding: spacing.md }]}
        testID="home-screen-scroll"
      >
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
});
