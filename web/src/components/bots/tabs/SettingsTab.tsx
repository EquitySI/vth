import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Trash2 } from "lucide-react";
import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  botDelete,
  botEdit,
  botMove,
  botSetEnabled,
  departmentsList,
} from "../../../api/bots";
import type {
  BotEditInput,
  Department,
  PlatformAccess,
} from "../../../api/bots-types";
import { errorText } from "../../../api/cli";
import {
  chatHarnessesList,
  chatModels,
  chatReasoning,
  type HarnessInfo,
  type ModelInfo,
} from "../../../api/commands";
import { useI18n } from "../../../lib/i18n";
import { CopyCommand } from "../../chat/HarnessPanel";
import { DeleteBotDialog } from "../DeleteBotDialog";
import type { BotTabProps } from "./index";

export function SettingsTab({ bot }: BotTabProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const navigate = useNavigate();

  const isFather = bot.kind === "father" || bot.id === "father";

  // Form states
  const [name, setName] = useState(bot.name);
  const [description, setDescription] = useState(bot.description);
  const [harness, setHarness] = useState(bot.harness.name ?? "");
  const [model, setModel] = useState(bot.harness.model ?? "");
  const [customModel, setCustomModel] = useState("");
  const [isCustomModel, setIsCustomModel] = useState(false);
  const [reasoning, setReasoning] = useState(bot.harness.reasoning ?? "");
  const [platformAccess, setPlatformAccess] = useState<PlatformAccess>(bot.platform_access);
  const extraArgs = bot.harness.extra_args ?? [];
  const [clearArgs, setClearArgs] = useState(false);
  const [enabled, setEnabled] = useState(bot.enabled);
  const [deptId, setDeptId] = useState(bot.department ?? "");

  const [saving, setSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);

  // Queries for harnesses, models, reasoning, departments
  const harnessesQuery = useQuery({
    queryKey: ["chat", "harnesses"],
    queryFn: () => chatHarnessesList(),
    enabled: !isFather,
  });

  const modelsQuery = useQuery({
    queryKey: ["chat", "models", harness],
    queryFn: () => chatModels(harness),
    enabled: !isFather && Boolean(harness),
  });

  const reasoningQuery = useQuery({
    queryKey: ["chat", "reasoning", harness, model],
    queryFn: () => chatReasoning(harness, model || undefined),
    enabled: !isFather && Boolean(harness),
  });

  const deptsQuery = useQuery({
    queryKey: ["departments"],
    queryFn: () => departmentsList(),
    enabled: !isFather,
  });

  const readyHarnesses = (harnessesQuery.data ?? []).filter(
    (h: HarnessInfo) => h.status === "ready",
  );

  const availableModels = modelsQuery.data?.items ?? [];
  const reasoningLevels = reasoningQuery.data?.items ?? [];
  const departments = deptsQuery.data?.items ?? [];

  const handleHarnessChange = (newHarness: string) => {
    setHarness(newHarness);
    setModel("");
    setCustomModel("");
    setIsCustomModel(false);
    setReasoning("");
  };

  const handleModelSelect = (selected: string) => {
    if (selected === "__custom__") {
      setIsCustomModel(true);
      setModel(customModel);
    } else {
      setIsCustomModel(false);
      setModel(selected);
    }
  };

  const handleCustomModelChange = (customVal: string) => {
    setCustomModel(customVal);
    setModel(customVal);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setSaveError(null);
    setSaveSuccess(false);

    try {
      const editInput: BotEditInput = {};
      let hasEdit = false;

      if (name !== bot.name) {
        editInput.name = name;
        hasEdit = true;
      }
      if (description !== bot.description) {
        editInput.description = description;
        hasEdit = true;
      }

      if (!isFather) {
        if (harness !== (bot.harness.name ?? "")) {
          editInput.harness = harness;
          hasEdit = true;
        }

        const effectiveModel = isCustomModel ? customModel.trim() : model.trim();
        const oldModel = (bot.harness.model ?? "").trim();
        if (effectiveModel !== oldModel) {
          if (effectiveModel) {
            editInput.model = effectiveModel;
          } else {
            editInput.clearModel = true;
          }
          hasEdit = true;
        }

        const effectiveReasoning = reasoning.trim();
        const oldReasoning = (bot.harness.reasoning ?? "").trim();
        if (effectiveReasoning !== oldReasoning) {
          if (effectiveReasoning) {
            editInput.reasoning = effectiveReasoning;
          } else {
            editInput.clearReasoning = true;
          }
          hasEdit = true;
        }

        if (platformAccess !== bot.platform_access) {
          editInput.platformAccess = platformAccess;
          hasEdit = true;
        }

        // Extra arguments are set only on the person's own terminal; this tab can only remove them.
        if (clearArgs && extraArgs.length > 0) {
          editInput.clearArgs = true;
          hasEdit = true;
        }
      }

      // Execute botEdit only if changed
      if (hasEdit) {
        await botEdit(bot.id, editInput);
      }

      // Enable / Disable
      if (!isFather && enabled !== bot.enabled) {
        await botSetEnabled(bot.id, enabled);
      }

      // Department move
      if (!isFather) {
        const oldDept = bot.department ?? "";
        if (deptId !== oldDept) {
          if (!deptId || deptId === "unassigned") {
            await botMove(bot.id, { unassigned: true });
          } else {
            await botMove(bot.id, { department: deptId });
          }
        }
      }

      await Promise.all([
        qc.invalidateQueries({ queryKey: ["bots"] }),
        qc.invalidateQueries({ queryKey: ["bots", bot.id] }),
      ]);

      setClearArgs(false);
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 2500);
    } catch (err: unknown) {
      setSaveError(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteBot = async (botId: string, purge: boolean) => {
    await botDelete(botId, purge);
    await qc.invalidateQueries({ queryKey: ["bots"] });
    navigate("/bots");
  };

  const dangerAbout = t("settings.dangerAbout").split("{path}");

  return (
    <div className="max-w-2xl flex flex-col gap-6">
      <form onSubmit={handleSave} className="flex flex-col gap-5">
        {saveError && (
          <div className="text-bad text-xs bg-bad-bg p-3 rounded-lg border border-bad">
            {saveError}
          </div>
        )}

        {/* Basic info */}
        <div>
          <label className="block text-xs font-semibold text-fg mb-1">{t("bots.name")}</label>
          <input
            type="text"
            className="input"
            value={name}
            onChange={(e) => setName(e.target.value)}
            required
          />
        </div>

        <div>
          <label className="block text-xs font-semibold text-fg mb-1">{t("bots.description")}</label>
          <textarea
            className="input resize-y min-h-[70px]"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>

        {/* Bot-only settings */}
        {!isFather && (
          <>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-semibold text-fg mb-1">{t("bots.harness")}</label>
                <select
                  className="input"
                  value={harness}
                  onChange={(e) => handleHarnessChange(e.target.value)}
                >
                  <option value="">{t("settings.defaultHarness")}</option>
                  {readyHarnesses.map((h: HarnessInfo) => (
                    <option key={h.name} value={h.name}>
                      {h.display_name} ({h.name})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-xs font-semibold text-fg mb-1">{t("bots.model")}</label>
                <select
                  className="input"
                  value={isCustomModel ? "__custom__" : model}
                  onChange={(e) => handleModelSelect(e.target.value)}
                >
                  <option value="">{t("settings.defaultModel")}</option>
                  {availableModels.map((m: ModelInfo) => (
                    <option key={m.id} value={m.id}>
                      {m.name}
                    </option>
                  ))}
                  <option value="__custom__">{t("settings.customModel")}</option>
                </select>
                {isCustomModel && (
                  <input
                    type="text"
                    className="input mt-1.5 font-mono text-xs"
                    placeholder={t("settings.enterModelId")}
                    value={customModel}
                    onChange={(e) => handleCustomModelChange(e.target.value)}
                    autoFocus
                  />
                )}
              </div>
            </div>

            {/* Reasoning (hidden when empty) */}
            {reasoningLevels.length > 0 && (
              <div>
                <label className="block text-xs font-semibold text-fg mb-1">{t("settings.reasoning")}</label>
                <select
                  className="input"
                  value={reasoning}
                  onChange={(e) => setReasoning(e.target.value)}
                >
                  <option value="">{t("settings.reasoningNone")}</option>
                  {reasoningLevels.map((r: string) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* Platform access */}
            <div>
              <label className="block text-xs font-semibold text-fg mb-1">{t("settings.platformAccess")}</label>
              <select
                className="input"
                value={platformAccess}
                onChange={(e) => setPlatformAccess(e.target.value as PlatformAccess)}
              >
                <option value="read">{t("settings.accessRead")}</option>
                <option value="none">{t("settings.accessNone")}</option>
              </select>
              <p className="text-xs text-muted mt-1">
                {t("settings.accessAbout")}
              </p>
            </div>

            {/* Extra arguments: read-only here, set on the person's own terminal (Spec 31 E7) */}
            <div>
              <span id="bot-extra-args" className="block text-xs font-semibold text-fg mb-1">{t("settings.extraArgs")}</span>
              <pre aria-labelledby="bot-extra-args" className="rounded bg-bg px-2 py-1.5 font-mono text-xs whitespace-pre-wrap">
                {extraArgs.length > 0 ? extraArgs.join("\n") : t("settings.noExtraArgs")}
              </pre>
              <p className="text-xs text-muted mt-1 leading-relaxed">
                {t("settings.extraArgsAbout")}
              </p>
              <p className="text-xs text-muted mt-1 flex flex-wrap items-center gap-1.5">
                {t("settings.extraArgsOnTerminal")} <CopyCommand text={`vth bots edit ${bot.id} --arg FLAG`} />
              </p>
              {extraArgs.length > 0 && (
                <label className="mt-1.5 flex items-center gap-2 text-xs text-fg">
                  <input type="checkbox" checked={clearArgs} onChange={(e) => setClearArgs(e.target.checked)} />
                  {t("settings.clearExtraArgs")}
                </label>
              )}
            </div>

            {/* Enabled switch */}
            <div className="pt-2">
              <label className="flex items-center gap-2.5 cursor-pointer text-sm font-medium text-fg">
                <input
                  type="checkbox"
                  checked={enabled}
                  onChange={(e) => setEnabled(e.target.checked)}
                  className="rounded border-line"
                />
                <span>{t("settings.enabled")}</span>
              </label>
              <p className="text-xs text-muted mt-0.5">
                {t("settings.enabledAbout")}
              </p>
            </div>

            {/* Department select */}
            <div>
              <label className="block text-xs font-semibold text-fg mb-1">{t("bots.department")}</label>
              <select
                className="input"
                value={deptId}
                onChange={(e) => setDeptId(e.target.value)}
              >
                <option value="">{t("bots.noDepartment")}</option>
                {departments.map((d: Department) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
            </div>
          </>
        )}

        {/* Submit button */}
        <div className="flex items-center gap-3 pt-3 border-t border-line">
          <button
            type="submit"
            className="btn btn-primary"
            disabled={saving}
          >
            {t(saving ? "bots.saving" : "settings.save")}
          </button>
          {saveSuccess && (
            <span className="text-good flex items-center gap-1 text-xs font-medium">
              <Check size={13} /> {t("settings.saved")}
            </span>
          )}
        </div>
      </form>

      {/* Danger zone / Delete bot */}
      {!isFather && (
        <div className="pt-6 border-t border-line flex flex-col gap-3">
          <h3 className="text-sm font-semibold text-bad">{t("settings.dangerZone")}</h3>
          <p className="text-xs text-muted">
            {dangerAbout[0]}<code className="code">bots/.trash</code>{dangerAbout[1]}
          </p>
          <div>
            <button
              type="button"
              className="btn text-bad border-bad hover:bg-bad-bg"
              onClick={() => setDeleteOpen(true)}
            >
              <Trash2 size={13} /> {t("settings.deleteBotMore")}
            </button>
          </div>
        </div>
      )}

      {/* Delete bot modal */}
      {deleteOpen && (
        <DeleteBotDialog
          bot={bot}
          onClose={() => setDeleteOpen(false)}
          onDelete={handleDeleteBot}
        />
      )}
    </div>
  );
}
