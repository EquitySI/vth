import type { ReactNode } from "react";
import { Button, EmptyState, Notice, Skeleton, Text } from "../../design/primitives";
import { plural } from "../shared/format";
import { ReturnsResults } from "../strategy-shared/ReturnsResults";
import { StepBar } from "./parts";
import { ReturnsNote } from "./ReturnsNote";
import type { ReturnsState } from "./ReturnsPanel";
import { fitChanges, listed, type BuilderModel } from "./model";

// Step 4: the results of the fit (the shared view, passed in), then Save. Of a Returns view: its combination, never saved.

export interface ResultsStepProps {
  model: BuilderModel;
  /** The results of `model.fit`: StrategyResultsPanel in the app, the pure view in the gallery. */
  results: ReactNode;
  onSave: () => void;
  onCombine: () => void;
  onCandidates: () => void;
  onRetry: () => void;
}

export function ResultsStep({ model, results, onSave, onCombine, onCandidates, onRetry }: ResultsStepProps) {
  const fit = model.fit;
  if (!fit) {
    if (model.fitError) {
      return (
        <Notice
          tone="danger"
          title={`The fit ${model.fitRun ?? ""} did not load`}
          action={{ label: "Try again", onPress: onRetry }}
          secondaryAction={{ label: "Start from the candidates", onPress: onCandidates }}
        >
          {model.fitError.message}
        </Notice>
      );
    }
    return model.fitRun ? (
      <Skeleton label="Loading the fit" shape="chart" />
    ) : (
      <EmptyState icon="chart" title="No fit yet" action={{ label: "Go to Combine", onPress: onCombine }}>
        <Text tone="muted">Fit the candidates to see the results.</Text>
      </EmptyState>
    );
  }
  const changes = fitChanges(model);
  return (
    <>
      {changes.length > 0 ? (
        <Notice tone="warning" title="These results are out of date" action={{ label: "Go to Combine", onPress: onCombine }}>
          {`You changed ${listed(changes)} after this fit. What you see, and what Save keeps, is the fit ${fit.run} of the earlier choices. Fit again for the new ones.`}
        </Notice>
      ) : null}
      {results}
      <StepBar
        label="Save"
        note={
          <>
            <Text weight="medium">{`Fit ${fit.run}`}</Text>
            <Text size="sm" tone="muted">{`${plural(fit.members.length, "member")} of ${plural(fit.candidates.length, "candidate")} on ${fit.data.dataset}`}</Text>
          </>
        }
      >
        <Button label="Save as strategy" popup="dialog" onPress={onSave} />
      </StepBar>
    </>
  );
}

/** The combination of what is chosen now. A refusal stands on the Combine step, which this one leads to. */
export function ReturnsResultsStep({ state, onCombine, onMakeStrategy }: { state: ReturnsState; onCombine: () => void; onMakeStrategy: () => void }) {
  if (state.status === "loading") {
    return <Skeleton label="Combining the returns" shape="chart" slow={state.slow} />;
  }
  if (state.status !== "ready" || !state.view.combined) {
    return (
      <EmptyState icon="chart" title="Combine the returns first" action={{ label: "Go to Combine", onPress: onCombine }}>
        <Text tone="muted">The results are of the target, the candidates and the method that are chosen now.</Text>
      </EmptyState>
    );
  }
  return (
    <>
      <ReturnsNote combined />
      <ReturnsResults view={state.view} combined={state.view.combined} onMakeStrategy={onMakeStrategy} />
    </>
  );
}
