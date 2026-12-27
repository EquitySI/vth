import { own } from "../../design/i18n";
import { BottomSheet, Button, Checkbox, Dialog, GroupList, Notice, OneWindow, Segmented, Select, Skeleton, Stack, Switch, Text, TextArea, TextField, useT } from "../../design/primitives";
import { formatCount } from "../shared/format";
import { DAYS, NAME_LIMIT, TASK_LIMIT, nextStep, oftenText, previewOf, problemsOf, whenOf, type Day, type Repeat, type ScheduleForm, type WhenKind } from "./addSchedule";
import { utcText } from "./format";

// New schedule as a sheet: which agent, what it should do, and when, with the next runs the computer works out. An agent's
// task only: a command is registered and scheduled on the computer. Closing the sheet keeps what was typed. The question whether
// it may run often stands in the same window: after its Yes the computer can answer at once, and a window of its own would then be
// taken away while it still slides in.

export interface AddScheduleSheetProps {
  form: ScheduleForm;
  agents: readonly { id: string; name: string }[];
  onField: (change: Partial<ScheduleForm>) => void;
  /** Create, or the Yes of the question. */
  onSave: (said: boolean) => unknown;
  onClose: () => void;
}

const KINDS: { value: WhenKind; label: string }[] = [
  { value: "once", label: "Once" },
  { value: "interval", label: "Every" },
  { value: "repeat", label: "Repeats" },
];
const UNITS = [
  { value: "m", label: "minutes" },
  { value: "h", label: "hours" },
];
const REPEATS: { value: Repeat; label: string }[] = [
  { value: "daily", label: "Daily" },
  { value: "weekdays", label: "Weekdays" },
  { value: "weekly", label: "Weekly" },
  { value: "monthly", label: "Monthly" },
];
const DAY_WORD: Record<Day, string> = { mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun" };

function When({ form, error, onField }: { form: ScheduleForm; error: string | undefined; onField: AddScheduleSheetProps["onField"] }) {
  const t = useT();
  const off = form.sending;
  return (
    <Stack gap={3}>
      <Segmented label="When" value={form.kind} options={KINDS} onChange={(value) => onField({ kind: value as WhenKind })} />
      {form.kind === "once" ? <TextField label={t("Date and time")} value={form.at} onChange={(at) => onField({ at })} placeholder="2026-12-10 09:00" error={error} disabled={off} /> : null}
      {form.kind === "interval" ? (
        <>
          <TextField label={t("Every")} value={form.every} onChange={(every) => onField({ every })} inputMode="numeric" hint="At least 5 minutes." error={error} disabled={off} />
          <Select label="Unit" value={form.unit} options={UNITS} onChange={(unit) => onField({ unit: unit === "h" ? "h" : "m" })} disabled={off} />
        </>
      ) : null}
      {form.kind === "repeat" ? (
        <>
          <Select label="Repeats" value={form.repeat} options={REPEATS} onChange={(repeat) => onField({ repeat: repeat as Repeat })} disabled={off} />
          {form.repeat === "weekly" ? (
            <Stack direction="row" gap={3} wrap>
              {DAYS.map((day) => (
                <Checkbox
                  key={day}
                  label={DAY_WORD[day]}
                  checked={form.days.includes(day)}
                  onChange={(checked) => onField({ days: checked ? [...form.days, day] : form.days.filter((one) => one !== day) })}
                />
              ))}
            </Stack>
          ) : null}
          {form.repeat === "monthly" ? <TextField label={t("Day of the month")} value={form.monthDay} onChange={(monthDay) => onField({ monthDay })} inputMode="numeric" disabled={off} /> : null}
          <TextField label={t("Time")} value={form.time} onChange={(time) => onField({ time })} placeholder="08:00" error={error} disabled={off} />
        </>
      ) : null}
      {form.kind === "interval" ? null : <TextField label={t("Time zone")} value={form.zone} onChange={(zone) => onField({ zone })} placeholder="Asia/Ho_Chi_Minh" disabled={off} />}
    </Stack>
  );
}

function NextRuns({ form }: { form: ScheduleForm }) {
  if (whenOf(form) === null) {
    return <Text size="sm" tone="muted">The next runs show here when the time is complete.</Text>;
  }
  const info = previewOf(form);
  if (info === null) {
    return form.preview.is === "refused" ? null : <Skeleton label="Working out the next runs" rows={2} />;
  }
  return (
    <Stack gap={2}>
      <Text size="sm" tone="muted">{info.trigger_text}</Text>
      <GroupList label="Next runs" rows={info.next_runs.map((at) => ({ id: at, title: utcText(at), slim: true }))} />
    </Stack>
  );
}

export function AddScheduleSheet(props: AddScheduleSheetProps) {
  return (
    <OneWindow>
      <FormOrQuestion {...props} />
    </OneWindow>
  );
}

function FormOrQuestion({ form, agents, onField, onSave, onClose }: AddScheduleSheetProps) {
  const t = useT();
  const problems = problemsOf(form);
  const step = nextStep(form, false);
  const shown = form.tried ? problems : {};
  const runs = previewOf(form)?.fires_per_day ?? 0;
  if (form.asking) {
    const back = () => onField({ asking: false });
    return (
      <Dialog
        title="It runs often"
        icon="calendar"
        onClose={back}
        actions={
          <>
            <Button variant="ghost" label="No" onPress={back} />
            <Button label="Add it" onPress={() => onSave(true)} />
          </>
        }
      >
        <Text>{oftenText(runs)}</Text>
      </Dialog>
    );
  }
  return (
    <BottomSheet
      title="New schedule"
      onClose={onClose}
      dismissible={!form.sending}
      footer={<Button variant="primary" fill label={form.failure ? "Try again" : "Create"} busy={form.sending} disabled={form.sending || step.is === "wait"} onPress={() => onSave(false)} />}
    >
      <Stack gap={4}>
        {form.failure ? (
          <Notice tone={form.failure.open ? "warning" : "danger"} title={form.failure.open ? "Not confirmed" : "The schedule was not added"}>
            {form.failure.text}
          </Notice>
        ) : null}
        <Select
          label="Agent"
          value={form.agent}
          onChange={(agent) => onField({ agent })}
          options={[{ value: "", label: "Pick an agent" }, ...agents.map((agent) => ({ value: agent.id, label: own(agent.name) }))]}
          error={shown.agent}
          disabled={form.sending}
        />
        <TextField label={t("Name")} value={form.name} onChange={(name) => onField({ name })} error={shown.name} disabled={form.sending} maxLength={NAME_LIMIT} />
        <TextArea
          label={t("Task")}
          value={form.task}
          onChange={(task) => onField({ task })}
          rows={4}
          hint="Each run opens a new chat with the agent and sends this."
          counter={form.task.length > TASK_LIMIT * 0.9 ? `${formatCount(form.task.length)} of ${formatCount(TASK_LIMIT)} characters` : undefined}
          error={shown.task}
          disabled={form.sending}
        />
        <When form={form} error={shown.when ?? (form.preview.is === "refused" ? form.preview.text : undefined)} onField={onField} />
        <NextRuns form={form} />
        <Switch label="Start paused" checked={form.paused} onChange={(paused) => onField({ paused })} disabled={form.sending} />
        <Text size="sm" tone="muted">Commands, the harness and missed runs are set on the computer.</Text>
      </Stack>
    </BottomSheet>
  );
}
