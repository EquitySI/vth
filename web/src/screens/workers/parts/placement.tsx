import { Button } from "../../../design/primitives/controls";
import { Icon, type IconName } from "../../../design/primitives/icons";
import { Select, type Option } from "../../../design/primitives/menu";
import css from "./placement.module.css";
import type { StatusTone } from "../../../design/primitives/statuschip";

// Where a job runs (UX-10): "Run on", in the page's one dropdown style (Auto, this main, then each worker with its state
// chip; a worker that cannot take a job is off and says why), and the line under it that always says, in words, where
// the job goes and why. With several workers ready it asks once: each is a button, and the answer is kept for the job.

export interface PlaceChoice {
  value: string;
  label: string;
  /** The second line: "Ready, 3 of 8 jobs", "Offline: no answer for 2 days". */
  detail: string;
  disabled: boolean;
  /** The worker's state chip; none for Auto and the main. */
  chip: { label: string; tone: StatusTone; icon: IconName } | null;
}

export interface PlacementFieldProps {
  /** "Run on" for a job; a schedule says "Runs on". */
  label?: string | undefined;
  value: string;
  choices: readonly PlaceChoice[];
  onChange: (value: string) => void;
  /** The control sits in a toolbar strip: its label inside it. */
  inline?: boolean | undefined;
  disabled?: boolean | undefined;
  /** The workers are being read: a spinner in the control. */
  busy?: boolean | undefined;
  defaultOpen?: boolean | undefined;
}

export function PlacementField({ label = "Run on", value, choices, onChange, inline, disabled, busy, defaultOpen }: PlacementFieldProps) {
  const options: Option[] = choices.map((choice) => ({
    value: choice.value,
    label: choice.label,
    detail: choice.detail,
    disabled: choice.disabled,
    group: choice.chip ? "Workers" : undefined,
    ...(choice.chip ? { chip: choice.chip } : {}),
  }));
  return <Select label={label} inline={inline} value={value} options={options} onChange={onChange} disabled={disabled} busy={busy} defaultOpen={defaultOpen} />;
}

export type PlacementTone = "info" | "success" | "warning" | "danger" | "muted";

const ICON: Record<PlacementTone, IconName> = { info: "server", success: "check", warning: "alert", danger: "alert", muted: "info" };

export interface PlacementReasonProps {
  /** The sentence, as "Auto: only ready worker, <name>." */
  text: string;
  tone: PlacementTone;
  /** A second, quieter line: who was not asked and who lacks what. */
  aside?: string | null | undefined;
  /** Ask once: the ready workers to choose from. */
  choices?: readonly { value: string; label: string }[] | undefined;
  onChoose?: ((value: string) => void) | undefined;
}

export function PlacementReason({ text, tone, aside, choices, onChoose }: PlacementReasonProps) {
  return (
    <div className={css.reason} data-tone={tone}>
      <p className={css.line} role="status">
        <Icon name={ICON[tone]} size={14} />
        <span>{text}</span>
      </p>
      {choices && choices.length > 0 ? (
        <div className={css.choices} role="group" aria-label="Choose a worker">
          {choices.map((choice) => (
            <Button key={choice.value} size="sm" variant="secondary" icon="server" label={choice.label} context="to run this job" onPress={() => onChoose?.(choice.value)} />
          ))}
        </div>
      ) : null}
      {aside ? <p className={css.aside}>{aside}</p> : null}
    </div>
  );
}
