import React, { useState } from "react";
import { defaultName, validateBotId } from "../../api/bots";
import type { BotCreateInput, Department } from "../../api/bots-types";
import { Modal } from "../ui";

export interface NewBotDialogProps {
  departments: Department[];
  onClose: () => void;
  onSubmit: (input: BotCreateInput) => Promise<void>;
}

export function NewBotDialog({ departments, onClose, onSubmit }: NewBotDialogProps) {
  const [id, setId] = useState("");
  const [name, setName] = useState("");
  const [nameManuallyEdited, setNameManuallyEdited] = useState(false);
  const [description, setDescription] = useState("");
  const [department, setDepartment] = useState("");
  const [harness, setHarness] = useState("");
  const [model, setModel] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const idValidation = id ? validateBotId(id) : "ID is required";

  const handleIdChange = (newId: string) => {
    setId(newId);
    if (!nameManuallyEdited) {
      setName(defaultName(newId));
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (idValidation) return;
    setBusy(true);
    setError(null);
    try {
      await onSubmit({
        id,
        name: name.trim() || undefined,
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
      title="New bot"
      onClose={onClose}
      width={500}
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button
            type="submit"
            form="new-bot-form"
            className="btn btn-primary"
            disabled={Boolean(idValidation) || busy}
          >
            {busy ? "Creating…" : "Create bot"}
          </button>
        </div>
      }
    >
      <form id="new-bot-form" onSubmit={handleSubmit} className="flex flex-col gap-3.5">
        {error && <div className="text-bad text-xs bg-bad-bg p-2.5 rounded-lg">{error}</div>}

        <div>
          <label className="block text-xs font-medium text-muted mb-1">
            Bot ID <span className="text-bad">*</span>
          </label>
          <input
            type="text"
            className="input font-mono"
            placeholder="e.g. analyst-2"
            value={id}
            onChange={(e) => handleIdChange(e.target.value)}
            autoFocus
          />
          {id && idValidation && (
            <p className="mt-1 text-xs text-bad" role="alert">
              {idValidation}
            </p>
          )}
        </div>

        <div>
          <label className="block text-xs font-medium text-muted mb-1">Display Name</label>
          <input
            type="text"
            className="input"
            placeholder="e.g. Analyst 2"
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setNameManuallyEdited(true);
            }}
          />
        </div>

        <div>
          <label className="block text-xs font-medium text-muted mb-1">Description</label>
          <textarea
            className="input resize-none h-16"
            placeholder="What this bot does…"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-medium text-muted mb-1">Department</label>
            <select
              className="input"
              value={department}
              onChange={(e) => setDepartment(e.target.value)}
            >
              <option value="">No department</option>
              {departments.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-muted mb-1">Harness</label>
            <select className="input" value={harness} onChange={(e) => setHarness(e.target.value)}>
              <option value="">Default (agy)</option>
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
          <label className="block text-xs font-medium text-muted mb-1">Model</label>
          <input
            type="text"
            className="input"
            placeholder="e.g. sonnet, haiku, gpt-4o"
            value={model}
            onChange={(e) => setModel(e.target.value)}
          />
        </div>
      </form>
    </Modal>
  );
}
