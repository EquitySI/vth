import { Link } from "react-router-dom";
import type { ScheduleInfo } from "../../api/schedules-types";
import { useI18n } from "../../lib/i18n";
import { ActionMenu, type MenuItem } from "../bots/BotRow";
import { Badge } from "../ui";
import { formatLocalTime } from "./TriggerPicker";
import { RunStatusBadge, ScheduleStatusBadge } from "./ScheduleStatusBadge";

export interface ScheduleListProps {
  items: ScheduleInfo[];
  /** Adds the Bot column of the overview page (Spec 32 12.5). */
  showBot: boolean;
  selectedKey?: string | null;
  runningKeys?: ReadonlySet<string>;
  botNames?: Record<string, string>;
  onSelect: (item: ScheduleInfo) => void;
  onRun: (item: ScheduleInfo) => void;
  onTogglePause: (item: ScheduleInfo) => void;
  onEdit: (item: ScheduleInfo) => void;
  onDelete: (item: ScheduleInfo) => void;
}

export const scheduleKey = (item: { bot_id: string; id: string }) => `${item.bot_id}/${item.id}`;

/** The schedule rows of Spec 32 12.4; the overview page of 12.5 reuses them with `showBot`. */
export function ScheduleList({
  items,
  showBot,
  selectedKey,
  runningKeys,
  botNames,
  onSelect,
  onRun,
  onTogglePause,
  onEdit,
  onDelete,
}: ScheduleListProps) {
  const { t } = useI18n();
  return (
    <div data-testid="schedule-list" className="overflow-x-auto rounded-xl border border-line bg-panel">
      <table className="grid">
        <thead>
          <tr>
            {showBot && <th scope="col">{t("schedules.bot")}</th>}
            <th scope="col">{t("bots.name")}</th>
            <th scope="col">{t("schedules.trigger")}</th>
            <th scope="col">{t("schedules.statusLabel")}</th>
            <th scope="col">{t("schedules.nextRun")}</th>
            <th scope="col">{t("schedules.lastRun")}</th>
            <th scope="col" className="r">
              {t("bots.actions")}
            </th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => {
            const key = scheduleKey(item);
            const running = runningKeys?.has(key) ?? false;
            const menu: MenuItem[] = [
              { label: t("schedules.runNow"), disabled: running, onClick: () => onRun(item) },
              {
                label: t(item.enabled ? "schedules.pause" : "schedules.resume"),
                onClick: () => onTogglePause(item),
              },
              { label: t("bots.menuEdit"), onClick: () => onEdit(item) },
              { label: t("bots.delete"), danger: true, onClick: () => onDelete(item) },
            ];

            return (
              <tr
                key={key}
                data-testid={`schedule-row-${item.bot_id}-${item.id}`}
                className={selectedKey === key ? "sel cursor-pointer" : "cursor-pointer"}
                tabIndex={0}
                onClick={() => onSelect(item)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onSelect(item);
                  }
                }}
              >
                {showBot && (
                  <td className="whitespace-nowrap">
                    <Link
                      to={`/bots/${item.bot_id}?tab=schedules`}
                      onClick={(e) => e.stopPropagation()}
                      className="text-accent hover:underline"
                    >
                      {botNames?.[item.bot_id] ?? item.bot_id}
                    </Link>
                  </td>
                )}
                <td className="min-w-40">
                  <div className="font-medium text-fg">{item.name}</div>
                  <div className="font-mono text-xs text-muted">{item.id}</div>
                  {running && (
                    <div className="mt-1 text-[11px] text-muted">
                      {t("schedules.keepOpen")}
                    </div>
                  )}
                </td>
                <td className="whitespace-nowrap font-mono text-xs">{item.trigger_text}</td>
                <td className="whitespace-nowrap">
                  <div className="flex items-center gap-1.5">
                    <ScheduleStatusBadge status={item.status} />
                    {running && <Badge kind="accent">{t("schedules.running")}</Badge>}
                  </div>
                </td>
                <td className="whitespace-nowrap font-mono text-xs">
                  {formatLocalTime(item.next_run_at)}
                </td>
                <td className="whitespace-nowrap">
                  {item.last_run ? (
                    <div className="flex items-center gap-1.5">
                      <RunStatusBadge status={item.last_run.status} />
                      <span className="font-mono text-xs text-muted">
                        {formatLocalTime(item.last_run.started_at)}
                      </span>
                    </div>
                  ) : (
                    "-"
                  )}
                </td>
                <td className="r">
                  <ActionMenu items={menu} label={t("bots.actionsFor", { name: item.name })} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
