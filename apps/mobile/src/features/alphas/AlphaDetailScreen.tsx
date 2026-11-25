import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  View,
  Text,
  ScrollView,
  StyleSheet,
  TouchableOpacity,
} from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import * as Clipboard from "expo-clipboard";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { useConnection } from "../../connection/provider";
import { Card } from "../../components/Card";
import { Loading } from "../../components/Loading";
import { ErrorState } from "../../components/ErrorState";
import { Button } from "../../components/Button";
import { MonoText } from "../../components/MonoText";
import { argv } from "../../api/argv";
import type { AlphaShow, AlphaSource } from "../../api/types";

export function AlphaDetailScreen() {
  const { name } = useLocalSearchParams<{ name: string }>();
  const router = useRouter();
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const { transport } = useConnection();

  const [alpha, setAlpha] = useState<AlphaShow | null>(null);
  const [sourceCode, setSourceCode] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<boolean>(false);
  const tRef = useRef(t);

  useEffect(() => {
    tRef.current = t;
  }, [t]);

  const fetchAlphaData = useCallback(async () => {
    if (!transport || !name) return;
    setLoading(true);
    setError(null);
    try {
      const [showRes, sourceRes] = await Promise.all([
        transport.run(argv.alphasShow(name)),
        transport.run(argv.alphasSource(name)),
      ]);

      if (showRes.ok && showRes.data) {
        setAlpha(showRes.data as AlphaShow);
      } else if (showRes.error) {
        setError(showRes.error.message || tRef.current.alphas.alphaNotFoundNamed(name));
        return;
      }

      if (sourceRes.ok && sourceRes.data) {
        const srcObj = sourceRes.data as AlphaSource;
        setSourceCode(srcObj.source || "");
      }
    } catch (err: any) {
      setError(err.message || tRef.current.alphas.failedToLoadAlpha);
    } finally {
      setLoading(false);
    }
  }, [transport, name]);

  useEffect(() => {
    let active = true;
    void Promise.resolve().then(() => {
      if (active) {
        void fetchAlphaData();
      }
    });
    return () => {
      active = false;
    };
  }, [fetchAlphaData]);

  const handleCopySource = async () => {
    if (!sourceCode) return;
    await Clipboard.setStringAsync(sourceCode);
    setCopied(true);
    setTimeout(() => {
      setCopied(false);
    }, 2000);
  };

  const handleViewRuns = () => {
    if (!name) return;
    router.push({
      pathname: "/(tabs)/runs" as any,
      params: { alpha: name },
    });
  };

  if (loading && !alpha) {
    return <Loading title={t.alphas.loadingAlphaDetails} testID="loading-alpha" />;
  }

  if (error || !alpha) {
    return (
      <View
        style={[
          styles.container,
          { backgroundColor: colors.background, padding: spacing.md },
        ]}
      >
        <ErrorState message={error || t.alphas.alphaNotFound} onRetry={fetchAlphaData} />
      </View>
    );
  }

  // The app shows the file name only (the last path component of file), never the full path
  const fileName = (alpha.file || "").split("/").pop() || alpha.file;

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: colors.background }]}
      contentContainerStyle={{ padding: spacing.md }}
      testID="alpha-detail-screen"
    >
      {/* Header Info */}
      <Card style={styles.card}>
        <Text
          style={[
            typography.heading,
            { color: colors.text, fontWeight: "700" },
          ]}
        >
          {alpha.name}
        </Text>
        {alpha.description ? (
          <Text
            style={[
              typography.body,
              { color: colors.textSecondary, marginTop: spacing.xs },
            ]}
          >
            {alpha.description}
          </Text>
        ) : null}

        <View style={[styles.metaRow, { marginTop: spacing.sm }]}>
          <Text
            style={[
              typography.caption,
              { color: colors.textSecondary, fontWeight: "600" },
            ]}
          >
            {t.alphas.fileLabel}
          </Text>
          <Text
            style={[typography.caption, { color: colors.text }]}
            testID="alpha-filename"
          >
            {fileName}
          </Text>
        </View>

        {alpha.source_hash ? (
          <View style={[styles.metaRow, { marginTop: 2 }]}>
            <Text
              style={[
                typography.caption,
                { color: colors.textSecondary, fontWeight: "600" },
              ]}
            >
              {t.alphas.hashLabel}
            </Text>
            <Text style={[typography.caption, { color: colors.textSecondary }]}>
              {alpha.source_hash}
            </Text>
          </View>
        ) : null}

        {/* Action Button: Runs of this alpha */}
        <View style={{ marginTop: spacing.md }}>
          <Button
            title={t.alphas.runsOfThisAlpha}
            onPress={handleViewRuns}
            variant="outline"
            accessibilityLabel={`View runs for alpha ${alpha.name}`}
            testID="btn-runs-of-alpha"
          />
        </View>
      </Card>

      {/* Parameters */}
      {alpha.params && alpha.params.length > 0 && (
        <Card style={styles.card}>
          <Text
            style={[
              typography.body,
              { color: colors.text, fontWeight: "700", marginBottom: spacing.xs },
            ]}
          >
            {t.alphas.parameters}
          </Text>
          {alpha.params.map((p, idx) => (
            <View
              key={idx}
              style={[
                styles.paramRow,
                {
                  borderBottomColor: colors.border,
                  borderBottomWidth: idx < alpha.params.length - 1 ? 1 : 0,
                  paddingVertical: spacing.xs,
                },
              ]}
            >
              <Text
                style={[
                  typography.caption,
                  { color: colors.text, fontWeight: "600" },
                ]}
              >
                {p.name} ({p.type})
              </Text>
              <Text
                style={[
                  typography.caption,
                  { color: colors.textSecondary },
                ]}
              >
                {t.alphas.defaultValue(String(p.default))}
              </Text>
            </View>
          ))}
        </Card>
      )}

      {/* Read-only Source View with Copy button */}
      <Card style={styles.card}>
        <View style={styles.sourceHeader}>
          <Text
            style={[
              typography.body,
              { color: colors.text, fontWeight: "700" },
            ]}
          >
            {t.alphas.sourceCode}
          </Text>
          <TouchableOpacity
            style={[
              styles.copyBtn,
              {
                backgroundColor: copied ? colors.successBg : colors.surfaceSubtle,
                borderColor: copied ? colors.success : colors.border,
              },
            ]}
            onPress={handleCopySource}
            accessibilityRole="button"
            accessibilityLabel={t.alphas.copySourceA11y}
            testID="btn-copy-source"
          >
            <Text
              style={[
                typography.caption,
                {
                  color: copied ? colors.success : colors.text,
                  fontWeight: "600",
                },
              ]}
            >
              {copied ? t.common.copied : t.common.copy}
            </Text>
          </TouchableOpacity>
        </View>

        <ScrollView
          horizontal
          style={[
            styles.sourceScroll,
            { backgroundColor: colors.surfaceSubtle, borderColor: colors.border },
          ]}
        >
          <MonoText style={styles.sourceText} testID="alpha-source-text">
            {sourceCode || t.alphas.noSourceAvailable}
          </MonoText>
        </ScrollView>
      </Card>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  card: {
    padding: 16,
    marginBottom: 12,
  },
  metaRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  paramRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  sourceHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: 8,
  },
  copyBtn: {
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: 6,
    borderWidth: 1,
  },
  sourceScroll: {
    padding: 10,
    borderRadius: 6,
    borderWidth: 1,
    maxHeight: 350,
  },
  sourceText: {
    fontSize: 12,
    lineHeight: 18,
  },
});
