import { Text as NativeText, TextInput, View } from "react-native";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { Field } from "./controls";
import { MONO, TABULAR, size as scale, useColors } from "./theme";

export interface SqlEditorProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  /** Run the query: the keyboard's Run key, where there is one. */
  onRun: () => void;
  /** The last run was refused: the box says so, and the screen says why in words. */
  invalid?: boolean | undefined;
  /** Lines shown before the editor grows; it grows to twice this, then scrolls. */
  rows?: number | undefined;
  hint?: string | undefined;
}

/** A field for one query: monospaced, with line numbers, run from the keyboard's Run key. */
export function SqlEditor({ label, value, onChange, onRun, invalid, rows = 5, hint }: SqlEditorProps) {
  const colors = useColors();
  const lines = value.split("\n").length;
  const shown = Math.min(rows * 2, Math.max(rows, lines));
  const line = scale.sm * 1.45;
  return (
    <Field label={label} hint={hint}>
      {() => (
        <View style={{ backgroundColor: colors.bg.surface, borderColor: invalid ? colors.status.dangerFill : colors.border.strong, borderRadius: radius.md, borderWidth: borderWidth.thin, flexDirection: "row", minHeight: target.touch }}>
          <View accessible={false} importantForAccessibility="no-hide-descendants" style={{ alignItems: "flex-end", backgroundColor: colors.bg.raised, padding: space[2], paddingRight: space[1] }}>
            {Array.from({ length: Math.max(rows, lines) }, (_, index) => (
              <NativeText key={index} style={{ color: colors.text.faint, fontFamily: MONO, fontSize: scale.sm, height: line, ...TABULAR }}>
                {index + 1}
              </NativeText>
            ))}
          </View>
          <TextInput
            accessibilityLabel={label}
            multiline
            textAlignVertical="top"
            autoCorrect={false}
            autoCapitalize="none"
            spellCheck={false}
            returnKeyType="go"
            translate="no"
            value={value}
            onChangeText={onChange}
            onSubmitEditing={onRun}
            style={{ color: colors.text.default, flex: 1, fontFamily: MONO, fontSize: scale.sm, height: shown * line + space[4], lineHeight: line, padding: space[2] }}
          />
        </View>
      )}
    </Field>
  );
}
