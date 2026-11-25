import { useId } from "react";
import type { ScheduleTrigger, TriggerInput } from "../../api/schedules-types";
import { type MessageKey, useI18n } from "../../lib/i18n";

export type TriggerKind = "once" | "interval" | "cron";
export type IntervalUnit = "m" | "h" | "d";

/** The editable trigger state of the form (Spec 32 12.4). */
export interface TriggerState {
  kind: TriggerKind;
  /** `datetime-local` value for a once trigger. */
  at: string;
  /** The number of the interval, as typed. */
  every: string;
  unit: IntervalUnit;
  cron: string;
  tz: string;
}

const UNIT_MINUTES: Record<IntervalUnit, number> = { m: 1, h: 60, d: 1440 };

let supportedZones: string[] | null = null;

/** The browser's IANA zone. */
export function browserTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

function zones(): string[] {
  if (supportedZones) return supportedZones;
  try {
    // Some runtimes and the ES2022 lib type do not declare supportedValuesOf.
    const intl: unknown = Intl;
    const list =
      typeof intl === "object" && intl !== null && "supportedValuesOf" in intl
        ? intl.supportedValuesOf
        : undefined;
    if (typeof list !== "function") {
      supportedZones = [];
      return supportedZones;
    }
    const read = list as (key: string) => string[];
    supportedZones = read("timeZone");
  } catch {
    supportedZones = [];
  }
  return supportedZones;
}

function partsInZone(date: Date, timeZone: string) {
  const fmt = new Intl.DateTimeFormat("en-US", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  });
  const parts = fmt.formatToParts(date);
  const value = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return {
    year: value("year"),
    month: value("month"),
    day: value("day"),
    hour: value("hour"),
    minute: value("minute"),
    second: value("second"),
  };
}

const pad = (n: number) => String(n).padStart(2, "0");

/** A UTC instant as `YYYY-MM-DD HH:mm` in the browser's zone. */
export function formatLocalTime(iso: string | null, withSeconds = false): string {
  if (!iso) return "-";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "-";
  const text = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
  return withSeconds ? `${text}:${pad(date.getSeconds())}` : text;
}

/** A UTC instant as `YYYY-MM-DD HH:mm` in a chosen IANA zone. */
export function formatInZone(iso: string | null, timeZone?: string): string {
  if (!iso) return "-";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "-";
  if (!timeZone) return formatLocalTime(iso);
  try {
    const p = partsInZone(date, timeZone);
    return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}`;
  } catch {
    return formatLocalTime(iso);
  }
}

/** The zone used to show the times of a trigger. Intervals have no zone. */
export function triggerZone(trigger: ScheduleTrigger): string {
  return trigger.kind === "interval" ? browserTimeZone() : trigger.timezone;
}

/** Minutes as the compact duration the commands accept (`30m`, `2h`, `1d`). */
export function formatMinutes(minutes: number): string {
  if (minutes > 0 && minutes % 1440 === 0) return `${minutes / 1440}d`;
  if (minutes > 0 && minutes % 60 === 0) return `${minutes / 60}h`;
  return `${minutes}m`;
}

function localInputValue(iso: string, timeZone: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  try {
    const p = partsInZone(date, timeZone);
    return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
  } catch {
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }
}

function intervalParts(minutes: number): { every: string; unit: IntervalUnit } {
  if (minutes > 0 && minutes % 1440 === 0) return { every: String(minutes / 1440), unit: "d" };
  if (minutes > 0 && minutes % 60 === 0) return { every: String(minutes / 60), unit: "h" };
  return { every: String(minutes), unit: "m" };
}

export function defaultTriggerState(): TriggerState {
  return { kind: "interval", at: "", every: "30", unit: "m", cron: "", tz: browserTimeZone() };
}

/** The form state that edits an existing trigger. */
export function triggerStateFrom(trigger: ScheduleTrigger): TriggerState {
  if (trigger.kind === "once") {
    return {
      kind: "once",
      at: localInputValue(trigger.at, trigger.timezone),
      every: "30",
      unit: "m",
      cron: "",
      tz: trigger.timezone,
    };
  }
  if (trigger.kind === "interval") {
    const parts = intervalParts(trigger.minutes);
    return { kind: "interval", at: "", ...parts, cron: "", tz: browserTimeZone() };
  }
  return { kind: "cron", at: "", every: "30", unit: "m", cron: trigger.cron, tz: trigger.timezone };
}

/**
 * The argv input of the current picker state, or null when a field is missing
 * or outside the grammar of Spec 32 10.2. `--tz` belongs only to once and cron.
 */
export function toTriggerInput(state: TriggerState): TriggerInput | null {
  const tz = state.tz.trim() || browserTimeZone();
  if (state.kind === "once") {
    const at = state.at.trim();
    return at ? { at, tz } : null;
  }
  if (state.kind === "interval") {
    if (!/^[1-9][0-9]{0,5}$/.test(state.every.trim())) return null;
    const value = Number(state.every);
    if (value < 5) return null;
    return { every: `${value}${state.unit}` };
  }
  const cron = state.cron.trim();
  return cron ? { cron, tz } : null;
}

/** The minutes of an interval state, or NaN when it cannot be parsed. */
export function intervalMinutesOf(state: TriggerState): number {
  if (!/^[1-9][0-9]{0,5}$/.test(state.every.trim())) return Number.NaN;
  return Number(state.every) * UNIT_MINUTES[state.unit];
}

/** True when two picker states describe the same trigger. */
export function sameTriggerState(a: TriggerState, b: TriggerState): boolean {
  if (a.kind !== b.kind) return false;
  if (a.kind === "interval") return intervalMinutesOf(a) === intervalMinutesOf(b);
  if (a.kind === "once") {
    return a.at.trim() === b.at.trim() && (a.tz.trim() || browserTimeZone()) === (b.tz.trim() || browserTimeZone());
  }
  return a.cron.trim() === b.cron.trim() && (a.tz.trim() || browserTimeZone()) === (b.tz.trim() || browserTimeZone());
}

const KINDS: { id: TriggerKind; label: MessageKey }[] = [
  { id: "once", label: "schedules.kindOnce" },
  { id: "interval", label: "schedules.kindEvery" },
  { id: "cron", label: "schedules.kindCron" },
];

export interface TriggerPickerProps {
  value: TriggerState;
  onChange: (value: TriggerState) => void;
  /** A `SCHEDULE_INVALID` message shown under the picker. */
  error?: string | null;
}

/** The trigger picker of Spec 32 12.4: Once, Every or Cron in a radiogroup. */
export function TriggerPicker({ value, onChange, error }: TriggerPickerProps) {
  const { t } = useI18n();
  const listId = useId();
  const set = (patch: Partial<TriggerState>) => onChange({ ...value, ...patch });

  return (
    <div data-testid="trigger-picker" className="flex flex-col gap-3">
      <div className="seg" role="radiogroup" aria-label={t("schedules.trigger")}>
        {KINDS.map((kind) => (
          <button
            key={kind.id}
            type="button"
            role="radio"
            aria-checked={value.kind === kind.id}
            className={value.kind === kind.id ? "on" : ""}
            onClick={() => set({ kind: kind.id })}
          >
            {t(kind.label)}
          </button>
        ))}
      </div>

      {value.kind === "once" && (
        <label className="flex flex-col gap-1 text-xs text-muted">
          <span>{t("schedules.onceAt")}</span>
          <input
            type="datetime-local"
            className="input"
            aria-label={t("schedules.onceAt")}
            value={value.at}
            onChange={(e) => set({ at: e.target.value })}
          />
        </label>
      )}

      {value.kind === "interval" && (
        <>
          <div className="flex flex-wrap items-end gap-3">
            <label className="flex w-28 flex-col gap-1 text-xs text-muted">
              <span>{t("schedules.kindEvery")}</span>
              <input
                type="number"
                min={5}
                className="input"
                aria-label={t("schedules.kindEvery")}
                value={value.every}
                onChange={(e) => set({ every: e.target.value })}
              />
            </label>
            <label className="flex flex-col gap-1 text-xs text-muted">
              <span>{t("schedules.unit")}</span>
              <select
                className="input"
                aria-label={t("schedules.everyUnit")}
                value={value.unit}
                onChange={(e) => set({ unit: e.target.value as IntervalUnit })}
              >
                <option value="m">{t("schedules.minutes")}</option>
                <option value="h">{t("schedules.hours")}</option>
                <option value="d">{t("schedules.days")}</option>
              </select>
            </label>
          </div>
          <p className="text-xs text-muted">{t("schedules.atLeast5")}</p>
        </>
      )}

      {value.kind === "cron" && (
        <>
          <label className="flex flex-col gap-1 text-xs text-muted">
            <span>{t("schedules.cronExpression")}</span>
            <input
              type="text"
              className="input font-mono"
              aria-label={t("schedules.cronExpression")}
              placeholder="0 9 * * 1-5"
              value={value.cron}
              onChange={(e) => set({ cron: e.target.value })}
            />
          </label>
          <p className="text-xs text-muted">{t("schedules.cronHint")}</p>
        </>
      )}

      {value.kind !== "interval" && (
        <label className="flex flex-col gap-1 text-xs text-muted">
          <span>{t("schedules.timeZone")}</span>
          <input
            type="text"
            className="input font-mono"
            aria-label={t("schedules.timeZone")}
            list={listId}
            value={value.tz}
            onChange={(e) => set({ tz: e.target.value })}
          />
          <datalist id={listId}>
            {zones().map((zone) => (
              <option key={zone} value={zone} />
            ))}
          </datalist>
        </label>
      )}

      {error && (
        <p role="alert" className="whitespace-pre-wrap text-xs text-bad">
          {error}
        </p>
      )}
    </div>
  );
}
