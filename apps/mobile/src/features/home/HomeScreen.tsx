import React from "react";
import { ScrollView, StyleSheet, View } from "react-native";
import { useTheme } from "../../theme/ThemeProvider";
import { useConnection } from "../../connection/provider";
import { Banner } from "../../components/Banner";
import { ConnectionCard } from "./ConnectionCard";
import { PaperSummaryCard } from "../paper/PaperSummaryCard";
import { LatestRunsCard } from "../runs/LatestRunsCard";
import { LibraryCard } from "./LibraryCard";

export function HomeScreen() {
  const { colors, spacing } = useTheme();
  const { state, server, pairing, retry } = useConnection();

  const renderBanner = () => {
    switch (state) {
      case "offline":
        return <Banner message="No network on this phone" type="warning" />;
      case "reconnecting":
        return (
          <Banner
            message={`Reconnecting to ${server?.name || pairing?.serverName || "PC server"}...`}
            type="info"
          />
        );
      case "unreachable":
        return (
          <Banner
            message={`Cannot reach ${server?.name || pairing?.serverName || "PC server"} at ${pairing?.host}:${pairing?.port}`}
            type="error"
            onAction={retry}
            actionLabel="Retry"
          />
        );
      default:
        return null;
    }
  };

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      {renderBanner()}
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
