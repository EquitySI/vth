import { Text as NativeText, TextInput, View } from "react-native";
import { borderWidth, radius, space } from "../tokens/tokens";
import { Field } from "./controls";
import { MONO, size as scale, useColors } from "./theme";

export interface TextAreaProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  /** Visible lines before the field scrolls; default 8. */
  rows?: number | undefined;
  placeholder?: string | undefined;
  hint?: string | undefined;
  error?: string | undefined;
  /** Monospaced text: a profile file, a prompt, a command. */
  mono?: boolean | undefined;
  disabled?: boolean | undefined;
  readOnly?: boolean | undefined;
  maxLength?: number | undefined;
  /** A line under the field, at its end: how much of the limit the text uses. */
  counter?: string | undefined;
}

/** A field for text of several lines. The text is kept as typed: no trimming, no wrapping marks. */
export function TextArea({ label, value, onChange, rows = 8, placeholder, hint, error, mono, disabled, readOnly, maxLength, counter }: TextAreaProps) {
  const colors = useColors();
  const font = mono ? scale.sm : scale.md;
  return (
    <Field label={label} hint={hint} error={error}>
      {(invalid) => (
        <View>
          <TextInput
            accessibilityLabel={label}
            multiline
            numberOfLines={rows}
            textAlignVertical="top"
            autoCorrect={false}
            autoCapitalize="none"
            spellCheck={false}
            translate="no"
            value={value}
            placeholder={placeholder}
            placeholderTextColor={colors.text.muted}
            editable={!disabled && !readOnly}
            maxLength={maxLength}
            onChangeText={onChange}
            style={{
              backgroundColor: disabled ? colors.bg.raised : colors.bg.surface,
              borderColor: invalid ? colors.status.dangerFill : colors.border.strong,
              borderRadius: radius.md,
              borderWidth: borderWidth.thin,
              color: colors.text.default,
              fontFamily: mono ? MONO : undefined,
              fontSize: font,
              minHeight: rows * font * 1.45 + space[4],
              padding: space[3],
            }}
          />
          {counter ? <NativeText style={{ alignSelf: "flex-end", color: colors.text.muted, fontSize: scale.sm, marginTop: space[1] }}>{counter}</NativeText> : null}
        </View>
      )}
    </Field>
  );
}
