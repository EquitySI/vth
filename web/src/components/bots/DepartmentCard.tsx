import type { BotInfo, Department } from "../../api/bots-types";
import { useI18n } from "../../lib/i18n";
import { ActionMenu, BotRow, type MenuItem } from "./BotRow";

export interface DepartmentCardProps {
  department: Department;
  bots: BotInfo[];
  canMoveUp?: boolean;
  canMoveDown?: boolean;
  onManage?: (dept: Department) => void;
  onEdit?: (dept: Department) => void;
  onMoveUp?: (dept: Department) => void;
  onMoveDown?: (dept: Department) => void;
  onDelete?: (dept: Department) => void;
  onMoveBotTo?: (bot: BotInfo) => void;
  onMoveBotUp?: (bot: BotInfo) => void;
  onMoveBotDown?: (bot: BotInfo) => void;
  onMakeHead?: (bot: BotInfo) => void;
  onToggleBotEnabled?: (bot: BotInfo) => void;
  onDeleteBot?: (bot: BotInfo) => void;
}

export function DepartmentCard({
  department,
  bots,
  canMoveUp = false,
  canMoveDown = false,
  onManage,
  onEdit,
  onMoveUp,
  onMoveDown,
  onDelete,
  onMoveBotTo,
  onMoveBotUp,
  onMoveBotDown,
  onMakeHead,
  onToggleBotEnabled,
  onDeleteBot,
}: DepartmentCardProps) {
  const { t } = useI18n();
  const deptMenu: MenuItem[] = [
    ...(onManage
      ? [
          {
            label: t("bots.menuManage"),
            onClick: () => onManage(department),
          },
        ]
      : []),
    ...(onEdit
      ? [
          {
            label: t("bots.menuEdit"),
            onClick: () => onEdit(department),
          },
        ]
      : []),
    ...(onMoveUp
      ? [
          {
            label: t("bots.menuMoveUp"),
            disabled: !canMoveUp,
            onClick: () => onMoveUp(department),
          },
        ]
      : []),
    ...(onMoveDown
      ? [
          {
            label: t("bots.menuMoveDown"),
            disabled: !canMoveDown,
            onClick: () => onMoveDown(department),
          },
        ]
      : []),
    ...(onDelete
      ? [
          {
            label: t("bots.delete"),
            danger: true,
            onClick: () => onDelete(department),
          },
        ]
      : []),
  ];

  // Head first with Head badge, then members in order
  const botMap = new Map(bots.map((b) => [b.id, b]));
  const orderedBots: BotInfo[] = [];

  if (department.head && botMap.has(department.head)) {
    orderedBots.push(botMap.get(department.head)!);
  }

  for (const memberId of department.members) {
    if (memberId !== department.head && botMap.has(memberId)) {
      orderedBots.push(botMap.get(memberId)!);
    }
  }

  const titleId = `dept-${department.id}-title`;

  return (
    <section
      aria-labelledby={titleId}
      className="card p-4 flex flex-col justify-between border-line bg-panel shadow-sm"
      data-testid={`department-card-${department.id}`}
    >
      <div>
        <div className="flex items-start justify-between gap-2 border-b border-line/60 pb-3">
          <div className="min-w-0">
            <h3 id={titleId} className="font-semibold text-base text-fg truncate">
              {department.name}
            </h3>
            {department.description && (
              <p className="mt-1 text-xs text-muted line-clamp-2">{department.description}</p>
            )}
          </div>
          <ActionMenu items={deptMenu} label={t("bots.actionsFor", { name: department.name })} />
        </div>

        <ul className="mt-3 flex flex-col divide-y divide-line/30" aria-label={t("bots.membersOf", { name: department.name })}>
          {orderedBots.length === 0 ? (
            <li className="p-3 text-xs text-muted text-center italic">{t("bots.emptyDepartment")}</li>
          ) : (
            orderedBots.map((bot) => {
              const isHead = department.head === bot.id;
              // Reorder positions in the original members array
              const memberIndex = department.members.indexOf(bot.id);
              const canBotMoveUp = memberIndex > 0;
              const canBotMoveDown = memberIndex >= 0 && memberIndex < department.members.length - 1;

              return (
                <BotRow
                  key={bot.id}
                  bot={bot}
                  department={department}
                  isHead={isHead}
                  canMoveUp={canBotMoveUp}
                  canMoveDown={canBotMoveDown}
                  onMoveTo={onMoveBotTo}
                  onMoveUp={onMoveBotUp}
                  onMoveDown={onMoveBotDown}
                  onMakeHead={onMakeHead}
                  onToggleEnabled={onToggleBotEnabled}
                  onDelete={onDeleteBot}
                />
              );
            })
          )}
        </ul>
      </div>
    </section>
  );
}
