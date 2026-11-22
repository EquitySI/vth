import React, { useState } from "react";
import { Link } from "react-router-dom";
import type { BotInfo, Department, DepartmentEditInput } from "../../api/bots-types";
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
          title: `Make ${selected} the head of ${department.name}?`,
          body: `${selected} will manage the bots of ${department.name}: read and change their instructions, skills, memory, files and settings, enable and disable them, create new bots in ${department.name}, take bots out of it, hand them tasks and manage their schedules.`,
          extra: current ? `${current} stops being the head.` : null,
        }
      : current
        ? {
            title: `Stop ${current} being the head of ${department.name}?`,
            body: `${current} keeps its own data and chats but can no longer manage the other bots of ${department.name}.`,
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
      title={`Manage ${department.name}`}
      onClose={onClose}
      width={520}
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button
            type="submit"
            form="manage-department-form"
            className="btn btn-primary"
            disabled={!changed || busy}
          >
            {busy ? "Saving…" : "Save"}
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
            Head
          </label>
          <select
            id="manage-head"
            className="input"
            value={head}
            onChange={(e) => setHead(e.target.value)}
          >
            <option value="">No head</option>
            {memberBots.map((member) => (
              <option key={member.id} value={member.id}>
                {member.name}
              </option>
            ))}
          </select>
        </div>

        <p className="text-sm text-fg">
          A head cannot touch other departments or the chief of staff, cannot change who is head,
          cannot give a bot platform access or extra arguments, and cannot delete a bot without
          your confirmation.
        </p>

        <div className="flex flex-col gap-1 text-sm">
          {head ? (
            <Link className="link" to={`/bots/${head}?tab=chat`}>
              Chat with the head
            </Link>
          ) : (
            <span className="text-muted" aria-disabled="true">
              Chat with the head
            </span>
          )}
          <Link className="link" to={`/bots/schedules?department=${department.id}`}>
            Schedules of this department
          </Link>
        </div>
      </form>
    </Modal>
  );
}
