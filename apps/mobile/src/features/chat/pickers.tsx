import React, { useEffect, useState, useCallback } from "react";
import {
  View,
  Text,
  TextInput,
  TouchableOpacity,
  StyleSheet,
  ActivityIndicator,
  Modal,
  ScrollView,
} from "react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { useConnection } from "../../connection/provider";
import { argv } from "../../api/argv";
import type { HarnessInfo, ModelInfo, ModelsResult, ReasoningResult } from "../../api/types";
import { Badge } from "../../components/Badge";
import { HARNESS_KEY, harnessItems, isReady, pickHarness } from "./harness";

export interface ChatPickersProps {
  selectedHarness: string;
  selectedModel: string;
  selectedReasoning: string | null;
  onHarnessChange: (harness: string) => void;
  onModelChange: (model: string) => void;
  onReasoningChange: (reasoning: string | null) => void;
  disabled?: boolean;
}

export function ChatPickers({
  selectedHarness,
  selectedModel,
  selectedReasoning,
  onHarnessChange,
  onModelChange,
  onReasoningChange,
  disabled = false,
}: ChatPickersProps) {
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { t } = useI18n();
  const { transport } = useConnection();

  const [harnesses, setHarnesses] = useState<HarnessInfo[]>([]);
  const [loadingHarnesses, setLoadingHarnesses] = useState(false);
  const [harnessesLoaded, setHarnessesLoaded] = useState(false);
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [modelsSource, setModelsSource] = useState<string>("");
  const [modelsNote, setModelsNote] = useState<string | null>(null);
  const [loadingModels, setLoadingModels] = useState(false);
  const [refreshingModels, setRefreshingModels] = useState(false);
  const [reasoningLevels, setReasoningLevels] = useState<string[]>([]);

  // Custom model state
  const [isCustomModel, setIsCustomModel] = useState(false);
  const [customModelText, setCustomModelText] = useState("");
  const [customModelError, setCustomModelError] = useState<string | null>(null);

  // Modals for selection
  const [harnessModalVisible, setHarnessModalVisible] = useState(false);
  const [modelModalVisible, setModelModalVisible] = useState(false);
  const [reasoningModalVisible, setReasoningModalVisible] = useState(false);

  // Load harnesses
  const loadHarnesses = useCallback(async () => {
    if (!transport) return;
    setLoadingHarnesses(true);
    try {
      const res = await transport.run(argv.chatHarnessesList());
      if (res.ok) {
        // Every harness is listed; one that is not ready is shown disabled with its reason.
        const items = harnessItems(res.data);
        setHarnesses(items);
        if (!selectedHarness) {
          const choice = pickHarness(items, await AsyncStorage.getItem(HARNESS_KEY));
          if (choice) {
            onHarnessChange(choice);
          }
        }
      }
    } catch {
      // Ignore load error
    } finally {
      setLoadingHarnesses(false);
      setHarnessesLoaded(true);
    }
  }, [transport, selectedHarness, onHarnessChange]);

  // Load models for harness
  const loadModels = useCallback(
    async (harness: string, refresh = false) => {
      if (!transport || !harness) return;
      if (refresh) setRefreshingModels(true);
      else setLoadingModels(true);

      try {
        const res = await transport.run(argv.chatModels(harness, refresh));
        if (res.ok && res.data) {
          const result = res.data as ModelsResult;
          const items = result.items || [];
          setModels(items);
          setModelsSource(result.source || "");
          setModelsNote(result.note || null);

          // Select model if none selected or not in items
          const savedModel = await AsyncStorage.getItem(`vt.chat.model.${harness}`);
          if (savedModel && (items.some((m) => m.id === savedModel) || savedModel.length > 0)) {
            const inList = items.some((m) => m.id === savedModel);
            if (!inList) {
              setIsCustomModel(true);
              setCustomModelText(savedModel);
            }
            onModelChange(savedModel);
          } else {
            const def = items.find((m) => m.is_default) || items[0];
            if (def) {
              onModelChange(def.id);
            }
          }
        }
      } catch {
        // Ignore load error
      } finally {
        setLoadingModels(false);
        setRefreshingModels(false);
      }
    },
    [transport, onModelChange]
  );

  // Load reasoning levels
  const loadReasoning = useCallback(
    async (harness: string, model: string) => {
      if (!transport || !harness) return;
      try {
        const res = await transport.run(argv.chatReasoning(harness, model || undefined));
        if (res.ok && res.data) {
          const result = res.data as ReasoningResult;
          setReasoningLevels(result.items || []);
        } else {
          setReasoningLevels([]);
        }
      } catch {
        setReasoningLevels([]);
      }
    },
    [transport]
  );

  useEffect(() => {
    let mounted = true;
    void Promise.resolve().then(() => {
      if (mounted) {
        loadHarnesses();
      }
    });
    return () => {
      mounted = false;
    };
  }, [loadHarnesses]);

  useEffect(() => {
    let mounted = true;
    if (selectedHarness) {
      void Promise.resolve().then(() => {
        if (mounted) {
          loadModels(selectedHarness);
        }
      });
    }
    return () => {
      mounted = false;
    };
  }, [selectedHarness, loadModels]);

  useEffect(() => {
    let mounted = true;
    if (selectedHarness && selectedModel) {
      void Promise.resolve().then(() => {
        if (mounted) {
          loadReasoning(selectedHarness, selectedModel);
        }
      });
    }
    return () => {
      mounted = false;
    };
  }, [selectedHarness, selectedModel, loadReasoning]);

  const handleSelectHarness = async (harnessName: string) => {
    onHarnessChange(harnessName);
    setHarnessModalVisible(false);
    await AsyncStorage.setItem(HARNESS_KEY, harnessName);
  };

  const handleSelectModel = async (modelId: string) => {
    setIsCustomModel(false);
    setCustomModelError(null);
    onModelChange(modelId);
    setModelModalVisible(false);
    if (selectedHarness) {
      await AsyncStorage.setItem(`vt.chat.model.${selectedHarness}`, modelId);
    }
  };

  const handleCustomModelSubmit = async () => {
    const trimmed = customModelText.trim();
    if (!trimmed) {
      setCustomModelError(t.chat.customModelEmpty);
      return;
    }
    if (trimmed.startsWith("-")) {
      setCustomModelError(t.chat.customModelDash);
      return;
    }
    if (trimmed.length > 200) {
      setCustomModelError(t.chat.customModelTooLong);
      return;
    }
    setCustomModelError(null);
    setIsCustomModel(true);
    onModelChange(trimmed);
    setModelModalVisible(false);
    if (selectedHarness) {
      await AsyncStorage.setItem(`vt.chat.model.${selectedHarness}`, trimmed);
    }
  };

  const handleSelectReasoning = (level: string | null) => {
    onReasoningChange(level);
    setReasoningModalVisible(false);
  };

  const statusLabel = (h: HarnessInfo) => {
    if (isReady(h)) return t.chat.ready;
    if (h.status === "not_detected" || !h.detected) return t.chat.statusNotDetected;
    if (h.status === "planned") return t.chat.statusPlanned;
    return t.chat.statusDisabled;
  };
  const noneReady = harnessesLoaded && !harnesses.some(isReady);

  const selectedModelObj = models.find((m) => m.id === selectedModel);
  const displayModelName = isCustomModel
    ? `${selectedModel} ${t.chat.customSuffix}`
    : selectedModelObj?.name || selectedModel || t.chat.selectModel;

  return (
    <View style={[styles.container, { backgroundColor: colors.surface, borderColor: colors.border }]}>
      {/* Pickers Header Row */}
      <View style={styles.pickersRow}>
        {/* Harness Picker Button */}
        <TouchableOpacity
          onPress={() => setHarnessModalVisible(true)}
          disabled={disabled || loadingHarnesses || harnesses.length === 0}
          accessibilityRole="button"
          accessibilityLabel={`Harness: ${selectedHarness || "None"}`}
          testID="harness-picker-button"
          style={[
            styles.pickerButton,
            {
              borderColor: colors.border,
              backgroundColor: colors.surfaceSubtle,
              minHeight: minTouchTarget,
              paddingHorizontal: spacing.sm,
            },
          ]}
        >
          <Text style={[styles.pickerLabel, typography.caption, { color: colors.textSecondary }]}>
            {t.chat.harness}
          </Text>
          <Text style={[styles.pickerValue, typography.body, { color: colors.text, fontWeight: "600" }]}>
            {loadingHarnesses ? t.common.loading : selectedHarness || t.chat.select}
          </Text>
        </TouchableOpacity>

        {/* Model Picker Button */}
        <TouchableOpacity
          onPress={() => setModelModalVisible(true)}
          disabled={disabled || loadingModels}
          accessibilityRole="button"
          accessibilityLabel={`Model: ${displayModelName}`}
          testID="model-picker-button"
          style={[
            styles.pickerButton,
            {
              borderColor: colors.border,
              backgroundColor: colors.surfaceSubtle,
              minHeight: minTouchTarget,
              paddingHorizontal: spacing.sm,
              flex: 1.5,
            },
          ]}
        >
          <View style={styles.modelHeaderInButton}>
            <Text style={[styles.pickerLabel, typography.caption, { color: colors.textSecondary }]}>
              {t.chat.model}
            </Text>
            {modelsSource ? (
              <Badge
                label={modelsSource}
                color={modelsSource === "live" ? "green" : "neutral"}
                testID="models-source-badge"
              />
            ) : null}
          </View>
          <Text
            numberOfLines={1}
            style={[styles.pickerValue, typography.body, { color: colors.text, fontWeight: "600" }]}
          >
            {loadingModels ? t.common.loading : displayModelName}
          </Text>
        </TouchableOpacity>

        {/* Reasoning Picker Button (HIDDEN when reasoningLevels is empty) */}
        {reasoningLevels.length > 0 ? (
          <TouchableOpacity
            onPress={() => setReasoningModalVisible(true)}
            disabled={disabled}
            accessibilityRole="button"
            accessibilityLabel={`Reasoning: ${selectedReasoning || "Not set"}`}
            testID="reasoning-picker-button"
            style={[
              styles.pickerButton,
              {
                borderColor: colors.border,
                backgroundColor: colors.surfaceSubtle,
                minHeight: minTouchTarget,
                paddingHorizontal: spacing.sm,
              },
            ]}
          >
            <Text style={[styles.pickerLabel, typography.caption, { color: colors.textSecondary }]}>
              {t.chat.reasoning}
            </Text>
            <Text style={[styles.pickerValue, typography.body, { color: colors.text, fontWeight: "600" }]}>
              {selectedReasoning || t.chat.notSet}
            </Text>
          </TouchableOpacity>
        ) : null}
      </View>

      {noneReady ? (
        <Text style={[typography.caption, { color: colors.danger, marginTop: spacing.xs }]} testID="no-ready-harness">
          {t.chat.noReadyHarness}
        </Text>
      ) : null}

      {/* Model note if present */}
      {modelsNote ? (
        <Text
          style={[
            styles.modelsNoteText,
            typography.caption,
            { color: colors.textSecondary, marginTop: spacing.xs },
          ]}
        >
          {modelsNote}
        </Text>
      ) : null}

      {/* Harness Selection Modal */}
      <Modal
        visible={harnessModalVisible}
        transparent={true}
        animationType="fade"
        onRequestClose={() => setHarnessModalVisible(false)}
      >
        <View style={styles.modalBackdrop}>
          <View style={[styles.modalContent, { backgroundColor: colors.surface, borderColor: colors.border }]}>
            <Text style={[styles.modalTitle, typography.heading, { color: colors.text }]}>
              {t.chat.selectHarness}
            </Text>
            <ScrollView style={styles.modalScroll}>
              {harnesses.map((h) => {
                const ready = isReady(h);
                const failed = h.last_turn && !h.last_turn.ok ? h.last_turn : null;
                return (
                  <TouchableOpacity
                    key={h.name}
                    onPress={() => handleSelectHarness(h.name)}
                    disabled={!ready}
                    accessibilityRole="button"
                    accessibilityState={{ disabled: !ready }}
                    accessibilityLabel={`Select harness ${h.display_name}`}
                    testID={`harness-option-${h.name}`}
                    style={[
                      styles.modalOption,
                      {
                        borderColor: colors.border,
                        backgroundColor: selectedHarness === h.name ? colors.surfaceSubtle : "transparent",
                        minHeight: minTouchTarget,
                        opacity: ready ? 1 : 0.6,
                      },
                    ]}
                  >
                    <View style={{ flex: 1 }}>
                      <Text style={[styles.modalOptionText, typography.body, { color: colors.text, fontWeight: "600" }]}>
                        {h.display_name} ({h.name})
                      </Text>
                      {!ready ? (
                        <View testID={`harness-setup-${h.name}`}>
                          <Text style={[typography.caption, { color: colors.textSecondary }]}>{t.chat.setUpOnPc}</Text>
                          <Text style={[typography.caption, { color: colors.textSecondary }]}>
                            {h.login_hint ? t.chat.signInWith(h.login_hint) : t.chat.noLoginHint}
                          </Text>
                        </View>
                      ) : null}
                      {failed ? (
                        <Text style={[typography.caption, { color: colors.danger }]} testID={`harness-failed-${h.name}`}>
                          {t.chat.lastFailed(failed.message ?? failed.code ?? "")}
                        </Text>
                      ) : null}
                    </View>
                    <Badge label={statusLabel(h)} color={ready ? "green" : "amber"} />
                  </TouchableOpacity>
                );
              })}
            </ScrollView>
            <TouchableOpacity
              onPress={() => setHarnessModalVisible(false)}
              style={[styles.closeButton, { borderColor: colors.border, minHeight: minTouchTarget }]}
            >
              <Text style={[typography.body, { color: colors.primary, textAlign: "center" }]}>{t.common.close}</Text>
            </TouchableOpacity>
          </View>
        </View>
      </Modal>

      {/* Model Selection Modal */}
      <Modal
        visible={modelModalVisible}
        transparent={true}
        animationType="fade"
        onRequestClose={() => setModelModalVisible(false)}
      >
        <View style={styles.modalBackdrop}>
          <View style={[styles.modalContent, { backgroundColor: colors.surface, borderColor: colors.border }]}>
            <View style={styles.modalHeaderRow}>
              <Text style={[styles.modalTitle, typography.heading, { color: colors.text }]}>
                {t.chat.selectModel}
              </Text>
              <TouchableOpacity
                onPress={() => loadModels(selectedHarness, true)}
                disabled={refreshingModels}
                accessibilityRole="button"
                accessibilityLabel="Refresh models"
                testID="refresh-models-button"
                style={[styles.refreshButton, { minHeight: minTouchTarget, minWidth: minTouchTarget }]}
              >
                {refreshingModels ? (
                  <ActivityIndicator size="small" color={colors.primary} />
                ) : (
                  <Text style={[typography.caption, { color: colors.primary, fontWeight: "600" }]}>
                    {t.common.refresh}
                  </Text>
                )}
              </TouchableOpacity>
            </View>

            {modelsNote ? (
              <Text style={[typography.caption, { color: colors.textSecondary, marginBottom: spacing.sm }]}>
                {modelsNote}
              </Text>
            ) : null}

            <ScrollView style={styles.modalScroll}>
              {models.map((m) => (
                <TouchableOpacity
                  key={m.id}
                  onPress={() => handleSelectModel(m.id)}
                  accessibilityRole="button"
                  accessibilityLabel={`Select model ${m.name}`}
                  testID={`model-option-${m.id}`}
                  style={[
                    styles.modalOption,
                    {
                      borderColor: colors.border,
                      backgroundColor:
                        !isCustomModel && selectedModel === m.id ? colors.surfaceSubtle : "transparent",
                      minHeight: minTouchTarget,
                    },
                  ]}
                >
                  <View style={{ flex: 1 }}>
                    <Text style={[styles.modalOptionText, typography.body, { color: colors.text, fontWeight: "600" }]}>
                      {m.name}
                    </Text>
                    <Text style={[typography.caption, { color: colors.textSecondary }]}>
                      {m.id} {m.is_default ? t.chat.defaultBadge : ""}
                    </Text>
                  </View>
                  <Badge label={m.source || "static"} color={m.source === "live" ? "green" : "neutral"} />
                </TouchableOpacity>
              ))}

              {/* Custom Model ID section */}
              <View style={[styles.customModelSection, { borderTopColor: colors.border, marginTop: spacing.md }]}>
                <Text style={[typography.caption, { color: colors.text, fontWeight: "600", marginBottom: spacing.xs }]}>
                  {t.chat.customModelId}
                </Text>
                <TextInput
                  value={customModelText}
                  onChangeText={(text) => {
                    setCustomModelText(text);
                    setCustomModelError(null);
                  }}
                  placeholder={t.chat.enterCustomModelPlaceholder}
                  placeholderTextColor={colors.textSecondary}
                  accessibilityLabel="Custom model id"
                  testID="custom-model-input"
                  style={[
                    styles.customModelInput,
                    typography.body,
                    {
                      backgroundColor: colors.surfaceSubtle,
                      borderColor: customModelError ? colors.danger : colors.border,
                      color: colors.text,
                    },
                  ]}
                />
                {customModelError ? (
                  <Text style={[typography.caption, { color: colors.danger, marginTop: 2 }]} testID="custom-model-error">
                    {customModelError}
                  </Text>
                ) : null}
                <TouchableOpacity
                  onPress={handleCustomModelSubmit}
                  accessibilityRole="button"
                  accessibilityLabel="Use custom model"
                  testID="use-custom-model-button"
                  style={[
                    styles.useCustomButton,
                    {
                      backgroundColor: colors.primary,
                      minHeight: minTouchTarget,
                      marginTop: spacing.sm,
                    },
                  ]}
                >
                  <Text style={[typography.body, { color: colors.primaryText, textAlign: "center", fontWeight: "600" }]}>
                    {t.chat.useCustomModel}
                  </Text>
                </TouchableOpacity>
              </View>
            </ScrollView>

            <TouchableOpacity
              onPress={() => setModelModalVisible(false)}
              style={[styles.closeButton, { borderColor: colors.border, minHeight: minTouchTarget }]}
            >
              <Text style={[typography.body, { color: colors.primary, textAlign: "center" }]}>{t.common.close}</Text>
            </TouchableOpacity>
          </View>
        </View>
      </Modal>

      {/* Reasoning Selection Modal */}
      <Modal
        visible={reasoningModalVisible}
        transparent={true}
        animationType="fade"
        onRequestClose={() => setReasoningModalVisible(false)}
      >
        <View style={styles.modalBackdrop}>
          <View style={[styles.modalContent, { backgroundColor: colors.surface, borderColor: colors.border }]}>
            <Text style={[styles.modalTitle, typography.heading, { color: colors.text }]}>
              {t.chat.selectReasoningLevel}
            </Text>
            <ScrollView style={styles.modalScroll}>
              <TouchableOpacity
                onPress={() => handleSelectReasoning(null)}
                accessibilityRole="button"
                accessibilityLabel="Reasoning not set"
                testID="reasoning-option-none"
                style={[
                  styles.modalOption,
                  {
                    borderColor: colors.border,
                    backgroundColor: selectedReasoning === null ? colors.surfaceSubtle : "transparent",
                    minHeight: minTouchTarget,
                  },
                ]}
              >
                <Text style={[styles.modalOptionText, typography.body, { color: colors.text, fontWeight: "600" }]}>
                  {t.chat.notSetDefault}
                </Text>
              </TouchableOpacity>
              {reasoningLevels.map((lvl) => (
                <TouchableOpacity
                  key={lvl}
                  onPress={() => handleSelectReasoning(lvl)}
                  accessibilityRole="button"
                  accessibilityLabel={`Select reasoning ${lvl}`}
                  testID={`reasoning-option-${lvl}`}
                  style={[
                    styles.modalOption,
                    {
                      borderColor: colors.border,
                      backgroundColor: selectedReasoning === lvl ? colors.surfaceSubtle : "transparent",
                      minHeight: minTouchTarget,
                    },
                  ]}
                >
                  <Text style={[styles.modalOptionText, typography.body, { color: colors.text, fontWeight: "600" }]}>
                    {lvl}
                  </Text>
                </TouchableOpacity>
              ))}
            </ScrollView>
            <TouchableOpacity
              onPress={() => setReasoningModalVisible(false)}
              style={[styles.closeButton, { borderColor: colors.border, minHeight: minTouchTarget }]}
            >
              <Text style={[typography.body, { color: colors.primary, textAlign: "center" }]}>{t.common.close}</Text>
            </TouchableOpacity>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    borderBottomWidth: 1,
    padding: 8,
  },
  pickersRow: {
    flexDirection: "row",
    gap: 8,
  },
  pickerButton: {
    flex: 1,
    borderWidth: 1,
    borderRadius: 8,
    justifyContent: "center",
  },
  pickerLabel: {
    fontSize: 10,
    textTransform: "uppercase",
    letterSpacing: 0.5,
  },
  pickerValue: {
    marginTop: 2,
  },
  modelHeaderInButton: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  modelsNoteText: {
    paddingHorizontal: 4,
  },
  modalBackdrop: {
    flex: 1,
    backgroundColor: "rgba(0, 0, 0, 0.5)",
    justifyContent: "center",
    alignItems: "center",
    padding: 16,
  },
  modalContent: {
    width: "100%",
    maxWidth: 480,
    maxHeight: "80%",
    borderRadius: 12,
    borderWidth: 1,
    padding: 16,
  },
  modalHeaderRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: 8,
  },
  modalTitle: {
    fontWeight: "600",
  },
  refreshButton: {
    justifyContent: "center",
    alignItems: "center",
    paddingHorizontal: 8,
  },
  modalScroll: {
    marginVertical: 8,
  },
  modalOption: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    padding: 12,
    borderWidth: 1,
    borderRadius: 8,
    marginBottom: 8,
  },
  modalOptionText: {
    flex: 1,
  },
  customModelSection: {
    borderTopWidth: 1,
    paddingTop: 12,
  },
  customModelInput: {
    borderWidth: 1,
    borderRadius: 8,
    paddingHorizontal: 12,
    paddingVertical: 8,
  },
  useCustomButton: {
    borderRadius: 8,
    justifyContent: "center",
    alignItems: "center",
  },
  closeButton: {
    marginTop: 8,
    borderWidth: 1,
    borderRadius: 8,
    justifyContent: "center",
    alignItems: "center",
  },
});
