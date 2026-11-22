import React, { useState } from "react";
import type { BotInfo, Department } from "../../api/bots-types";
import { Modal } from "../ui";

export interface MoveBotDialogProps {
  bot: BotInfo;
  departments: Department[];
  onClose: () => void;
  onMove: (botId: string, target: { department?: string; unassigned?: boolean }) => Promise<void>;
}

export function MoveBotDialog({ bot, departments, onClose, onMove }: MoveBotDialogProps) {
  const [targetDept, setTargetDept] = useState(bot.department ?? "unassigned");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (targetDept === "unassigned") {
        await onMove(bot.id, { unassigned: true });
      } else {
        await onMove(bot.id, { department: targetDept });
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
      title={`Move bot ${bot.name}`}
      onClose={onClose}
      width={420}
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button type="submit" form="move-bot-form" className="btn btn-primary" disabled={busy}>
            {busy ? "Moving…" : "Move"}
          </button>
        </div>
      }
    >
      <form id="move-bot-form" onSubmit={handleSubmit} className="flex flex-col gap-3.5">
        {error && <div className="text-bad text-xs bg-bad-bg p-2.5 rounded-lg">{error}</div>}

        <p className="text-xs text-muted">
          Choose a department to move <strong className="text-fg">{bot.name}</strong> to:
        </p>

        <div>
          <label className="block text-xs font-medium text-muted mb-1">Destination Department</label>
          <select
            className="input"
            value={targetDept}
            onChange={(e) => setTargetDept(e.target.value)}
            autoFocus
          >
            <option value="unassigned">No department</option>
            {departments.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
        </div>
      </form>
    </Modal>
  );
}
