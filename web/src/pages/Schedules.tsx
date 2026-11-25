import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Settings as SettingsIcon } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { botsList, departmentsList } from "../api/bots";
import type { BotInfo, DepartmentsListResponse } from "../api/bots-types";
import { errorText } from "../api/cli";
import {
  scheduleDelete,
  schedulePause,
  scheduleResume,
  scheduleRun,
  scheduleShow,
  schedulesList,
  schedulesPauseAll,
  schedulesResumeAll,
} from "../api/schedules";
import type {
  ScheduleDetail,
  ScheduleInfo,
  ScheduleStatus,
} from "../api/schedules-types";
import { Page } from "../components/Layout";
import { ScheduleDetailPane } from "../components/schedules/ScheduleDetailPane";
import { ScheduleForm } from "../components/schedules/ScheduleForm";
import { ScheduleList, scheduleKey } from "../components/schedules/ScheduleList";
import { SchedulerBanner } from "../components/schedules/SchedulerBanner";
import { SchedulerSettingsDialog } from "../components/schedules/SchedulerSettingsDialog";
import { Empty, Loading } from "../components/ui";
import { type MessageKey, useI18n } from "../lib/i18n";

const UNASSIGNED = "unassigned";

const STATUS_OPTIONS: { value: ScheduleStatus | "all"; label: MessageKey }[] = [
  { value: "all", label: "schedules.status.all" },
  { value: "active", label: "schedules.status.active" },
  { value: "paused", label: "schedules.status.paused" },
  { value: "done", label: "schedules.status.done" },
  { value: "bot-disabled", label: "schedules.status.bot-disabled" },
  { value: "scheduler-paused", label: "schedules.status.scheduler-paused" },
];

interface BotChoice {
  id: string;
  name: string;
}

/** The bot ids the Bot filter offers for a department choice (Spec 32 12.5). */
function scopedBotIds(
  department: string,
  departments: DepartmentsListResponse | undefined,
  bots: BotInfo[],
): string[] {
  if (department === UNASSIGNED) return departments?.unassigned ?? [];
  if (department) {
    const found = departments?.items.find((item) => item.id === department);
    return found?.members ?? [];
  }
  return bots.map((bot) => bot.id);
}

/** The schedules overview page of Spec 32 12.5. */
export function Schedules() {
  const { t } = useI18n();
  const qc = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [editing, setEditing] = useState<ScheduleDetail | null>(null);
  const [runningKeys, setRunningKeys] = useState<Set<string>>(() => new Set());
  const [actionError, setActionError] = useState<string | null>(null);
  const [allBusy, setAllBusy] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);

  const department = searchParams.get("department") ?? "";
  const bot = searchParams.get("bot") ?? "";
  const status = (searchParams.get("status") ?? "all") as ScheduleStatus | "all";

  const botsQuery = useQuery({ queryKey: ["bots"], queryFn: () => botsList() });
  const deptsQuery = useQuery({ queryKey: ["departments"], queryFn: () => departmentsList() });

  // `list` refuses a bot together with `--department`, so a chosen bot wins and
  // the department remains a display and navigation filter (Spec 32 10.4, 12.5).
  const departmentArg =
    !bot && department && department !== UNASSIGNED ? department : undefined;
  const listFilter = {
    department: departmentArg,
    bot: bot || undefined,
    status: status === "all" ? undefined : status,
  };

  const listQuery = useQuery({
    queryKey: ["schedules", "list", listFilter],
    queryFn: () => schedulesList(listFilter),
  });

  const invalidate = async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["schedules"] }),
      qc.invalidateQueries({ queryKey: ["schedule-runs"] }),
    ]);
  };

  const changeFilter = (name: "department" | "bot" | "status", value: string) => {
    const next = new URLSearchParams(searchParams);
    if (value === "" || (name === "status" && value === "all")) next.delete(name);
    else next.set(name, value);
    if (name === "department") {
      const currentBot = next.get("bot");
      if (currentBot && !scopedBotIds(value, deptsQuery.data, botsQuery.data?.items ?? []).includes(currentBot)) {
        next.delete("bot");
      }
    }
    setSearchParams(next);
  };

  const pauseAll = async () => {
    if (!window.confirm(t("schedules.pauseAllConfirm"))) return;
    setAllBusy(true);
    setActionError(null);
    try {
      await schedulesPauseAll();
      await invalidate();
    } catch (err) {
      setActionError(errorText(err));
    } finally {
      setAllBusy(false);
    }
  };

  const resumeAll = async () => {
    if (!window.confirm(t("schedules.resumeAllConfirm"))) return;
    setAllBusy(true);
    setActionError(null);
    try {
      await schedulesResumeAll();
      await invalidate();
    } catch (err) {
      setActionError(errorText(err));
    } finally {
      setAllBusy(false);
    }
  };

  const runNow = async (item: ScheduleInfo) => {
    const key = scheduleKey(item);
    setActionError(null);
    setRunningKeys((prev) => new Set(prev).add(key));
    try {
      const handle = await scheduleRun(item.bot_id, item.id, () => {});
      const final = await handle.done;
      if (!final.ok) setActionError(final.error?.message ?? t("schedules.runFailed"));
    } catch (err) {
      setActionError(errorText(err));
    } finally {
      setRunningKeys((prev) => {
        const next = new Set(prev);
        next.delete(key);
        return next;
      });
      await invalidate();
    }
  };

  const togglePause = async (item: ScheduleInfo) => {
    setActionError(null);
    try {
      if (item.enabled) await schedulePause(item.bot_id, item.id);
      else await scheduleResume(item.bot_id, item.id);
      await invalidate();
    } catch (err) {
      setActionError(errorText(err));
    }
  };

  const openEdit = async (item: ScheduleInfo) => {
    setActionError(null);
    try {
      setEditing(await scheduleShow(item.bot_id, item.id));
    } catch (err) {
      setActionError(errorText(err));
    }
  };

  const remove = async (item: ScheduleInfo) => {
    if (!window.confirm(t("schedules.deleteConfirm", { name: item.name }))) return;
    setActionError(null);
    try {
      await scheduleDelete(item.bot_id, item.id);
      if (selectedKey === scheduleKey(item)) setSelectedKey(null);
      await invalidate();
    } catch (err) {
      setActionError(errorText(err));
    }
  };

  const loading = listQuery.isLoading || botsQuery.isLoading || deptsQuery.isLoading;
  const failed = listQuery.isError || botsQuery.isError || deptsQuery.isError;

  const allBots = botsQuery.data?.items ?? [];
  const botNames: Record<string, string> = {};
  for (const item of allBots) botNames[item.id] = item.name;

  const departments = deptsQuery.data;
  const botChoices: BotChoice[] = scopedBotIds(department, departments, allBots).map((id) => ({
    id,
    name: botNames[id] ?? id,
  }));

  const data = listQuery.data;
  const scheduler = data?.scheduler;
  const unassigned = departments?.unassigned ?? [];
  const items = (data?.items ?? []).filter(
    (item) => department !== UNASSIGNED || unassigned.includes(item.bot_id),
  );
  const selected = selectedKey
    ? items.find((item) => scheduleKey(item) === selectedKey)
    : undefined;

  return (
    <Page
      title={t("schedules.title")}
      actions={
        <>
          {scheduler?.enabled === true && (
            <button
              type="button"
              className="btn"
              data-testid="pause-all"
              onClick={() => void pauseAll()}
              disabled={allBusy}
            >
              {t("schedules.pauseAll")}
            </button>
          )}
          {scheduler?.enabled === false && (
            <button
              type="button"
              className="btn"
              data-testid="resume-all"
              onClick={() => void resumeAll()}
              disabled={allBusy}
            >
              {t("schedules.resumeAll")}
            </button>
          )}
          <button
            type="button"
            className="btn"
            aria-label={t("schedules.settings")}
            onClick={() => setSettingsOpen(true)}
          >
            <SettingsIcon size={14} />
            {t("schedules.settings")}
          </button>
        </>
      }
    >
      <div data-testid="schedules-page" className="flex flex-col gap-4">
        {scheduler && <SchedulerBanner scheduler={scheduler} />}

        {loading ? (
          <Loading label={t("schedules.loading")} />
        ) : failed ? (
          <div className="card flex flex-col items-start gap-3 p-4">
            <p className="whitespace-pre-wrap text-sm text-bad">
              {errorText(listQuery.error ?? botsQuery.error ?? deptsQuery.error)}
            </p>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                void listQuery.refetch();
                void botsQuery.refetch();
                void deptsQuery.refetch();
              }}
            >
              {t("bots.retry")}
            </button>
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-end gap-3">
              <label className="flex flex-col gap-1 text-xs text-muted">
                <span>{t("bots.department")}</span>
                <select
                  className="input"
                  value={department}
                  onChange={(e) => changeFilter("department", e.target.value)}
                >
                  <option value="">{t("schedules.allDepartments")}</option>
                  {(departments?.items ?? []).map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
                  <option value={UNASSIGNED}>{t("bots.noDepartment")}</option>
                </select>
              </label>

              <label className="flex flex-col gap-1 text-xs text-muted">
                <span>{t("schedules.bot")}</span>
                <select
                  className="input"
                  value={bot}
                  onChange={(e) => changeFilter("bot", e.target.value)}
                >
                  <option value="">{t("schedules.allBots")}</option>
                  {botChoices.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
                </select>
              </label>

              <label className="flex flex-col gap-1 text-xs text-muted">
                <span>{t("schedules.statusLabel")}</span>
                <select
                  className="input"
                  value={status}
                  onChange={(e) => changeFilter("status", e.target.value)}
                >
                  {STATUS_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {t(option.label)}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            {actionError && (
              <p role="alert" className="whitespace-pre-wrap text-sm text-bad">
                {actionError}
              </p>
            )}

            {items.length === 0 ? (
              <Empty>
                {t("schedules.empty")}
              </Empty>
            ) : (
              <ScheduleList
                items={items}
                showBot
                botNames={botNames}
                selectedKey={selectedKey}
                runningKeys={runningKeys}
                onSelect={(item) => setSelectedKey(scheduleKey(item))}
                onRun={(item) => void runNow(item)}
                onTogglePause={(item) => void togglePause(item)}
                onEdit={(item) => void openEdit(item)}
                onDelete={(item) => void remove(item)}
              />
            )}
          </>
        )}

        {selected && (
          <ScheduleDetailPane
            bot={selected.bot_id}
            scheduleId={selected.id}
            onClose={() => setSelectedKey(null)}
          />
        )}

        {editing && (
          <ScheduleForm
            key={editing.id}
            bot={editing.bot_id}
            schedule={editing}
            onClose={() => setEditing(null)}
            onSaved={(result) => {
              setEditing(null);
              setSelectedKey(`${result.bot_id}/${result.id}`);
              void invalidate();
            }}
          />
        )}

        {settingsOpen && <SchedulerSettingsDialog onClose={() => setSettingsOpen(false)} />}
      </div>
    </Page>
  );
}
