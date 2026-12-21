import { Icon, type IconName } from "./icons";
import css from "./steps.module.css";
import { Spinner } from "./spinner";

export type StepState = "waiting" | "running" | "done" | "failed" | "skipped";

export interface StepItem {
  id: string;
  label: string;
  state: StepState;
  /** What went wrong, for a failed step: its code and message, shown under the label. */
  error?: string | undefined;
  /** A muted line under the label: when the step was reached. */
  note?: string | undefined;
  /** The written state, when the default word would not fit the step ("Now" for a job's current state). */
  word?: string | undefined;
}

export interface StepsProps {
  /** The list's name for screen readers. */
  label: string;
  steps: readonly StepItem[];
  /** Fewer lines per step: for a long list. */
  dense?: boolean | undefined;
  /** One column at every width: the steps are a sequence read from the top (a change that runs). */
  single?: boolean | undefined;
}

const WORD: Record<StepState, string> = {
  waiting: "Waiting",
  running: "Running",
  done: "Done",
  failed: "Failed",
  skipped: "Skipped",
};

const ICON: Record<Exclude<StepState, "running">, IconName> = {
  waiting: "circle",
  done: "check",
  failed: "alert",
  skipped: "skip",
};

/** A checklist of steps with a state each: the state is always written (Waiting, Running, Done, Failed,
 * Skipped) as well as drawn, so it never rests on colour alone. */
export function Steps({ label, steps, dense = false, single = false }: StepsProps) {
  return (
    <ol className={css.steps} aria-label={label} data-dense={dense || undefined} data-single={single || undefined}>
      {steps.map((step, at) => (
        <li key={step.id} className={css.step} data-state={step.state} aria-current={step.state === "running" ? "step" : undefined}>
          <span className={css.marker} aria-hidden="true">
            {step.state === "running" ? <Spinner /> : <Icon name={ICON[step.state]} size={16} />}
          </span>
          <span className={css.number} aria-hidden="true">
            {at + 1}
          </span>
          <span className={css.text}>
            <span className={css.label}>{step.label}</span>
            {step.error ? <span className={css.error}>{step.error}</span> : null}
            {step.note ? <span className={css.note}>{step.note}</span> : null}
          </span>
          <span className={css.state}>{step.word ?? WORD[step.state]}</span>
        </li>
      ))}
    </ol>
  );
}
