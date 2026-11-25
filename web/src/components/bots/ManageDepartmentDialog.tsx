import React, { useState } from "react";
import { Link } from "react-router-dom";
import type { BotInfo, Department, DepartmentEditInput } from "../../api/bots-types";
import { useI18n } from "../../lib/i18n";
import { Modal } from "../ui";

export interface ManageDepartmentDialogProps {
  department: Department;
  bots: BotInfo[];
  onClose: () => void;
  onSave: (id: string, input: DepartmentEditInput) => Promise<void>;
}

export function ManageDepartmentDialog({
  department,
  bots,
  onClose,
  onSave,
}: ManageDepartmentDialogProps) {
  const { t } = useI18n();
  const [head, setHead] = useState(department.head ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const nameOf = (id: string) => bots.find((b) => b.id === id)?.name ?? id;
  const memberBots = department.members.map(
    (id) => bots.find((b) => b.id === id) ?? { id, name: id },
  );
  const selected = head ? nameOf(head) : null;
  const current = department.head ? nameOf(department.head) : null;
  const changed = head !== (department.head ?? "");

  const preview = !changed
    ? null
    : head && selected
      ? {
          title: t("bots.makeHeadTitle", { bot: selected, dept: department.name }),
          body: t("bots.headPowers", { bot: selected, dept: department.name }),
          extra: current ? t("bots.stopsBeingHead", { name: current }) : null,
        }
      : current
        ? {
            title: t("bots.stopHeadTitle", { bot: current, dept: department.name }),
            body: t("bots.keepsData", { bot: current, dept: department.name }),
            extra: null,
          }
        : null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onSave(department.id, head ? { head } : { clearHead: true });
      onClose();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title={t("bots.manageTitle", { name: department.name })}
      onClose={onClose}
      width={520}
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            {t("bots.cancel")}
          </button>
          <button
            type="submit"
            form="manage-department-form"
            className="btn btn-primary"
            disabled={!changed || busy}
          >
            {t(busy ? "bots.saving" : "bots.save")}
          </button>
        </div>
      }
    >
      <form
        id="manage-department-form"
        onSubmit={handleSubmit}
        className="flex flex-col gap-3.5"
        data-testid={`manage-department-${department.id}`}
      >
        {error && <div className="text-bad text-xs bg-bad-bg p-2.5 rounded-lg">{error}</div>}

        {preview && (
          <div className="flex flex-col gap-2 rounded-lg bg-panel2 p-3">
            <h3 className="text-sm font-semibold text-fg">{preview.title}</h3>
            <p className="text-sm text-fg">{preview.body}</p>
            {preview.extra && <p className="text-sm text-fg">{preview.extra}</p>}
          </div>
        )}

        <div>
          <label className="block text-xs font-medium text-muted mb-1" htmlFor="manage-head">
            {t("bots.head")}
          </label>
          <select
            id="manage-head"
            className="input"
            value={head}
            onChange={(e) => setHead(e.target.value)}
          >
            <option value="">{t("bots.noHead")}</option>
            {memberBots.map((member) => (
              <option key={member.id} value={member.id}>
                {member.name}
              </option>
            ))}
          </select>
        </div>

        <p className="text-sm text-fg">
          {t("bots.headLimits")}
        </p>

        <div className="flex flex-col gap-1 text-sm">
          {head ? (
            <Link className="link" to={`/bots/${head}?tab=chat`}>
              {t("bots.chatWithHead")}
            </Link>
          ) : (
            <span className="text-muted" aria-disabled="true">
              {t("bots.chatWithHead")}
            </span>
          )}
          <Link className="link" to={`/bots/schedules?department=${department.id}`}>
            {t("bots.departmentSchedules")}
          </Link>
        </div>
      </form>
    </Modal>
  );
}
