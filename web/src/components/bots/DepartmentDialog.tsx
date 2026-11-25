import React, { useState } from "react";
import { defaultName, validateDepartmentId } from "../../api/bots";
import type { Department, DepartmentCreateInput, DepartmentEditInput } from "../../api/bots-types";
import { useI18n } from "../../lib/i18n";
import { Modal } from "../ui";
import { idError } from "./idError";

export interface DepartmentDialogProps {
  department?: Department | null; // null for create
  onClose: () => void;
  onCreate?: (input: DepartmentCreateInput) => Promise<void>;
  onEdit?: (id: string, input: DepartmentEditInput) => Promise<void>;
}

export function DepartmentDialog({
  department,
  onClose,
  onCreate,
  onEdit,
}: DepartmentDialogProps) {
  const { t } = useI18n();
  const isEditing = Boolean(department);
  const [id, setId] = useState(department?.id ?? "");
  const [name, setName] = useState(department?.name ?? "");
  const [nameManuallyEdited, setNameManuallyEdited] = useState(isEditing);
  const [description, setDescription] = useState(department?.description ?? "");
  const [head, setHead] = useState(department?.head ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const idValidation = !isEditing && id ? validateDepartmentId(id) : null;

  const handleIdChange = (newId: string) => {
    setId(newId);
    if (!nameManuallyEdited) {
      setName(defaultName(newId));
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (isEditing && department && onEdit) {
        await onEdit(department.id, {
          name: name.trim() || undefined,
          description: description.trim() || undefined,
          head: head || undefined,
          clearHead: head === "",
        });
      } else if (!isEditing && onCreate) {
        if (!id || idValidation) return;
        await onCreate({
          id,
          name: name.trim() || undefined,
          description: description.trim() || undefined,
        });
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
      title={t(isEditing ? "bots.editDepartment" : "bots.newDepartment")}
      onClose={onClose}
      width={460}
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            {t("bots.cancel")}
          </button>
          <button
            type="submit"
            form="dept-form"
            className="btn btn-primary"
            disabled={(!isEditing && (!id || Boolean(idValidation))) || busy}
          >
            {t(busy ? "bots.saving" : isEditing ? "bots.save" : "bots.create")}
          </button>
        </div>
      }
    >
      <form id="dept-form" onSubmit={handleSubmit} className="flex flex-col gap-3.5">
        {error && <div className="text-bad text-xs bg-bad-bg p-2.5 rounded-lg">{error}</div>}

        {!isEditing ? (
          <div>
            <label className="block text-xs font-medium text-muted mb-1">
              {t("bots.departmentId")} <span className="text-bad">*</span>
            </label>
            <input
              type="text"
              className="input font-mono"
              placeholder={t("bots.departmentIdExample")}
              value={id}
              onChange={(e) => handleIdChange(e.target.value)}
              autoFocus
            />
            {id && idValidation && (
              <p className="mt-1 text-xs text-bad" role="alert">
                {idError(t, idValidation)}
              </p>
            )}
          </div>
        ) : (
          <div>
            <label className="block text-xs font-medium text-muted mb-1">{t("bots.departmentId")}</label>
            <input type="text" className="input font-mono" value={department?.id} disabled />
          </div>
        )}

        <div>
          <label className="block text-xs font-medium text-muted mb-1">{t("bots.name")}</label>
          <input
            type="text"
            className="input"
            placeholder={t("bots.departmentNameExample")}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setNameManuallyEdited(true);
            }}
          />
        </div>

        <div>
          <label className="block text-xs font-medium text-muted mb-1">{t("bots.description")}</label>
          <textarea
            className="input resize-none h-16"
            placeholder={t("bots.departmentDescriptionHint")}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>

        {isEditing && department && (
          <div>
            <label className="block text-xs font-medium text-muted mb-1">{t("bots.departmentHead")}</label>
            <select className="input" value={head} onChange={(e) => setHead(e.target.value)}>
              <option value="">{t("bots.none")}</option>
              {department.members.map((memberId) => (
                <option key={memberId} value={memberId}>
                  {memberId}
                </option>
              ))}
            </select>
          </div>
        )}
      </form>
    </Modal>
  );
}
