import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  View,
  Text,
  TextInput,
  TouchableOpacity,
  ScrollView,
  StyleSheet,
  KeyboardAvoidingView,
  Platform,
  ActivityIndicator,
  Modal,
} from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { useConnection } from "../../connection/provider";
import { argv } from "../../api/argv";
import type { ChatMessage, ChatSession } from "../../api/types";
import type { CliEvent, StreamHandle } from "../../api/transport";
import { RemoteError } from "../../api/errors";
import {
  idleTurn,
  initialTurn,
  isFinal,
  reconnectTurn,
  reduce,
  failTransport,
  stopTurn,
  type Turn,
} from "./reducer";
import { isRetryable, reattach } from "./reattach";
import { TurnStatus } from "./TurnStatus";
import { MarkdownMessage } from "./markdown";
import { ChatPickers } from "./pickers";
import { HARNESS_KEY } from "./harness";
import { Button } from "../../components/Button";
import { Loading } from "../../components/Loading";
import { ErrorState } from "../../components/ErrorState";

export function SessionScreen() {
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { t } = useI18n();
  const { transport } = useConnection();
  const router = useRouter();
  const params = useLocalSearchParams<{ session: string }>();

  const isInitialNew = params.session === "new" || !params.session;
  const [sessionId, setSessionId] = useState<string | null>(isInitialNew ? null : params.session);
  const [sessionDetail, setSessionDetail] = useState<ChatSession | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(!isInitialNew);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Pickers state for harness/model/reasoning
  // Empty until the pickers choose: the last used ready harness, else the first ready one, else none.
  const [selectedHarness, setSelectedHarness] = useState<string>("");
  const [selectedModel, setSelectedModel] = useState<string>("");
  const [selectedReasoning, setSelectedReasoning] = useState<string | null>(null);

  // Input & Turn state
  const [inputText, setInputText] = useState("");
  const [turn, setTurn] = useState<Turn>(() => idleTurn(sessionId));
  const lastSentTextRef = useRef<string>("");
  const streamHandleRef = useRef<StreamHandle | null>(null);
  // The detached call of the current turn, for a re-attach after a dropped connection (Spec 30 section 11).
  const callIdRef = useRef<string | null>(null);
  const lastSeqRef = useRef(0);
  const stoppedRef = useRef(false);
  const attachCancelRef = useRef<(() => Promise<void>) | null>(null);
  const scrollViewRef = useRef<React.ElementRef<typeof ScrollView>>(null);

  // Rename state
  const [renameModalVisible, setRenameModalVisible] = useState(false);
  const [renameTitle, setRenameTitle] = useState("");
  const [renaming, setRenaming] = useState(false);

  const mountedRef = useRef(true);
  const tRef = useRef(t);
  useEffect(() => {
    tRef.current = t;
  }, [t]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadSession = useCallback(
    async (id: string) => {
      if (!transport || !id) return;
      try {
        const res = await transport.run(argv.chatSessionsShow(id));
        if (!mountedRef.current) return;
        if (res.ok && res.data) {
          const data = res.data as { session: ChatSession; messages: ChatMessage[] };
          setSessionDetail(data.session);
          setMessages(data.messages || []);
          setSelectedHarness(data.session.harness);
          setSelectedModel(data.session.model);
          setSelectedReasoning(data.session.reasoning);
          setLoadError(null);
        } else {
          setLoadError(res.error?.message || tRef.current.chat.failedToLoadSession);
        }
      } catch (err: any) {
        if (!mountedRef.current) return;
        setLoadError(err?.message || tRef.current.chat.failedToLoadSession);
      } finally {
        if (mountedRef.current) {
          setLoading(false);
        }
      }
    },
    [transport]
  );

  useEffect(() => {
    let mounted = true;
    if (sessionId) {
      void Promise.resolve().then(() => {
        if (mounted) {
          loadSession(sessionId);
        }
      });
    }
    return () => {
      mounted = false;
    };
  }, [sessionId, loadSession]);

  const scrollToBottom = () => {
    setTimeout(() => {
      scrollViewRef.current?.scrollToEnd({ animated: true });
    }, 100);
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages, turn.text, turn.phase]);

  const handleSend = async (overrideText?: string) => {
    // IMPORTANT: User text is sent UNCHANGED (no .trim(), no templating)
    const textToSend = overrideText !== undefined ? overrideText : inputText;
    if (!textToSend || !textToSend.trim() || !transport) return;
    if (textToSend.length > 65536) return;

    const isStreaming = turn.phase === "sending" || turn.phase === "streaming";
    if (isStreaming) return;

    lastSentTextRef.current = textToSend;
    if (overrideText === undefined) {
      setInputText("");
    }

    const currentSessionId = sessionId;
    if (!currentSessionId && !selectedHarness) return;
    if (selectedHarness) {
      void AsyncStorage.setItem(HARNESS_KEY, selectedHarness).catch(() => undefined);
    }
    const initial = initialTurn(currentSessionId);
    setTurn(initial);

    const sendArgv = !currentSessionId
      ? argv.chatSendNew(textToSend, {
          harness: selectedHarness || undefined,
          model: selectedModel || undefined,
          reasoning: selectedReasoning || undefined,
        })
      : argv.chatSendExisting(currentSessionId, textToSend, {
          harness: selectedHarness || undefined,
          model: selectedModel || undefined,
          reasoning: selectedReasoning || undefined,
        });

    let activeSessionId = currentSessionId;
    callIdRef.current = null;
    lastSeqRef.current = 0;
    stoppedRef.current = false;
    attachCancelRef.current = null;

    const onEvent = (event: CliEvent) => {
      if (!mountedRef.current) return;
      if (event.event === "start" && typeof event.call_id === "string") {
        callIdRef.current = event.call_id;
      }
      if (typeof event.seq === "number" && event.seq > lastSeqRef.current) {
        lastSeqRef.current = event.seq;
      }
      let newSessionId: string | null = null;
      setTurn((prev) => {
        const next = reduce(prev, event);
        if (next.sessionId && !activeSessionId) {
          activeSessionId = next.sessionId;
          newSessionId = next.sessionId;
        }
        return next;
      });
      if (newSessionId) {
        setSessionId(newSessionId);
        router.setParams({ session: newSessionId });
      }
    };

    try {
      const handle = transport.stream(sendArgv, onEvent);
      streamHandleRef.current = handle;

      await handle.done;
    } catch (err: any) {
      if (!mountedRef.current) return;
      // A detached call (its events carry `seq`) keeps running on the PC: re-attach to it.
      const callId = callIdRef.current;
      const detached = lastSeqRef.current > 0;
      if (callId !== null && detached && isRetryable(err) && !stoppedRef.current) {
        setTurn((prev) => reconnectTurn(prev));
        try {
          await reattach(transport, callId, onEvent, {
            lastSeq: () => lastSeqRef.current,
            active: () => mountedRef.current && !stoppedRef.current,
            onAttempt: (cancel) => {
              attachCancelRef.current = cancel;
            },
          });
        } catch (attachErr: any) {
          if (mountedRef.current && attachErr instanceof RemoteError && attachErr.kind !== "ABORTED") {
            setTurn((prev) => failTransport(prev, attachErr));
          }
        }
      } else if (err instanceof RemoteError && err.kind !== "ABORTED") {
        setTurn((prev) => failTransport(prev, err));
      }
    } finally {
      streamHandleRef.current = null;
      // Reload the session after every final event (Spec 30 §6.10.9)
      if (activeSessionId && mountedRef.current) {
        await loadSession(activeSessionId);
      }
    }
  };

  const handleStop = async () => {
    stoppedRef.current = true;
    if (attachCancelRef.current) {
      await attachCancelRef.current();
    }
    if (streamHandleRef.current) {
      await streamHandleRef.current.cancel();
      if (!mountedRef.current) return;
      setTurn((prev) => stopTurn(prev));
    }
  };

  const handleRetry = async () => {
    if (lastSentTextRef.current) {
      await handleSend(lastSentTextRef.current);
    }
  };

  const handleRenameConfirm = async () => {
    if (!transport || !sessionId) return;
    const trimmed = renameTitle.trim();
    if (!trimmed) return;

    setRenaming(true);
    try {
      const res = await transport.run(argv.chatSessionsRename(sessionId, trimmed));
      if (res.ok) {
        setRenameModalVisible(false);
        await loadSession(sessionId);
      }
    } catch {
      // Ignore
    } finally {
      setRenaming(false);
    }
  };

  if (loading) {
    return <Loading title={t.chat.loadingSession} testID="session-loading" />;
  }

  if (loadError) {
    return (
      <ErrorState
        message={loadError}
        onRetry={() => sessionId && loadSession(sessionId)}
        testID="session-error-state"
      />
    );
  }

  const isSendingOrStreaming = turn.phase === "sending" || turn.phase === "streaming";
  const titleText = sessionDetail?.title || t.chat.newSession;
  const isInputEmpty = !inputText || !inputText.trim();
  const isInputTooLong = inputText.length > 65536;
  const noHarness = !sessionId && !selectedHarness;
  const isSendDisabled = isInputEmpty || isInputTooLong || isSendingOrStreaming || noHarness;

  return (
    <KeyboardAvoidingView
      behavior={Platform.OS === "ios" ? "padding" : undefined}
      style={[styles.container, { backgroundColor: colors.background }]}
    >
      {/* Header Bar */}
      <View
        style={[
          styles.headerBar,
          {
            backgroundColor: colors.surface,
            borderBottomColor: colors.border,
            paddingHorizontal: spacing.md,
            paddingVertical: spacing.sm,
          },
        ]}
      >
        <TouchableOpacity
          onPress={() => router.back()}
          accessibilityRole="button"
          accessibilityLabel="Back to sessions"
          testID="session-back-button"
          style={[styles.backButton, { minHeight: minTouchTarget, minWidth: minTouchTarget }]}
        >
          <Text style={[typography.body, { color: colors.primary, fontWeight: "600" }]}>
            {t.chat.backToChat}
          </Text>
        </TouchableOpacity>

        <View style={styles.titleContainer}>
          <Text
            numberOfLines={1}
            style={[styles.headerTitle, typography.body, { color: colors.text, fontWeight: "700" }]}
          >
            {titleText}
          </Text>
          {sessionDetail ? (
            <Text style={[typography.caption, { color: colors.textSecondary }]}>
              {sessionDetail.harness} • {sessionDetail.model}
            </Text>
          ) : null}
        </View>

        {sessionId ? (
          <TouchableOpacity
            onPress={() => {
              setRenameTitle(sessionDetail?.title || "");
              setRenameModalVisible(true);
            }}
            accessibilityRole="button"
            accessibilityLabel="Rename session"
            testID="session-rename-button"
            style={[styles.renameButton, { minHeight: minTouchTarget }]}
          >
            <Text style={[typography.caption, { color: colors.primary, fontWeight: "600" }]}>
              {t.common.rename}
            </Text>
          </TouchableOpacity>
        ) : (
          <View style={{ width: minTouchTarget }} />
        )}
      </View>

      {/* Pickers for new session or at top */}
      {!sessionId ? (
        <ChatPickers
          selectedHarness={selectedHarness}
          selectedModel={selectedModel}
          selectedReasoning={selectedReasoning}
          onHarnessChange={setSelectedHarness}
          onModelChange={setSelectedModel}
          onReasoningChange={setSelectedReasoning}
          disabled={isSendingOrStreaming}
        />
      ) : null}

      {/* Message History & Streaming Area */}
      <ScrollView
        ref={scrollViewRef}
        style={styles.messageScroll}
        contentContainerStyle={[styles.messageScrollContent, { padding: spacing.md }]}
        testID="session-message-list"
      >
        {messages.map((msg) => {
          const isUser = msg.role === "user";
          return (
            <View
              key={msg.id}
              style={[
                styles.messageBubbleWrapper,
                isUser ? styles.userBubbleWrapper : styles.assistantBubbleWrapper,
                { marginBottom: spacing.md },
              ]}
              testID={`chat-message-${msg.id}`}
            >
              <View
                style={[
                  styles.messageBubble,
                  {
                    backgroundColor: isUser ? colors.primary : colors.surface,
                    borderColor: colors.border,
                    borderWidth: isUser ? 0 : 1,
                    padding: spacing.md,
                  },
                ]}
              >
                <Text
                  style={[
                    styles.roleLabel,
                    typography.caption,
                    {
                      color: isUser ? colors.primaryText : colors.textSecondary,
                      marginBottom: spacing.xs,
                      fontWeight: "600",
                    },
                  ]}
                >
                  {isUser ? t.chat.you : selectedHarness}
                </Text>
                {isUser ? (
                  <Text style={[typography.body, { color: colors.primaryText }]}>
                    {msg.content}
                  </Text>
                ) : (
                  <MarkdownMessage content={msg.content} role={msg.role} />
                )}
                {msg.usage && !isUser ? (
                  <View style={[styles.usageRow, { marginTop: spacing.xs }]}>
                    <Text style={[typography.caption, { color: colors.textSecondary, fontSize: 10 }]}>
                      Tokens: {String(msg.usage.input_tokens ?? 0)} in / {String(msg.usage.output_tokens ?? 0)} out
                      {msg.usage.total_cost_usd !== undefined
                        ? ` • $${Number(msg.usage.total_cost_usd).toFixed(4)}`
                        : ""}
                    </Text>
                  </View>
                ) : null}
              </View>
            </View>
          );
        })}

        {/* Streaming Turn Display */}
        {turn.startedAt !== null && turn.phase !== "done" && (turn.text || !isFinal(turn)) ? (
          <View
            style={[
              styles.messageBubbleWrapper,
              styles.assistantBubbleWrapper,
              { marginBottom: spacing.md },
            ]}
            testID="streaming-turn-container"
          >
            <View
              style={[
                styles.messageBubble,
                {
                  backgroundColor: colors.surface,
                  borderColor:
                    turn.phase === "failed"
                      ? colors.danger
                      : turn.phase === "cancelled"
                      ? colors.border
                      : colors.primary,
                  borderWidth: 1,
                  padding: spacing.md,
                },
              ]}
            >
              <Text
                style={[
                  styles.roleLabel,
                  typography.caption,
                  { color: colors.textSecondary, marginBottom: spacing.xs, fontWeight: "600" },
                ]}
              >
                {selectedHarness} {turn.phase === "streaming" ? t.chat.typing : ""}
              </Text>

              {turn.text ? (
                <View>
                  <MarkdownMessage content={turn.text} />
                  {turn.phase === "cancelled" ? (
                    <Text
                      style={[
                        typography.caption,
                        { color: colors.textSecondary, fontStyle: "italic", marginTop: spacing.xs },
                      ]}
                      testID="turn-stopped-label"
                    >
                      {t.chat.stopped}
                    </Text>
                  ) : null}
                </View>
              ) : null}

              {/* Streaming Progress & Notice */}
              {turn.reconnecting && !isFinal(turn) ? (
                <Text
                  style={[typography.caption, { color: colors.textSecondary, marginTop: spacing.sm }]}
                  testID="turn-reconnecting"
                >
                  {t.chat.reconnecting}
                </Text>
              ) : null}
              {turn.phase === "streaming" || turn.phase === "sending" ? (
                <View style={[styles.streamingNoticeRow, { marginTop: spacing.sm }]}>
                  <ActivityIndicator size="small" color={colors.primary} />
                  <Text
                    style={[
                      styles.streamingNoticeText,
                      typography.caption,
                      { color: colors.textSecondary, marginLeft: spacing.xs },
                    ]}
                  >
                    {t.chat.keepAppOpen}
                  </Text>
                </View>
              ) : null}
            </View>
          </View>
        ) : null}
        <TurnStatus turn={turn} onRetry={handleRetry} />
      </ScrollView>

      {/* Input / Control Bar */}
      <View
        style={[
          styles.inputContainer,
          {
            backgroundColor: colors.surface,
            borderTopColor: colors.border,
            padding: spacing.sm,
          },
        ]}
      >
        {/* Character count notice past 60 000 chars */}
        {inputText.length > 60000 ? (
          <Text
            style={[
              styles.charCounter,
              typography.caption,
              { color: isInputTooLong ? colors.danger : colors.textSecondary },
            ]}
            testID="char-counter"
          >
            {inputText.length} / 65536
          </Text>
        ) : null}

        <View style={styles.inputRow}>
          <TextInput
            value={inputText}
            onChangeText={setInputText}
            placeholder={t.chat.typeMessagePlaceholder}
            placeholderTextColor={colors.textSecondary}
            multiline={true}
            editable={!isSendingOrStreaming}
            accessibilityLabel="Chat message input"
            testID="chat-input"
            style={[
              styles.textInput,
              typography.body,
              {
                backgroundColor: colors.surfaceSubtle,
                borderColor: colors.border,
                color: colors.text,
              },
            ]}
          />

          {isSendingOrStreaming ? (
            <Button
              title={t.common.stop}
              onPress={handleStop}
              variant="danger"
              accessibilityLabel="Stop reply"
              testID="stop-reply-button"
              style={{ marginLeft: spacing.sm }}
            />
          ) : (
            <Button
              title={t.common.send}
              onPress={() => handleSend()}
              disabled={isSendDisabled}
              variant="primary"
              accessibilityLabel="Send message"
              testID="send-message-button"
              style={{ marginLeft: spacing.sm }}
            />
          )}
        </View>
      </View>

      {/* Rename Dialog */}
      {renameModalVisible ? (
        <Modal
          visible={true}
          transparent={true}
          animationType="fade"
          onRequestClose={() => setRenameModalVisible(false)}
        >
          <View style={styles.modalBackdrop}>
            <View
              style={[
                styles.modalContent,
                { backgroundColor: colors.surface, borderColor: colors.border, padding: spacing.lg },
              ]}
            >
              <Text
                style={[
                  typography.heading,
                  { color: colors.text, fontWeight: "600", marginBottom: spacing.md },
                ]}
              >
                {t.chat.renameSession}
              </Text>
              <TextInput
                value={renameTitle}
                onChangeText={setRenameTitle}
                placeholder={t.chat.sessionTitlePlaceholder}
                placeholderTextColor={colors.textSecondary}
                accessibilityLabel="New session title"
                testID="session-rename-input"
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
                  onPress={() => setRenameModalVisible(false)}
                  variant="secondary"
                  style={{ flex: 1, marginRight: spacing.sm }}
                />
                <Button
                  title={t.common.save}
                  onPress={handleRenameConfirm}
                  loading={renaming}
                  disabled={!renameTitle.trim()}
                  variant="primary"
                  style={{ flex: 1, marginLeft: spacing.sm }}
                  testID="session-save-rename-button"
                />
              </View>
            </View>
          </View>
        </Modal>
      ) : null}
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  headerBar: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    borderBottomWidth: 1,
  },
  backButton: {
    justifyContent: "center",
  },
  titleContainer: {
    flex: 1,
    alignItems: "center",
    paddingHorizontal: 8,
  },
  headerTitle: {
    fontSize: 16,
  },
  renameButton: {
    justifyContent: "center",
    paddingHorizontal: 8,
  },
  messageScroll: {
    flex: 1,
  },
  messageScrollContent: {
    flexGrow: 1,
    justifyContent: "flex-end",
  },
  messageBubbleWrapper: {
    width: "100%",
  },
  userBubbleWrapper: {
    alignItems: "flex-end",
  },
  assistantBubbleWrapper: {
    alignItems: "flex-start",
  },
  messageBubble: {
    maxWidth: "85%",
    borderRadius: 12,
  },
  roleLabel: {
    fontSize: 11,
    textTransform: "uppercase",
    letterSpacing: 0.5,
  },
  usageRow: {
    alignSelf: "flex-end",
  },
  streamingNoticeRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  streamingNoticeText: {
    fontSize: 12,
  },
  inputContainer: {
    borderTopWidth: 1,
  },
  charCounter: {
    textAlign: "right",
    marginBottom: 4,
    marginRight: 8,
  },
  inputRow: {
    flexDirection: "row",
    alignItems: "flex-end",
  },
  textInput: {
    flex: 1,
    borderWidth: 1,
    borderRadius: 8,
    paddingHorizontal: 12,
    paddingVertical: 8,
    maxHeight: 120,
    minHeight: 40,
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
