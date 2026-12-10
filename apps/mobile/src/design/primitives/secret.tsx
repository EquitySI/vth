import { TextInput, View } from "react-native";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { Field } from "./controls";
import { Icon } from "./icons";
import { InkContext, size as scale, useColors } from "./theme";

export interface SecretFieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  hint?: string | undefined;
  error?: string | undefined;
  disabled?: boolean | undefined;
  placeholder?: string | undefined;
}

/** A field for a secret: what is typed shows as dots, and the system is told not to remember it. */
export function SecretField({ label, value, onChange, hint, error, disabled, placeholder }: SecretFieldProps) {
  const colors = useColors();
  return (
    <Field label={label} hint={hint} error={error}>
      {(invalid) => (
        <View
          style={{ alignItems: "center", backgroundColor: disabled ? colors.bg.raised : colors.bg.surface, borderColor: invalid ? colors.status.dangerFill : colors.border.strong, borderRadius: radius.md, borderWidth: borderWidth.thin, flexDirection: "row", gap: space[2], minHeight: target.touch, paddingHorizontal: space[3] }}
        >
          <InkContext.Provider value={colors.text.muted}>
            <Icon name="lock" size={16} />
          </InkContext.Provider>
          <TextInput
            accessibilityLabel={label}
            secureTextEntry
            autoComplete="new-password"
            autoCorrect={false}
            autoCapitalize="none"
            spellCheck={false}
            textContentType="newPassword"
            importantForAutofill="no"
            translate="no"
            value={value}
            placeholder={placeholder}
            placeholderTextColor={colors.text.muted}
            editable={!disabled}
            onChangeText={onChange}
            style={{ color: colors.text.default, flex: 1, fontSize: scale.md, minHeight: target.touch, minWidth: 0, padding: 0 }}
          />
        </View>
      )}
    </Field>
  );
}
