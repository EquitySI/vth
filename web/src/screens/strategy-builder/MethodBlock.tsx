import type { ReactNode } from "react";
import { Badge, BareField, Segmented, Select, SettingList, SettingRow, SettingSection, Stack, Switch, Text, TextField } from "../../design/primitives";
import { capHint, defaultNote } from "../strategy-shared/words";
import {
  BUILTIN_METHODS,
  BUILTIN_PARAMS,
  PLUGIN_BLOCKED,
  SOURCES,
  builtinProblems,
  isBuiltin,
  type MethodParamSchema,
  type MethodSource,
  type ParamProblems,
  type ParamValues,
} from "./method";
import type { BuilderAction, BuilderModel } from "./model";

// The Method block of the Combine step: the source (built-in, plugin, code), the method of that source and its parameters,
// drawn from a schema with each one's default, range and problem.

/** One parameter of a schema as a row: a field of its type, its default and its range under the label. */
export function ParamRow({
  param,
  value,
  problem,
  locked,
  onChange,
}: {
  param: MethodParamSchema;
  value: string;
  problem?: string | undefined;
  locked: boolean;
  onChange: (value: string) => void;
}) {
  const range =
    param.min !== undefined || param.max !== undefined
      ? `${param.minExclusive ? "Above" : "From"} ${param.min ?? "-"}${param.max === undefined ? "" : `, up to ${param.max}`}`
      : "";
  const hint = [defaultNote(String(param.default)), param.help, range].filter(Boolean).join(". ");
  return (
    <SettingRow label={param.label} hint={hint}>
      <BareField fixed>
        {param.type === "choice" ? (
          <Select label={param.label} bare disabled={locked} value={value} error={problem} options={(param.choices ?? []).map((choice) => ({ value: choice, label: choice }))} onChange={onChange} />
        ) : param.type === "bool" ? (
          <Switch label={param.label} checked={value === "true"} disabled={locked} onChange={(on) => onChange(String(on))} />
        ) : (
          <TextField
            label={param.label}
            value={value}
            inputMode={param.type === "str" ? "text" : "decimal"}
            readOnly={locked}
            error={problem}
            onChange={onChange}
          />
        )}
      </BareField>
    </SettingRow>
  );
}

/** The parameters of any method, from its schema. */
export function ParamsBlock({
  schema,
  values,
  problems,
  locked,
  onChange,
}: {
  schema: readonly MethodParamSchema[];
  values: ParamValues;
  problems: ParamProblems;
  locked: boolean;
  onChange: (name: string, value: string) => void;
}) {
  return (
    <SettingList>
      {schema.map((param) => (
        <ParamRow key={param.name} param={param} value={values[param.name] ?? String(param.default)} problem={problems[param.name]} locked={locked} onChange={(value) => onChange(param.name, value)} />
      ))}
    </SettingList>
  );
}

export interface MethodBlockProps {
  model: BuilderModel;
  dispatch: (action: BuilderAction) => void;
  locked: boolean;
  /** One alpha is a strategy of weight 1: no method applies. */
  single: boolean;
  /** The Code source, drawn while it is chosen. */
  code: ReactNode;
}

export function MethodBlock({ model, dispatch, locked, single, code }: MethodBlockProps) {
  const { settings, source } = model;
  const values: ParamValues = { cap: settings.cap, floor: settings.floor, max_change: settings.max_change };
  const refused = (name: string) => model.refused?.problems.find((problem) => problem.field === `weights.${name}`)?.message;
  const typed = builtinProblems(values);
  const problems: ParamProblems = Object.fromEntries(BUILTIN_PARAMS.map((param) => [param.name, typed[param.name] ?? refused(param.name)]).filter(([, message]) => message));
  const method = BUILTIN_METHODS.find((entry) => entry.id === settings.method) ?? BUILTIN_METHODS[0];
  return (
    <SettingSection id="method" title="Method" note={single ? "One member holds weight 1: no method or cap applies." : "How the members are weighted, fitted in each training window"}>
      <Stack gap={2}>
        <Stack direction="row" gap={2} align="center" wrap>
          <Segmented
            label="Method source"
            size="sm"
            value={source}
            options={SOURCES.map((entry) => ({
              value: entry.id,
              label: entry.label,
              disabled: locked || single || entry.id === "plugin",
            }))}
            onChange={(next) => dispatch({ type: "source", source: next as MethodSource })}
          />
          <Badge label="Plugin: Not available yet" tone="info" quiet />
        </Stack>
        <Text size="sm" tone="muted">{PLUGIN_BLOCKED}</Text>
        {source === "code" && !single ? (
          code
        ) : (
          <>
            <SettingList>
              <SettingRow label="Method" hint={`${method?.summary ?? ""} ${method?.needs ?? ""}`}>
                <BareField fixed>
                  <Select
                    label="Method"
                    bare
                    disabled={locked || single}
                    value={settings.method}
                    options={BUILTIN_METHODS.map((entry) => ({ value: entry.id, label: entry.name, detail: `${entry.summary} ${entry.needs}` }))}
                    onChange={(id) => {
                      if (isBuiltin(id)) {
                        dispatch({ type: "setting", patch: { method: id } });
                      }
                    }}
                  />
                </BareField>
              </SettingRow>
            </SettingList>
            {single ? (
              <Text size="sm" tone="muted">{capHint(1)}</Text>
            ) : (
              <ParamsBlock
                schema={BUILTIN_PARAMS}
                values={values}
                problems={problems}
                locked={locked}
                onChange={(name, value) => dispatch({ type: "setting", patch: { [name]: value } })}
              />
            )}
          </>
        )}
      </Stack>
    </SettingSection>
  );
}
