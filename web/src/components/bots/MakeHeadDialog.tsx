import React, { useState } from "react";
import type { BotInfo, Department, DepartmentEditInput } from "../../api/bots-types";
import { useI18n } from "../../lib/i18n";
import { Modal } from "../ui";

export interface MakeHeadDialogProps {
  bot: BotInfo;
  department: Department;
  bots: BotInfo[];
  mode: "make" | "clear";
  onClose: () => void;
  onSubmit: (input: DepartmentEditInput) => Promise<void>;
}

export function MakeHeadDialog({
  bot,
  department,
  bots,
  mode,
  onClose,
  onSubmit,
}: MakeHeadDialogProps) {
  const { t } = useI18n();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const nameOf = (id: string) => bots.find((b) => b.id === id)?.name ?? id;
  const currentHead =
    department.head && department.head !== bot.id ? nameOf(department.head) : null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onSubmit(mode === "make" ? { head: bot.id } : { clearHead: true });
      onClose();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title={
        t(mode === "make" ? "bots.makeHeadTitle" : "bots.stopHeadTitle", { bot: bot.name, dept: department.name })
      }
      onClose={onClose}
      width={520}
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            {t("bots.cancel")}
          </button>
          <button
            type="submit"
            form="make-head-form"
            className="btn btn-primary"
            disabled={busy}
          >
            {t(busy ? "bots.saving" : mode === "make" ? "bots.makeHead" : "bots.clearHead")}
          </button>
        </div>
      }
    >
      <form
        id="make-head-form"
        onSubmit={handleSubmit}
        className="flex flex-col gap-3.5"
        data-testid="make-head-dialog"
      >
        {error && <div className="text-bad text-xs bg-bad-bg p-2.5 rounded-lg">{error}</div>}

        {mode === "make" ? (
          <>
            <p className="text-sm text-fg">
              {t("bots.headPowers", { bot: bot.name, dept: department.name })}
            </p>
            <p className="text-sm text-fg">
              {t("bots.headLimits")}
            </p>
            {currentHead && (
              <p className="text-sm text-fg">{t("bots.stopsBeingHead", { name: currentHead })}</p>
            )}
          </>
        ) : (
          <p className="text-sm text-fg">
            {t("bots.keepsData", { bot: bot.name, dept: department.name })}
          </p>
        )}
      </form>
    </Modal>
  );
}
