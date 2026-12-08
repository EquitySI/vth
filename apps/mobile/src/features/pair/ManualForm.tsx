import React from "react";
import { View, Text, TextInput, StyleSheet, type TextInputProps } from "react-native";
import { useTheme } from "../../theme/ThemeProvider";
import { Button } from "../../components/Button";
import { Card } from "../../components/Card";
import { usePairStrings } from "./strings";

export interface ManualFormProps {
  address: string;
  code: string;
  deviceName: string;
  onAddressChange: (text: string) => void;
  onCodeChange: (text: string) => void;
  onDeviceNameChange: (text: string) => void;
  onNext: () => void;
  canNext: boolean;
  addressError: string | null;
  codeError: string | null;
}

interface FieldProps extends TextInputProps {
  label: string;
  hint?: string;
  error?: string | null;
  testID: string;
}

function Field({ label, hint, error, testID, ...input }: FieldProps) {
  const { colors, typography, minTouchTarget } = useTheme();
  return (
    <View style={styles.inputGroup}>
      <Text style={[styles.label, typography.caption, { color: colors.textSecondary }]}>
        {label}
      </Text>
      <TextInput
        {...input}
        style={[
          styles.input,
          typography.body,
          {
            backgroundColor: colors.surfaceSubtle,
            color: colors.text,
            borderColor: error ? colors.danger : colors.border,
            minHeight: minTouchTarget,
          },
        ]}
        placeholderTextColor={colors.textSecondary}
        accessibilityLabel={label}
        testID={testID}
      />
      {error ? (
        <Text
          style={[typography.caption, styles.label, { color: colors.danger }]}
          accessibilityRole="alert"
          testID={`${testID}-error`}
        >
          {error}
        </Text>
      ) : hint ? (
        <Text style={[typography.caption, styles.label, { color: colors.textSecondary }]}>
          {hint}
        </Text>
      ) : null}
    </View>
  );
}

/** The first step: the address the PC shows and the code typed on this phone. */
export function ManualForm({
  address,
  code,
  deviceName,
  onAddressChange,
  onCodeChange,
  onDeviceNameChange,
  onNext,
  canNext,
  addressError,
  codeError,
}: ManualFormProps) {
  const { colors, typography, spacing } = useTheme();
  const s = usePairStrings();

  return (
    <Card style={styles.card}>
      <Text style={[typography.heading, { color: colors.text, marginBottom: spacing.sm }]}>
        {s.title}
      </Text>
      <Text
        style={[typography.caption, { color: colors.textSecondary, marginBottom: spacing.md }]}
      >
        {s.intro}
      </Text>

      <Field
        label={s.addressLabel}
        hint={s.addressHint}
        error={addressError}
        value={address}
        onChangeText={onAddressChange}
        placeholder="100.101.102.103:8765"
        autoCapitalize="none"
        autoCorrect={false}
        keyboardType="url"
        testID="input-address"
      />
      <Field
        label={s.codeLabel}
        hint={s.codeHint}
        error={codeError}
        value={code}
        onChangeText={onCodeChange}
        placeholder="ABCD-EFGH"
        autoCapitalize="characters"
        autoCorrect={false}
        testID="input-code"
      />
      <Field
        label={s.nameLabel}
        value={deviceName}
        onChangeText={onDeviceNameChange}
        testID="input-device-name"
      />

      <Button title={s.next} onPress={onNext} disabled={!canNext} testID="btn-next" />
    </Card>
  );
}

const styles = StyleSheet.create({
  card: {
    padding: 20,
    width: "100%",
  },
  inputGroup: {
    marginBottom: 14,
  },
  label: {
    marginBottom: 4,
  },
  input: {
    borderWidth: 1,
    borderRadius: 8,
    paddingHorizontal: 12,
    paddingVertical: 10,
  },
});
