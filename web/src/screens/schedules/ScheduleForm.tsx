import type { Repeat } from "../../design/contract/schedules";
import { Button, Checkbox, Dialog, Notice, RowList, Segmented, Select, Skeleton, Stack, Switch, Text, TextArea, TextField } from "../../design/primitives";
import { utcText } from "./format";
import { PROMPT_LIMIT, formProblems, type EveryUnit, type ScheduleFormState, type TriggerKind } from "./schedules";

// The New and Edit form (PC, Spec 16 section 18.23): the bot, a name, the task, when it runs (once, every N minutes
// or hours, or a time that repeats) with the next runs previewed under it, and the rest under More. A cron trigger,
// made at the terminal or by a bot, shows its words and no editor (D-133). Save stays off until the form passes the
// rules and the preview found no problem with the trigger.

export interface ScheduleFormProps {
  form: ScheduleFormState;
  bots: readonly { id: string; name: string }[];
  harnesses: readonly string[];
  onField: (change: Partial<ScheduleFormState>) => void;
  onSave: () => void;
  onClose: () => void;
}

const KINDS: { value: TriggerKind; label: string }[] = [
  { value: "once", label: "Once" },
  { value: "interval", label: "Every" },
  { value: "repeat", label: "Repeats" },
];

const UNITS: { value: EveryUnit; label: string }[] = [
  { value: "m", label: "minutes" },
  { value: "h", label: "hours" },
];

const REPEATS: { value: Repeat; label: string }[] = [
  { value: "daily", label: "Daily" },
  { value: "weekdays", label: "Weekdays" },
  { value: "weekly", label: "Weekly" },
  { value: "monthly", label: "Monthly" },
];

const DAYS: { value: number; label: string }[] = [
  { value: 1, label: "Mon" },
  { value: 2, label: "Tue" },
  { value: 3, label: "Wed" },
  { value: 4, label: "Thu" },
  { value: 5, label: "Fri" },
  { value: 6, label: "Sat" },
  { value: 0, label: "Sun" },
];

function problemOf(form: ScheduleFormState, field: string): string | undefined {
  return form.problems.find((problem) => problem.field === field)?.message;
}

function TriggerFields({ form, onField }: Pick<ScheduleFormProps, "form" | "onField">) {
  const trigger = problemOf(form, "trigger") ?? (form.preview.status === "error" ? form.preview.message : undefined);
  if (form.kind === "cron") {
    return (
      <Stack gap={2} align="start">
        <Text weight="medium">When</Text>
        <Text>{form.cron}</Text>
        <Text size="sm" tone="muted">Set at the terminal. It stays as it is unless you pick another kind.</Text>
        <Button variant="secondary" label="Change" onPress={() => onField({ kind: "repeat" })} />
      </Stack>
    );
  }
  return (
    <Stack gap={3}>
      <Segmented label="When" value={form.kind} options={KINDS} onChange={(value) => onField({ kind: value as TriggerKind })} />
      {form.kind === "once" ? (
        <TextField label="Date and time" value={form.at} onChange={(at) => onField({ at })} placeholder="2026-12-10 09:00" mono error={trigger} />
      ) : null}
      {form.kind === "interval" ? (
        <Stack direction="row" gap={2} align="start" wrap>
          <TextField label="Every" value={form.every} onChange={(every) => onField({ every })} inputMode="numeric" hint="At least 5 minutes." error={trigger} />
          <Select label="Unit" value={form.unit} options={UNITS} onChange={(unit) => onField({ unit: unit as EveryUnit })} />
        </Stack>
      ) : null}
      {form.kind === "repeat" ? (
        <Stack gap={3}>
          <Stack direction="row" gap={2} align="start" wrap>
            <Select label="Repeats" value={form.repeat} options={REPEATS} onChange={(repeat) => onField({ repeat: repeat as Repeat })} />
            {form.repeat === "monthly" ? <TextField label="Day of the month" value={form.monthDay} onChange={(monthDay) => onField({ monthDay })} inputMode="numeric" /> : null}
            <TextField label="Time" value={form.time} onChange={(time) => onField({ time })} placeholder="08:00" mono error={trigger} />
          </Stack>
          {form.repeat === "weekly" ? (
            <Stack direction="row" gap={3} wrap>
              {DAYS.map((day) => (
                <Checkbox
                  key={day.value}
                  label={day.label}
                  checked={form.weekdays.includes(day.value)}
                  onChange={(checked) => onField({ weekdays: checked ? [...form.weekdays, day.value] : form.weekdays.filter((one) => one !== day.value) })}
                />
              ))}
            </Stack>
          ) : null}
        </Stack>
      ) : null}
      {form.kind === "interval" ? null : <TextField label="Time zone" value={form.timezone} onChange={(timezone) => onField({ timezone })} mono placeholder="Asia/Ho_Chi_Minh" />}
    </Stack>
  );
}

function NextRuns({ form }: { form: ScheduleFormState }) {
  const { preview } = form;
  if (preview.status === "idle") {
    return <Text size="sm" tone="muted">The next runs show here when the time is complete.</Text>;
  }
  if (preview.status === "loading") {
    return <Skeleton label="Working out the next runs" rows={2} />;
  }
  if (preview.status === "error") {
    return null;
  }
  return (
    <Stack gap={2}>
      <Text weight="medium">{`Next runs: ${preview.text}`}</Text>
      <RowList label="Next runs" items={preview.times.map((time) => ({ id: time, primary: utcText(time) }))} />
    </Stack>
  );
}

export function ScheduleForm({ form, bots, harnesses, onField, onSave, onClose }: ScheduleFormProps) {
  const problems = formProblems(form);
  const edit = form.mode === "edit";
  const remaining = PROMPT_LIMIT - form.prompt.length;
  return (
    <Dialog
      title={edit ? "Edit schedule" : "New schedule"}
      icon="calendar"
      onClose={onClose}
      actions={
        <>
          <Button variant="ghost" label="Cancel" onPress={onClose} />
          <Button label={edit ? "Save" : "Create"} busy={form.sending} disabled={problems.length > 0 || form.sending} onPress={onSave} />
        </>
      }
    >
      <Stack gap={4}>
        {form.refusal ? (
          <Notice tone="danger" title="The schedule was not saved">
            {form.refusal}
          </Notice>
        ) : null}
        {edit ? null : (
          <Select
            label="Agent"
            value={form.bot}
            onChange={(bot) => onField({ bot })}
            options={[{ value: "", label: "Pick an agent" }, ...bots.map((bot) => ({ value: bot.id, label: bot.name }))]}
            error={problemOf(form, "bot")}
          />
        )}
        <TextField label="Name" value={form.name} onChange={(name) => onField({ name })} error={problemOf(form, "name")} />
        <TextArea
          label="Task"
          value={form.prompt}
          onChange={(prompt) => onField({ prompt })}
          rows={4}
          hint="Each run opens a new chat with the agent and sends this."
          counter={`${form.prompt.length.toLocaleString("en-US")} / ${PROMPT_LIMIT.toLocaleString("en-US")} characters`}
          error={remaining < 0 ? `Use at most ${PROMPT_LIMIT.toLocaleString("en-US")} characters.` : problemOf(form, "prompt")}
        />
        <TriggerFields form={form} onField={onField} />
        {form.kind === "cron" ? null : <NextRuns form={form} />}
        <Button
          variant="link"
          label={form.advanced ? "Hide more" : "More"}
          icon={form.advanced ? "chevronUp" : "chevronDown"}
          pressed={form.advanced}
          onPress={() => onField({ advanced: !form.advanced })}
        />
        {form.advanced ? (
          <Stack gap={3}>
            <Select
              label="Harness"
              value={form.harness}
              onChange={(harness) => onField({ harness })}
              options={[{ value: "", label: "The agent's own" }, ...harnesses.map((harness) => ({ value: harness, label: harness }))]}
            />
            <Select
              label="Missed runs"
              value={form.misfire}
              onChange={(misfire) => onField({ misfire: misfire as "run-once" | "skip" })}
              options={[
                { value: "run-once", label: "Run once when the PC is back" },
                { value: "skip", label: "Skip missed runs" },
              ]}
            />
            <TextField label="Catch-up window" value={form.catchup} onChange={(catchup) => onField({ catchup })} mono hint="How late a missed run may still start, such as 6h." />
            <TextField label="Timeout" value={form.timeout} onChange={(timeout) => onField({ timeout })} mono hint="A run that takes longer is stopped, such as 30m." />
            {edit ? null : <Switch label="Start paused" checked={form.paused} onChange={(paused) => onField({ paused })} />}
          </Stack>
        ) : null}
      </Stack>
    </Dialog>
  );
}
