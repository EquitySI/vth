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
} from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { useConnection } from "../../connection/provider";
import { argv } from "../../api/argv";
import type { BotInfo, ChatMessage, ChatSession } from "../../api/types";
import type { StreamHandle } from "../../api/transport";
import { RemoteError } from "../../api/errors";
import { initialTurn, reduce, failTransport, type Turn } from "../chat/reducer";
import { MarkdownMessage } from "../chat/markdown";
import { Button } from "../../components/Button";
import { Loading } from "../../components/Loading";
import { ErrorState } from "../../components/ErrorState";

export function BotChatScreen() {
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { t } = useI18n();
  const { transport } = useConnection();
  const router = useRouter();
  const params = useLocalSearchParams<{ id: string; session?: string }>();
  const id = params.id;
  const initialSession = params.session === "new" ? undefined : params.session;

  const [bot, setBot] = useState<BotInfo | null>(null);
  const [botDeleted, setBotDeleted] = useState(false);
  const [sessionId, setSessionId] = useState<string | null>(initialSession || null);
  const [sessionDetail, setSessionDetail] = useState<ChatSession | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Input & Turn state
  const [inputText, setInputText] = useState("");
  const [turn, setTurn] = useState<Turn>({
    phase: "done",
    callId: null,
    sessionId: initialSession || null,
    text: "",
    message: null,
    error: null,
  });

  const lastSentTextRef = useRef<string>("");
  const streamHandleRef = useRef<StreamHandle | null>(null);
  const scrollViewRef = useRef<React.ElementRef<typeof ScrollView>>(null);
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

  const loadBotAndSession = useCallback(async () => {
    if (!transport || !id) return;
    try {
      // 1. Fetch bot details
      const botRes = await transport.run(argv.botsShow(id));
      if (!mountedRef.current) return;

      if (botRes.ok && botRes.data) {
        setBot(botRes.data as BotInfo);
        setBotDeleted(false);
      } else {
        const errCode = botRes.error?.code;
        if (errCode === "BOT_NOT_FOUND" || errCode === "NOT_FOUND") {
          setBotDeleted(true);
        } else {
          setLoadError(botRes.error?.message || tRef.current.bots.failedToLoadBot(id));
          return;
        }
      }

      // 2. Fetch session history if session is present
      if (sessionId) {
        const sessRes = await transport.run(argv.chatSessionsShow(sessionId));
        if (!mountedRef.current) return;

        if (sessRes.ok && sessRes.data) {
          const data = sessRes.data as { session: ChatSession; messages: ChatMessage[] };
          setSessionDetail(data.session);
          setMessages(data.messages || []);
        } else {
          const msg = sessRes.error?.message || "";
          if (msg.includes("deleted") || sessRes.error?.code === "BOT_NOT_FOUND") {
            setBotDeleted(true);
          } else {
            setLoadError(sessRes.error?.message || tRef.current.chat.failedToLoadSession);
          }
        }
      }
    } catch (err: any) {
      if (!mountedRef.current) return;
      setLoadError(err?.message || tRef.current.bots.failedToLoadChat);
    } finally {
      if (mountedRef.current) {
        setLoading(false);
      }
    }
  }, [transport, id, sessionId]);

  useEffect(() => {
    let mounted = true;
    void Promise.resolve().then(async () => {
      if (!mounted || !transport || !id) return;
      await loadBotAndSession();
    });
    return () => {
      mounted = false;
    };
  }, [transport, id, loadBotAndSession]);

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
    if (!textToSend || !textToSend.trim() || !transport || !id) return;
    if (textToSend.length > 65536) return;
    if (bot && !bot.enabled) return;
    if (botDeleted) return;

    const isStreaming = turn.phase === "sending" || turn.phase === "streaming";
    if (isStreaming) return;

    lastSentTextRef.current = textToSend;
    if (overrideText === undefined) {
      setInputText("");
    }

    const currentSessionId = sessionId;
    const initial = initialTurn(currentSessionId);
    setTurn(initial);

    // Exact argv per Spec 31 Section 9.2:
    // new: ["chat", "send", "--ndjson", "--new", "--bot", id, "--", "new", text]
    // existing: ["chat", "send", "--ndjson", "--", session, text]
    const sendArgv = !currentSessionId
      ? argv.chatSendBotNew(id, textToSend)
      : argv.chatSendExisting(currentSessionId, textToSend);

    let activeSessionId = currentSessionId;

    try {
      const handle = transport.stream(sendArgv, (event) => {
        if (!mountedRef.current) return;

        let newSessionId: string | null = null;
        if (event.event === "start" && typeof event.session === "object" && event.session !== null) {
          const sessId = (event.session as { id?: string }).id;
          if (sessId && !activeSessionId) {
            activeSessionId = sessId;
            newSessionId = sessId;
          }
        } else if (event.event === "result" && event.ok === true) {
          const data = event.data as { session?: { id?: string } } | undefined;
          const sessId = data?.session?.id;
          if (sessId && !activeSessionId) {
            activeSessionId = sessId;
            newSessionId = sessId;
          }
        }

        if (newSessionId) {
          setSessionId(newSessionId);
          router.setParams({ session: newSessionId });
        }

        setTurn((prev) => reduce(prev, event));
      });
      streamHandleRef.current = handle;

      await handle.done;
    } catch (err: any) {
      if (!mountedRef.current) return;
      if (err instanceof RemoteError && err.kind !== "ABORTED") {
        setTurn((prev) => failTransport(prev, err));
      }
    } finally {
      streamHandleRef.current = null;
      if (activeSessionId && mountedRef.current) {
        try {
          const sessRes = await transport.run(argv.chatSessionsShow(activeSessionId));
          if (sessRes.ok && sessRes.data && mountedRef.current) {
            const data = sessRes.data as { session: ChatSession; messages: ChatMessage[] };
            setSessionDetail(data.session);
            setMessages(data.messages || []);
          }
        } catch {
          // Ignore reload error
        }
      }
    }
  };

  const handleStop = async () => {
    if (streamHandleRef.current) {
      await streamHandleRef.current.cancel();
      if (!mountedRef.current) return;
      setTurn((prev) => ({
        ...prev,
        phase: "cancelled",
      }));
    }
  };

  const handleRetry = async () => {
    if (lastSentTextRef.current) {
      await handleSend(lastSentTextRef.current);
    }
  };

  if (loading) {
    return <Loading title={t.common.loading} testID="chat-loading" />;
  }

  if (loadError && !botDeleted) {
    return (
      <ErrorState
        message={loadError}
        onRetry={loadBotAndSession}
        testID="chat-error-state"
      />
    );
  }

  const isSendingOrStreaming = turn.phase === "sending" || turn.phase === "streaming";
  const botName = bot?.name || id;
  const harnessText = bot?.harness?.name
    ? bot.harness.model
      ? `${bot.harness.name} · ${bot.harness.model}`
      : bot.harness.name
    : t.bots.defaultHarness;

  const isInputEmpty = !inputText || !inputText.trim();
  const isInputTooLong = inputText.length > 65536;
  const isSendDisabled = isInputEmpty || isInputTooLong || isSendingOrStreaming;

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
          accessibilityLabel="Back to bots"
          testID="bot-chat-back-button"
          style={[styles.backButton, { minHeight: minTouchTarget, minWidth: minTouchTarget }]}
        >
          <Text style={[typography.body, { color: colors.primary, fontWeight: "600" }]}>
            {t.bots.backToBots}
          </Text>
        </TouchableOpacity>

        <View style={styles.titleContainer}>
          <Text
            numberOfLines={1}
            style={[styles.headerTitle, typography.body, { color: colors.text, fontWeight: "700" }]}
            testID="bot-chat-title"
          >
            {sessionDetail?.title || botName}
          </Text>
          <Text style={[typography.caption, { color: colors.textSecondary }]} testID="bot-chat-harness">
            {harnessText}
          </Text>
        </View>

        <View style={{ width: minTouchTarget }} />
      </View>

      {/* Deleted Bot Notice */}
      {botDeleted ? (
        <View
          style={[
            styles.bannerContainer,
            { backgroundColor: colors.dangerBg, borderColor: colors.danger },
          ]}
          testID="bot-deleted-banner"
        >
          <Text
            style={[
              typography.body,
              { color: colors.danger, fontWeight: "600", textAlign: "center" },
            ]}
          >
            {t.bots.botDeletedOnPc}
          </Text>
        </View>
      ) : null}

      {/* Disabled Bot Notice */}
      {bot && !bot.enabled && !botDeleted ? (
        <View
          style={[
            styles.bannerContainer,
            { backgroundColor: colors.warningBg, borderColor: colors.warning },
          ]}
          testID="bot-disabled-banner"
        >
          <Text
            style={[
              typography.body,
              { color: colors.warning, fontWeight: "600", textAlign: "center" },
            ]}
          >
            {t.bots.botDisabledOnPc}
          </Text>
        </View>
      ) : null}

      {/* Message History & Streaming Area */}
      <ScrollView
        ref={scrollViewRef}
        style={styles.messageScroll}
        contentContainerStyle={[styles.messageScrollContent, { padding: spacing.md }]}
        testID="bot-chat-message-list"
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
                  {isUser ? t.chat.you : botName}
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
        {turn.phase !== "done" && (turn.text || turn.phase !== "sending" || turn.error) ? (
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
                {botName} {turn.phase === "streaming" ? t.chat.typing : ""}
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

              {/* Streaming Notice */}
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

              {/* Error Display Verbatim */}
              {turn.phase === "failed" && turn.error ? (
                <View style={[styles.errorContainer, { marginTop: spacing.sm }]}>
                  <Text
                    style={[
                      styles.errorText,
                      typography.body,
                      { color: colors.danger, fontWeight: "600" },
                    ]}
                    testID="chat-error-message"
                  >
                    {turn.error}
                  </Text>
                  <TouchableOpacity
                    onPress={handleRetry}
                    accessibilityRole="button"
                    accessibilityLabel="Retry sending message"
                    testID="retry-button"
                    style={[
                      styles.retryButton,
                      {
                        backgroundColor: colors.surfaceSubtle,
                        borderColor: colors.border,
                        minHeight: minTouchTarget,
                        marginTop: spacing.sm,
                      },
                    ]}
                  >
                    <Text style={[typography.body, { color: colors.primary, fontWeight: "600" }]}>
                      {t.common.retry}
                    </Text>
                  </TouchableOpacity>
                </View>
              ) : null}
            </View>
          </View>
        ) : null}
      </ScrollView>

      {/* Input / Control Bar (hidden or disabled if bot deleted or disabled) */}
      {!botDeleted && (!bot || bot.enabled) ? (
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
              style={[
                styles.textInput,
                typography.body,
                {
                  backgroundColor: colors.surfaceSubtle,
                  borderColor: colors.border,
                  color: colors.text,
                },
              ]}
              placeholder={t.bots.messageBotPlaceholder(botName)}
              placeholderTextColor={colors.textSecondary}
              value={inputText}
              onChangeText={setInputText}
              multiline
              maxLength={70000}
              editable={!isSendingOrStreaming}
              accessibilityLabel={`Message input for ${botName}`}
              testID="bot-chat-input"
            />

            {isSendingOrStreaming ? (
              <Button
                title={t.common.stop}
                variant="danger"
                onPress={handleStop}
                accessibilityLabel="Stop generating reply"
                testID="stop-button"
                style={{ marginLeft: spacing.sm }}
              />
            ) : (
              <Button
                title={t.common.send}
                onPress={() => handleSend()}
                disabled={isSendDisabled}
                accessibilityLabel="Send message"
                testID="send-button"
                style={{ marginLeft: spacing.sm }}
              />
            )}
          </View>
        </View>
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
  },
  headerTitle: {
    textAlign: "center",
  },
  bannerContainer: {
    padding: 12,
    borderBottomWidth: 1,
  },
  messageScroll: {
    flex: 1,
  },
  messageScrollContent: {
    flexGrow: 1,
  },
  messageBubbleWrapper: {
    flexDirection: "row",
  },
  userBubbleWrapper: {
    justifyContent: "flex-end",
  },
  assistantBubbleWrapper: {
    justifyContent: "flex-start",
  },
  messageBubble: {
    maxWidth: "85%",
    borderRadius: 16,
  },
  roleLabel: {
    textTransform: "uppercase",
    letterSpacing: 0.5,
  },
  usageRow: {
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: "rgba(0,0,0,0.1)",
    paddingTop: 4,
  },
  streamingNoticeRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  streamingNoticeText: {
    fontStyle: "italic",
  },
  errorContainer: {
    paddingTop: 4,
  },
  errorText: {
    fontSize: 14,
  },
  retryButton: {
    borderRadius: 8,
    borderWidth: 1,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: 16,
  },
  inputContainer: {
    borderTopWidth: 1,
  },
  charCounter: {
    textAlign: "right",
    marginBottom: 4,
    marginRight: 4,
  },
  inputRow: {
    flexDirection: "row",
    alignItems: "flex-end",
  },
  textInput: {
    flex: 1,
    borderRadius: 20,
    borderWidth: 1,
    paddingHorizontal: 16,
    paddingVertical: 10,
    maxHeight: 120,
    minHeight: 44,
  },
});
