import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  View,
  Text,
  SectionList,
  StyleSheet,
  RefreshControl,
} from "react-native";
import { useRouter } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { useConnection } from "../../connection/provider";
import { argv } from "../../api/argv";
import type { BotsList, DepartmentsList } from "../../api/types";
import { Loading } from "../../components/Loading";
import { ErrorState } from "../../components/ErrorState";
import { Card } from "../../components/Card";
import { FatherCard } from "./FatherCard";
import { BotRow } from "./BotRow";
import { buildOrgSections, type BotSection } from "./org";

export function BotsScreen() {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const { transport } = useConnection();
  const router = useRouter();

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [sections, setSections] = useState<BotSection[]>([]);
  const [otherBotsCount, setOtherBotsCount] = useState<number>(0);
  const tRef = useRef(t);

  useEffect(() => {
    tRef.current = t;
  }, [t]);

  const loadData = useCallback(async () => {
    if (!transport) return;
    try {
      const [botsRes, deptsRes] = await Promise.all([
        transport.run(argv.botsList()),
        transport.run(argv.departmentsList()),
      ]);

      if (!botsRes.ok) {
        setError(botsRes.error?.message || tRef.current.bots.failedToLoadBots);
        return;
      }

      if (!deptsRes.ok) {
        setError(deptsRes.error?.message || tRef.current.bots.failedToLoadDepartments);
        return;
      }

      const botsData = botsRes.data as BotsList;
      const deptsData = deptsRes.data as DepartmentsList;

      const bots = Array.isArray(botsData?.items) ? botsData.items : [];
      const departments = Array.isArray(deptsData?.items) ? deptsData.items : [];
      const unassigned = Array.isArray(deptsData?.unassigned) ? deptsData.unassigned : [];

      const org = buildOrgSections(bots, departments, unassigned);
      setSections(org.sections);
      setOtherBotsCount(org.otherBotsCount);
      setError(null);
    } catch (err: any) {
      setError(err?.message || tRef.current.bots.failedToLoadBots);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [transport]);

  useEffect(() => {
    let mounted = true;
    void Promise.resolve().then(async () => {
      if (!mounted || !transport) return;
      await loadData();
    });
    return () => {
      mounted = false;
    };
  }, [transport, loadData]);

  const handleRefresh = async () => {
    setRefreshing(true);
    await loadData();
  };

  const handleSelectBot = (botId: string) => {
    router.push({
      pathname: "/(tabs)/bots/[id]",
      params: { id: botId },
    });
  };

  if (loading) {
    return <Loading title={t.bots.loadingBots} testID="bots-loading" />;
  }

  if (error) {
    return (
      <ErrorState
        message={error}
        onRetry={loadData}
        testID="bots-error-state"
      />
    );
  }

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      <SectionList
        sections={sections}
        keyExtractor={(item) => item.id}
        initialNumToRender={50}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={handleRefresh}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
        contentContainerStyle={[styles.listContent, { padding: spacing.md }]}
        testID="bots-section-list"
        renderSectionHeader={({ section }) => {
          if (section.type === "father") {
            return null; // Header rendered as FatherCard inside section
          }

          return (
            <View
              style={[
                styles.sectionHeader,
                {
                  backgroundColor: colors.background,
                  paddingVertical: spacing.sm,
                  marginTop: spacing.md,
                },
              ]}
              testID={`section-header-${section.title.toLowerCase().replace(/\s+/g, "-")}`}
            >
              <Text
                style={[
                  typography.heading,
                  { color: colors.text, fontWeight: "700" },
                ]}
              >
                {section.type === "unassigned" ? t.bots.noDepartment : section.title}
              </Text>
              {section.subtitle ? (
                <Text
                  style={[
                    typography.caption,
                    { color: colors.textSecondary, marginTop: 2 },
                  ]}
                >
                  {section.subtitle}
                </Text>
              ) : null}
            </View>
          );
        }}
        renderItem={({ item, section }) => {
          if (section.type === "father") {
            return (
              <View>
                <FatherCard
                  bot={item}
                  onPress={() => handleSelectBot(item.id)}
                  testID="father-card"
                />
                {otherBotsCount === 0 ? (
                  <Card
                    style={styles.emptyNoticeCard}
                    testID="no-other-bots-notice"
                  >
                    <Text
                      style={[
                        typography.body,
                        { color: colors.textSecondary, textAlign: "center" },
                      ]}
                    >
                      {t.bots.noOtherBotsNotice}
                    </Text>
                  </Card>
                ) : null}
              </View>
            );
          }

          return (
            <BotRow
              bot={item}
              isHead={item.is_head}
              onPress={() => handleSelectBot(item.id)}
              testID={`bot-row-${item.id}`}
            />
          );
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  listContent: {
    paddingBottom: 40,
  },
  sectionHeader: {
    marginBottom: 4,
  },
  emptyNoticeCard: {
    marginTop: 12,
    padding: 16,
  },
});
