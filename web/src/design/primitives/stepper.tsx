import { Icon } from "./icons";
import css from "./stepper.module.css";

// The steps of a flow on one line, none of them a button: where the person is, what is done and what was skipped. Each
// step is written as well as drawn (Done, Current, Skipped), so nothing rests on colour. A flow with a step that does
// not apply to it (a venue that asks for no code) marks that step Skipped.

export type StepperState = "done" | "current" | "todo" | "skipped";

export interface StepperStep {
  id: string;
  label: string;
  state: StepperState;
}

export interface StepperProps {
  /** The list's name for screen readers: "Steps of a new connection". */
  label: string;
  steps: readonly StepperStep[];
}

const WORD: Record<StepperState, string> = { done: "Done", current: "Current", todo: "Next", skipped: "Skipped" };

export function Stepper({ label, steps }: StepperProps) {
  return (
    <ol className={css.steps} aria-label={label}>
      {steps.map((step, at) => (
        <li key={step.id} className={css.step} data-state={step.state} aria-current={step.state === "current" ? "step" : undefined}>
          <span className={css.mark} aria-hidden="true">
            {step.state === "done" ? <Icon name="check" size={14} /> : step.state === "skipped" ? <Icon name="skip" size={14} /> : at + 1}
          </span>
          <span className={css.text}>
            <span className={css.label}>{step.label}</span>
            <span className={css.word}>{WORD[step.state]}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}
