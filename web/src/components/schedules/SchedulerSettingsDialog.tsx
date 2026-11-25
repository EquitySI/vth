import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useState } from "react";
import { errorText } from "../../api/cli";
import { schedulerConfig, schedulerStatus } from "../../api/schedules";
import type { SchedulerConfig, SchedulerStatus } from "../../api/schedules-types";
import { useI18n } from "../../lib/i18n";
import { Loading, Modal } from "../ui";
import { formatLocalTime } from "./TriggerPicker";

let supportedZones: string[] | null = null;

/** The IANA zones the browser knows, or nothing when it cannot list them. */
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

export interface SchedulerSettingsDialogProps {
  onClose: () => void;
}

/** The scheduler settings and status of Spec 32 12.5. */
export function SchedulerSettingsDialog({ onClose }: SchedulerSettingsDialogProps) {
  const { t } = useI18n();
  const configQuery = useQuery({
    queryKey: ["schedules", "config"],
    queryFn: () => schedulerConfig(),
  });
  const statusQuery = useQuery({
    queryKey: ["schedules", "status"],
    queryFn: () => schedulerStatus(),
  });

  if (configQuery.isLoading || statusQuery.isLoading) {
    return (
      <Modal title={t("schedules.schedulerSettings")} onClose={onClose} width={460}>
        <Loading label={t("schedules.loadingSettings")} />
      </Modal>
    );
  }

  if (configQuery.isError || statusQuery.isError || !configQuery.data || !statusQuery.data) {
    return (
      <Modal title={t("schedules.schedulerSettings")} onClose={onClose} width={460}>
        <div className="flex flex-col items-start gap-3">
          <p role="alert" className="whitespace-pre-wrap text-sm text-bad">
            {errorText(configQuery.error ?? statusQuery.error)}
          </p>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              void configQuery.refetch();
              void statusQuery.refetch();
            }}
          >
            {t("bots.retry")}
          </button>
        </div>
      </Modal>
    );
  }

  return (
    <SchedulerSettingsForm
      config={configQuery.data}
      status={statusQuery.data}
      onClose={onClose}
    />
  );
}

/** `HH:mm:ss` of a UTC instant in the browser's zone (Spec 32 12.5). */
function clockTime(iso: string): string {
  const text = formatLocalTime(iso, true);
  const cut = text.indexOf(" ");
  return cut >= 0 ? text.slice(cut + 1) : text;
}

interface SchedulerSettingsFormProps {
  config: SchedulerConfig;
  status: SchedulerStatus;
  onClose: () => void;
}

function SchedulerSettingsForm({ config, status, onClose }: SchedulerSettingsFormProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const listId = useId();
  const [maxConcurrent, setMaxConcurrent] = useState(String(config.max_concurrent_runs));
  const [timezone, setTimezone] = useState(config.default_timezone);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const max = Number(maxConcurrent);
  const valid =
    Number.isInteger(max) && max >= 1 && max <= 4 && timezone.trim().length > 0;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!valid || busy) return;
    setBusy(true);
    setError(null);
    try {
      await schedulerConfig({ maxConcurrent: max, timezone: timezone.trim() });
      await qc.invalidateQueries({ queryKey: ["schedules"] });
      onClose();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const statusText =
    status.running && status.holder
      ? t("schedules.schedulerRunning", { host: status.holder.host, pid: status.holder.pid, time: clockTime(status.holder.heartbeat_at) })
      : t("schedules.schedulerStopped");

  return (
    <Modal
      title={t("schedules.schedulerSettings")}
      onClose={onClose}
      width={460}
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            {t("bots.cancel")}
          </button>
          <button
            type="submit"
            form="scheduler-settings-form"
            className="btn btn-primary"
            disabled={!valid || busy}
          >
            {t(busy ? "schedules.saving" : "bots.save")}
          </button>
        </div>
      }
    >
      <form
        id="scheduler-settings-form"
        onSubmit={(event) => void submit(event)}
        className="flex flex-col gap-3.5"
      >
        <p
          data-testid="scheduler-status"
          className="rounded-lg bg-panel2 px-3 py-2 text-xs text-muted"
        >
          {statusText}
        </p>

        {error && (
          <p role="alert" className="whitespace-pre-wrap text-xs text-bad">
            {error}
          </p>
        )}

        <label className="flex flex-col gap-1 text-xs text-muted">
          <span>{t("schedules.maxConcurrent")}</span>
          <input
            type="number"
            min={1}
            max={4}
            className="input"
            aria-label={t("schedules.maxConcurrent")}
            value={maxConcurrent}
            onChange={(e) => setMaxConcurrent(e.target.value)}
          />
        </label>
        <p className="-mt-2 text-[11px] text-muted">{t("schedules.maxConcurrentHint")}</p>

        <label className="flex flex-col gap-1 text-xs text-muted">
          <span>{t("schedules.defaultTimeZone")}</span>
          <input
            type="text"
            className="input font-mono"
            aria-label={t("schedules.defaultTimeZone")}
            list={listId}
            value={timezone}
            onChange={(e) => setTimezone(e.target.value)}
          />
          <datalist id={listId}>
            {zones().map((zone) => (
              <option key={zone} value={zone} />
            ))}
          </datalist>
        </label>
      </form>
    </Modal>
  );
}
