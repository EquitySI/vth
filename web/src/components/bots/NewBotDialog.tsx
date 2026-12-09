import React, { useState } from "react";
import type { BotCreateInput, Department } from "../../api/bots-types";
import { useI18n } from "../../lib/i18n";
import { Modal } from "../ui";

export interface NewBotDialogProps {
  departments: Department[];
  onClose: () => void;
  onSubmit: (input: BotCreateInput) => Promise<void>;
}

export function NewBotDialog({ departments, onClose, onSubmit }: NewBotDialogProps) {
  const { t } = useI18n();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [department, setDepartment] = useState("");
  const [harness, setHarness] = useState("");
  const [model, setModel] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // The command makes the id from the name, so the name is what it needs (D-130).
  const nameMissing = name.trim() === "";

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (nameMissing || busy) return;
    setBusy(true);
    setError(null);
    try {
      await onSubmit({
        name: name.trim(),
        description: description.trim() || undefined,
        department: department || undefined,
        harness: harness || undefined,
        model: model.trim() || undefined,
      });
      onClose();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title={t("bots.newBot")}
      onClose={onClose}
      width={500}
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            {t("bots.cancel")}
          </button>
          <button
            type="submit"
            form="new-bot-form"
            className="btn btn-primary"
            disabled={nameMissing || busy}
          >
            {t(busy ? "bots.creating" : "bots.createBot")}
          </button>
        </div>
      }
    >
      <form id="new-bot-form" onSubmit={handleSubmit} className="flex flex-col gap-3.5">
        {error && <div className="text-bad text-xs bg-bad-bg p-2.5 rounded-lg">{error}</div>}

        <div>
          <label className="block text-xs font-medium text-muted mb-1">
            {t("bots.displayName")} <span className="text-bad">*</span>
          </label>
          <input
            type="text"
            className="input"
            placeholder={t("bots.displayNameExample")}
            value={name}
            onChange={(e) => setName(e.target.value)}
            autoFocus
          />
        </div>

        <div>
          <label className="block text-xs font-medium text-muted mb-1">{t("bots.description")}</label>
          <textarea
            className="input resize-none h-16"
            placeholder={t("bots.botDescriptionHint")}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted mb-1">{t("bots.department")}</label>
            <select
              className="input"
              value={department}
              onChange={(e) => setDepartment(e.target.value)}
            >
              <option value="">{t("bots.noDepartment")}</option>
              {departments.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-muted mb-1">{t("bots.harness")}</label>
            <select className="input" value={harness} onChange={(e) => setHarness(e.target.value)}>
              <option value="">{t("bots.defaultAgy")}</option>
              <option value="claude">Claude</option>
              <option value="agy">Antigravity (agy)</option>
              <option value="gemini">Gemini</option>
              <option value="openai">OpenAI</option>
              <option value="codex">Codex</option>
              <option value="grok">Grok</option>
              <option value="omp">OMP</option>
              <option value="devin">Devin</option>
            </select>
          </div>
        </div>

        <div>
          <label className="block text-xs font-medium text-muted mb-1">{t("bots.model")}</label>
          <input
            type="text"
            className="input"
            placeholder={t("bots.modelExample")}
            value={model}
            onChange={(e) => setModel(e.target.value)}
          />
        </div>
      </form>
    </Modal>
  );
}
