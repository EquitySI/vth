import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { BuilderOptions, BuilderStep } from "../../design/contract/strategies";
import { EmptyState, Notice, Screen, Skeleton, Spinner, Stack, StepLine, Text } from "../../design/primitives";
import { plural } from "../shared/format";
import { CandidatesStep } from "./CandidatesStep";
import { METHOD_PATH } from "./CodeMethod";
import { CombineStep } from "./CombineStep";
import { CorrelationStep } from "./CorrelationStep";
import { Running } from "./parts";
import { ResultsStep } from "./ResultsStep";
import { SaveDialog } from "./SaveDialog";
import { stepItems, type BuilderAction, type BuilderModel } from "./model";
import type { SaveAction, SaveModel } from "./save";

// S-40: the strategy builder (Spec 16 section 18.37), one view in four steps. A pure view of the choices
// loaded and what the person did with them.

export interface BuilderViewProps {
  /** The alpha library, the datasets, the profiles and the names that exist. */
  state: ScreenState<BuilderOptions>;
  model: BuilderModel;
  save: SaveModel;
  /** The results of `model.fit`, at the results step. */
  results?: ReactNode | undefined;
  dispatch: (action: BuilderAction) => void;
  onSaveAction: (action: SaveAction) => void;
  onSaveConfirm: () => void;
  /** Move to a step; the correlation step runs its check when it has none. */
  onStep: (step: BuilderStep) => void;
  onCorrelate: () => void;
  onFit: () => void;
  onCancel: () => void;
  /** Load the choices again, or the fit the address names. */
  onRetry: () => void;
  onNavigate: (address: string) => void;
}

export function BuilderView(props: BuilderViewProps) {
  const { state, model } = props;
  const data = state.data;
  const subtitle =
    state.status === "loading"
      ? "Loading the alphas, the datasets and the profiles"
      : data && data.choices.library.length > 0 && data.choices.datasets.length > 0
        ? `${model.product === "returns" ? "Returns view" : `${model.dataset}, ${model.profile}`}: ${model.candidates.length === 0 ? "no candidate ticked" : plural(model.candidates.length, "candidate")}`
        : undefined;
  return (
    <Screen
      title="New strategy"
      subtitle={subtitle}
      back={{ label: "Strategies", onPress: () => props.onNavigate("/research/strategies") }}
      aside={state.stale && !state.error ? <Spinner label="Updating the choices" /> : undefined}
    >
      <Body {...props} />
      {props.save.open && model.fit && data ? (
        <SaveDialog save={props.save} names={data.names} run={model.fit.run} dispatch={props.onSaveAction} onConfirm={props.onSaveConfirm} />
      ) : null}
    </Screen>
  );
}

function Body(props: BuilderViewProps) {
  const { state, model, dispatch } = props;
  const data = state.data;
  if (state.status === "loading") {
    return (
      <Stack gap={3}>
        <Skeleton label="Loading the steps" shape="rows" rows={1} />
        <Skeleton label="Loading the alphas" shape="table" rows={10} slow={state.slow} />
      </Stack>
    );
  }
  if (!data) {
    return (
      <Notice tone="danger" title="The builder did not load" action={{ label: "Try again", onPress: props.onRetry }}>
        {state.error?.message ?? "The alphas, the datasets and the profiles did not answer."}
      </Notice>
    );
  }
  if (data.choices.library.length === 0) {
    return (
      <EmptyState icon="flask" title="No alphas yet. Create one with New alpha." action={{ label: "New alpha", onPress: () => props.onNavigate("/research/alphas/new") }}>
        <Text tone="muted">A strategy combines alphas of the library.</Text>
      </EmptyState>
    );
  }
  if (data.choices.datasets.length === 0) {
    return (
      <EmptyState icon="download" title="Download data first" action={{ label: "Download data", onPress: () => props.onNavigate("/research/datasets/download") }}>
        <Text tone="muted">The fit runs every candidate on one dataset, and there is none.</Text>
      </EmptyState>
    );
  }
  const toCandidates = () => props.onStep("candidates");
  return (
    <Stack gap={3}>
      <StepLine label="Steps of the builder" steps={stepItems(model)} current={model.step} onPick={(id) => props.onStep(id as BuilderStep)} />
      <Running model={model} onCancel={props.onCancel} />
      {model.step === "candidates" ? (
        <CandidatesStep
          choices={data.choices}
          model={model}
          dispatch={dispatch}
          onNext={() => props.onStep(model.candidates.length === 1 ? "combine" : "correlation")}
        />
      ) : model.step === "correlation" ? (
        <CorrelationStep
          choices={data.choices}
          model={model}
          dispatch={dispatch}
          onRun={props.onCorrelate}
          onCandidates={toCandidates}
          onNext={() => props.onStep("combine")}
        />
      ) : model.step === "combine" ? (
        <CombineStep model={model} dispatch={dispatch} onFit={props.onFit} onCandidates={toCandidates} onCorrelation={props.onCorrelate} onCodeMethod={() => props.onNavigate(METHOD_PATH)} />
      ) : (
        <ResultsStep
          model={model}
          results={props.results}
          onSave={() => props.onSaveAction({ type: "open" })}
          onCombine={() => props.onStep("combine")}
          onCandidates={toCandidates}
          onRetry={props.onRetry}
        />
      )}
    </Stack>
  );
}
