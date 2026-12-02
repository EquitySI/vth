import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, Plus } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  botCreate,
  botDelete,
  botMove,
  botSetEnabled,
  botsList,
  departmentCreate,
  departmentDelete,
  departmentEdit,
  departmentsList,
} from "../api/bots";
import type {
  BotCreateInput,
  BotInfo,
  Department,
  DepartmentCreateInput,
  DepartmentEditInput,
} from "../api/bots-types";
import { errorText } from "../api/cli";
import { Page } from "../components/Layout";
import { BotRow } from "../components/bots/BotRow";
import { DeleteBotDialog } from "../components/bots/DeleteBotDialog";
import { DeleteDepartmentDialog } from "../components/bots/DeleteDepartmentDialog";
import { DepartmentCard } from "../components/bots/DepartmentCard";
import { DepartmentDialog } from "../components/bots/DepartmentDialog";
import { FatherCard } from "../components/bots/FatherCard";
import { MakeHeadDialog } from "../components/bots/MakeHeadDialog";
import { ManageDepartmentDialog } from "../components/bots/ManageDepartmentDialog";
import { MoveBotDialog } from "../components/bots/MoveBotDialog";
import { NewBotDialog } from "../components/bots/NewBotDialog";
import { NewBotFromTemplateDialog } from "../components/dock/NewBotFromTemplateDialog";
import { Empty, Loading } from "../components/ui";
import { useI18n } from "../lib/i18n";

export function Bots() {
  const navigate = useNavigate();
  const { t } = useI18n();
  const qc = useQueryClient();

  const botsQuery = useQuery({
    queryKey: ["bots"],
    queryFn: () => botsList(),
  });

  const deptsQuery = useQuery({
    queryKey: ["departments"],
    queryFn: () => departmentsList(),
  });

  // Dialog states
  const [newBotOpen, setNewBotOpen] = useState(false);
  const [templateOpen, setTemplateOpen] = useState(false);
  const [newDeptOpen, setNewDeptOpen] = useState(false);
  const [editDept, setEditDept] = useState<Department | null>(null);
  const [deleteDept, setDeleteDept] = useState<Department | null>(null);
  const [moveBot, setMoveBot] = useState<BotInfo | null>(null);
  const [deleteBot, setDeleteBot] = useState<BotInfo | null>(null);
  const [headDialog, setHeadDialog] = useState<{
    bot: BotInfo;
    department: Department;
    mode: "make" | "clear";
  } | null>(null);
  const [manageDept, setManageDept] = useState<Department | null>(null);

  const invalidateAll = async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["bots"] }),
      qc.invalidateQueries({ queryKey: ["departments"] }),
    ]);
  };

  const handleCreateBot = async (input: BotCreateInput) => {
    await botCreate(input);
    await invalidateAll();
  };

  const handleCreateDepartment = async (input: DepartmentCreateInput) => {
    await departmentCreate(input);
    await invalidateAll();
  };

  const handleEditDepartment = async (id: string, input: DepartmentEditInput) => {
    await departmentEdit(id, input);
    await invalidateAll();
  };

  const handleDeleteDepartment = async (
    deptId: string,
    options?: { moveTo?: string; force?: boolean },
  ) => {
    await departmentDelete(deptId, options);
    await invalidateAll();
  };

  const handleMoveBot = async (
    botId: string,
    target: { department?: string; unassigned?: boolean },
  ) => {
    await botMove(botId, target);
    await invalidateAll();
  };

  const handleDeleteBot = async (botId: string, purge: boolean) => {
    await botDelete(botId, purge);
    await invalidateAll();
  };

  const handleToggleBotEnabled = async (bot: BotInfo) => {
    await botSetEnabled(bot.id, !bot.enabled);
    await invalidateAll();
  };

  const openHeadDialog = (bot: BotInfo) => {
    if (!bot.department) return;
    const dept = deptsQuery.data?.items.find((d) => d.id === bot.department);
    if (!dept) return;
    setHeadDialog({
      bot,
      department: dept,
      mode: dept.head === bot.id ? "clear" : "make",
    });
  };

  const handleMoveBotUp = async (bot: BotInfo) => {
    if (!bot.department) return;
    const dept = deptsQuery.data?.items.find((d) => d.id === bot.department);
    if (!dept) return;
    const idx = dept.members.indexOf(bot.id);
    if (idx > 0) {
      await botMove(bot.id, { department: dept.id, position: idx - 1 });
      await invalidateAll();
    }
  };

  const handleMoveBotDown = async (bot: BotInfo) => {
    if (!bot.department) return;
    const dept = deptsQuery.data?.items.find((d) => d.id === bot.department);
    if (!dept) return;
    const idx = dept.members.indexOf(bot.id);
    if (idx >= 0 && idx < dept.members.length - 1) {
      await botMove(bot.id, { department: dept.id, position: idx + 1 });
      await invalidateAll();
    }
  };

  const handleMoveDepartmentUp = async (dept: Department) => {
    if (dept.position > 0) {
      await departmentEdit(dept.id, { position: dept.position - 1 });
      await invalidateAll();
    }
  };

  const handleMoveDepartmentDown = async (dept: Department) => {
    const totalDepts = deptsQuery.data?.items.length ?? 0;
    if (dept.position < totalDepts - 1) {
      await departmentEdit(dept.id, { position: dept.position + 1 });
      await invalidateAll();
    }
  };

  if (botsQuery.isLoading || deptsQuery.isLoading) {
    return (
      <Page title={t("bots.title")}>
        <Loading label={t("bots.loading")} />
      </Page>
    );
  }

  if (botsQuery.isError || deptsQuery.isError) {
    const err = botsQuery.error ?? deptsQuery.error;
    return (
      <Page title={t("bots.title")}>
        <div className="card p-6 border-line bg-panel flex flex-col items-center justify-center gap-3 text-center">
          <p className="text-bad text-sm font-medium whitespace-pre-wrap">{errorText(err)}</p>
          <button
            type="button"
            className="btn"
            onClick={() => {
              void botsQuery.refetch();
              void deptsQuery.refetch();
            }}
          >
            {t("bots.retry")}
          </button>
        </div>
      </Page>
    );
  }

  const botsData = botsQuery.data;
  const deptsData = deptsQuery.data;

  const allBots = botsData?.items ?? [];
  const father = allBots.find((b) => b.kind === "father" || b.id === "father");
  const otherBots = allBots.filter((b) => b.kind !== "father" && b.id !== "father");
  const departments = deptsData?.items ?? [];

  // Build map of bots
  const botMap = new Map(allBots.map((b) => [b.id, b]));

  // Unassigned bots
  const unassignedIds = deptsData?.unassigned ?? [];
  const unassignedBots: BotInfo[] = [];
  for (const id of unassignedIds) {
    const b = botMap.get(id);
    if (b) unassignedBots.push(b);
  }
  // Also collect bots with department === null that aren't father or already included
  for (const b of otherBots) {
    if (b.department === null && !unassignedIds.includes(b.id)) {
      unassignedBots.push(b);
    }
  }

  const isEmpty = otherBots.length === 0;

  return (
    <Page
      title={t("bots.title")}
      actions={
        <>
          <button
            type="button"
            className="btn"
            onClick={() => setNewDeptOpen(true)}
            aria-label={t("bots.newDepartment")}
          >
            <Plus size={14} />
            {t("bots.newDepartment")}
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => setNewBotOpen(true)}
            aria-label={t("bots.newBot")}
          >
            <Plus size={14} />
            {t("bots.newBot")}
          </button>
          <button type="button" className="btn" onClick={() => setTemplateOpen(true)} aria-label={t("tpl.newFromTemplate")}>
            <Plus size={14} />
            {t("tpl.newFromTemplate")}
          </button>
          <Link className="btn" to="/bots/schedules" aria-label={t("bots.schedules")}>
            <CalendarClock size={14} />
            {t("bots.schedules")}
          </Link>
        </>
      }
    >
      <div className="flex flex-col gap-6">
        {father && <FatherCard father={father} />}

        {isEmpty ? (
          <Empty>{t("bots.emptyOthers")}</Empty>
        ) : (
          <div className="grid grid-cols-1 min-[700px]:grid-cols-2 min-[1100px]:grid-cols-3 gap-4">
            {departments.map((dept, index) => {
              const deptBots = allBots.filter((b) => dept.members.includes(b.id));
              return (
                <DepartmentCard
                  key={dept.id}
                  department={dept}
                  bots={deptBots}
                  canMoveUp={index > 0}
                  canMoveDown={index < departments.length - 1}
                  onEdit={(d) => setEditDept(d)}
                  onManage={(d) => setManageDept(d)}
                  onMoveUp={handleMoveDepartmentUp}
                  onMoveDown={handleMoveDepartmentDown}
                  onDelete={(d) => setDeleteDept(d)}
                  onMoveBotTo={(b) => setMoveBot(b)}
                  onMoveBotUp={handleMoveBotUp}
                  onMoveBotDown={handleMoveBotDown}
                  onMakeHead={openHeadDialog}
                  onToggleBotEnabled={handleToggleBotEnabled}
                  onDeleteBot={(b) => setDeleteBot(b)}
                />
              );
            })}

            {/* Last card: No department */}
            <section
              aria-labelledby="dept-unassigned-title"
              className="card p-4 flex flex-col justify-between border-line bg-panel shadow-sm"
              data-testid="department-card-unassigned"
            >
              <div>
                <div className="flex items-start justify-between gap-2 border-b border-line/60 pb-3">
                  <div>
                    <h3 id="dept-unassigned-title" className="font-semibold text-base text-fg">
                      {t("bots.noDepartment")}
                    </h3>
                    <p className="mt-1 text-xs text-muted">{t("bots.unassignedAbout")}</p>
                  </div>
                </div>

                <ul
                  className="mt-3 flex flex-col divide-y divide-line/30"
                  aria-label={t("bots.unassignedList")}
                >
                  {unassignedBots.length === 0 ? (
                    <li className="p-3 text-xs text-muted text-center italic">{t("bots.noUnassigned")}</li>
                  ) : (
                    unassignedBots.map((bot) => (
                      <BotRow
                        key={bot.id}
                        bot={bot}
                        department={null}
                        isHead={false}
                        canMoveUp={false}
                        canMoveDown={false}
                        onMoveTo={(b) => setMoveBot(b)}
                        onToggleEnabled={handleToggleBotEnabled}
                        onDelete={(b) => setDeleteBot(b)}
                      />
                    ))
                  )}
                </ul>
              </div>
            </section>
          </div>
        )}
      </div>

      {/* Dialogs */}
      {newBotOpen && (
        <NewBotDialog
          departments={departments}
          onClose={() => setNewBotOpen(false)}
          onSubmit={handleCreateBot}
        />
      )}

      {templateOpen && (
        <NewBotFromTemplateDialog
          departments={departments.map((d) => ({ id: d.id, name: d.name }))}
          onClose={() => setTemplateOpen(false)}
          onCreated={(id) => navigate(`/bots/${id}`)}
        />
      )}

      {newDeptOpen && (
        <DepartmentDialog
          onClose={() => setNewDeptOpen(false)}
          onCreate={handleCreateDepartment}
        />
      )}

      {editDept && (
        <DepartmentDialog
          department={editDept}
          onClose={() => setEditDept(null)}
          onEdit={handleEditDepartment}
        />
      )}

      {deleteDept && (
        <DeleteDepartmentDialog
          department={deleteDept}
          allDepartments={departments}
          onClose={() => setDeleteDept(null)}
          onDelete={handleDeleteDepartment}
        />
      )}

      {moveBot && (
        <MoveBotDialog
          bot={moveBot}
          departments={departments}
          onClose={() => setMoveBot(null)}
          onMove={handleMoveBot}
        />
      )}

      {deleteBot && (
        <DeleteBotDialog
          bot={deleteBot}
          onClose={() => setDeleteBot(null)}
          onDelete={handleDeleteBot}
        />
      )}

      {headDialog && (
        <MakeHeadDialog
          bot={headDialog.bot}
          department={headDialog.department}
          bots={allBots}
          mode={headDialog.mode}
          onClose={() => setHeadDialog(null)}
          onSubmit={(input) => handleEditDepartment(headDialog.department.id, input)}
        />
      )}

      {manageDept && (
        <ManageDepartmentDialog
          department={manageDept}
          bots={allBots}
          onClose={() => setManageDept(null)}
          onSave={handleEditDepartment}
        />
      )}
    </Page>
  );
}
