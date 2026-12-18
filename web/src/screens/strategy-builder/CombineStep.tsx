import { useState, type ReactNode } from "react";
import type { WeightMethod } from "../../design/contract/strategies";
import {
  BareField,
  Badge,
  Button,
  Columns,
  Disclosure,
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

// Step 3: how the members are weighted and how the fit is judged. Every setting shows its default, and that the
// default was not validated on data (Spec 40 section 12).

export interface CombineStepProps {
  model: BuilderModel;
  dispatch: (action: BuilderAction) => void;
  onFit: () => void;
  onCandidates: () => void;
  onCorrelation: () => void;
  /** Opens the check of a method written as code. */
  onCodeMethod?: (() => void) | undefined;
}

/** Where a method comes from. A plugin has no discovery and no parameter schema yet; code is checked, never run. */
type MethodSource = "builtin" | "plugin" | "code";

/** Why a plugin cannot be chosen, as `strategies methods` says it. */
export const PLUGIN_BLOCKED = "No method plugin exists: there is no discovery and no parameter schema yet.";
/** What a method written as code is here. */
export const CODE_ONLY = "A method written as code is checked, never run: a fit cannot use it. Check it on its own page.";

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

export function CombineStep({ model, dispatch, onFit, onCandidates, onCorrelation, onCodeMethod }: CombineStepProps) {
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
        {source === "code" ? (
          <SettingRow label="Code method" hint="Check only">
            <Stack gap={1} align="end">
              <Text size="sm" align="end">{CODE_ONLY}</Text>
              {onCodeMethod ? <Button label="Check a method" variant="secondary" size="sm" onPress={onCodeMethod} /> : null}
            </Stack>
          </SettingRow>
        ) : (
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
        )}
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
      </SettingList>
    </SettingSection>
  );
  const walk = (
    <SettingSection id="walk" title="Walk-forward and holdout">
      <SettingList>
        <SettingRow label="Window mode" hint={defaultNote("rolling")}>
          <Segmented
            label="Window mode"
            size="sm"
            value={settings.mode}
            options={[
              { value: "rolling", label: "Rolling", disabled: locked },
              { value: "expanding", label: "Expanding", disabled: locked },
            ]}
            onChange={(mode) => dispatch({ type: "setting", patch: { mode: mode === "expanding" ? "expanding" : "rolling" } })}
          />
        </SettingRow>
        <Field {...field} setting="window_days" label="Training window" suffix="days" allowed="At least 120" />
        <Field {...field} setting="step_days" label="Step" suffix="days" allowed="At least 10" />
        <Field {...field} setting="embargo_days" label="Embargo" suffix="days" allowed="At least 0" />
        <Field {...field} setting="holdout_months" label="Holdout" suffix="months" allowed="0 to 12, kept from every fold" />
      </SettingList>
    </SettingSection>
  );
  const backtest = (
    <SettingSection id="backtest" title="Backtest and risk" note="Fees come from the profile">
      <SettingList>
        <Field {...field} setting="initial_cash" label="Initial cash" />
        <SettingRow label="Fill at" hint={defaultNote("Next open")}>
          <BareField fixed>
            <Select
              label="Fill at"
              bare
              disabled={locked}
              value={settings.fill_at}
              options={[
                { value: "NEXT_OPEN", label: "Next open" },
                { value: "NEXT_CLOSE", label: "Next close" },
              ]}
              onChange={(value) => dispatch({ type: "setting", patch: { fill_at: value === "NEXT_CLOSE" ? "NEXT_CLOSE" : "NEXT_OPEN" } })}
            />
          </BareField>
        </SettingRow>
        <Field {...field} setting="slippage_bps" label="Slippage" suffix="bps" />
        <Field {...field} setting="max_gross_leverage" label="Max gross leverage" suffix="x" />
      </SettingList>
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
      <Columns
        ratio="1:1"
        main={
          <Stack gap={4}>
            <Members model={model} onCandidates={onCandidates} />
            {weights}
          </Stack>
        }
        side={
          <Disclosure label="Advanced: defaults used" note="Walk-forward, holdout, backtest and risk">
            <Stack gap={4}>
              <Text size="sm" tone="muted">Each field holds its default until you change it. None has been validated on data.</Text>
              {walk}
              {backtest}
            </Stack>
          </Disclosure>
        }
      />
      <StepBar
        label="Fit"
        note={
          <>
            <Text weight="medium">{`${plural(model.candidates.length, "candidate")}, ${single ? "one member" : methodName(settings.method)}`}</Text>
            <Text size="sm" tone="muted">The fit runs as a job; the results open when it ends.</Text>
          </>
        }
      >
        <Button label="Fit" disabled={locked || model.candidates.length === 0 || (source === "code" && !single)} onPress={onFit} />
      </StepBar>
    </>
  );
}
