import React, { useCallback, useEffect, useState, useRef } from "react";
import {
  View,
  Text,
  TextInput,
  TouchableOpacity,
  FlatList,
  StyleSheet,
  RefreshControl,
  Modal,
} from "react-native";
import { useRouter } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { useConnection } from "../../connection/provider";
import { argv } from "../../api/argv";
import type { ChatSession, SearchHit } from "../../api/types";
import { Button } from "../../components/Button";
import { Card } from "../../components/Card";
import { EmptyState } from "../../components/EmptyState";
import { ErrorState } from "../../components/ErrorState";
import { Loading } from "../../components/Loading";
import { ConfirmDialog } from "../../components/ConfirmDialog";

/** The `items` of a `vt.chat.sessions.list.v1` result (Spec 30 §6.10.9); `null` when the shape is wrong. */
function sessionItems(data: unknown): ChatSession[] | null {
  const items = (data as { items?: unknown } | null)?.items;
  return Array.isArray(items) ? (items as ChatSession[]) : null;
}

export function ChatScreen() {
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { t } = useI18n();
  const { transport } = useConnection();
  const router = useRouter();

  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Search state
  const [searchQuery, setSearchQuery] = useState("");
  const [searching, setSearching] = useState(false);
  const [searchResults, setSearchResults] = useState<SearchHit[]>([]);
  const searchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Rename dialog state
  const [renameTarget, setRenameTarget] = useState<ChatSession | null>(null);
  const [newTitle, setNewTitle] = useState("");
  const [renameLoading, setRenameLoading] = useState(false);

  // Delete dialog state
  const [deleteTarget, setDeleteTarget] = useState<ChatSession | null>(null);
  const tRef = useRef(t);

  useEffect(() => {
    tRef.current = t;
  }, [t]);

  const loadSessions = useCallback(async () => {
    if (!transport) return;
    try {
      const res = await transport.run(argv.chatSessionsList(100));
      const items = res.ok ? sessionItems(res.data) : null;
      if (items) {
        setSessions(items);
        setError(null);
      } else {
        setError(res.error?.message || tRef.current.chat.failedToLoadSessions);
      }
    } catch (err: any) {
      setError(err?.message || tRef.current.chat.failedToLoadSessions);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [transport]);

  useEffect(() => {
    let mounted = true;
    void Promise.resolve().then(async () => {
      if (!mounted || !transport) return;
      try {
        const res = await transport.run(argv.chatSessionsList(100));
        if (mounted) {
          const items = res.ok ? sessionItems(res.data) : null;
          if (items) {
            setSessions(items);
            setError(null);
          } else {
            setError(res.error?.message || tRef.current.chat.failedToLoadSessions);
          }
        }
      } catch (err: any) {
        if (mounted) {
          setError(err?.message || tRef.current.chat.failedToLoadSessions);
        }
      } finally {
        if (mounted) {
          setLoading(false);
        }
      }
    });
    return () => {
      mounted = false;
    };
  }, [transport]);

  const handleRefresh = async () => {
    setRefreshing(true);
    await loadSessions();
  };

  const handleSearchChange = (text: string) => {
    setSearchQuery(text);
    if (text.trim().length < 2) {
      setSearchResults([]);
      setSearching(false);
    }
  };

  // Debounced search
  useEffect(() => {
    let mounted = true;
    if (searchTimerRef.current) {
      clearTimeout(searchTimerRef.current);
    }

    const trimmed = searchQuery.trim();
    if (trimmed.length < 2) {
      return;
    }

    searchTimerRef.current = setTimeout(async () => {
      if (!mounted) return;
      setSearching(true);
      if (!transport) return;
      try {
        const res = await transport.run(argv.chatSearch(trimmed, 50));
        if (mounted) {
          if (res.ok && res.data) {
            const hits = (res.data as { items?: SearchHit[] }).items || (res.data as SearchHit[]);
            setSearchResults(Array.isArray(hits) ? hits : []);
          } else {
            setSearchResults([]);
          }
        }
      } catch {
        if (mounted) {
          setSearchResults([]);
        }
      } finally {
        if (mounted) {
          setSearching(false);
        }
      }
    }, 300);
    searchTimerRef.current?.unref?.();

    return () => {
      mounted = false;
      if (searchTimerRef.current) {
        clearTimeout(searchTimerRef.current);
      }
    };
  }, [searchQuery, transport]);

  const handleOpenSession = (sessionId: string) => {
    router.push({
      pathname: "/(tabs)/chat/[session]",
      params: { session: sessionId },
    });
  };

  const handleNewSession = () => {
    router.push({
      pathname: "/(tabs)/chat/[session]",
      params: { session: "new" },
    });
  };

  const handleOpenRename = (session: ChatSession) => {
    setRenameTarget(session);
    setNewTitle(session.title);
  };

  const handleConfirmRename = async () => {
    if (!transport || !renameTarget) return;
    const trimmed = newTitle.trim();
    if (!trimmed) return;

    setRenameLoading(true);
    try {
      const res = await transport.run(argv.chatSessionsRename(renameTarget.id, trimmed));
      if (res.ok) {
        setRenameTarget(null);
        await loadSessions();
      }
    } catch {
      // Ignore
    } finally {
      setRenameLoading(false);
    }
  };

  const handleOpenDelete = (session: ChatSession) => {
    setDeleteTarget(session);
  };

  const handleConfirmDelete = async () => {
    if (!transport || !deleteTarget) return;
    try {
      const res = await transport.run(argv.chatSessionsDelete(deleteTarget.id));
      if (res.ok) {
        setDeleteTarget(null);
        await loadSessions();
      }
    } catch {
      // Ignore
    }
  };

  if (loading && !refreshing) {
    return <Loading title={t.chat.loadingSessions} testID="chat-loading" />;
  }

  if (error && sessions.length === 0) {
    return <ErrorState message={error} onRetry={loadSessions} testID="chat-error-state" />;
  }

  const isSearchActive = searchQuery.trim().length >= 2;

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      {/* Top Header / Actions Bar */}
      <View style={[styles.headerBar, { borderBottomColor: colors.border, padding: spacing.md }]}>
        <View style={styles.headerTitleRow}>
          <Text style={[styles.headerTitle, typography.heading, { color: colors.text, fontWeight: "700" }]}>
            {t.chat.title}
          </Text>
          <Button
            title={t.chat.newSession}
            onPress={handleNewSession}
            variant="primary"
            accessibilityLabel={t.chat.newSessionA11y}
            testID="new-session-button"
          />
        </View>

        {/* Search Input Box */}
        <View style={[styles.searchContainer, { marginTop: spacing.sm }]}>
          <TextInput
            value={searchQuery}
            onChangeText={handleSearchChange}
            placeholder={t.chat.searchPlaceholder}
            placeholderTextColor={colors.textSecondary}
            accessibilityLabel="Search chat messages"
            testID="chat-search-input"
            style={[
              styles.searchInput,
              typography.body,
              {
                backgroundColor: colors.surfaceSubtle,
                borderColor: colors.border,
                color: colors.text,
                minHeight: minTouchTarget,
                paddingHorizontal: spacing.md,
              },
            ]}
          />
          {searchQuery ? (
            <TouchableOpacity
              onPress={() => setSearchQuery("")}
              accessibilityRole="button"
              accessibilityLabel="Clear search"
              testID="clear-search-button"
              style={[styles.clearButton, { minHeight: minTouchTarget, minWidth: minTouchTarget }]}
            >
              <Text style={[typography.body, { color: colors.textSecondary }]}>✕</Text>
            </TouchableOpacity>
          ) : null}
        </View>
      </View>

      {/* Main Content: Search Results or Sessions List */}
      {isSearchActive ? (
        <View style={styles.listContainer}>
          <Text
            style={[
              styles.sectionHeader,
              typography.caption,
              { color: colors.textSecondary, paddingHorizontal: spacing.md, paddingVertical: spacing.sm },
            ]}
          >
            {searching ? t.chat.searching : t.chat.searchResultsCount(searchResults.length)}
          </Text>
          {searchResults.length === 0 && !searching ? (
            <EmptyState
              title={t.chat.noMessagesFound}
              description={t.chat.noMessagesMatching(searchQuery)}
              testID="search-empty-state"
            />
          ) : (
            <FlatList
              data={searchResults}
              keyExtractor={(item) => item.message_id}
              testID="search-results-list"
              renderItem={({ item }) => (
                <TouchableOpacity
                  onPress={() => handleOpenSession(item.session_id)}
                  accessibilityRole="button"
                  accessibilityLabel={`Search result: ${item.content}`}
                  testID={`search-hit-${item.message_id}`}
                  style={[
                    styles.searchHitCard,
                    {
                      backgroundColor: colors.surface,
                      borderColor: colors.border,
                      marginHorizontal: spacing.md,
                      marginVertical: spacing.xs,
                      padding: spacing.md,
                    },
                  ]}
                >
                  <View style={styles.searchHitHeader}>
                    <Text
                      style={[typography.caption, { color: colors.primary, fontWeight: "600" }]}
                    >
                      {item.session_title}
                    </Text>
                    <Text style={[typography.caption, { color: colors.textSecondary }]}>
                      {item.role.toUpperCase()} • {item.harness}
                    </Text>
                  </View>
                  <Text
                    numberOfLines={2}
                    style={[typography.body, { color: colors.text, marginTop: spacing.xs }]}
                  >
                    {item.content}
                  </Text>
                </TouchableOpacity>
              )}
            />
          )}
        </View>
      ) : (
        <View style={styles.listContainer}>
          {sessions.length === 0 ? (
            <EmptyState
              title={t.chat.noSessions}
              description={t.chat.noSessionsDescription}
              testID="chat-empty-state"
            />
          ) : (
            <FlatList
              data={sessions}
              keyExtractor={(item) => item.id}
              refreshControl={
                <RefreshControl refreshing={refreshing} onRefresh={handleRefresh} />
              }
              testID="chat-sessions-list"
              renderItem={({ item }) => (
                <Card
                  style={{
                    marginHorizontal: spacing.md,
                    marginVertical: spacing.xs,
                    padding: spacing.md,
                  }}
                >
                  <View style={styles.sessionHeaderRow}>
                    <TouchableOpacity
                      onPress={() => handleOpenSession(item.id)}
                      activeOpacity={0.7}
                      accessibilityRole="button"
                      accessibilityLabel={`Session: ${item.title}`}
                      testID={`session-card-${item.id}`}
                      style={{ flex: 1 }}
                    >
                      <Text
                        numberOfLines={1}
                        style={[
                          styles.sessionTitle,
                          typography.body,
                          { color: colors.text, fontWeight: "600" },
                        ]}
                      >
                        {item.title}
                      </Text>
                    </TouchableOpacity>
                    <View style={styles.sessionActionsRow}>
                      <TouchableOpacity
                        onPress={() => handleOpenRename(item)}
                        accessibilityRole="button"
                        accessibilityLabel={`Rename session ${item.title}`}
                        testID={`rename-session-${item.id}`}
                        style={[
                          styles.actionButton,
                          { minHeight: minTouchTarget, minWidth: minTouchTarget, justifyContent: "center", alignItems: "center" },
                        ]}
                      >
                        <Text style={[typography.caption, { color: colors.primary, fontWeight: "600" }]}>
                          {t.common.rename}
                        </Text>
                      </TouchableOpacity>
                      <TouchableOpacity
                        onPress={() => handleOpenDelete(item)}
                        accessibilityRole="button"
                        accessibilityLabel={`Delete session ${item.title}`}
                        testID={`delete-session-${item.id}`}
                        style={[
                          styles.actionButton,
                          { minHeight: minTouchTarget, minWidth: minTouchTarget, justifyContent: "center", alignItems: "center", marginLeft: spacing.xs },
                        ]}
                      >
                        <Text style={[typography.caption, { color: colors.danger, fontWeight: "600" }]}>
                          {t.common.delete}
                        </Text>
                      </TouchableOpacity>
                    </View>
                  </View>

                  <TouchableOpacity
                    onPress={() => handleOpenSession(item.id)}
                    activeOpacity={0.7}
                  >
                    <View style={[styles.sessionSubRow, { marginTop: spacing.xs }]}>
                      <Text style={[typography.caption, { color: colors.textSecondary }]}>
                        {item.harness} • {item.model} • {item.message_count} {item.message_count === 1 ? "msg" : "msgs"}
                      </Text>
                      <Text style={[typography.caption, { color: colors.textSecondary }]}>
                        {new Date(item.updated_at).toLocaleDateString()}
                      </Text>
                    </View>
                  </TouchableOpacity>
                </Card>
              )}
            />
          )}
        </View>
      )}

      {/* Rename Dialog */}
      {renameTarget ? (
        <Modal
          visible={true}
          transparent={true}
          animationType="fade"
          onRequestClose={() => setRenameTarget(null)}
        >
          <View style={styles.modalBackdrop}>
            <View style={[styles.modalContent, { backgroundColor: colors.surface, borderColor: colors.border, padding: spacing.lg }]}>
              <Text style={[typography.heading, { color: colors.text, fontWeight: "600", marginBottom: spacing.md }]}>
                {t.chat.renameSession}
              </Text>
              <TextInput
                value={newTitle}
                onChangeText={setNewTitle}
                placeholder={t.chat.sessionTitlePlaceholder}
                placeholderTextColor={colors.textSecondary}
                accessibilityLabel="New session title"
                testID="rename-session-input"
                style={[
                  styles.renameInput,
                  typography.body,
                  {
                    backgroundColor: colors.surfaceSubtle,
                    borderColor: colors.border,
                    color: colors.text,
                    minHeight: minTouchTarget,
                    paddingHorizontal: spacing.md,
                  },
                ]}
              />
              <View style={[styles.modalActionsRow, { marginTop: spacing.lg }]}>
                <Button
                  title={t.common.cancel}
                  onPress={() => setRenameTarget(null)}
                  variant="secondary"
                  style={{ flex: 1, marginRight: spacing.sm }}
                />
                <Button
                  title={t.common.save}
                  onPress={handleConfirmRename}
                  loading={renameLoading}
                  disabled={!newTitle.trim()}
                  variant="primary"
                  style={{ flex: 1, marginLeft: spacing.sm }}
                  testID="save-rename-button"
                />
              </View>
            </View>
          </View>
        </Modal>
      ) : null}

      {/* Delete Confirmation Dialog */}
      <ConfirmDialog
        visible={deleteTarget !== null}
        title={t.chat.deleteSessionTitle}
        message={t.chat.deleteSessionMessage(deleteTarget?.title || "")}
        confirmText={t.common.delete}
        cancelText={t.common.cancel}
        isDestructive={true}
        onConfirm={handleConfirmDelete}
        onCancel={() => setDeleteTarget(null)}
        testID="delete-session-dialog"
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  headerBar: {
    borderBottomWidth: 1,
  },
  headerTitleRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  headerTitle: {
    fontSize: 24,
  },
  searchContainer: {
    flexDirection: "row",
    alignItems: "center",
    position: "relative",
  },
  searchInput: {
    flex: 1,
    borderWidth: 1,
    borderRadius: 8,
  },
  clearButton: {
    position: "absolute",
    right: 8,
    justifyContent: "center",
    alignItems: "center",
  },
  listContainer: {
    flex: 1,
  },
  sectionHeader: {
    textTransform: "uppercase",
    letterSpacing: 0.5,
  },
  searchHitCard: {
    borderWidth: 1,
    borderRadius: 8,
  },
  searchHitHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  sessionHeaderRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  sessionTitle: {
    marginRight: 8,
  },
  sessionActionsRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
  },
  actionButton: {
    justifyContent: "center",
    alignItems: "center",
    paddingHorizontal: 8,
  },
  sessionSubRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  modalBackdrop: {
    flex: 1,
    backgroundColor: "rgba(0, 0, 0, 0.5)",
    justifyContent: "center",
    alignItems: "center",
    padding: 24,
  },
  modalContent: {
    width: "100%",
    maxWidth: 400,
    borderRadius: 12,
    borderWidth: 1,
  },
  renameInput: {
    borderWidth: 1,
    borderRadius: 8,
  },
  modalActionsRow: {
    flexDirection: "row",
    justifyContent: "space-between",
  },
});
