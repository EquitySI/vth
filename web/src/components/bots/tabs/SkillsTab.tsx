import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Plus, Trash2 } from "lucide-react";
import React, { useEffect, useState } from "react";
import {
  skillDelete,
  skillSet,
  skillShow,
  skillsList,
  validateBotId,
} from "../../../api/bots";
import type { SkillListItem } from "../../../api/bots-types";
import type { SkillSource } from "../../../api/dock-types";
import { ApiError, errorText } from "../../../api/cli";
import { useI18n } from "../../../lib/i18n";
import { Badge, Empty, Loading, Modal } from "../../ui";
import { idError } from "../idError";
import type { BotTabProps } from "./index";

/** `bots skills list` names the source of each skill since layout 2; an older answer has none and means own. */
const sourceOf = (s: SkillListItem): SkillSource => (s as { source?: SkillSource }).source ?? "own";
const SOURCE_LABEL = { own: "cfg.skillOwn", shared: "cfg.skillShared", builtin: "cfg.skillBuiltin" } as const;

function formatBytes(bytes: number | null | undefined): string {
  if (bytes == null) return "-";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

export function SkillsTab({ bot }: BotTabProps) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const listQuery = useQuery({
    queryKey: ["bots", bot.id, "skills"],
    queryFn: () => skillsList(bot.id),
  });

  const skills = listQuery.data?.items ?? [];
  const [selectedSkillName, setSelectedSkillName] = useState<string | null>(null);

  // Dialog states
  const [newSkillOpen, setNewSkillOpen] = useState(false);
  const [newSkillName, setNewSkillName] = useState("");
  const [newSkillError, setNewSkillError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  // Editor states
  const [text, setText] = useState("");
  const [sha256, setSha256] = useState("");
  const [originalText, setOriginalText] = useState("");
  const [conflict, setConflict] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);

  // Default selection when skills load
  useEffect(() => {
    if (skills.length > 0 && !selectedSkillName) {
      const first = skills[0];
      if (first) {
        setSelectedSkillName(first.name);
      }
    }
  }, [skills, selectedSkillName]);

  const detailQuery = useQuery({
    queryKey: ["bots", bot.id, "skills", selectedSkillName],
    queryFn: () => skillShow(bot.id, selectedSkillName!),
    enabled: Boolean(selectedSkillName),
  });

  useEffect(() => {
    if (detailQuery.data) {
      setText(detailQuery.data.text);
      setOriginalText(detailQuery.data.text);
      setSha256(detailQuery.data.sha256);
      setConflict(false);
      setSaveError(null);
    }
  }, [detailQuery.data]);

  if (listQuery.isLoading) {
    return <Loading label={t("skills.loading")} />;
  }

  if (listQuery.isError) {
    return (
      <div className="card p-6 border-line bg-panel flex flex-col items-center justify-center gap-3 text-center">
        <p className="text-bad text-sm font-medium whitespace-pre-wrap">
          {errorText(listQuery.error)}
        </p>
        <button
          type="button"
          className="btn"
          onClick={() => void listQuery.refetch()}
        >
          {t("bots.retry")}
        </button>
      </div>
    );
  }

  const deleteText = t("skills.deleteAbout").split("{name}");
  const selectedSkill = skills.find((s) => s.name === selectedSkillName);
  const isDirty = text !== originalText;
  const readOnly = selectedSkill ? sourceOf(selectedSkill) !== "own" : false;

  const handleCreateSkill = async (e: React.FormEvent) => {
    e.preventDefault();
    const idErr = validateBotId(newSkillName);
    if (idErr) {
      setNewSkillError(idError(t, idErr));
      return;
    }
    setCreating(true);
    setNewSkillError(null);
    try {
      const template = `---
name: ${newSkillName}
description: Description of ${newSkillName}.
---

# ${newSkillName}

Instructions for ${newSkillName}...
`;
      await skillSet(bot.id, newSkillName, template);
      await listQuery.refetch();
      setSelectedSkillName(newSkillName);
      setNewSkillOpen(false);
      setNewSkillName("");
    } catch (err: unknown) {
      setNewSkillError(errorText(err));
    } finally {
      setCreating(false);
    }
  };

  const handleSave = async (forceOverwrite = false) => {
    if (!selectedSkillName) return;
    setSaving(true);
    setSaveError(null);
    try {
      const ifMatch = forceOverwrite ? undefined : sha256;
      const res = await skillSet(bot.id, selectedSkillName, text, ifMatch);
      setSha256(res.sha256);
      setOriginalText(text);
      setConflict(false);
      qc.invalidateQueries({ queryKey: ["bots", bot.id, "skills"] });
    } catch (err: unknown) {
      if (
        (err instanceof ApiError && err.kind === "BOT_CONFLICT") ||
        (err as { kind?: string })?.kind === "BOT_CONFLICT"
      ) {
        setConflict(true);
      } else {
        setSaveError(errorText(err));
      }
    } finally {
      setSaving(false);
    }
  };

  const handleReload = async () => {
    setConflict(false);
    setSaveError(null);
    const res = await detailQuery.refetch();
    if (res.data) {
      setText(res.data.text);
      setOriginalText(res.data.text);
      setSha256(res.data.sha256);
    }
  };

  const handleDelete = async () => {
    if (!selectedSkillName) return;
    setDeleting(true);
    try {
      await skillDelete(bot.id, selectedSkillName);
      setConfirmDelete(false);
      setSelectedSkillName(null);
      await listQuery.refetch();
    } catch (err: unknown) {
      setSaveError(errorText(err));
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="grid grid-cols-1 md:grid-cols-12 gap-5 min-h-[500px]">
      {/* Left pane: skills list */}
      <div className="md:col-span-4 flex flex-col gap-3">
        <div className="flex items-center justify-between pb-2 border-b border-line">
          <h2 className="text-sm font-semibold text-fg">{t("skills.title", { n: skills.length })}</h2>
          <button
            type="button"
            className="btn btn-sm btn-primary"
            onClick={() => {
              setNewSkillName("");
              setNewSkillError(null);
              setNewSkillOpen(true);
            }}
          >
            <Plus size={13} /> {t("skills.new")}
          </button>
        </div>

        {skills.length === 0 ? (
          <Empty>{t("skills.empty")}</Empty>
        ) : (
          <div className="flex flex-col gap-1.5 overflow-y-auto max-h-[600px] pr-1">
            {skills.map((s: SkillListItem) => {
              const isSelected = s.name === selectedSkillName;
              return (
                <button
                  key={s.name}
                  type="button"
                  onClick={() => setSelectedSkillName(s.name)}
                  className={`text-left p-3 rounded-xl border transition-all ${
                    isSelected
                      ? "border-accent bg-accent-bg"
                      : "border-line bg-panel hover:bg-hover"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs font-semibold text-fg truncate">
                      {s.name}
                    </span>
                    <Badge kind={sourceOf(s) === "own" ? "accent" : ""}>{t(SOURCE_LABEL[sourceOf(s)])}</Badge>
                    {!s.valid && (
                      <Badge kind="warn" title={s.problem ?? t("skills.invalidTitle")}>
                        {t("skills.invalid")}
                      </Badge>
                    )}
                  </div>
                  <p className="text-xs text-muted mt-1 line-clamp-2">
                    {s.description || t("skills.noDescription")}
                  </p>
                  <div className="mt-1.5 flex items-center justify-between text-[11px] text-faint font-mono">
                    <span>{formatBytes(s.bytes)}</span>
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Right pane: SKILL.md editor */}
      <div className="md:col-span-8 flex flex-col gap-4">
        {selectedSkillName ? (
          detailQuery.isLoading ? (
            <Loading label={t("skills.loadingOne")} />
          ) : detailQuery.isError ? (
            <div className="card p-6 border-line bg-panel flex flex-col items-center justify-center gap-3 text-center">
              <p className="text-bad text-sm font-medium whitespace-pre-wrap">
                {errorText(detailQuery.error)}
              </p>
              <button
                type="button"
                className="btn"
                onClick={() => void detailQuery.refetch()}
              >
                {t("bots.retry")}
              </button>
            </div>
          ) : (
            <div className="flex flex-col gap-3 flex-1">
              {conflict && (
                <div
                  role="alert"
                  className="p-3.5 rounded-xl border border-warn bg-warn-bg text-warn flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-sm"
                >
                  <div className="flex items-center gap-2">
                    <AlertTriangle size={16} className="shrink-0" />
                    <span>
                      {t("editor.conflict", { file: "SKILL.md" })}
                    </span>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={handleReload}
                      disabled={saving}
                    >
                      {t("editor.reload")}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm bg-warn text-white border-warn hover:bg-warn/90"
                      onClick={() => void handleSave(true)}
                      disabled={saving}
                    >
                      {t("editor.overwrite")}
                    </button>
                  </div>
                </div>
              )}

              {saveError && (
                <div className="text-bad text-xs bg-bad-bg p-3 rounded-lg border border-bad">
                  {saveError}
                </div>
              )}

              {readOnly && <div className="text-xs text-muted">{t("cfg.skillReadOnly")}</div>}
              <div className="flex items-center justify-between gap-2 border-b border-line pb-2">
                <div>
                  <h3 className="font-mono text-sm font-bold text-fg">
                    {selectedSkillName}/SKILL.md
                  </h3>
                  {selectedSkill?.description && (
                    <p className="text-xs text-muted mt-0.5">{selectedSkill.description}</p>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  {!readOnly && (
                    <>
                      <button
                        type="button"
                        className="btn btn-sm text-bad hover:border-bad"
                        onClick={() => setConfirmDelete(true)}
                        disabled={saving}
                      >
                        <Trash2 size={13} /> {t("bots.delete")}
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm btn-primary"
                        onClick={() => void handleSave(false)}
                        disabled={saving || !isDirty}
                      >
                        {t(saving ? "bots.saving" : "bots.save")}
                      </button>
                    </>
                  )}
                </div>
              </div>

              <textarea
                aria-label={t("skills.editorLabel")}
                value={text}
                readOnly={readOnly}
                onChange={(e) => setText(e.target.value)}
                className="w-full flex-1 min-h-[420px] font-mono text-xs sm:text-sm bg-panel border border-line rounded-xl p-4 resize-y outline-none focus:border-accent"
                placeholder="---\nname: skill\ndescription: ...\n---\n..."
                spellCheck={false}
              />
            </div>
          )
        ) : (
          <div className="card p-12 border-line bg-panel flex flex-col items-center justify-center text-center text-muted">
            <p>{t("skills.select")}</p>
          </div>
        )}
      </div>

      {/* New skill dialog */}
      {newSkillOpen && (
        <Modal
          title={t("skills.new")}
          onClose={() => setNewSkillOpen(false)}
          width={420}
          footer={
            <div className="flex justify-end gap-2">
              <button
                type="button"
                className="btn"
                onClick={() => setNewSkillOpen(false)}
                disabled={creating}
              >
                {t("bots.cancel")}
              </button>
              <button
                type="submit"
                form="new-skill-form"
                className="btn btn-primary"
                disabled={creating}
              >
                {t(creating ? "bots.creating" : "skills.create")}
              </button>
            </div>
          }
        >
          <form id="new-skill-form" onSubmit={handleCreateSkill} className="flex flex-col gap-3.5">
            {newSkillError && (
              <div className="text-bad text-xs bg-bad-bg p-2.5 rounded-lg border border-bad">
                {newSkillError}
              </div>
            )}
            <div>
              <label className="block text-xs font-medium text-muted mb-1">{t("skills.name")}</label>
              <input
                type="text"
                className="input font-mono"
                placeholder="weekly-report"
                value={newSkillName}
                onChange={(e) => setNewSkillName(e.target.value.toLowerCase())}
                autoFocus
              />
              <p className="text-[11px] text-muted mt-1">
                {t("skills.nameRule")}
              </p>
            </div>
          </form>
        </Modal>
      )}

      {/* Delete confirmation dialog */}
      {confirmDelete && (
        <Modal
          title={t("skills.deleteTitle", { name: selectedSkillName ?? "" })}
          onClose={() => setConfirmDelete(false)}
          width={400}
          footer={
            <div className="flex justify-end gap-2">
              <button
                type="button"
                className="btn"
                onClick={() => setConfirmDelete(false)}
                disabled={deleting}
              >
                {t("bots.cancel")}
              </button>
              <button
                type="button"
                className="btn bg-bad text-white border-bad hover:bg-bad/90"
                onClick={() => void handleDelete()}
                disabled={deleting}
              >
                {t(deleting ? "bots.deleting" : "skills.delete")}
              </button>
            </div>
          }
        >
          <p className="text-sm text-fg">
            {deleteText[0]}<code className="code">{selectedSkillName}</code>{deleteText[1]}
          </p>
        </Modal>
      )}
    </div>
  );
}
