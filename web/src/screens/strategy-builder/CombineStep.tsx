import {
  Badge,
  Button,
  Notice,
  Skeleton,
  SettingList,
  SettingRow,
  SettingSection,
  Stack,
  Text,
} from "../../design/primitives";
import { plural } from "../shared/format";
import { capHint, methodName } from "../strategy-shared/words";
import { AdvancedFold } from "./AdvancedFold";
import { CodeMethod, type CodeMethodProps } from "./codemethod/CodeMethod";
import { MethodBlock } from "./MethodBlock";
import { CODE_ONLY, builtinProblems } from "./method";
import { Failed, Refused, StepBar } from "./parts";
import { ReturnsNote } from "./ReturnsNote";
import { ReturnsRefused, type ReturnsState } from "./ReturnsPanel";
import {
  busy,
  correlationChanges,
  keptMembers,
  listed,
  type BuilderAction,
  type BuilderModel,
} from "./model";

// Step 3: how the members are weighted (the Method: built-in, or code that is checked only), and what the fit uses
// without asking (Advanced, read only). Every setting shows its default, and that the default was not validated on data
// (Spec 40 section 12). A Returns view has the same Method and combines the returns instead of a fit (Spec 40 section 18).

export interface CombineStepProps {
  model: BuilderModel;
  dispatch: (action: BuilderAction) => void;
  onFit: () => unknown;
  onCandidates: () => void;
  onCorrelation: () => unknown;
  /** The code method drawn under the Code source; a test gives it its own client. */
  code?: CodeMethodProps | undefined;
}

function Members({ model, onCandidates }: { model: BuilderModel; onCandidates: () => void }) {
  const kept = keptMembers(model);
  const problems = model.refused?.problems.filter((problem) => problem.field.startsWith("candidates")) ?? [];
  return (
    <SettingSection id="members" title="Members">
      <SettingList>
        <SettingRow label={plural(model.candidates.length, "candidate")} hint={`${model.dataset}, ${model.profile || "no profile chosen"}`}>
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
  const locked = busy(model);
  const { settings } = model;
  const single = model.candidates.length === 1;
  const kept = keptMembers(model);
  const changes = single ? [] : correlationChanges(model);
  const problems = builtinProblems({ cap: settings.cap, floor: settings.floor, max_change: settings.max_change });
  // A Code method can be checked only.
  const checkOnly = !single && model.source === "code";
  const bad = !single && !checkOnly && Object.keys(problems).length > 0;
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
        <MethodBlock model={model} dispatch={dispatch} locked={locked} single={single} code={<CodeMethod {...code} />} />
        {single || !kept ? null : <Text size="sm" tone="muted">{`${capHint(kept.length)}. The fit checks every fold.`}</Text>}
        <AdvancedFold model={model} />
      </Stack>
      <StepBar
        label="Fit"
        note={
          <>
            <Text weight="medium">{`${plural(model.candidates.length, "candidate")}, ${single ? "one member" : checkOnly ? "a code method" : methodName(settings.method)}`}</Text>
            <Text size="sm" tone={bad ? "danger" : "muted"}>
              {bad ? "Fix the method's parameters first." : checkOnly ? CODE_ONLY : "The fit runs as a job; the results open when it ends."}
            </Text>
          </>
        }
      >
        <Button label="Fit" disabled={locked || model.candidates.length === 0 || bad || checkOnly} onPress={onFit} />
      </StepBar>
    </>
  );
}

/** What a method written as code is to a Returns view. */
const CODE_NOT_COMBINED = "A method written as code is checked, never run: a Returns view cannot use it. Choose Built-in to combine.";

export interface ReturnsCombineProps {
  model: BuilderModel;
  dispatch: (action: BuilderAction) => void;
  /** The combination of what is chosen now. */
  state: ReturnsState;
  onCombine: () => unknown;
  onCandidates: () => void;
  code?: CodeMethodProps | undefined;
}

export function ReturnsCombineStep({ model, dispatch, state, onCombine, onCandidates, code }: ReturnsCombineProps) {
  const { settings } = model;
  const count = model.candidates.length;
  const single = count === 1;
  const working = state.status === "loading";
  const checkOnly = !single && model.source === "code";
  const bad = !single && !checkOnly && Object.keys(builtinProblems({ cap: settings.cap, floor: settings.floor, max_change: settings.max_change })).length > 0;
  return (
    <>
      {state.status === "refused" ? <ReturnsRefused refusal={state.refusal} asked={state.asked} onCandidates={onCandidates} /> : null}
      {state.status === "failed" ? (
        <Notice tone="danger" title="The returns were not combined" action={{ label: "Try again", onPress: onCombine }}>
          {state.message}
        </Notice>
      ) : null}
      <Stack gap={4}>
        <Stack gap={1}>
          <ReturnsNote combined />
          <Text size="sm" tone="muted">
            Walk-forward: the weights of each fold are fitted on 252 shared days and judged on the 63 days after them. That needs 315 shared days.
          </Text>
        </Stack>
        <MethodBlock model={{ ...model, refused: null }} dispatch={dispatch} locked={working} single={single} code={<CodeMethod {...code} />} />
        {single ? null : <Text size="sm" tone="muted">{`${capHint(count)}. A fold that drops a duplicate needs a higher one.`}</Text>}
        {working ? <Skeleton label="Combining the returns" shape="table" rows={3} slow={state.slow} /> : null}
      </Stack>
      <StepBar
        label="Combine"
        note={
          <>
            <Text weight="medium">{`${plural(count, "candidate")}, ${single ? "one member" : checkOnly ? "a code method" : methodName(settings.method)}`}</Text>
            <Text size="sm" tone={bad ? "danger" : "muted"}>
              {bad ? "Fix the method's parameters first." : checkOnly ? CODE_NOT_COMBINED : "The results open when the returns are combined. Nothing is saved."}
            </Text>
          </>
        }
      >
        <Button label="Combine the returns" busy={working} disabled={working || count === 0 || bad || checkOnly} onPress={onCombine} />
      </StepBar>
    </>
  );
}
