import React, { useState } from "react";
import type { Department } from "../../api/bots-types";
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

  return (
    <Modal
      title={`Delete department ${department.name}`}
      onClose={onClose}
      width={460}
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button
            type="submit"
            form="delete-dept-form"
            className="btn bg-bad text-white border-bad hover:bg-bad/90"
            disabled={busy || (hasMembers && mode === "move" && !moveTo)}
          >
            {busy ? "Deleting…" : "Delete department"}
          </button>
        </div>
      }
    >
      <form id="delete-dept-form" onSubmit={handleSubmit} className="flex flex-col gap-3.5">
        {error && <div className="text-bad text-xs bg-bad-bg p-2.5 rounded-lg">{error}</div>}

        {hasMembers ? (
          <>
            <p className="text-sm text-fg">
              Department <strong className="text-fg">{department.name}</strong> currently has{" "}
              {department.members.length} member{department.members.length > 1 ? "s" : ""}.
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
                    <span className="font-medium text-fg">Move the bots to</span>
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
                  <span className="font-medium text-fg">Leave them without a department</span>
                </div>
              </label>
            </div>
          </>
        ) : (
          <p className="text-sm text-fg">
            Are you sure you want to delete department{" "}
            <strong className="text-fg">{department.name}</strong>?
          </p>
        )}
      </form>
    </Modal>
  );
}
