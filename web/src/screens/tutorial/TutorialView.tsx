import { useState } from "react";
import type { TutorialProgress, TutorialStep } from "../../design/contract/tutorial";
import { Badge, Button, Card, Checkbox, Code, Notice, ProgressBar, RowList, Screen, Stack, Text } from "../../design/primitives";
import { STEPS } from "./steps";
import { STATUS_WORDS, doneCount, statusOf, type StepStatus } from "./tutorial";

// S-33: the Tutorial (Spec 16 section 18.30), PC only. Five steps from data to paper trading: each has its status
// in words, what to do, what you will see, the same step as a command, and a button that opens the real screen.
// It is static content: it has no loading, empty or error state. Only the person's ticks are state.

export interface TutorialViewProps {
  progress: TutorialProgress;
  onOpen: (address: string) => void;
  onTick: (id: TutorialStep["id"], done: boolean) => void;
  onReset: () => void;
  /** The steps shipped with the build; the view draws these. */
  steps?: readonly TutorialStep[] | undefined;
}

const TONE: Record<StepStatus, "success" | "info" | "muted"> = { done: "success", next: "info", todo: "muted" };
const ICON: Record<StepStatus, "check" | "play" | "circle"> = { done: "check", next: "play", todo: "circle" };

function StepCard({
  step,
  number,
  status,
  onOpen,
  onTick,
}: {
  step: TutorialStep;
  number: number;
  status: StepStatus;
  onOpen: (address: string) => void;
  onTick: (done: boolean) => void;
}) {
  const [shown, setShown] = useState(false);
  // A step that is done keeps its summary and its button; what to do, what you will see and the command come
  // back with "Show details", so the step still to do is the one in view.
  const detail = status !== "done" || shown;
  return (
    <Card
      title={`${number}. ${step.title}`}
      tone={status === "next" ? "raised" : "default"}
      actions={<Badge label={STATUS_WORDS[status]} tone={TONE[status]} icon={ICON[status]} />}
    >
      <Stack gap={4}>
        <Text>{step.summary}</Text>
        {detail ? (
          <>
            <RowList label={`How to do step ${number}`} items={step.how.map((line, index) => ({ id: `${step.id}-${index}`, primary: `${index + 1}. ${line}` }))} />
            <Text tone="muted">{`You will see: ${step.result}`}</Text>
            <Stack gap={1}>
              <Text size="sm" tone="muted">The same step in a terminal</Text>
              <Code label={`Step ${number} in a terminal`}>{step.command}</Code>
            </Stack>
          </>
        ) : null}
        <Stack direction="row" gap={3} align="center" wrap>
          <Button
            variant={status === "next" ? "primary" : "secondary"}
            icon="external"
            label={step.open}
            onPress={() => onOpen(step.address)}
          />
          {step.help ? <Button variant="link" label={step.help.label} onPress={() => onOpen(step.help?.address ?? step.address)} /> : null}
          <Checkbox label={`I did step ${number}`} checked={status === "done"} onChange={onTick} />
          {status === "done" ? (
            <Button variant="ghost" size="sm" label="Show details" context={`of step ${number}`} pressed={shown} onPress={() => setShown(!shown)} />
          ) : null}
        </Stack>
      </Stack>
    </Card>
  );
}

export function TutorialView({ progress, onOpen, onTick, onReset, steps = STEPS }: TutorialViewProps) {
  const done = doneCount(progress);
  const total = steps.length;
  const finished = done === total;
  return (
    <Screen
      title="Tutorial"
      subtitle="Five steps from data to paper trading. Each button opens the real screen."
      aside={<Button variant="ghost" icon="refresh" label="Start over" disabled={done === 0} onPress={onReset} />}
    >
      <Card title="Your progress">
        <Stack gap={3}>
          <ProgressBar label="Steps done" value={done / total} tone={finished ? "success" : "accent"} />
          <Text weight="medium">{`${done} of ${total} steps done`}</Text>
          <Text size="sm" tone="muted">Tick a step when you have done it. This device remembers what you ticked.</Text>
        </Stack>
      </Card>
      {finished ? (
        <Notice tone="success" title="All five steps are done" action={{ label: "Open Paper", onPress: () => onOpen("/paper") }}>
          You went from data to a paper session. Open any step again, or start over to go through them once more.
        </Notice>
      ) : null}
      {steps.map((step, index) => (
        <StepCard
          key={step.id}
          step={step}
          number={index + 1}
          status={statusOf(progress, step.id)}
          onOpen={onOpen}
          onTick={(isDone) => onTick(step.id, isDone)}
        />
      ))}
    </Screen>
  );
}
