import type { FieldSpec } from "../../../api/connectors";
import { SecretField, Select, TextField } from "../../../design/primitives";

// One field of a venue's form, drawn from its kind: text, password and secret (masked, with a show toggle), otp (digits)
// and select. The connector declares the kinds; no screen knows a venue by name.

export interface FieldInputProps {
  field: FieldSpec;
  value: string;
  error: string | undefined;
  disabled: boolean;
  onChange: (value: string) => void;
}

export function FieldInput({ field, value, error, disabled, onChange }: FieldInputProps) {
  const hint = field.help || undefined;
  const placeholder = field.placeholder || undefined;
  if (field.secret || field.kind === "secret" || field.kind === "password") {
    return <SecretField label={field.label} value={value} onChange={onChange} hint={hint} error={error} disabled={disabled} placeholder={placeholder} />;
  }
  switch (field.kind) {
    case "select":
      return (
        <Select
          label={field.label}
          value={value || field.default || ""}
          onChange={onChange}
          hint={hint}
          error={error}
          disabled={disabled}
          placeholder={placeholder}
          options={field.options.map((option) => ({ value: option, label: option }))}
        />
      );
    default:
      return <TextField label={field.label} value={value} onChange={onChange} hint={hint} error={error} disabled={disabled} placeholder={placeholder} mono />;
  }
}
