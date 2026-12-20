import { useState, type ReactNode } from "react";
import type { WeightMethod } from "../../design/contract/strategies";
import {
  BareField,
  Badge,
  Button,
  Notice,
  Segmented,
  Select,
  SettingList,
  SettingRow,
  SettingSection,
  Stack,
  Text,
  TextField,
} from "../../design/primitives";
import { plural } from "../shared/format";
import { capHint, defaultNote, methodName } from "../strategy-shared/words";
import { AdvancedFold } from "./AdvancedFold";
import { CodeMethod, type CodeMethodProps } from "./codemethod/CodeMethod";
import { Failed, Refused, StepBar, problemOf } from "./parts";
import {
  DEFAULTS,
  busy,
  correlationChanges,
  fieldOf,
  keptMembers,
  listed,
  type BuilderAction,
  type BuilderModel,
  type Settings,
} from "./model";

// Step 3: how the members are weighted (the Method: built-in, or code that is checked only), and what the fit uses
// without asking (Advanced, read only). Every setting shows its default, and that the default was not validated on data
// (Spec 40 section 12).

export interface CombineStepProps {
  model: BuilderModel;
  dispatch: (action: BuilderAction) => void;
  onFit: () => void;
  onCandidates: () => void;
  onCorrelation: () => void;
  /** The code method drawn under the Code source; a test gives it its own client. */
  code?: CodeMethodProps | undefined;
}

/** Where a method comes from. A plugin has no discovery and no parameter schema yet; code is checked, never run. */
type MethodSource = "builtin" | "plugin" | "code";

/** Why a plugin cannot be chosen, as `strategies methods` says it. */
export const PLUGIN_BLOCKED = "No method plugin exists: there is no discovery and no parameter schema yet.";
/** What a method written as code is here. */
export const CODE_ONLY = "A method written as code is checked, never run: a fit cannot use it. Choose Built-in to fit.";

/** The limit of each method (Spec 40 section 4.1). */
const LIMIT: Record<WeightMethod, string> = {
  equal: "1 / n each. Ignores how much each member moves.",
  inverse_vol: "Less to a member that moves more. Ignores correlation.",
  risk_parity: "The same share of risk each. Falls back to inverse volatility when it cannot be computed.",
};

type TextKey = Exclude<keyof Settings, "method" | "mode" | "fill_at">;

interface FieldProps {
  model: BuilderModel;
  dispatch: (action: BuilderAction) => void;
  setting: TextKey;
  label: string;
  suffix?: string | undefined;
  /** What the number may be. */
  allowed?: string | undefined;
  children?: ReactNode | undefined;
  /** The value does not apply here, so it cannot be edited. */
  fixed?: boolean | undefined;
}

function Field({ model, dispatch, setting, label, suffix, allowed, children, fixed }: FieldProps) {
  return (
    <SettingRow label={label} hint={[defaultNote(DEFAULTS[setting]), allowed].filter(Boolean).join(". ")}>
      <BareField fixed>
        <TextField
          label={label}
          value={model.settings[setting]}
          suffix={suffix}
          inputMode="decimal"
          readOnly={busy(model) || fixed}
          error={problemOf(model, fieldOf(setting))}
          onChange={(value) => dispatch({ type: "setting", patch: { [setting]: value } })}
        />
      </BareField>
      {children}
    </SettingRow>
  );
}

function Members({ model, onCandidates }: { model: BuilderModel; onCandidates: () => void }) {
  const kept = keptMembers(model);
  const problems = model.refused?.problems.filter((problem) => problem.field.startsWith("candidates")) ?? [];
  return (
    <SettingSection id="members" title="Members">
      <SettingList>
        <SettingRow label={plural(model.candidates.length, "candidate")} hint={`${model.dataset}, ${model.profile}`}>
          <Button label="Change the candidates" variant="secondary" size="sm" onPress={onCandidates} />
          {problems.map((problem) => (
            <Text key={problem.field} size="sm" tone="danger">{problem.message}</Text>
          ))}
        </SettingRow>
        <SettingRow
          label={kept ? `${plural(kept.length, "member")} kept` : "Members not known yet"}
          hint={model.candidates.length === 1 ? "One alpha, weight 1" : "By the correlation check, for the next weights"}
        >
          <Stack direction="row" gap={1} justify="end" wrap>
            {(kept ?? []).slice(0, 12).map((name) => (
              <Badge key={name} label={name} quiet />
            ))}
            {kept && kept.length > 12 ? <Text size="sm" tone="muted">{`and ${kept.length - 12} more`}</Text> : null}
          </Stack>
        </SettingRow>
      </SettingList>
    </SettingSection>
  );
}

export function CombineStep({ model, dispatch, onFit, onCandidates, onCorrelation, code }: CombineStepProps) {
  const [source, setSource] = useState<MethodSource>("builtin");
  const locked = busy(model);
  const { settings } = model;
  const single = model.candidates.length === 1;
  const kept = keptMembers(model);
  const changes = single ? [] : correlationChanges(model);
  const field = { model, dispatch };
  const weights = (
    <SettingSection id="weights" title="Weights" note={single ? "One member holds weight 1: no method or cap applies." : "Fitted in each training window"}>
      <SettingList>
        <SettingRow label="Method source" hint="Built-in methods only, for now">
          <Stack gap={1} align="end">
            <Segmented
              label="Method source"
              size="sm"
              value={source}
              options={[
                { value: "builtin", label: "Built-in", disabled: locked || single },
                { value: "plugin", label: "Plugin", disabled: true },
                { value: "code", label: "Code", disabled: locked || single },
              ]}
              onChange={(value) => setSource(value === "code" ? "code" : "builtin")}
            />
            <Badge label="Plugin: Not available yet" quiet />
            <Text size="sm" tone="muted" align="end">{PLUGIN_BLOCKED}</Text>
          </Stack>
        </SettingRow>
        {source === "code" ? null : (
          <>
            <SettingRow label="Method" hint={`${defaultNote(methodName(DEFAULTS.method, true))}. ${LIMIT[settings.method]}`}>
              <BareField fixed>
                <Select
                  label="Method"
                  bare
                  disabled={locked || single}
                  value={settings.method}
                  options={(Object.keys(LIMIT) as WeightMethod[]).map((method) => ({ value: method, label: methodName(method, true), detail: LIMIT[method] }))}
                  onChange={(method) => dispatch({ type: "setting", patch: { method: method as WeightMethod } })}
                />
              </BareField>
            </SettingRow>
            <Field {...field} setting="cap" fixed={single} label="Cap per member" allowed="Above 0, up to 1.0">
              <Text size="sm" weight="medium" align="end">
                {kept ? capHint(kept.length) : "Check the correlation to see the members kept"}
              </Text>
              {kept && kept.length > 1 ? (
                <Text size="sm" tone="muted" align="end">The fit checks every fold</Text>
              ) : null}
            </Field>
            <Field {...field} setting="floor" fixed={single} label="Floor per member" allowed="0 to 0.2, below the cap" />
            <Field {...field} setting="max_change" fixed={single} label="Change cap" allowed="How far a weight moves between folds; 1.0 turns it off" />
          </>
        )}
      </SettingList>
      {source === "code" ? <CodeMethod {...code} /> : null}
    </SettingSection>
  );
  return (
    <>
      <Refused model={model} kind="fit" onCandidates={onCandidates} />
      <Failed model={model} kind="fit" onRetry={onFit} />
      <Failed model={model} kind="correlation" onRetry={onCorrelation} />
      {changes.length > 0 ? (
        <Notice tone="warning" title="The correlation check is out of date" action={{ label: "Check again", onPress: onCorrelation }}>
          {`You changed ${listed(changes)} after it, so the members kept below may differ.`}
        </Notice>
      ) : null}
      <Stack gap={4}>
        <Members model={model} onCandidates={onCandidates} />
        {weights}
        <AdvancedFold model={model} />
      </Stack>
      <StepBar
        label="Fit"
        note={
          <>
            <Text weight="medium">{`${plural(model.candidates.length, "candidate")}, ${single ? "one member" : source === "code" ? "a code method" : methodName(settings.method)}`}</Text>
            <Text size="sm" tone="muted">{source === "code" && !single ? CODE_ONLY : "The fit runs as a job; the results open when it ends."}</Text>
          </>
        }
      >
        <Button label="Fit" disabled={locked || model.candidates.length === 0 || (source === "code" && !single)} onPress={onFit} />
      </StepBar>
    </>
  );
}
