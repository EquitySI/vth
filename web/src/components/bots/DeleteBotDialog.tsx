import React, { useState } from "react";
import type { BotInfo } from "../../api/bots-types";
import { Modal } from "../ui";

export interface DeleteBotDialogProps {
  bot: BotInfo;
  onClose: () => void;
  onDelete: (botId: string, purge: boolean) => Promise<void>;
}

export function DeleteBotDialog({ bot, onClose, onDelete }: DeleteBotDialogProps) {
  const [purge, setPurge] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onDelete(bot.id, purge);
      onClose();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title={`Delete bot ${bot.name}`}
      onClose={onClose}
      width={440}
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button
            type="submit"
            form="delete-bot-form"
            className="btn bg-bad text-white border-bad hover:bg-bad/90"
            disabled={busy}
          >
            {busy ? "Deleting…" : "Delete bot"}
          </button>
        </div>
      }
    >
      <form id="delete-bot-form" onSubmit={handleSubmit} className="flex flex-col gap-3.5">
        {error && <div className="text-bad text-xs bg-bad-bg p-2.5 rounded-lg">{error}</div>}

        <p className="text-sm text-fg">
          The bot directory moves to <code className="code">bots/.trash</code>. Its chats stay.
        </p>

        <label className="flex items-center gap-2 cursor-pointer text-xs text-muted mt-1">
          <input
            type="checkbox"
            checked={purge}
            onChange={(e) => setPurge(e.target.checked)}
            className="rounded border-line"
          />
          <span>Delete for good</span>
        </label>
      </form>
    </Modal>
  );
}
