import React, { useState } from "react";
import type { Department } from "../../api/bots-types";
import { useI18n } from "../../lib/i18n";
import { Modal } from "../ui";

export interface DeleteDepartmentDialogProps {
  department: Department;
  allDepartments: Department[];
  onClose: () => void;
  onDelete: (deptId: string, options?: { moveTo?: string; force?: boolean }) => Promise<void>;
}

export function DeleteDepartmentDialog({
  department,
  allDepartments,
  onClose,
  onDelete,
}: DeleteDepartmentDialogProps) {
  const { t } = useI18n();
  const hasMembers = department.members.length > 0;
  const otherDepartments = allDepartments.filter((d) => d.id !== department.id);

  const [mode, setMode] = useState<"move" | "force">(
    otherDepartments.length > 0 ? "move" : "force",
  );
  const [moveTo, setMoveTo] = useState(otherDepartments[0]?.id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (hasMembers) {
        if (mode === "move") {
          await onDelete(department.id, { moveTo });
        } else {
          await onDelete(department.id, { force: true });
        }
      } else {
        await onDelete(department.id);
      }
      onClose();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const members = t(department.members.length > 1 ? "bots.deptHasMany" : "bots.deptHasOne", { n: department.members.length }).split("{name}");
  const confirmText = t("bots.deleteDeptConfirm").split("{name}");

  return (
    <Modal
      title={t("bots.deleteDeptTitle", { name: department.name })}
      onClose={onClose}
      width={460}
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            {t("bots.cancel")}
          </button>
          <button
            type="submit"
            form="delete-dept-form"
            className="btn bg-bad text-white border-bad hover:bg-bad/90"
            disabled={busy || (hasMembers && mode === "move" && !moveTo)}
          >
            {t(busy ? "bots.deleting" : "bots.deleteDept")}
          </button>
        </div>
      }
    >
      <form id="delete-dept-form" onSubmit={handleSubmit} className="flex flex-col gap-3.5">
        {error && <div className="text-bad text-xs bg-bad-bg p-2.5 rounded-lg">{error}</div>}

        {hasMembers ? (
          <>
            <p className="text-sm text-fg">
              {members[0]}<strong className="text-fg">{department.name}</strong>{members[1]}
            </p>

            <div className="flex flex-col gap-2.5 mt-1">
              {otherDepartments.length > 0 && (
                <label className="flex items-start gap-2.5 cursor-pointer text-xs">
                  <input
                    type="radio"
                    name="delete-mode"
                    checked={mode === "move"}
                    onChange={() => setMode("move")}
                    className="mt-0.5"
                  />
                  <div className="flex-1">
                    <span className="font-medium text-fg">{t("bots.moveBotsTo")}</span>
                    {mode === "move" && (
                      <select
                        className="input mt-1.5"
                        value={moveTo}
                        onChange={(e) => setMoveTo(e.target.value)}
                      >
                        {otherDepartments.map((d) => (
                          <option key={d.id} value={d.id}>
                            {d.name}
                          </option>
                        ))}
                      </select>
                    )}
                  </div>
                </label>
              )}

              <label className="flex items-start gap-2.5 cursor-pointer text-xs">
                <input
                  type="radio"
                  name="delete-mode"
                  checked={mode === "force"}
                  onChange={() => setMode("force")}
                  className="mt-0.5"
                />
                <div className="flex-1">
                  <span className="font-medium text-fg">{t("bots.leaveWithout")}</span>
                </div>
              </label>
            </div>
          </>
        ) : (
          <p className="text-sm text-fg">
            {confirmText[0]}<strong className="text-fg">{department.name}</strong>{confirmText[1]}
          </p>
        )}
      </form>
    </Modal>
  );
}
