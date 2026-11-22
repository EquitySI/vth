import React, { useState } from "react";
import type { BotInfo, Department, DepartmentEditInput } from "../../api/bots-types";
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
        mode === "make"
          ? `Make ${bot.name} the head of ${department.name}?`
          : `Stop ${bot.name} being the head of ${department.name}?`
      }
      onClose={onClose}
      width={520}
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button
            type="submit"
            form="make-head-form"
            className="btn btn-primary"
            disabled={busy}
          >
            {busy ? "Saving…" : mode === "make" ? "Make head" : "Clear head"}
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
              {bot.name} will manage the bots of {department.name}: read and change their
              instructions, skills, memory, files and settings, enable and disable them, create new
              bots in {department.name}, take bots out of it, hand them tasks and manage their
              schedules.
            </p>
            <p className="text-sm text-fg">
              A head cannot touch other departments or the chief of staff, cannot change who is
              head, cannot give a bot platform access or extra arguments, and cannot delete a bot
              without your confirmation.
            </p>
            {currentHead && (
              <p className="text-sm text-fg">{currentHead} stops being the head.</p>
            )}
          </>
        ) : (
          <p className="text-sm text-fg">
            {bot.name} keeps its own data and chats but can no longer manage the other bots of{" "}
            {department.name}.
          </p>
        )}
      </form>
    </Modal>
  );
}
