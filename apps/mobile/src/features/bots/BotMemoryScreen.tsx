import React, { useCallback, useEffect, useState } from "react";
import {
  View,
  Text,
  ScrollView,
  TouchableOpacity,
  StyleSheet,
  RefreshControl,
  ActivityIndicator,
} from "react-native";
import { useLocalSearchParams } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { useConnection } from "../../connection/provider";
import { argv } from "../../api/argv";
import type { MemoryList, MemoryListItem, MemoryFile } from "../../api/types";
import { Loading } from "../../components/Loading";
import { ErrorState } from "../../components/ErrorState";
import { Card } from "../../components/Card";
import { MonoText } from "../../components/MonoText";
import { MarkdownMessage } from "../chat/markdown";

export function BotMemoryScreen() {
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { t } = useI18n();
  const { transport } = useConnection();
  const params = useLocalSearchParams<{ id: string }>();
  const id = params.id;

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [files, setFiles] = useState<MemoryListItem[]>([]);
  const [selectedFile, setSelectedFile] = useState<string | null>(null);
  const [fileContent, setFileContent] = useState<string>("");
  const [loadingContent, setLoadingContent] = useState(false);
  const [contentError, setContentError] = useState<string | null>(null);

  const loadFileContent = useCallback(
    async (filename: string) => {
      if (!transport || !id) return;
      setLoadingContent(true);
      setContentError(null);
      try {
        const res = await transport.run(argv.botsMemoryShow(id, filename));
        if (res.ok && res.data) {
          const fileData = res.data as MemoryFile;
          setFileContent(fileData.text || "");
          setSelectedFile(filename);
        } else {
          setContentError(res.error?.message || `Failed to load ${filename}`);
        }
      } catch (err: any) {
        setContentError(err?.message || `Failed to load ${filename}`);
      } finally {
        setLoadingContent(false);
      }
    },
    [transport, id]
  );

  const loadFiles = useCallback(async () => {
    if (!transport || !id) return;
    try {
      const res = await transport.run(argv.botsMemoryList(id));
      if (!res.ok) {
        setError(res.error?.message || `Failed to load memory for bot '${id}'`);
        return;
      }

      const memoryData = res.data as MemoryList;
      const rawItems = Array.isArray(memoryData?.items) ? memoryData.items : [];

      // Ensure MEMORY.md is first if present
      const memoryMd = rawItems.find((f) => f.file === "MEMORY.md");
      const otherFiles = rawItems.filter((f) => f.file !== "MEMORY.md");
      const sorted = memoryMd ? [memoryMd, ...otherFiles] : otherFiles;

      setFiles(sorted);
      setError(null);

      // Load the initially selected file or default to first file
      const initialTarget = selectedFile || (sorted.length > 0 ? sorted[0].file : null);
      if (initialTarget) {
        await loadFileContent(initialTarget);
      }
    } catch (err: any) {
      setError(err?.message || `Failed to load memory files`);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [transport, id, selectedFile, loadFileContent]);

  useEffect(() => {
    let mounted = true;
    void Promise.resolve().then(async () => {
      if (!mounted || !transport || !id) return;
      await loadFiles();
    });
    return () => {
      mounted = false;
    };
  }, [transport, id, loadFiles]);

  const handleRefresh = async () => {
    setRefreshing(true);
    await loadFiles();
  };

  const handleSelectFile = async (filename: string) => {
    if (filename === selectedFile && fileContent) return;
    setSelectedFile(filename);
    await loadFileContent(filename);
  };

  if (loading) {
    return <Loading title={t.bots.loadingMemory} testID="memory-loading" />;
  }

  if (error) {
    return (
      <ErrorState
        message={error}
        onRetry={loadFiles}
        testID="memory-error-state"
      />
    );
  }

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: colors.background }]}
      contentContainerStyle={[styles.content, { padding: spacing.md }]}
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          onRefresh={handleRefresh}
          tintColor={colors.primary}
          colors={[colors.primary]}
        />
      }
      testID="memory-scroll-view"
    >
      {/* File List Header */}
      <Text
        style={[
          typography.heading,
          { color: colors.text, fontWeight: "700", marginBottom: spacing.sm },
        ]}
      >
        {t.bots.memoryFiles}
      </Text>

      {files.length === 0 ? (
        <Card testID="no-memory-card">
          <Text
            style={[
              typography.body,
              { color: colors.textSecondary, textAlign: "center" },
            ]}
          >
            {t.bots.noMemoryFiles}
          </Text>
        </Card>
      ) : (
        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          style={styles.fileChipsScroll}
          contentContainerStyle={styles.fileChipsContent}
          testID="file-chips-scroll"
        >
          {files.map((fileItem) => {
            const isSelected = fileItem.file === selectedFile;
            return (
              <TouchableOpacity
                key={fileItem.file}
                onPress={() => handleSelectFile(fileItem.file)}
                accessibilityRole="button"
                accessibilityLabel={`Memory file ${fileItem.file}`}
                testID={`memory-file-chip-${fileItem.file}`}
                style={[
                  styles.fileChip,
                  {
                    backgroundColor: isSelected ? colors.primary : colors.surface,
                    borderColor: isSelected ? colors.primary : colors.border,
                    minHeight: minTouchTarget,
                    paddingHorizontal: spacing.md,
                    paddingVertical: spacing.sm,
                  },
                ]}
              >
                <MonoText
                  style={{
                    color: isSelected ? colors.primaryText : colors.text,
                    fontWeight: isSelected ? "700" : "500",
                    fontSize: 13,
                  }}
                >
                  {fileItem.file}
                </MonoText>
                <Text
                  style={[
                    typography.caption,
                    {
                      color: isSelected ? colors.primaryText : colors.textSecondary,
                      fontSize: 11,
                      marginTop: 2,
                    },
                  ]}
                >
                  {fileItem.bytes} B
                </Text>
              </TouchableOpacity>
            );
          })}
        </ScrollView>
      )}

      {/* Selected File Content Viewer (Read-only Markdown) */}
      <View style={[styles.contentSection, { marginTop: spacing.lg }]}>
        <View style={styles.viewerHeader}>
          <Text
            style={[
              typography.heading,
              { color: colors.text, fontWeight: "600" },
            ]}
          >
            {selectedFile || t.bots.contentFallback}
          </Text>
          <Text style={[typography.caption, { color: colors.textSecondary }]}>
            {t.bots.readOnly}
          </Text>
        </View>

        <Card style={styles.contentCard} testID="memory-content-card">
          {loadingContent ? (
            <View style={styles.contentLoading}>
              <ActivityIndicator size="small" color={colors.primary} />
              <Text
                style={[
                  typography.caption,
                  { color: colors.textSecondary, marginTop: spacing.sm },
                ]}
              >
                {t.bots.loadingFile}
              </Text>
            </View>
          ) : contentError ? (
            <Text style={[typography.body, { color: colors.danger }]} testID="content-error">
              {contentError}
            </Text>
          ) : fileContent ? (
            <MarkdownMessage content={fileContent} testID="memory-markdown-viewer" />
          ) : (
            <Text
              style={[
                typography.body,
                { color: colors.textSecondary, fontStyle: "italic" },
              ]}
              testID="empty-content-notice"
            >
              {t.bots.emptyFile}
            </Text>
          )}
        </Card>
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  content: {
    paddingBottom: 40,
  },
  fileChipsScroll: {
    marginVertical: 4,
  },
  fileChipsContent: {
    flexDirection: "row",
    gap: 8,
  },
  fileChip: {
    borderRadius: 8,
    borderWidth: 1,
    justifyContent: "center",
    alignItems: "center",
  },
  contentSection: {
    marginTop: 16,
  },
  viewerHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    marginBottom: 8,
  },
  contentCard: {
    minHeight: 200,
    padding: 16,
  },
  contentLoading: {
    alignItems: "center",
    justifyContent: "center",
    paddingVertical: 32,
  },
});
