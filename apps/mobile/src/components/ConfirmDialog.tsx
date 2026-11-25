import React from "react";
import { Modal, View, Text, StyleSheet } from "react-native";
import { useTheme } from "../theme/ThemeProvider";
import { useI18n } from "../i18n";
import { Button } from "./Button";

export interface ConfirmDialogProps {
  visible: boolean;
  title: string;
  message: string;
  confirmText?: string;
  cancelText?: string;
  isDestructive?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  testID?: string;
}

export function ConfirmDialog({
  visible,
  title,
  message,
  confirmText,
  cancelText,
  isDestructive = false,
  onConfirm,
  onCancel,
  testID,
}: ConfirmDialogProps) {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const resolvedConfirmText = confirmText ?? t.common.confirm;
  const resolvedCancelText = cancelText ?? t.common.cancel;

  if (!visible) return null;

  return (
    <Modal
      visible={visible}
      transparent
      animationType="fade"
      onRequestClose={onCancel}
      testID={testID}
    >
      <View style={styles.backdrop}>
        <View
          style={[
            styles.dialog,
            {
              backgroundColor: colors.surface,
              borderColor: colors.border,
              padding: spacing.lg,
            },
          ]}
        >
          <Text
            style={[
              styles.title,
              typography.heading,
              { color: colors.text, fontWeight: "600" },
            ]}
          >
            {title}
          </Text>
          <Text
            style={[
              styles.message,
              typography.body,
              { color: colors.textSecondary, marginVertical: spacing.md },
            ]}
          >
            {message}
          </Text>
          <View style={styles.actions}>
            <Button
              title={resolvedCancelText}
              onPress={onCancel}
              variant="secondary"
              style={{ flex: 1, marginRight: spacing.sm }}
              testID={testID ? `${testID}-cancel` : undefined}
            />
            <Button
              title={resolvedConfirmText}
              onPress={onConfirm}
              variant={isDestructive ? "danger" : "primary"}
              style={{ flex: 1, marginLeft: spacing.sm }}
              testID={testID ? `${testID}-confirm` : undefined}
            />
          </View>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    backgroundColor: "rgba(0, 0, 0, 0.5)",
    alignItems: "center",
    justifyContent: "center",
    padding: 24,
  },
  dialog: {
    width: "100%",
    maxWidth: 400,
    borderRadius: 16,
    borderWidth: 1,
    elevation: 8,
  },
  title: {
    textAlign: "left",
  },
  message: {
    textAlign: "left",
  },
  actions: {
    flexDirection: "row",
    justifyContent: "flex-end",
    marginTop: 8,
  },
});
