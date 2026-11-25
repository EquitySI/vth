import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { BotInfo } from "../../../api/bots-types";
import { errorText } from "../../../api/cli";
import {
  scheduleDelete,
  schedulePause,
  scheduleResume,
  scheduleRun,
  scheduleShow,
  schedulesList,
} from "../../../api/schedules";
import type { ScheduleDetail, ScheduleInfo } from "../../../api/schedules-types";
import { ScheduleDetailPane } from "../../schedules/ScheduleDetailPane";
import { ScheduleForm } from "../../schedules/ScheduleForm";
import { ScheduleList, scheduleKey } from "../../schedules/ScheduleList";
import { SchedulerBanner } from "../../schedules/SchedulerBanner";
import { useI18n } from "../../../lib/i18n";
import { Empty, Loading } from "../../ui";

export interface SchedulesTabProps {
  bot: BotInfo;
}

type Editor = { mode: "create" } | { mode: "edit"; detail: ScheduleDetail };

/** The Schedules tab of the bot workspace (Spec 32 12.4). */
export function SchedulesTab({ bot }: SchedulesTabProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [editor, setEditor] = useState<Editor | null>(null);
  const [runningKeys, setRunningKeys] = useState<Set<string>>(() => new Set());
  const [actionError, setActionError] = useState<string | null>(null);

  const listQuery = useQuery({
    queryKey: ["schedules", "list", bot.id],
    queryFn: () => schedulesList({ bot: bot.id }),
  });

  const invalidate = async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["schedules"] }),
      qc.invalidateQueries({ queryKey: ["schedule-runs"] }),
    ]);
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
      const detail = await scheduleShow(item.bot_id, item.id);
      setEditor({ mode: "edit", detail });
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

  if (listQuery.isLoading) return <Loading label={t("schedules.loading")} />;

  if (listQuery.isError) {
    return (
      <div className="card flex flex-col items-start gap-3 p-4">
        <p className="whitespace-pre-wrap text-sm text-bad">{errorText(listQuery.error)}</p>
        <button type="button" className="btn btn-sm" onClick={() => void listQuery.refetch()}>
          {t("bots.retry")}
        </button>
      </div>
    );
  }

  const data = listQuery.data;
  const items = data?.items ?? [];
  const selected = selectedKey ? items.find((item) => scheduleKey(item) === selectedKey) : undefined;

  return (
    <div className="flex flex-col gap-4">
      {data?.scheduler && <SchedulerBanner scheduler={data.scheduler} />}

      <div className="flex flex-wrap items-center justify-end gap-2">
        <button type="button" className="btn btn-primary" onClick={() => setEditor({ mode: "create" })}>
          {t("schedules.new")}
        </button>
      </div>

      {actionError && (
        <p role="alert" className="whitespace-pre-wrap text-sm text-bad">
          {actionError}
        </p>
      )}

      {items.length === 0 ? (
        <Empty>{t("schedules.emptyForBot")}</Empty>
      ) : (
        <ScheduleList
          items={items}
          showBot={false}
          selectedKey={selectedKey}
          runningKeys={runningKeys}
          onSelect={(item) => setSelectedKey(scheduleKey(item))}
          onRun={(item) => void runNow(item)}
          onTogglePause={(item) => void togglePause(item)}
          onEdit={(item) => void openEdit(item)}
          onDelete={(item) => void remove(item)}
        />
      )}

      {selected && (
        <ScheduleDetailPane
          bot={selected.bot_id}
          scheduleId={selected.id}
          onClose={() => setSelectedKey(null)}
        />
      )}

      {editor && (
        <ScheduleForm
          key={editor.mode === "edit" ? editor.detail.id : "new"}
          bot={bot.id}
          schedule={editor.mode === "edit" ? editor.detail : undefined}
          onClose={() => setEditor(null)}
          onSaved={(result) => {
            setEditor(null);
            setSelectedKey(`${result.bot_id}/${result.id}`);
            void invalidate();
          }}
        />
      )}
    </div>
  );
}
