/**
 * The confirmation sheet of the live halt (Spec 30 section 13.2, Spec 16 sections 15 and 18.19).
 *
 * The phone's one way to stop a live account: the sheet names the account and asks; only its
 * confirm button sends. `haltReducer` is the pure model of the flow (ask, send, fail, done) and is
 * the same shape as the design's `haltModel.ts`: while a halt is on its way another cannot be
 * asked or sent, and the sheet cannot be dismissed.
 */
import React from "react";
import { Modal, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import type { ConnectorAccount } from "../../api/types";
import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { useI18n } from "../../i18n";
import { useTheme } from "../../theme/ThemeProvider";
import type { ErrorView } from "./errors";
import { environmentColor } from "./status";

export type HaltPhase = "idle" | "asking" | "sending" | "failed";

export interface HaltModel {
  phase: HaltPhase;
  /** The account the sheet is about; null while idle. */
  key: string | null;
  /** What the PC answered when the halt failed; the sheet shows it verbatim. */
  error: ErrorView | null;
}

export const IDLE_HALT: HaltModel = { phase: "idle", key: null, error: null };

export type HaltAction =
  | { type: "ask"; key: string }
  | { type: "cancel" }
  | { type: "send" }
  | { type: "failed"; error: ErrorView }
  /** The halt was answered (no key), or the PC says that account is halted already (its key). */
  | { type: "done"; key?: string };

export function haltReducer(model: HaltModel, action: HaltAction): HaltModel {
  switch (action.type) {
    case "ask":
      // One action at a time: while a halt is on its way, another cannot be asked.
      return model.phase === "sending" ? model : { phase: "asking", key: action.key, error: null };
    case "cancel":
      return model.phase === "asking" || model.phase === "failed" ? IDLE_HALT : model;
    case "send":
      return (model.phase === "asking" || model.phase === "failed") && model.key
        ? { phase: "sending", key: model.key, error: null }
        : model;
    case "failed":
      return model.phase === "sending" ? { ...model, phase: "failed", error: action.error } : model;
    case "done":
      if (action.key === undefined) {
        return model.phase === "sending" ? IDLE_HALT : model;
      }
      // Another device halted it while the sheet was asking: there is nothing left to ask. A halt
      // that is on its way answers on its own.
      return model.key === action.key && (model.phase === "asking" || model.phase === "failed")
        ? IDLE_HALT
        : model;
  }
}

export const isHaltOpen = (model: HaltModel): boolean => model.phase !== "idle";

export interface HaltSheetProps {
  model: HaltModel;
  /** The account the sheet is about, as the detail shows it. */
  account: ConnectorAccount;
  onCancel: () => void;
  onConfirm: () => void;
}

export function HaltSheet({ model, account, onCancel, onConfirm }: HaltSheetProps) {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const key = model.key ?? account.key;
  const sending = model.phase === "sending";
  const dismiss = () => {
    if (!sending) onCancel();
  };

  if (!isHaltOpen(model)) {
    return null;
  }

  return (
    <Modal
      visible
      transparent
      animationType="slide"
      onRequestClose={dismiss}
      testID="halt-sheet"
    >
      <View style={styles.root}>
        <Pressable
          style={styles.backdrop}
          onPress={dismiss}
          accessibilityRole="button"
          accessibilityLabel={t.common.cancel}
          accessibilityState={{ disabled: sending }}
          testID="halt-sheet-backdrop"
        />
        <View
          style={[
            styles.sheet,
            {
              backgroundColor: colors.surface,
              borderColor: colors.border,
              padding: spacing.lg,
            },
          ]}
        >
          <ScrollView bounces={false}>
            <Text style={[typography.heading, { color: colors.text, fontWeight: "700" }]}>
              {t.connectors.haltTitle(key)}
            </Text>

            {model.phase === "failed" && model.error ? (
              <View
                testID="halt-sheet-error"
                accessibilityRole="alert"
                style={[
                  styles.notice,
                  { backgroundColor: colors.dangerBg, marginTop: spacing.md, padding: spacing.md },
                ]}
              >
                <Text style={[typography.body, { color: colors.danger, fontWeight: "700" }]}>
                  {t.connectors.haltFailedTitle(key)}
                </Text>
                <Text style={[typography.body, { color: colors.danger, marginTop: spacing.xs }]}>
                  {model.error.message}
                </Text>
                {model.error.problems.map((problem, index) => (
                  <Text
                    key={`${index}-${problem}`}
                    style={[typography.caption, { color: colors.danger, marginTop: spacing.xs }]}
                  >
                    {problem}
                  </Text>
                ))}
                <Text style={[typography.caption, { color: colors.danger, marginTop: spacing.sm }]}>
                  {t.connectors.haltFailedNote}
                </Text>
              </View>
            ) : null}

            <View style={[styles.keyRow, { marginTop: spacing.md }]}>
              <Text
                style={[typography.body, { color: colors.text, fontWeight: "600", marginRight: spacing.sm }]}
              >
                {key}
              </Text>
              <Badge
                label={account.environment}
                color={environmentColor(account.environment)}
              />
            </View>
            <Text style={[typography.body, { color: colors.text, marginTop: spacing.sm }]}>
              {t.connectors.haltStops}
            </Text>
            <Text
              style={[typography.caption, { color: colors.textSecondary, marginTop: spacing.sm }]}
            >
              {`${t.connectors.haltOpenOrders} ${
                account.environment === "LIVE" ? t.connectors.haltLive : t.connectors.haltSandbox
              }`}
            </Text>
          </ScrollView>

          <View style={[styles.actions, { marginTop: spacing.lg }]}>
            <Button
              title={t.common.cancel}
              variant="secondary"
              disabled={sending}
              onPress={dismiss}
              style={{ flex: 1, marginRight: spacing.sm }}
              testID="halt-sheet-cancel"
            />
            <Button
              title={
                sending
                  ? t.connectors.haltingButton
                  : model.phase === "failed"
                  ? t.connectors.haltTryAgain
                  : t.connectors.haltConfirm(key)
              }
              variant="danger"
              disabled={sending}
              onPress={onConfirm}
              style={{ flex: 2, marginLeft: spacing.sm }}
              testID="halt-sheet-confirm"
            />
          </View>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    justifyContent: "flex-end",
    alignItems: "center",
  },
  backdrop: {
    position: "absolute",
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: "rgba(0, 0, 0, 0.5)",
  },
  sheet: {
    width: "100%",
    maxWidth: 560,
    maxHeight: "85%",
    borderTopLeftRadius: 16,
    borderTopRightRadius: 16,
    borderWidth: 1,
    elevation: 8,
  },
  notice: {
    borderRadius: 8,
  },
  keyRow: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
  },
  actions: {
    flexDirection: "row",
  },
});
