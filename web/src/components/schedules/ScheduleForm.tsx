import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";
import { ApiError, errorText } from "../../api/cli";
import { chatHarnessesList } from "../../api/commands";
import { scheduleAdd, scheduleEdit, schedulePreview } from "../../api/schedules";
import type {
  ScheduleDetail,
  ScheduleEditInput,
  ScheduleMisfire,
  SchedulePreview,
  ScheduleSaveResult,
  ScheduleSession,
} from "../../api/schedules-types";
import { Modal } from "../ui";
import {
  TriggerPicker,
  type TriggerState,
  browserTimeZone,
  defaultTriggerState,
  formatInZone,
  formatMinutes,
  sameTriggerState,
  toTriggerInput,
  triggerStateFrom,
  triggerZone,
} from "./TriggerPicker";

export interface ScheduleFormProps {
  bot: string;
  schedule?: ScheduleDetail;
  onClose: () => void;
  onSaved: (result: ScheduleSaveResult) => void;
}

interface FormState {
  id: string;
  idEdited: boolean;
  name: string;
  prompt: string;
  trigger: TriggerState;
  session: ScheduleSession;
  harness: string;
  model: string;
  misfire: ScheduleMisfire;
  catchup: string;
  timeout: string;
  paused: boolean;
}

const PROMPT_LIMIT = 8000;

function slugifyId(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 32)
    .replace(/-+$/, "");
}

function validId(id: string): boolean {
  return /^[a-z][a-z0-9-]{1,31}$/.test(id) && !id.endsWith("-") && !id.includes("--");
}

function durationMinutes(text: string): number | null {
  const match = /^([1-9][0-9]{0,5})([mhd])$/.exec(text.trim());
  if (!match) return null;
  const digits = match[1];
  const unit = match[2];
  if (!digits || !unit) return null;
  const factor = unit === "h" ? 60 : unit === "d" ? 1440 : 1;
  return Number(digits) * factor;
}

function initialForm(schedule?: ScheduleDetail): FormState {
  if (schedule) {
    return {
      id: schedule.id,
      idEdited: true,
      name: schedule.name,
      prompt: schedule.prompt,
      trigger: triggerStateFrom(schedule.trigger),
      session: schedule.session,
      harness: schedule.harness ?? "",
      model: schedule.model ?? "",
      misfire: schedule.misfire,
      catchup: formatMinutes(schedule.catchup_minutes),
      timeout: formatMinutes(schedule.timeout_minutes),
      paused: !schedule.enabled,
    };
  }
  return {
    id: "",
    idEdited: false,
    name: "",
    prompt: "",
    trigger: defaultTriggerState(),
    session: "new",
    harness: "",
    model: "",
    misfire: "run-once",
    catchup: "6h",
    timeout: "30m",
    paused: false,
  };
}

/** The new/edit schedule form of Spec 32 12.4. */
export function ScheduleForm({ bot, schedule, onClose, onSaved }: ScheduleFormProps) {
  const uid = useId();
  const [form, setForm] = useState<FormState>(() => initialForm(schedule));
  const [preview, setPreview] = useState<SchedulePreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewInvalid, setPreviewInvalid] = useState(false);
  const [saving, setSaving] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const harnessesQuery = useQuery({
    queryKey: ["chat-harnesses"],
    queryFn: chatHarnessesList,
    staleTime: 60_000,
  });
  const readyHarnesses = (harnessesQuery.data ?? []).filter((h) => h.status === "ready");

  const triggerKey = JSON.stringify(toTriggerInput(form.trigger));
  useEffect(() => {
    const input = toTriggerInput(form.trigger);
    if (!input) {
      setPreview(null);
      setPreviewError(null);
      setPreviewInvalid(false);
      return;
    }
    let cancelled = false;
    setPreviewError(null);
    setPreviewInvalid(false);
    const timer = window.setTimeout(() => {
      void schedulePreview(input, 5).then(
        (result) => {
          if (!cancelled) setPreview(result);
        },
        (err: unknown) => {
          if (cancelled) return;
          setPreview(null);
          setPreviewError(errorText(err));
          setPreviewInvalid(err instanceof ApiError && err.kind === "SCHEDULE_INVALID");
        },
      );
    }, 400);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // `triggerKey` is the serialized argv input; the trigger object itself is fresh each render.
  }, [triggerKey]);

  const update = (patch: Partial<FormState>) => setForm((prev) => ({ ...prev, ...patch }));
  const changeName = (name: string) =>
    setForm((prev) => ({ ...prev, name, ...(prev.idEdited ? {} : { id: slugifyId(name) }) }));

  const buildPatch = (): ScheduleEditInput => {
    if (!schedule) return {};
    const patch: ScheduleEditInput = {};
    const name = form.name.trim();
    if (name !== schedule.name) patch.name = name;
    if (form.prompt !== schedule.prompt) patch.prompt = form.prompt;
    if (!sameTriggerState(form.trigger, triggerStateFrom(schedule.trigger))) {
      const trigger = toTriggerInput(form.trigger);
      if (trigger) patch.trigger = trigger;
    }
    if (form.session !== schedule.session) patch.session = form.session;
    const harness = form.harness.trim();
    if (harness !== (schedule.harness ?? "")) {
      if (harness) patch.harness = harness;
      else patch.clearHarness = true;
    }
    const model = form.model.trim();
    if (model !== (schedule.model ?? "")) {
      if (model) patch.model = model;
      else patch.clearModel = true;
    }
    if (form.misfire !== schedule.misfire) patch.misfire = form.misfire;
    if (durationMinutes(form.catchup) !== schedule.catchup_minutes) patch.catchup = form.catchup.trim();
    if (durationMinutes(form.timeout) !== schedule.timeout_minutes) patch.timeout = form.timeout.trim();
    return patch;
  };

  const patch = buildPatch();
  const triggerReady = toTriggerInput(form.trigger) !== null;
  const changed = Object.keys(patch).length > 0;
  const canSubmit =
    !saving &&
    triggerReady &&
    !previewInvalid &&
    form.prompt.trim().length > 0 &&
    (schedule ? changed : validId(form.id.trim()));

  const submit = async () => {
    if (!canSubmit) return;
    const trigger = toTriggerInput(form.trigger);
    if (!trigger) return;
    setSaving(true);
    setSubmitError(null);
    try {
      const result = schedule
        ? await scheduleEdit(bot, schedule.id, patch)
        : await scheduleAdd({
            bot,
            id: form.id.trim(),
            prompt: form.prompt,
            name: form.name.trim() || undefined,
            trigger,
            session: form.session,
            harness: form.harness.trim() || undefined,
            model: form.model.trim() || undefined,
            misfire: form.misfire,
            catchup: form.catchup.trim(),
            timeout: form.timeout.trim(),
            paused: form.paused || undefined,
          });
      onSaved(result);
    } catch (err) {
      setSubmitError(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  const previewZone = preview
    ? triggerZone(preview.trigger)
    : form.trigger.kind === "interval"
      ? browserTimeZone()
      : form.trigger.tz;

  return (
    <Modal
      title={schedule ? `Edit schedule ${schedule.id}` : "New schedule"}
      onClose={onClose}
      width={760}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void submit()}
            disabled={!canSubmit}
          >
            {saving ? "Saving..." : schedule ? "Save" : "Create"}
          </button>
        </>
      }
    >
      <div data-testid="schedule-form" className="flex flex-col gap-4">
        {!schedule && (
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="flex flex-col gap-1 text-xs text-muted" htmlFor={`${uid}-id`}>
              <span>Id</span>
              <input
                id={`${uid}-id`}
                type="text"
                className="input font-mono"
                value={form.id}
                onChange={(e) => update({ id: e.target.value, idEdited: true })}
              />
            </label>
            <label className="flex flex-col gap-1 text-xs text-muted" htmlFor={`${uid}-name`}>
              <span>Name</span>
              <input
                id={`${uid}-name`}
                type="text"
                className="input"
                maxLength={64}
                value={form.name}
                onChange={(e) => changeName(e.target.value)}
              />
            </label>
          </div>
        )}

        {!schedule && form.id.length > 0 && !validId(form.id) && (
          <p className="text-[11px] text-warn">
            Use 2 to 32 lower-case letters, digits and single hyphens, starting with a letter.
          </p>
        )}

        {schedule && (
          <label className="flex flex-col gap-1 text-xs text-muted" htmlFor={`${uid}-name`}>
            <span>Name</span>
            <input
              id={`${uid}-name`}
              type="text"
              className="input"
              maxLength={64}
              value={form.name}
              onChange={(e) => update({ name: e.target.value })}
            />
          </label>
        )}

        <div className="flex flex-col gap-1">
          <label className="text-xs text-muted" htmlFor={`${uid}-prompt`}>
            Prompt
          </label>
          <textarea
            id={`${uid}-prompt`}
            className="input min-h-28 resize-y font-mono text-xs"
            maxLength={PROMPT_LIMIT}
            value={form.prompt}
            onChange={(e) => update({ prompt: e.target.value })}
          />
          <span className="text-right text-[11px] text-muted">
            {form.prompt.length} / 8 000 characters
          </span>
        </div>

        <TriggerPicker
          value={form.trigger}
          onChange={(trigger) => update({ trigger })}
          error={previewError}
        />

        {preview && (
          <div>
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">Next runs</h3>
            <ul
              data-testid="form-next-runs"
              aria-live="polite"
              className="flex flex-col gap-0.5 font-mono text-xs"
            >
              {preview.next_runs.map((time) => (
                <li key={time}>{formatInZone(time, previewZone)}</li>
              ))}
            </ul>
          </div>
        )}

        <fieldset className="flex flex-col gap-1.5">
          <legend className="mb-1 text-xs text-muted">Session</legend>
          <label className="flex items-center gap-2 text-xs">
            <input
              type="radio"
              name={`${uid}-session`}
              value="new"
              checked={form.session === "new"}
              onChange={() => update({ session: "new" })}
            />
            New chat each run
          </label>
          <label className="flex items-center gap-2 text-xs">
            <input
              type="radio"
              name={`${uid}-session`}
              value="reuse"
              checked={form.session === "reuse"}
              onChange={() => update({ session: "reuse" })}
            />
            Continue one chat
          </label>
        </fieldset>

        <details className="rounded-lg border border-line bg-panel2 p-3">
          <summary className="cursor-pointer select-none text-xs font-medium text-muted">Advanced</summary>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <label className="flex flex-col gap-1 text-xs text-muted">
              <span>Harness</span>
              <select
                className="input"
                aria-label="Harness"
                value={form.harness}
                onChange={(e) => update({ harness: e.target.value })}
              >
                <option value="">Bot default</option>
                {form.harness && !readyHarnesses.some((h) => h.name === form.harness) && (
                  <option value={form.harness}>{form.harness}</option>
                )}
                {readyHarnesses.map((harness) => (
                  <option key={harness.name} value={harness.name}>
                    {harness.display_name}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex flex-col gap-1 text-xs text-muted">
              <span>Model</span>
              <input
                type="text"
                className="input"
                aria-label="Model"
                value={form.model}
                onChange={(e) => update({ model: e.target.value })}
              />
            </label>

            <label className="flex flex-col gap-1 text-xs text-muted">
              <span>Missed runs</span>
              <select
                className="input"
                aria-label="Missed runs"
                value={form.misfire}
                onChange={(e) => update({ misfire: e.target.value as ScheduleMisfire })}
              >
                <option value="run-once">Run once when the computer is back</option>
                <option value="skip">Skip missed runs</option>
              </select>
            </label>

            <label className="flex flex-col gap-1 text-xs text-muted">
              <span>Catch-up window</span>
              <input
                type="text"
                className="input font-mono"
                aria-label="Catch-up window"
                value={form.catchup}
                onChange={(e) => update({ catchup: e.target.value })}
              />
            </label>

            <label className="flex flex-col gap-1 text-xs text-muted">
              <span>Timeout</span>
              <input
                type="text"
                className="input font-mono"
                aria-label="Timeout"
                value={form.timeout}
                onChange={(e) => update({ timeout: e.target.value })}
              />
            </label>

            {!schedule && (
              <label className="flex items-center gap-2 self-end text-xs">
                <input
                  type="checkbox"
                  checked={form.paused}
                  onChange={(e) => update({ paused: e.target.checked })}
                />
                Start paused
              </label>
            )}
          </div>
        </details>

        {submitError && (
          <p role="alert" className="whitespace-pre-wrap text-xs text-bad">
            {submitError}
          </p>
        )}
      </div>
    </Modal>
  );
}
