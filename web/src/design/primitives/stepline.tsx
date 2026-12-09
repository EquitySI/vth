import { useDevice } from "./device";
import { Icon } from "./icons";
import css from "./stepline.module.css";

// The steps of a flow on one line, each a place to go back to. What a step has, or lacks, is written under its
// name, so nothing rests on colour: a step that needs an earlier one cannot be pressed and says what it needs.

export interface StepLineItem {
  id: string;
  label: string;
  /** "6 ticked", "Run again", "Needs a fit". */
  note: string;
  state: "done" | "todo" | "stale" | "locked" | "skipped";
}

export interface StepLineProps {
  /** The list's name for screen readers: "Steps of the builder". */
  label: string;
  steps: readonly StepLineItem[];
  current: string;
  onPick: (id: string) => void;
}

export function StepLine({ label, steps, current, onPick }: StepLineProps) {
  const { platform } = useDevice();
  return (
    <nav className={css.wrap} aria-label={label}>
      <ol className={css.steps} data-touch={platform === "app" || undefined}>
        {steps.map((step, at) => (
          <li key={step.id} className={css.item}>
            <button
              type="button"
              className={css.step}
              data-state={step.state}
              aria-current={step.id === current ? "step" : undefined}
              disabled={step.state === "locked" || step.state === "skipped"}
              onClick={() => onPick(step.id)}
            >
              <span className={css.mark} aria-hidden="true">
                {step.state === "done" ? <Icon name="check" size={14} /> : step.state === "stale" ? <Icon name="alert" size={14} /> : at + 1}
              </span>
              <span className={css.text}>
                <span className={css.label}>{step.label}</span> <span className={css.note}>{step.note}</span>
              </span>
            </button>
          </li>
        ))}
      </ol>
    </nav>
  );
}
