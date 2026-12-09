import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import type { BotInfo } from "../../../api/bots-types";
import { errorText } from "../../../api/cli";
import { chatHarnessesList } from "../../../api/commands";
import {
  scheduleDelete,
  schedulePause,
  scheduleResume,
  scheduleRun,
  scheduleShow,
  schedulesList,
} from "../../../api/schedules";
import type { ScheduleDetail, ScheduleInfo } from "../../../api/schedules-types";
import { Skeleton, UpdatingMark } from "../../../design/primitives";
import { startUpdating } from "../../../design/primitives/updating";
import { createSchedulesApi } from "../../../screens/schedules/client";
import { ScheduleFormHost } from "../../../screens/schedules/ScheduleFormHost";
import { emptyForm, formOf } from "../../../screens/schedules/schedules";
import { ScheduleDetailPane } from "../../schedules/ScheduleDetailPane";
import { ScheduleList, scheduleKey } from "../../schedules/ScheduleList";
import { SchedulerBanner } from "../../schedules/SchedulerBanner";
import { browserTimeZone } from "../../schedules/time";
import { isReady } from "../../chat/harness";
import { useI18n } from "../../../lib/i18n";
import { Empty } from "../../ui";

export interface SchedulesTabProps {
  bot: BotInfo;
}

type Editor = { mode: "create" } | { mode: "edit"; detail: ScheduleDetail };

/** The Schedules tab of the bot workspace (Spec 32 12.4, with the changes of D-129 and D-130): the bot's schedules with
 * the strip of their latest runs, one schedule below, and the design's form, which asks for no id and shows a cron
 * trigger read only. */
export function SchedulesTab({ bot }: SchedulesTabProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [editor, setEditor] = useState<Editor | null>(null);
  const [runningKeys, setRunningKeys] = useState<Set<string>>(() => new Set());
  const [actionError, setActionError] = useState<string | null>(null);
  const api = useMemo(() => createSchedulesApi(), []);
  const harnessesQuery = useQuery({ queryKey: ["chat-harnesses"], queryFn: chatHarnessesList, staleTime: 60_000 });
  // Run now takes no second press while its run is on the way.
  const running = useRef<Set<string>>(new Set());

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

  // A second read with the rows on the page says "Updating"; a first read draws the loading parts.
  const rereading = listQuery.isFetching && !listQuery.isLoading;
  useEffect(() => (rereading ? startUpdating() : undefined), [rereading]);

  const runNow = async (item: ScheduleInfo) => {
    const key = scheduleKey(item);
    if (running.current.has(key)) return;
    running.current.add(key);
    setActionError(null);
    setRunningKeys((prev) => new Set(prev).add(key));
    try {
      const handle = await scheduleRun(item.bot_id, item.id, () => {});
      const final = await handle.done;
      if (!final.ok) setActionError(final.error?.message ?? t("schedules.runFailed"));
    } catch (err) {
      setActionError(errorText(err));
    } finally {
      running.current.delete(key);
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

  if (listQuery.isLoading) return <Skeleton label="Loading the schedules" shape="table" rows={4} />;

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
      <UpdatingMark />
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
        <ScheduleFormHost
          key={editor.mode === "edit" ? editor.detail.id : "new"}
          api={api}
          form={editor.mode === "edit" ? formOf({ ...editor.detail, bot_name: bot.name }) : emptyForm(bot.id, browserTimeZone())}
          bots={[{ id: bot.id, name: bot.name }]}
          harnesses={(harnessesQuery.data ?? []).filter(isReady).map((harness) => harness.name)}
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
