import { useState, type ComponentProps } from "react";
import { HARNESS_STATE_WORD, type HarnessRow } from "../../design/contract/providers";
import { own } from "../../design/i18n";
import { BottomSheet, GroupList, HarnessBadge, Section, Skeleton, type GroupRow } from "../../design/primitives";
import { harnessIn, levelIn, levelLine, levelName, modelIn, type EngineChoice } from "./modelSheet";

// The model sheet: who answers, in one place. The first step has the harness, its models with a line each and the reasoning
// level (only where the model has one); the harness and the level open a step of their own, where every choice has one line.
// A choice counts at once; Done closes. The computer does not keep a permission level yet, so that row says so.
//
// `useModelSheet` is what stands in the sheet, for New agent, which shows it in the window it already has.

export type ModelStep = "main" | "harness" | "level";

export interface ModelSheetProps {
  harnesses: readonly HarnessRow[];
  value: EngineChoice;
  /** The models of the harness are on their way. */
  loading?: boolean | undefined;
  onEngine: (next: EngineChoice) => void;
  onClose: () => void;
  /** The step it opens at. */
  start?: ModelStep | undefined;
}

export function ModelSheet(props: ModelSheetProps) {
  return <BottomSheet {...useModelSheet(props)} />;
}

export function useModelSheet({ harnesses, value, loading = false, onEngine, onClose: close, start = "main" }: ModelSheetProps): ComponentProps<typeof BottomSheet> {
  const [step, setStep] = useState<ModelStep>(start);
  const harness = harnessIn(harnesses, value.harness);
  const model = modelIn(harness, value.model);
  const back = () => setStep("main");
  const onClose = () => {
    setStep(start);
    close();
  };

  if (step === "harness") {
    return {
      step,
      title: "Harness",
      onClose,
      back,
      done: onClose,
      children: (
        <GroupList
          label="Harness"
          rows={harnesses.map((entry) => ({
            id: entry.id,
            lead: <HarnessBadge harness={entry.id} />,
            title: entry.name,
            second: HARNESS_STATE_WORD[entry.state],
            wrap: true,
            muted: entry.state !== "ready",
            disabled: entry.state !== "ready" && entry.id !== value.harness,
            checked: entry.id === value.harness,
            onPress: () => {
              if (entry.id !== value.harness) {
                const own = modelIn(entry, null);
                onEngine({ harness: entry.id, model: own?.id ?? null, level: levelIn(own, value.level) });
              }
              back();
            },
          }))}
        />
      ),
    };
  }
  if (step === "level" && model) {
    return {
      step,
      title: "Reasoning level",
      subtitle: model.name,
      onClose,
      back,
      done: onClose,
      children: (
        <GroupList
          label="Reasoning level"
          rows={model.levels.map((entry) => ({
            id: entry,
            title: levelName(entry),
            second: levelLine(entry),
            wrap: true,
            checked: entry === value.level,
            onPress: () => {
              onEngine({ ...value, model: model.id, level: entry });
              back();
            },
          }))}
        />
      ),
    };
  }
  const more: GroupRow[] = [
    ...(model && model.levels.length > 0 ? [{ id: "level", title: "Reasoning level", value: value.level === null ? "Default" : levelName(value.level), onPress: () => setStep("level") }] : []),
    { id: "permission", title: "Permissions", value: "Not available yet" },
  ];
  return {
    step: "main",
    title: "Model and permissions",
    onClose,
    done: onClose,
    children: (
      <>
        <GroupList
          label="Harness"
          rows={[
            {
              id: "harness",
              lead: <HarnessBadge harness={value.harness} />,
              title: harness?.name ?? value.harness,
              second: harness ? HARNESS_STATE_WORD[harness.state] : undefined,
              wrap: true,
              openLabel: "Switch harness",
              onPress: () => setStep("harness"),
            },
          ]}
        />
        {harness && harness.models.length > 0 ? (
          <Section label="Model">
            <GroupList
              label="Model"
              rows={harness.models.map((entry) => ({
                id: entry.id,
                title: entry.name,
                second: entry.note === null ? undefined : own(entry.note),
                wrap: true,
                checked: entry.id === model?.id,
                onPress: () => onEngine({ ...value, model: entry.id, level: levelIn(entry, value.level) }),
              }))}
            />
          </Section>
        ) : loading ? (
          <Skeleton label="Loading models" shape="grouped" rows={3} />
        ) : null}
        <GroupList label="How it works" rows={more} />
      </>
    ),
  };
}
